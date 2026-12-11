"""Cliente CDP local, sem dependências externas.

Este módulo é apenas transporte e descoberta; o uso pelo agente depende da matriz
completa de segurança e não é autorizado por sua existência.
"""
import base64
import ctypes
import fcntl
import hashlib
import json
import os
import re
import queue
import select
import shutil
import signal
import socket
import struct
import subprocess
import threading
import time
import urllib.request
from urllib.parse import urljoin, urlsplit, urlunsplit


class ErroNavegador(Exception):
    pass


class _ErroTaint(ErroNavegador):
    """Falha de estado persistente exige encerrar o navegador."""


class DescobertaNavegador:
    NOMES = ('chromium', 'chromium-browser', 'google-chrome-stable', 'google-chrome')

    @classmethod
    def descobrir(cls):
        for nome in cls.NOMES:
            caminho = shutil.which(nome)
            if caminho and os.path.isfile(caminho) and os.access(caminho, os.X_OK):
                return os.path.realpath(caminho)
        return None


class ProcessoNavegador:
    """Perfil dedicado 0700 e processo encerrado quando o lado Python morre."""
    def __init__(self, executavel, perfil, visivel=False):
        if not os.path.isabs(executavel) or not os.path.isfile(executavel) or not os.access(executavel, os.X_OK):
            raise ErroNavegador('navegador não disponível')
        perfil = os.path.abspath(perfil)
        if os.path.lexists(perfil) and (os.path.islink(perfil) or not os.path.isdir(perfil)):
            raise ErroNavegador('perfil deve ser diretório sem link simbólico')
        if os.path.realpath(perfil) != perfil:
            raise ErroNavegador('perfil não pode atravessar links simbólicos')
        os.makedirs(perfil, mode=0o700, exist_ok=True)
        os.chmod(perfil, 0o700)
        self.perfil, self.processo = perfil, None
        self.executavel, self.visivel = executavel, visivel
        self.inicio_ns = None

    @staticmethod
    def _morrer_com_pai():
        # A biblioteca é carregada antes de criar threads do navegador; prctl é uma chamada C direta.
        if _LIBC.prctl(1, signal.SIGTERM, 0, 0, 0) != 0:
            os._exit(126)
        if os.getppid() == 1:
            os._exit(126)

    def iniciar(self):
        if self.processo is not None and self.processo.poll() is None:
            raise ErroNavegador('navegador já está aberto')
        args = [self.executavel, '--remote-debugging-address=127.0.0.1', '--remote-debugging-port=0',
                '--user-data-dir=' + self.perfil, '--no-first-run', '--no-default-browser-check',
                '--disable-extensions', '--disable-background-networking', '--disable-component-update', '--disable-sync']
        if not self.visivel:
            args.append('--headless=new')
        args.append('about:blank')
        permitidas = ("PATH", "HOME", "LANG", "LC_ALL", "DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR")
        env = {k: os.environ[k] for k in permitidas if k in os.environ}
        self.inicio_ns = time.time_ns()
        self.processo = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, close_fds=True, env=env,
                                         preexec_fn=self._morrer_com_pai)
        return self.processo.pid

    def esperar_endpoint(self, prazo=10):
        """Lê somente o DevToolsActivePort criado por este lançamento."""
        if self.processo is None or self.inicio_ns is None:
            raise ErroNavegador('navegador não iniciado')
        arquivo = os.path.join(self.perfil, 'DevToolsActivePort')
        fim = time.monotonic() + max(0, prazo)
        while time.monotonic() < fim:
            if self.processo.poll() is not None:
                raise ErroNavegador('navegador encerrou antes de abrir o CDP')
            try:
                fd = os.open(arquivo, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                try:
                    st = os.fstat(fd)
                    dados = os.read(fd, 1024).decode('ascii').splitlines()
                finally:
                    os.close(fd)
                if st.st_mtime_ns >= self.inicio_ns and len(dados) >= 2:
                    porta = int(dados[0])
                    caminho = dados[1]
                    if 1 <= porta <= 65535 and caminho.startswith('/devtools/browser/') and all(
                            c.isalnum() or c in '/-_' for c in caminho):
                        return porta
            except (OSError, ValueError, UnicodeError):
                pass
            time.sleep(.05)
        raise ErroNavegador('navegador não abriu o CDP a tempo')

    def alvo_pagina(self, prazo=10):
        porta = self.esperar_endpoint(prazo)
        cliente = urllib.request.build_opener(urllib.request.ProxyHandler({}), _SemRedirecionar())
        try:
            with cliente.open(f'http://127.0.0.1:{porta}/json/list', timeout=max(.1, prazo)) as r:
                lista = json.loads(r.read(1024 * 1024))
        except (OSError, ValueError):
            raise ErroNavegador('não foi possível descobrir a página local') from None
        for item in lista if isinstance(lista, list) else []:
            if not isinstance(item, dict) or item.get('type') != 'page':
                continue
            url = item.get('webSocketDebuggerUrl')
            try:
                u = urlsplit(url)
                if (u.scheme == 'ws' and u.hostname == '127.0.0.1' and u.port == porta and
                        u.username is None and u.password is None and not u.query and not u.fragment and
                        re.fullmatch(r'/devtools/page/[A-Za-z0-9_-]{1,128}', u.path)):
                    return url
            except (ValueError, TypeError):
                pass
        raise ErroNavegador('nenhuma página CDP local disponível')

    def fechar(self, prazo=5):
        if self.processo is None or self.processo.poll() is not None:
            return
        self.processo.terminate()
        try:
            self.processo.wait(timeout=prazo)
        except subprocess.TimeoutExpired:
            self.processo.kill()
            self.processo.wait(timeout=prazo)


_LIBC = ctypes.CDLL(None, use_errno=True)
# Resoluções bloqueadas não podem acumular threads ilimitadas entre conversas.
_DNS_SLOTS = threading.BoundedSemaphore(4)


class _SemRedirecionar(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _WebSocketLoopback:
    """RFC 6455 para um endpoint CDP estritamente em 127.0.0.1."""
    MAX_BYTES = 4 * 1024 * 1024

    def __init__(self, url, timeout=10):
        u = urlsplit(url)
        try:
            porta = u.port
        except ValueError:
            raise ErroNavegador('porta CDP inválida') from None
        if (u.scheme != 'ws' or u.hostname != '127.0.0.1' or not porta or
                u.username is not None or u.password is not None or u.query or u.fragment or
                not re.fullmatch(r'/devtools/(?:page|browser)/[A-Za-z0-9_-]{1,128}', u.path)):
            raise ErroNavegador('WebSocket CDP deve usar 127.0.0.1 e caminho devtools')
        self.sock = socket.create_connection(('127.0.0.1', porta), timeout=timeout)
        self.sock.settimeout(timeout)
        self.timeout = timeout
        self.deadline = time.monotonic() + timeout
        self._send_lock = threading.Lock()
        try:
            chave = base64.b64encode(os.urandom(16)).decode('ascii')
            pedido = (f'GET {u.path} HTTP/1.1\r\nHost: 127.0.0.1:{porta}\r\nUpgrade: websocket\r\n'
                      f'Connection: Upgrade\r\nSec-WebSocket-Key: {chave}\r\nSec-WebSocket-Version: 13\r\n\r\n')
            self.sock.sendall(pedido.encode('ascii'))
            cab = bytearray()
            while not cab.endswith(b'\r\n\r\n'):
                parte = self._ler(1)
                if not parte or len(cab) >= 16384:
                    raise ErroNavegador('handshake WebSocket incompleto')
                cab.extend(parte)
            linhas = bytes(cab).decode('iso-8859-1').split('\r\n')
            if not linhas[0].startswith('HTTP/1.1 101 '):
                raise ErroNavegador('handshake WebSocket recusado')
            headers = {}
            for linha in linhas[1:]:
                if ':' in linha:
                    k, v = linha.split(':', 1)
                    headers[k.strip().lower()] = v.strip()
            esperado = base64.b64encode(hashlib.sha1((chave + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()).decode()
            if (headers.get('sec-websocket-accept') != esperado or
                    headers.get('upgrade', '').lower() != 'websocket' or
                    'upgrade' not in [v.strip() for v in headers.get('connection', '').lower().split(',')]):
                raise ErroNavegador('resposta WebSocket inválida')
        except Exception:
            self.sock.close()
            raise

    def _ler(self, n):
        partes = bytearray()
        while len(partes) < n:
            restante = self.deadline - time.monotonic()
            if restante <= 0:
                raise ErroNavegador('tempo esgotado aguardando CDP')
            self.sock.settimeout(restante)
            try:
                bloco = self.sock.recv(n - len(partes))
            except socket.timeout:
                raise ErroNavegador('tempo esgotado aguardando CDP') from None
            if not bloco:
                raise ErroNavegador('conexão CDP encerrada')
            partes.extend(bloco)
        return bytes(partes)

    def _enviar_quadro(self, opcode, payload):
        if len(payload) > self.MAX_BYTES:
            raise ErroNavegador('mensagem CDP grande demais')
        tamanho = len(payload)
        cab = bytes([0x80 | opcode]) + (bytes([0x80 | tamanho]) if tamanho < 126 else
              bytes([0x80 | 126]) + struct.pack('!H', tamanho) if tamanho <= 65535 else
              bytes([0x80 | 127]) + struct.pack('!Q', tamanho))
        mascara = os.urandom(4)
        dados = bytes(b ^ mascara[i % 4] for i, b in enumerate(payload))
        with self._send_lock:
            self.sock.sendall(cab + mascara + dados)

    def enviar(self, texto):
        self._enviar_quadro(1, texto.encode('utf-8'))

    def receber(self, controle=False):
        partes, iniciado = bytearray(), False
        while True:
            a, b = self._ler(2)
            final, opcode = bool(a & 0x80), a & 15
            if a & 0x70 or b & 0x80:
                raise ErroNavegador('quadro WebSocket inválido')
            tamanho = b & 127
            if tamanho == 126:
                tamanho = struct.unpack('!H', self._ler(2))[0]
            elif tamanho == 127:
                tamanho = struct.unpack('!Q', self._ler(8))[0]
            if tamanho > self.MAX_BYTES or len(partes) + tamanho > self.MAX_BYTES:
                raise ErroNavegador('mensagem CDP grande demais')
            dados = self._ler(tamanho)
            if opcode >= 8:
                if not final or tamanho > 125:
                    raise ErroNavegador('quadro de controle inválido')
                if opcode == 8:
                    raise ErroNavegador('conexão CDP fechada')
                if opcode == 9:
                    self._enviar_quadro(10, dados)
                elif opcode != 10:
                    raise ErroNavegador('controle WebSocket desconhecido')
                if controle and not iniciado:
                    return None
                continue
            if opcode == 1 and not iniciado:
                iniciado = True
            elif opcode != 0 or not iniciado:
                raise ErroNavegador('fragmentação WebSocket inválida')
            partes.extend(dados)
            if final:
                try:
                    return bytes(partes).decode('utf-8')
                except UnicodeDecodeError:
                    raise ErroNavegador('texto CDP não é UTF-8') from None

    def fechar(self):
        self.sock.close()


class _DescritoresCDP:
    """Propriedade exclusiva dos dois descritores de um pipe CDP."""
    def __init__(self, leitura, escrita):
        self.leitura, self.escrita = leitura, escrita
        self._lock = threading.Lock()
        self._fechado = False

    def fileno(self):
        return self.leitura

    def shutdown(self, _modo):
        self.close()

    def close(self):
        with self._lock:
            if self._fechado:
                return
            self._fechado = True
            for fd in (self.leitura, self.escrita):
                try:
                    os.close(fd)
                except OSError:
                    pass


class _PipeCDP:
    """Transporte CDP por pipes locais já abertos; mensagens JSON terminadas em NUL."""
    MAX_BYTES = 4 * 1024 * 1024

    def __init__(self, leitura, escrita, timeout=10):
        if (isinstance(leitura, bool) or isinstance(escrita, bool) or not isinstance(leitura, int)
                or not isinstance(escrita, int) or leitura < 0 or escrita < 0 or leitura == escrita):
            raise ErroNavegador('descritores de pipe CDP inválidos')
        self.sock = _DescritoresCDP(leitura, escrita)
        self.timeout, self.deadline = timeout, time.monotonic() + timeout
        self.buffer = bytearray()
        self._send_lock = threading.Lock()
        try:
            os.set_blocking(leitura, False)
            os.set_blocking(escrita, False)
        except OSError:
            self.sock.close()
            raise ErroNavegador('não foi possível preparar o pipe CDP') from None

    def tem_mensagem(self):
        return b'\0' in self.buffer

    def enviar(self, texto):
        dados = texto.encode('utf-8')
        if len(dados) > self.MAX_BYTES or b'\0' in dados:
            raise ErroNavegador('mensagem CDP inválida ou grande demais')
        dados += b'\0'
        fim = time.monotonic() + self.timeout
        with self._send_lock:
            pos = 0
            while pos < len(dados):
                restante = fim - time.monotonic()
                if restante <= 0:
                    raise ErroNavegador('tempo esgotado enviando CDP')
                _, pronto, _ = select.select([], [self.sock.escrita], [], restante)
                if not pronto:
                    raise ErroNavegador('tempo esgotado enviando CDP')
                try:
                    n = os.write(self.sock.escrita, dados[pos:])
                except BlockingIOError:
                    continue
                if n <= 0:
                    raise ErroNavegador('pipe CDP encerrado')
                pos += n

    def receber(self, controle=False):
        del controle  # pipe não tem quadros de controle WebSocket
        while not self.tem_mensagem():
            if len(self.buffer) > self.MAX_BYTES:
                raise ErroNavegador('mensagem CDP grande demais')
            restante = self.deadline - time.monotonic()
            if restante <= 0:
                raise ErroNavegador('tempo esgotado aguardando CDP')
            pronto, _, _ = select.select([self.sock.leitura], [], [], restante)
            if not pronto:
                raise ErroNavegador('tempo esgotado aguardando CDP')
            try:
                bloco = os.read(self.sock.leitura, 65536)
            except BlockingIOError:
                continue
            if not bloco:
                raise ErroNavegador('pipe CDP encerrado')
            self.buffer.extend(bloco)
        pos = self.buffer.index(0)
        if pos > self.MAX_BYTES:
            raise ErroNavegador('mensagem CDP grande demais')
        dados = bytes(self.buffer[:pos])
        del self.buffer[:pos + 1]
        try:
            return dados.decode('utf-8')
        except UnicodeDecodeError:
            raise ErroNavegador('texto CDP não é UTF-8') from None

    def fechar(self):
        self.sock.close()


class CanalCDP:
    """Multiplexa respostas e eventos locais sem executar nem autorizar ações.

    A fila é limitada e o canal falha fechado em caso de excesso ou protocolo
    inválido. O consumidor é responsável por tratar eventos antes de navegar.
    """
    def __init__(self, url=None, timeout=10, max_eventos=16, *, transporte=None):
        if (url is None) == (transporte is None):
            raise ErroNavegador('informe exatamente um transporte CDP')
        if isinstance(max_eventos, bool) or not isinstance(max_eventos, int) or not 1 <= max_eventos <= 128:
            raise ErroNavegador('limite de eventos inválido')
        self.ws = transporte if transporte is not None else _WebSocketLoopback(url, timeout)
        self.timeout = timeout
        self.eventos = queue.Queue(max_eventos)
        self._lock = threading.Lock()
        self._pendentes = {}
        self._seq = 0
        self._erro = None
        self._leitor = threading.Thread(target=self._ler_mensagens, daemon=True)
        self._leitor.start()

    def _falhar(self, mensagem):
        with self._lock:
            if self._erro is not None:
                return
            self._erro = mensagem
            pendentes = list(self._pendentes.values())
        try:
            self.ws.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.ws.fechar()
        except OSError:
            pass
        for fila in pendentes:
            try:
                fila.put_nowait({'_erro_canal': mensagem})
            except queue.Full:
                pass
        try:
            self.eventos.put_nowait({'_erro_canal': mensagem})
        except queue.Full:
            pass

    def _ler_mensagens(self):
        try:
            while True:
                with self._lock:
                    if self._erro is not None:
                        return
                pendente = getattr(self.ws, 'tem_mensagem', lambda: False)()
                if not pendente:
                    pronto, _, _ = select.select([self.ws.sock], [], [], .2)
                    if not pronto:
                        continue
                with self._lock:
                    if self._erro is not None:
                        return
                self.ws.deadline = time.monotonic() + self.timeout
                quadro = self.ws.receber(controle=True)
                if quadro is None:
                    continue
                msg = json.loads(quadro)
                if not isinstance(msg, dict):
                    raise ErroNavegador('mensagem CDP inválida')
                ident = msg.get('id')
                if isinstance(ident, int) and not isinstance(ident, bool):
                    with self._lock:
                        fila = self._pendentes.get(ident)
                    if fila is not None:
                        try:
                            fila.put_nowait(msg)
                        except queue.Full:
                            raise ErroNavegador('resposta CDP duplicada') from None
                elif isinstance(msg.get('method'), str) and msg['method']:
                    try:
                        self.eventos.put_nowait(msg)
                    except queue.Full:
                        raise ErroNavegador('fila de eventos CDP excedida') from None
                else:
                    raise ErroNavegador('mensagem CDP inválida')
        except (OSError, EOFError, ValueError, ErroNavegador):
            self._falhar('canal CDP indisponível ou inválido')

    def chamar(self, metodo, params=None, *, sessao=None):
        if not isinstance(metodo, str) or not metodo or len(metodo) > 120:
            raise ErroNavegador('método CDP inválido')
        if sessao is not None and (not isinstance(sessao, str) or not sessao or len(sessao) > 256):
            raise ErroNavegador('sessão CDP inválida')
        fila = queue.Queue(1)
        with self._lock:
            if self._erro is not None:
                raise ErroNavegador(self._erro)
            if len(self._pendentes) >= 64:
                raise ErroNavegador('excesso de comandos CDP pendentes')
            self._seq += 1
            ident = self._seq
            self._pendentes[ident] = fila
        doc = {'id': ident, 'method': metodo, 'params': params or {}}
        if sessao is not None:
            doc['sessionId'] = sessao
        try:
            try:
                self.ws.enviar(json.dumps(doc, ensure_ascii=False))
                resposta = fila.get(timeout=self.timeout)
            except (OSError, ValueError, queue.Empty, ErroNavegador):
                self._falhar('tempo esgotado ou conexão CDP encerrada')
                raise ErroNavegador('tempo esgotado ou conexão CDP encerrada') from None
            if '_erro_canal' in resposta:
                raise ErroNavegador(resposta['_erro_canal'])
            if resposta.get('sessionId') != sessao:
                self._falhar('resposta CDP pertence a outra sessão')
                raise ErroNavegador('resposta CDP pertence a outra sessão')
            if 'error' in resposta:
                raise ErroNavegador('comando CDP recusado')
            return resposta.get('result') or {}
        finally:
            with self._lock:
                self._pendentes.pop(ident, None)

    def proximo_evento(self, timeout=None):
        """Consumidor único; falha fechada quando o leitor termina ou a fila transborda."""
        with self._lock:
            erro = self._erro
        if erro:
            raise ErroNavegador(erro)
        try:
            evento = self.eventos.get(timeout=timeout)
        except queue.Empty:
            with self._lock:
                erro = self._erro
            if erro:
                raise ErroNavegador(erro) from None
            return None
        with self._lock:
            erro = self._erro
        if erro or '_erro_canal' in evento:
            raise ErroNavegador(erro or evento['_erro_canal'])
        return evento

    def fechar(self):
        self._falhar('canal CDP fechado')
        if threading.current_thread() is not self._leitor:
            self._leitor.join(timeout=1)


def _caminho_de_sistema(caminho):
    """Só aceita caminhos e ancestrais não graváveis por usuários comuns."""
    import stat
    if not isinstance(caminho, str) or not os.path.isabs(caminho):
        raise ErroNavegador('caminho de sistema inválido')
    real = os.path.realpath(caminho)
    atual = real
    while True:
        try:
            st = os.stat(atual)
        except OSError:
            raise ErroNavegador('recurso de sistema indisponível') from None
        if st.st_uid != 0 or st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise ErroNavegador('caminho de sistema ou diretório não confiável')
        pai = os.path.dirname(atual)
        if pai == atual:
            return real
        atual = pai


def _executavel_de_sistema(caminho):
    real = _caminho_de_sistema(caminho)
    if not os.path.isfile(real) or not os.access(real, os.X_OK):
        raise ErroNavegador('executável de sistema indisponível')
    return real


def _duplicar_fd_alto(fd):
    """Evita colisão com stdin/stdout/stderr e com os descritores CDP 3 e 4."""
    import fcntl
    return fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 10)



def _filtro_seccomp_navegador():
    """Filtro Linux obrigatório: sem conexões, aceitação ou io_uring no sandbox."""
    arquiteturas = {
        'x86_64': (0xc000003e, 41, (42, 43, 288, 425, 426, 427)),
        'aarch64': (0xc00000b7, 198, (203, 202, 242, 425, 426, 427)),
    }
    arquitetura = os.uname().machine
    if arquitetura not in arquiteturas or not hasattr(os, 'memfd_create'):
        raise ErroNavegador('filtro de isolamento não suportado nesta arquitetura')
    audit, chamada_socket, bloqueadas = arquiteturas[arquitetura]
    negar, permitir = 0x00050001, 0x7fff0000  # EPERM / SECCOMP_RET_ALLOW
    instrucoes = [(0x20, 0, 0, 4), (0x15, 1, 0, audit), (0x06, 0, 0, 0x80000000),
                  (0x20, 0, 0, 0)]
    if arquitetura == 'x86_64':
        instrucoes += [(0x35, 0, 1, 0x40000000), (0x06, 0, 0, negar)]
    # Chrome precisa criar socket UNIX stream para seu singleton. Conexões e
    # accept continuam negados; socketpair permanece disponível para IPC interno.
    instrucoes += [(0x15, 0, 8, chamada_socket), (0x20, 0, 0, 16),
                   (0x15, 1, 0, socket.AF_UNIX), (0x06, 0, 0, negar),
                   (0x20, 0, 0, 24), (0x54, 0, 0, 15),
                   (0x15, 1, 0, socket.SOCK_STREAM), (0x06, 0, 0, negar),
                   (0x06, 0, 0, permitir)]
    for chamada in bloqueadas:
        instrucoes += [(0x15, 0, 1, chamada), (0x06, 0, 0, negar)]
    instrucoes.append((0x06, 0, 0, permitir))
    dados = b''.join(struct.pack('=HBBI', *instrucao) for instrucao in instrucoes)
    fd = os.memfd_create('alfred-seccomp', os.MFD_CLOEXEC)
    try:
        restante = memoryview(dados)
        while restante:
            escrito = os.write(fd, restante)
            if escrito <= 0:
                raise OSError('gravação incompleta do filtro')
            restante = restante[escrito:]
        os.lseek(fd, 0, os.SEEK_SET)
        return _duplicar_fd_alto(fd)
    finally:
        os.close(fd)

def _pipe_alto():
    leitura, escrita = os.pipe()
    leitura_alta = None
    try:
        leitura_alta = _duplicar_fd_alto(leitura)
        escrita_alta = _duplicar_fd_alto(escrita)
        return leitura_alta, escrita_alta
    except Exception:
        if leitura_alta is not None:
            os.close(leitura_alta)
        raise
    finally:
        os.close(leitura); os.close(escrita)


class ProcessoNavegadorIsolado:
    """Base headless sem rede e sem pasta pessoal, ainda não ligada ao agente.

    Depende de bubblewrap e navegador já instalados. Não há fallback sem
    isolamento; handoff visual e transporte de web exigem integração posterior.
    """
    def __init__(self, executavel, perfil, reserva_fd=None):
        self.reserva_fd = reserva_fd
        if reserva_fd is not None:
            _executavel_de_sistema('/usr/bin/sleep')
        self.executavel = _executavel_de_sistema(executavel)
        if (not (self.executavel.startswith('/usr/') or self.executavel.startswith('/opt/'))
                or self.executavel.startswith('/usr/local/')):
            raise ErroNavegador('navegador fora de uma instalação de sistema suportada')
        candidatos = ('/usr/bin/bwrap', '/bin/bwrap')
        self.bwrap = next((os.path.realpath(x) for x in candidatos if os.path.isfile(x)), None)
        if not self.bwrap:
            raise ErroNavegador('isolamento de navegador indisponível')
        self.bwrap = _executavel_de_sistema(self.bwrap)
        self.shell = _executavel_de_sistema('/bin/bash')
        # Reutiliza a validação de caminho e as permissões privadas do perfil.
        self.perfil = ProcessoNavegador(self.executavel, perfil).perfil
        self.processo, self.canal = None, None
        self._lock = threading.RLock()

    def _argumentos(self, perfil_fd, reserva_fd=None, filtro_fd=None):
        if _caminho_de_sistema('/usr') != '/usr':
            raise ErroNavegador('layout de runtime não suportado')
        args = [self.bwrap, '--unshare-net', '--unshare-pid', '--die-with-parent', '--cap-drop', 'ALL',
                '--tmpfs', '/', '--dir', '/usr', '--ro-bind', '/usr', '/usr']
        if os.path.isdir('/usr/local'):
            args += ['--tmpfs', '/usr/local']
        for nome in ('bin', 'lib', 'lib64'):
            origem = '/' + nome
            if os.path.islink(origem):
                alvo = os.readlink(origem)
                if alvo != 'usr/' + nome:
                    raise ErroNavegador('layout de runtime não suportado')
                args += ['--symlink', alvo, origem]
            elif os.path.isdir(origem):
                _caminho_de_sistema(origem)
                args += ['--ro-bind', origem, origem]
        if self.executavel.startswith('/opt/'):
            pasta = os.path.dirname(self.executavel)
            partes = pasta.strip('/').split('/')
            if len(partes) < 3:
                raise ErroNavegador('pasta de navegador não suficientemente restrita')
            for i in range(1, len(partes)):
                args += ['--dir', '/' + '/'.join(partes[:i])]
            args += ['--ro-bind', pasta, pasta]
        args += ['--dir', '/etc']
        for arquivo in ('/etc/ld.so.cache', '/etc/fonts'):
            if os.path.exists(arquivo):
                real = _caminho_de_sistema(arquivo)
                if not real.startswith('/etc/'):
                    raise ErroNavegador('recurso de runtime fora de /etc')
                args += ['--ro-bind', real, arquivo]
        if reserva_fd is not None:
            args += ['--sync-fd', str(reserva_fd)]
        if filtro_fd is not None:
            args += ['--seccomp', str(filtro_fd)]
        args += ['--proc', '/proc', '--dev', '/dev', '--dir', '/tmp', '--dir', '/tmp/perfil',
                 '--bind', '/proc/self/fd/' + str(perfil_fd), '/tmp/perfil', '--setenv', 'HOME', '/tmp/perfil',
                 '--setenv', 'XDG_CONFIG_HOME', '/tmp/perfil', '--setenv', 'XDG_CACHE_HOME', '/tmp/perfil',
                 self.executavel, '--headless=new', '--disable-extensions', '--disable-background-networking',
                 '--disable-component-update', '--disable-sync', '--no-first-run', '--no-default-browser-check',
                 '--user-data-dir=/tmp/perfil', '--remote-debugging-pipe', 'about:blank']
        return args

    def iniciar(self, timeout=10):
        with self._lock:
            return self._iniciar(timeout)

    def _iniciar(self, timeout):
        if self.processo is not None:
            raise ErroNavegador('navegador isolado já iniciado')
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout <= 30:
            raise ErroNavegador('prazo de inicialização inválido')
        try:
            ler, enviar = _pipe_alto()
            try:
                receber, escrever = _pipe_alto()
            except OSError:
                os.close(ler); os.close(enviar)
                raise
            perfil_fd = reserva_fd = pronto_ler = pronto_escrever = filtro_fd = None
            try:
                perfil_original = os.open(self.perfil, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    perfil_fd = _duplicar_fd_alto(perfil_original)
                finally:
                    os.close(perfil_original)
                if os.path.realpath('/proc/self/fd/' + str(perfil_fd)) != self.perfil:
                    raise OSError('perfil mudou durante abertura')
                if self.reserva_fd is not None:
                    reserva_fd = _duplicar_fd_alto(self.reserva_fd)
                    pronto_ler, pronto_escrever = _pipe_alto()
                filtro_fd = _filtro_seccomp_navegador()
                args = self._argumentos(perfil_fd, reserva_fd, filtro_fd)
            except Exception:
                for fd in (ler, enviar, receber, escrever):
                    os.close(fd)
                if filtro_fd is not None:
                    os.close(filtro_fd)
                if perfil_fd is not None:
                    os.close(perfil_fd)
                if reserva_fd is not None:
                    os.close(reserva_fd)
                if pronto_ler is not None:
                    os.close(pronto_ler)
                if pronto_escrever is not None:
                    os.close(pronto_escrever)
                raise
        except OSError:
            raise ErroNavegador('não foi possível abrir o perfil isolado') from None
        # O texto do shell é fixo; caminhos e descritores entram somente como
        # argumentos posicionais. close_fds impede herdar outros descritores.
        shell = 'exec 3<&"$1" 4>&"$2"; shift 2; exec "$@"'
        prefixo = [str(ler), str(escrever)]
        if reserva_fd is not None:
            # O supervisor mantém a reserva até todos os processos do grupo
            # terminarem, inclusive se o processo Alfred morrer abruptamente.
            shell = r"""
exec 3<&"$1" 4>&"$2"
dono="$3"; inicio_dono="$4"; pronto="$5"; shift 5
parar=0
trap 'parar=1' TERM INT HUP
"$@" & filho=$!
# O dono pode morrer antes de receber a confirmação; não abandonar a reserva.
trap '' PIPE
exec 3<&- 4>&-
dono_vivo() {
  local linha cauda
  local -a campos
  IFS= read -r linha < "/proc/$dono/stat" || return 1
  cauda="${linha##*) }"
  IFS=' ' read -r -a campos <<< "$cauda"
  [[ "${campos[0]}" != Z && "${campos[19]}" == "$inicio_dono" ]]
}
grupo_vivo() {
  local arquivo linha cauda pid
  local -a campos
  for arquivo in /proc/[0-9]*/stat; do
    IFS= read -r linha < "$arquivo" 2>/dev/null || continue
    pid="${arquivo#/proc/}"; pid="${pid%/stat}"
    [[ "$pid" == "$$" ]] && continue
    cauda="${linha##*) }"
    IFS=' ' read -r -a campos <<< "$cauda"
    [[ "${campos[2]}" == "$$" && "${campos[0]}" != Z ]] && return 0
  done
  return 1
}
filho_inicio=''
if IFS= read -r linha_filho < "/proc/$filho/stat" 2>/dev/null; then
  cauda_filho="${linha_filho##*) }"
  IFS=' ' read -r -a campos_filho <<< "$cauda_filho"
  filho_inicio="${campos_filho[19]}"
fi
filho_vivo() {
  local linha cauda
  local -a campos
  [[ -n "$filho_inicio" ]] || return 1
  IFS= read -r linha < "/proc/$filho/stat" 2>/dev/null || return 1
  cauda="${linha##*) }"
  IFS=' ' read -r -a campos <<< "$cauda"
  [[ "${campos[0]}" != Z && "${campos[1]}" == "$$" && "${campos[19]}" == "$filho_inicio" ]]
}
init_pid=''; init_inicio=''
descobrir_init() {
  local candidatos candidato linha cauda estado nome resto
  local -a campos nspids
  IFS= read -r candidatos < "/proc/$filho/task/$filho/children" 2>/dev/null || [[ -n "$candidatos" ]] || return 1
  for candidato in $candidatos; do
    IFS= read -r linha < "/proc/$candidato/stat" 2>/dev/null || continue
    cauda="${linha##*) }"; IFS=' ' read -r -a campos <<< "$cauda"
    [[ "${campos[1]}" == "$filho" && "${campos[0]}" != Z ]] || continue
    while IFS= read -r linha; do
      [[ "$linha" == NSpid:* ]] || continue
      IFS=$' \t' read -r -a nspids <<< "$linha"
      if (( ${#nspids[@]} >= 3 )) && [[ "${nspids[-1]}" == 1 ]]; then
        init_pid="$candidato"; init_inicio="${campos[19]}"
        return 0
      fi
    done < "/proc/$candidato/status" 2>/dev/null
  done
  return 1
}
init_vivo() {
  local linha cauda
  local -a campos
  [[ -n "$init_pid" ]] || return 1
  IFS= read -r linha < "/proc/$init_pid/stat" 2>/dev/null || return 1
  cauda="${linha##*) }"; IFS=' ' read -r -a campos <<< "$cauda"
  [[ "${campos[0]}" != Z && "${campos[19]}" == "$init_inicio" ]]
}
sinalizado=0; anunciado=0
while filho_vivo; do
  if (( ! anunciado )) && descobrir_init; then
    anunciado=1
    printf 1 >&"$pronto" || :
    exec {pronto}>&-
  fi
  dono_vivo || parar=1
  if (( parar && ! sinalizado )); then
    sinalizado=1
    # O supervisor é líder de uma sessão própria; o trap mantém a reserva.
    kill -TERM -- "-$$" 2>/dev/null || :
  fi
  /usr/bin/sleep 0.05
done
wait "$filho" 2>/dev/null || :
while init_vivo || grupo_vivo; do /usr/bin/sleep 0.05; done
"""
            try:
                with open('/proc/self/stat', encoding='ascii') as arquivo:
                    dono_inicio = arquivo.read().rsplit(') ', 1)[1].split()[19]
            except (OSError, IndexError):
                for fd in (ler, enviar, receber, escrever, perfil_fd, reserva_fd, pronto_ler, pronto_escrever, filtro_fd):
                    os.close(fd)
                raise ErroNavegador('não foi possível preparar supervisor do sandbox') from None
            prefixo += [str(os.getpid()), dono_inicio, str(pronto_escrever)]
        try:
            herdados = (ler, escrever, perfil_fd, filtro_fd) + ((reserva_fd, pronto_escrever) if reserva_fd is not None else ())
            self.processo = subprocess.Popen([self.shell, '-c', shell, 'alfred', *prefixo, *args],
                                             pass_fds=herdados, close_fds=True, start_new_session=True,
                                             env={'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'},
                                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL)
        except (OSError, ValueError):
            for fd in (ler, enviar, receber, escrever, perfil_fd, reserva_fd, pronto_ler, pronto_escrever, filtro_fd):
                if fd is not None:
                    os.close(fd)
            raise ErroNavegador('não foi possível iniciar o navegador isolado') from None
        os.close(ler); os.close(escrever); os.close(perfil_fd); os.close(filtro_fd)
        if reserva_fd is not None:
            os.close(reserva_fd)
            os.close(pronto_escrever)
            try:
                legivel, _, _ = select.select([pronto_ler], [], [], timeout)
                if not legivel or os.read(pronto_ler, 1) != b'1':
                    raise ErroNavegador('supervisor não identificou namespace isolado')
            except Exception:
                os.close(receber)
                os.close(enviar)
                self.fechar()
                raise ErroNavegador('supervisor do navegador indisponível') from None
            finally:
                os.close(pronto_ler)
        transporte = None
        try:
            transporte = _PipeCDP(receber, enviar, timeout=timeout)
            self.canal = CanalCDP(transporte=transporte, timeout=timeout, max_eventos=64)
            self.canal.chamar('Browser.getVersion')
            return self.canal
        except Exception:
            if self.canal is None and transporte is not None:
                transporte.fechar()
            self.fechar()
            raise ErroNavegador('navegador isolado não respondeu') from None

    def fechar(self):
        with self._lock:
            self._fechar()

    def _fechar(self):
        if self.canal is not None:
            self.canal.fechar()
            self.canal = None
        p = self.processo
        if p is None:
            return
        if p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            if getattr(self, 'reserva_fd', None) is not None:
                # Não matar o supervisor: ele retém a reserva até o grupo parar.
                raise ErroNavegador('sandbox ainda está encerrando') from None
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.wait(timeout=3)
        self.processo = None


class ClienteCDP:
    def __init__(self, url, timeout=10):
        self.ws = _WebSocketLoopback(url, timeout)
        self.lock = threading.Lock()
        self.seq = 0

    def chamar(self, metodo, params=None):
        if not isinstance(metodo, str) or not metodo or len(metodo) > 120:
            raise ErroNavegador('método CDP inválido')
        with self.lock:
            self.seq += 1
            ident = self.seq
            self.ws.deadline = time.monotonic() + self.ws.timeout
            self.ws.sock.settimeout(self.ws.timeout)
            self.ws.enviar(json.dumps({'id': ident, 'method': metodo, 'params': params or {}}, ensure_ascii=False))
            while True:
                try:
                    resposta = json.loads(self.ws.receber())
                except ValueError:
                    raise ErroNavegador('resposta CDP inválida') from None
                if not isinstance(resposta, dict):
                    raise ErroNavegador('resposta CDP inválida')
                if resposta.get('id') != ident:
                    continue  # eventos nunca são enviados ao modelo ou ao log
                if 'error' in resposta:
                    raise ErroNavegador('comando CDP recusado')
                return resposta.get('result') or {}

    def arvore(self):
        return self.chamar('Accessibility.getFullAXTree').get('nodes', [])

    def descrever(self, backend_id):
        return self.chamar('DOM.describeNode', {'backendNodeId': int(backend_id)}).get('node', {})

    def focar(self, backend_id):
        return self.chamar('DOM.focus', {'backendNodeId': int(backend_id)})

    def inserir_texto(self, texto):
        if not isinstance(texto, str) or len(texto) > 10000:
            raise ErroNavegador('texto inválido')
        return self.chamar('Input.insertText', {'text': texto})

    def clicar(self, backend_id):
        caixa = self.chamar('DOM.getBoxModel', {'backendNodeId': int(backend_id)}).get('model', {}).get('content', [])
        if len(caixa) != 8:
            raise ErroNavegador('elemento sem caixa clicável')
        x, y = sum(caixa[::2]) / 4, sum(caixa[1::2]) / 4
        for tipo in ('mousePressed', 'mouseReleased'):
            self.chamar('Input.dispatchMouseEvent', {'type': tipo, 'x': x, 'y': y, 'button': 'left', 'clickCount': 1})

    def fechar(self):
        self.ws.fechar()


def redigir_url(url):
    try:
        u = urlsplit(url)
        if u.scheme not in ('http', 'https') or not u.hostname:
            return '[URL inválida]'
        host = u.hostname if ':' not in u.hostname else '[' + u.hostname + ']'
        netloc = host + (f':{u.port}' if u.port else '')
        from alfred_projetos import limpar
        return limpar(urlunsplit((u.scheme, netloc, u.path, '', '')))[0]
    except (ValueError, TypeError):
        return '[URL inválida]'


def extrair_axtree_compacta(nos, descrever=None, limite=400):
    """Retorna apenas texto redigido e IDs; inputs protegidos nunca expõem valor."""
    from alfred_projetos import limpar
    saida = []
    for no in (nos or [])[:min(max(int(limite), 0), 1000)]:
        if not isinstance(no, dict) or no.get('ignored'):
            continue
        def campo(chave):
            item = no.get(chave)
            return str(item.get('value') or '') if isinstance(item, dict) else ''
        role, nome, valor = campo('role'), campo('name'), campo('value')
        ident = no.get('backendDOMNodeId')
        protegido = role.lower() in ('password', 'passwordtextbox')
        props = no.get('properties') if isinstance(no.get('properties'), list) else []
        protegido |= any(isinstance(p, dict) and str(p.get('name', '')).lower() in ('protected', 'password')
                          and isinstance(p.get('value'), dict) and bool(p['value'].get('value')) for p in props)
        campo_editavel = role.lower() in ('textbox', 'searchbox', 'textfield', 'textfieldwithcombobox')
        if descrever is None or not isinstance(ident, int):
            protegido |= campo_editavel or bool(valor)
        else:
            try:
                attrs = descrever(ident).get('attributes') or []
                pares = {str(attrs[i]).lower(): str(attrs[i + 1]).lower() for i in range(0, len(attrs) - 1, 2)}
                protegido |= pares.get('type') == 'password'
            except Exception:
                protegido |= campo_editavel or bool(valor)
        if protegido:
            nome = '[SENHA]'
            valor = '[SENHA]'
        def seguro(texto):
            texto = re.sub(r'https?://[^\s<>"\']+', lambda m: redigir_url(m.group(0)), texto)
            return limpar(texto)[0]
        saida.append({'id': ident if isinstance(ident, int) else None, 'papel': seguro(role)[:80],
                      'nome': seguro(nome)[:500], 'valor': seguro(valor)[:1000]})
    return saida


class PoliticaNavegador:
    """Política conservadora. Conectar por IP validado exige um transporte de saída que a imponha.

    Pré-validar URL não autoriza usar Page.navigate diretamente: o navegador poderia
    resolver novamente, seguir redirects ou buscar subrecursos sem passar por aqui.
    """
    NIVEIS = {'observar': 'L0', 'navegar': 'L1', 'ler': 'L1', 'clicar': 'L2', 'digitar': 'L2',
              'enviar': 'L3', 'upload': 'L3', 'login': 'L4', 'captcha': 'L4', 'pagamento': 'L4'}

    def __init__(self, *, modo='normal', destino='auto', regime='livre', permitir_web_externa=False,
                 dominios=()):
        if modo not in ('normal', 'privado', 'offline') or destino not in ('auto', 'local', 'claude', 'codex') or regime not in ('livre', 'equilibrado', 'protegido'):
            raise ErroNavegador('modo, destino ou regime inválido')
        self.modo, self.destino, self.regime = modo, destino, regime
        self.permitir_web_externa = permitir_web_externa is True
        if not isinstance(dominios, (list, tuple, set, frozenset)) or len(dominios) > 100:
            raise ErroNavegador('lista de domínios inválida')
        self.dominios = frozenset(self._dominio(d) for d in dominios)
        self.leu_arquivo_sensivel_ou_local = False
        self.leu_conteudo_web_externo = False
        self._dns_slots = _DNS_SLOTS

    @staticmethod
    def _dominio(host):
        if not isinstance(host, str) or not host or len(host) > 253 or any(c in host for c in '/@?#:%'):
            raise ErroNavegador('domínio inválido')
        try:
            nome = host.rstrip('.').encode('idna').decode('ascii').lower()
        except UnicodeError:
            raise ErroNavegador('domínio inválido') from None
        if not nome or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', p) for p in nome.split('.')):
            raise ErroNavegador('domínio inválido')
        return nome

    @staticmethod
    def _ip_publico(ip):
        """Bloqueia também IPv4 não global embutido em endereços IPv6."""
        import ipaddress
        if not ip.is_global or ip.is_multicast:
            return False
        if isinstance(ip, ipaddress.IPv6Address):
            # RFC 8215: prefixo de tradução reservado a uso local.
            if ip in ipaddress.IPv6Network('64:ff9b:1::/48'):
                return False
            embutidos = [ip.ipv4_mapped, ip.sixtofour]
            if ip.teredo is not None:
                embutidos.extend(ip.teredo)
            # RFC 6052: prefixo NAT64 conhecido, com IPv4 nos últimos 32 bits.
            if ip in ipaddress.IPv6Network('64:ff9b::/96'):
                embutidos.append(ipaddress.IPv4Address(ip.packed[-4:]))
            if any(v is not None and (not v.is_global or v.is_multicast) for v in embutidos):
                return False
        return True

    def validar_url(self, url):
        """Valida privacidade, esquema e domínio sem iniciar rede ou resolução DNS."""
        import ipaddress
        if self.modo != 'normal' or self.destino == 'local' or not self.permitir_web_externa:
            raise ErroNavegador('navegador bloqueado pelo modo ou sem consentimento de web externa')
        try:
            from alfred_projetos import limpar
            if not isinstance(url, str) or limpar(url)[1]:
                raise ErroNavegador('URL contém segredo detectado ou é inválida')
            u = urlsplit(url)
            if (u.scheme not in ('http', 'https') or not u.hostname or u.username is not None or
                    u.password is not None or u.port not in (None, 80, 443)):
                raise ErroNavegador('URL ou porta não permitida')
            try:
                literal = ipaddress.ip_address(u.hostname)
                nome = literal.compressed
            except ValueError:
                literal = None
                nome = self._dominio(u.hostname)
            if nome not in self.dominios:
                raise ErroNavegador('domínio não autorizado')
            if literal is not None:
                if not self._ip_publico(literal):
                    raise ErroNavegador('endereço interno ou especial bloqueado')
            return {'dominio': nome, 'porta': u.port or (443 if u.scheme == 'https' else 80), 'literal': literal}
        except (ValueError, TypeError):
            raise ErroNavegador('URL inválida') from None

    def destino_publico(self, url, resolver=socket.getaddrinfo):
        import ipaddress
        alvo = self.validar_url(url)
        nome, porta, literal = alvo['dominio'], alvo['porta'], alvo['literal']
        try:
            enderecos = {literal} if literal else {ipaddress.ip_address(r[4][0]) for r in
                                                    resolver(nome, porta, type=socket.SOCK_STREAM)}
            if not enderecos:
                raise ErroNavegador('domínio sem endereço')
            for ip in enderecos:
                if not self._ip_publico(ip):
                    raise ErroNavegador('endereço interno ou especial bloqueado')
            return {'dominio': nome, 'porta': porta, 'ips': tuple(sorted(str(ip) for ip in enderecos))}
        except (ValueError, OSError, TypeError):
            raise ErroNavegador('resolução de domínio inválida') from None

    def conectar_publico(self, url, *, resolver=socket.getaddrinfo, fabrica=socket.socket, timeout=5, cancelar=None):
        """Conecta ao próprio IP validado, sem uma segunda resolução DNS."""
        import errno
        import ipaddress
        fim = time.monotonic() + timeout
        if cancelar is not None and cancelar.is_set():
            raise ErroNavegador('busca cancelada')
        destino = self.destino_publico(url, resolver=resolver)
        ultimo = None
        for texto in destino['ips']:
            if cancelar is not None and cancelar.is_set():
                raise ErroNavegador('busca cancelada')
            restante = fim - time.monotonic()
            if restante <= 0:
                break
            ip = ipaddress.ip_address(texto)
            # Prefixos NAT64 definidos pela rede podem representar IPv4 privado
            # mesmo quando o IPv6 parece global. Não os conectamos enquanto não
            # houver descoberta confiável desses prefixos.
            if ip.version != 4:
                continue
            familia = socket.AF_INET
            s = fabrica(familia, socket.SOCK_STREAM)
            try:
                if cancelar is None:
                    s.settimeout(restante)
                    s.connect((texto, destino['porta']))
                else:
                    s.setblocking(False)
                    codigo = s.connect_ex((texto, destino['porta']))
                    if codigo not in (0, errno.EISCONN):
                        if codigo not in (errno.EINPROGRESS, errno.EWOULDBLOCK, errno.EALREADY, errno.EINTR):
                            raise OSError(codigo, 'conexão falhou')
                        while True:
                            if cancelar.is_set():
                                raise ErroNavegador('busca cancelada')
                            restante = fim - time.monotonic()
                            if restante <= 0:
                                raise TimeoutError()
                            _, escritos, erros = select.select([], [s], [s], min(.1, restante))
                            if escritos or erros:
                                codigo = s.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                                if codigo:
                                    raise OSError(codigo, 'conexão falhou')
                                break
                    s.settimeout(max(.001, fim - time.monotonic()))
                if cancelar is not None and cancelar.is_set():
                    raise ErroNavegador('busca cancelada')
                par = ipaddress.ip_address(s.getpeername()[0])
                if par != ip:
                    raise ErroNavegador('conexão não corresponde ao endereço validado')
                return s, destino
            except (OSError, ValueError, ErroNavegador) as exc:
                ultimo = exc
                s.close()
                if cancelar is not None and cancelar.is_set():
                    raise ErroNavegador('busca cancelada') from None
        raise ErroNavegador('nenhum endereço público validado respondeu') from ultimo

    def obter_publico(self, url, *, limite=2 * 1024 * 1024, timeout=10, cancelar=None):
        """GET limitado por IP validado; não envia credenciais nem segue redirects.

        Preparação para navegação somente leitura. O retorno é dado externo não
        confiável e só pode ser usado pelo controlador após delimitação e taint.
        """
        import http.client
        import ssl
        if (isinstance(limite, bool) or not isinstance(limite, int) or not 1 <= limite <= 2 * 1024 * 1024
                or isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout <= 30
                or (cancelar is not None and not isinstance(cancelar, threading.Event))):
            raise ErroNavegador('limite, prazo ou cancelamento de busca inválido')
        if cancelar is not None and cancelar.is_set():
            raise ErroNavegador('busca cancelada')
        fim = time.monotonic() + timeout
        sock = None
        conn = None
        resposta = None
        vigia = None
        vigia_cancelamento = None
        terminou = threading.Event()

        def resolver_limitado(*args, **kwargs):
            if not self._dns_slots.acquire(blocking=False):
                raise ErroNavegador('resolução de domínios ocupada')
            fila = queue.Queue(1)
            def resolver():
                try:
                    fila.put((True, socket.getaddrinfo(*args, **kwargs)))
                except Exception:  # noqa: BLE001 — resolução não deve vazar detalhes
                    fila.put((False, None))
                finally:
                    self._dns_slots.release()
            try:
                threading.Thread(target=resolver, daemon=True).start()
            except RuntimeError:
                self._dns_slots.release()
                raise ErroNavegador('não foi possível iniciar resolução de domínio') from None
            while True:
                if cancelar is not None and cancelar.is_set():
                    raise ErroNavegador('busca cancelada')
                restante = fim - time.monotonic()
                if restante <= 0:
                    raise ErroNavegador('resolução de domínio excedeu o prazo')
                try:
                    ok, resultado = fila.get(timeout=min(.1, restante))
                    break
                except queue.Empty:
                    continue
            if cancelar is not None and cancelar.is_set():
                raise ErroNavegador('busca cancelada')
            if not ok:
                raise ErroNavegador('resolução de domínio falhou')
            return resultado

        def interromper():
            try:
                if sock is not None:
                    sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        try:
            # Não há outra resolução depois desta conexão; inclusive o TLS usa
            # o domínio original para SNI e verificação do certificado.
            sock, destino = self.conectar_publico(url, resolver=resolver_limitado, timeout=timeout, cancelar=cancelar)
            restante = fim - time.monotonic()
            if restante <= 0:
                raise ErroNavegador('busca externa excedeu o prazo')
            vigia = threading.Timer(restante, interromper)
            vigia.daemon = True
            vigia.start()
            if cancelar is not None:
                def vigiar_cancelamento():
                    while not terminou.wait(.05):
                        if cancelar.is_set():
                            interromper()
                            return
                vigia_cancelamento = threading.Thread(target=vigiar_cancelamento, daemon=True)
                vigia_cancelamento.start()
            if cancelar is not None and cancelar.is_set():
                raise ErroNavegador('busca cancelada')
            u = urlsplit(url)
            host, porta = destino['dominio'], destino['porta']
            if u.scheme == 'https':
                sock.settimeout(max(.001, fim - time.monotonic()))
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host,
                                                                 do_handshake_on_connect=False)
                sock.do_handshake()
            conn = http.client.HTTPConnection(host, porta, timeout=timeout)
            conn.sock = sock
            caminho = (u.path or '/') + (('?' + u.query) if u.query else '')
            cab_host = host + ((':' + str(porta)) if porta != (443 if u.scheme == 'https' else 80) else '')
            conn.request('GET', caminho, headers={'Host': cab_host, 'Accept-Encoding': 'identity'})
            restante = fim - time.monotonic()
            if restante <= 0:
                raise ErroNavegador('busca externa excedeu o prazo')
            sock.settimeout(restante)
            # Uma única resposta: manter o socket sob nosso controle também
            # quando o servidor sinaliza Connection: close.
            resposta = http.client.HTTPResponse(sock, method='GET')
            resposta.begin()
            codificacao = (resposta.getheader('Content-Encoding') or 'identity').strip().lower()
            if codificacao != 'identity':
                raise ErroNavegador('resposta comprimida não aceita nesta busca')
            partes, tamanho = [], 0
            while True:
                restante = fim - time.monotonic()
                if restante <= 0:
                    raise ErroNavegador('busca externa excedeu o prazo')
                sock.settimeout(restante)
                bloco = resposta.read1(min(65536, limite + 1 - tamanho))
                if not bloco:
                    break
                partes.append(bloco)
                tamanho += len(bloco)
                if tamanho > limite:
                    raise ErroNavegador('resposta externa excede o limite')
            # Não devolver cabeçalhos de autenticação/cookies, nem framing que
            # já foi consumido pelo cliente; Location é dado não confiável.
            permitidos = {'content-type', 'location', 'cache-control', 'content-language'}
            cabecalhos = [(k, v) for k, v in resposta.getheaders() if k.lower() in permitidos]
            if (sum(len(k) + len(v) for k, v in cabecalhos) > 8192 or
                    any(any(ord(c) < 32 or ord(c) == 127 for c in k + v) for k, v in cabecalhos)):
                raise ErroNavegador('cabeçalhos da resposta externa inválidos')
            if cancelar is not None and cancelar.is_set():
                raise ErroNavegador('busca cancelada')
            if time.monotonic() >= fim:
                raise ErroNavegador('busca externa excedeu o prazo')
            return {'status': resposta.status, 'cabecalhos': cabecalhos, 'corpo': b''.join(partes)}
        except ErroNavegador:
            raise
        except (OSError, ValueError, UnicodeError, http.client.HTTPException):
            raise ErroNavegador('busca externa falhou') from None
        finally:
            terminou.set()
            if vigia is not None:
                vigia.cancel()
            if vigia_cancelamento is not None:
                vigia_cancelamento.join(timeout=.2)
            if resposta is not None:
                resposta.close()
            if conn is not None:
                conn.close()
            elif sock is not None:
                sock.close()

    def avaliar_acao(self, acao, *, aprovado=False):
        if acao not in self.NIVEIS:
            return 'negar'
        nivel = self.NIVEIS[acao]
        if nivel == 'L0':
            return 'permitir'
        if self.modo != 'normal' or self.destino == 'local' or not self.permitir_web_externa:
            return 'negar'
        if nivel == 'L4':
            return 'handoff_humano'
        if self.leu_arquivo_sensivel_ou_local and nivel == 'L3':
            return 'negar'
        if nivel == 'L3' or (nivel == 'L2' and self.regime != 'livre'):
            return 'permitir' if aprovado is True else 'aprovar'
        return 'permitir'

    def avaliar_comando(self, *, aprovado=False):
        if self.leu_conteudo_web_externo:
            return 'permitir' if aprovado is True else 'aprovar'
        return 'permitir'

    @staticmethod
    def conteudo_nao_confiavel(texto):
        from alfred_projetos import limpar
        if not isinstance(texto, str):
            raise ErroNavegador('conteúdo web inválido')
        texto = limpar(texto[:64000])[0]
        texto = texto.replace('[CONTEUDO_WEB_NAO_CONFIAVEL]', '[MARCADOR_WEB_REMOVIDO]')
        texto = texto.replace('[/CONTEUDO_WEB_NAO_CONFIAVEL]', '[MARCADOR_WEB_REMOVIDO]')
        return '[CONTEUDO_WEB_NAO_CONFIAVEL]\n' + texto + '\n[/CONTEUDO_WEB_NAO_CONFIAVEL]'

    @staticmethod
    def validar_upload(caminho, raizes, limite=10 * 1024 * 1024):
        import stat
        import alfred_fontes as fontes
        from alfred_projetos import limpar
        if not isinstance(caminho, str) or not os.path.isabs(caminho) or os.path.islink(caminho):
            raise ErroNavegador('upload exige arquivo local regular autorizado')
        real = os.path.realpath(caminho)
        raiz = next((os.path.realpath(r) for r in raizes if fontes.dentro(os.path.realpath(r), real)), None)
        if not raiz or fontes.eh_segredo(os.path.relpath(real, raiz)):
            raise ErroNavegador('arquivo sensível ou fora das pastas autorizadas')
        try:
            fd = os.open(caminho, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode) or st.st_size > limite:
                    raise ErroNavegador('arquivo não é regular ou excede o limite')
                aberto = os.path.realpath(f'/proc/self/fd/{fd}')
                if not fontes.dentro(raiz, aberto) or fontes.eh_segredo(os.path.relpath(aberto, raiz)):
                    raise ErroNavegador('arquivo aberto fora das pastas ou sensível')
                with os.fdopen(fd, 'rb') as f:
                    fd = -1
                    dados = f.read(limite + 1)
            finally:
                if fd >= 0:
                    os.close(fd)
        except OSError:
            raise ErroNavegador('arquivo indisponível para upload') from None
        # Sem inspeção confiável de formatos binários, não os liberar por engano.
        try:
            texto = dados.decode('utf-8')
        except UnicodeDecodeError:
            raise ErroNavegador('upload binário não pode ser inspecionado com segurança') from None
        if (len(dados) > limite or any(ord(c) < 32 and c not in '\n\r\t' for c in texto)
                or limpar(texto)[1]):
            raise ErroNavegador('arquivo excede o limite, não é texto inspecionável ou contém segredo detectado')
        # Retorna bytes para staging privado; não devolve o caminho sujeito a troca após a verificação.
        return dados


class NavegadorLeituraExperimental:
    """Controlador headless somente de leitura, ainda sem rotas nem handoff.

    O processo precisa ser o isolado acima. A web é buscada pelo backend com
    IP fixado; o navegador recebe somente texto inerte, sem cookies ou scripts.
    O callback de taint deve persistir a marca antes de liberar qualquer resposta.
    """
    MAX_REQUISICOES = 64

    def __init__(self, processo, politica, registrar_taint, consultar_taint, trava_taint, *, validar_estado):
        if not isinstance(processo, ProcessoNavegadorIsolado) or not isinstance(politica, PoliticaNavegador):
            raise ErroNavegador('processo isolado e política são obrigatórios')
        if not callable(registrar_taint) or not callable(consultar_taint) or not callable(validar_estado):
            raise ErroNavegador('registro, consulta de taint e validação de estado são obrigatórios')
        self.processo, self.politica = processo, politica
        self.registrar_taint, self.consultar_taint, self.validar_estado = registrar_taint, consultar_taint, validar_estado
        if not hasattr(trava_taint, '__enter__') or not hasattr(trava_taint, '__exit__'):
            raise ErroNavegador('trava de privacidade é obrigatória')
        self.trava_taint = trava_taint
        self.canal, self.sessao, self._thread = None, None, None
        self._parar = threading.Event()
        self._lock = threading.RLock()
        self._navegacao_lock = threading.Lock()
        self._requisicoes = 0
        self._geracao = 0
        self._geracao_falhou = None
        self._navegacao_iniciada = False
        self._pagina_confiavel = False
        self._pagina_url = None
        self.erro = None

    def _sincronizar_taint(self):
        try:
            if self.validar_estado() is not True:
                raise _ErroTaint('estado de privacidade mudou ou não está disponível')
            estado = self.consultar_taint()
        except Exception:  # noqa: BLE001 — falha de armazenamento fecha o gate
            raise _ErroTaint('não foi possível consultar taint') from None
        if (not isinstance(estado, dict) or set(estado) != {'local', 'web'}
                or any(type(estado[k]) is not bool for k in ('local', 'web'))):
            raise _ErroTaint('estado de taint inválido')
        # Marcas só avançam; nunca escrever False pode apagar um True concorrente.
        if estado['local']:
            self.politica.leu_arquivo_sensivel_ou_local = True
        if estado['web']:
            self.politica.leu_conteudo_web_externo = True
        return estado

    def iniciar(self):
        # Mesma ordem de aquisição usada em observação e buscas: a política
        # não pode mudar entre sua validação e a preparação do processo.
        with self.trava_taint, self._lock:
            if self.canal is not None or self._parar.is_set():
                raise ErroNavegador('controlador já iniciado ou encerrado')
            try:
                self._sincronizar_taint()
                c = self.processo.iniciar(timeout=20)
                if self._parar.is_set():
                    raise ErroNavegador('inicialização cancelada')
                self.canal = c
                alvos = c.chamar('Target.getTargets').get('targetInfos', [])
                paginas = [a for a in alvos if a.get('type') == 'page']
                if (len(paginas) != 1 or any(a.get('type') in ('worker', 'shared_worker', 'service_worker')
                                             for a in alvos)):
                    raise ErroNavegador('alvos existentes não são suportados')
                sessao = c.chamar('Target.attachToTarget', {'targetId': paginas[0]['targetId'],
                                                            'flatten': True})['sessionId']
                self.sessao = sessao
                c.chamar('Network.enable', sessao=sessao)
                c.chamar('Network.setCacheDisabled', {'cacheDisabled': True}, sessao=sessao)
                c.chamar('Network.setBypassServiceWorker', {'bypass': True}, sessao=sessao)
                c.chamar('Fetch.enable', sessao=sessao)
                c.chamar('Target.setAutoAttach', {'autoAttach': True, 'waitForDebuggerOnStart': True,
                                                 'flatten': True}, sessao=sessao)
                self._thread = threading.Thread(target=self._eventos, daemon=True)
                self._thread.start()
                if self._parar.is_set():
                    raise ErroNavegador('inicialização cancelada')
            except Exception:
                self._parar.set()
                self.canal = None
                self.processo.fechar()
                raise ErroNavegador('não foi possível preparar navegador de leitura seguro') from None
        return self

    def _bloquear(self, request_id):
        self.canal.chamar('Fetch.failRequest', {'requestId': request_id, 'errorReason': 'BlockedByClient'},
                          sessao=self.sessao)

    def _atender(self, evento):
        with self.trava_taint:
            if self._parar.is_set():
                return
            self._atender_serializado(evento)

    def _atender_serializado(self, evento):
        params = evento.get('params')
        if (evento.get('sessionId') != self.sessao or not isinstance(params, dict)
                or not isinstance(params.get('requestId'), str) or not isinstance(params.get('request'), dict)):
            raise ErroNavegador('evento de requisição inválido')
        request_id, req = params['requestId'], params['request']
        with self._lock:
            self._requisicoes += 1
            numero, geracao = self._requisicoes, self._geracao
            iniciada = self._navegacao_iniciada
        if not iniciada:
            self._bloquear(request_id)
            return
        if numero > self.MAX_REQUISICOES:
            raise ErroNavegador('limite de requisições excedido')
        if req.get('method') != 'GET':
            self._bloquear(request_id)
            return
        try:
            url = req.get('url')
            self._sincronizar_taint()
            self.politica.validar_url(url)
            if self.politica.leu_arquivo_sensivel_ou_local:
                raise ErroNavegador('envio após leitura local bloqueado')
            resposta = self.politica.obter_publico(url, timeout=8, cancelar=self._parar)
            # A privacidade ou o taint podem ter mudado durante a busca.
            self._sincronizar_taint()
            self.politica.validar_url(url)
            if self.politica.leu_arquivo_sensivel_ou_local or self._parar.is_set():
                raise ErroNavegador('envio após leitura local bloqueado')
            corpo = resposta['corpo']
            if not isinstance(corpo, bytes):
                raise ErroNavegador('corpo externo inválido')
            corpo.decode('utf-8')  # conteúdo binário e texto não inspecionável são recusados
            codigo = resposta['status']
            destinos = [valor for nome, valor in resposta['cabecalhos'] if nome.lower() == 'location']
            if len(destinos) > 1:
                raise ErroNavegador('redirecionamento ambíguo')
            if destinos and 300 <= codigo < 400:
                # Antes de o browser poder seguir, validar esquema e domínio;
                # a conexão seguinte ainda resolve e verifica todos os IPs.
                self.politica.validar_url(urljoin(url, destinos[0]))
            if self.registrar_taint() is not True:
                raise _ErroTaint('não foi possível registrar taint')
            estado_persistido = self._sincronizar_taint()
            if not estado_persistido['web']:
                raise _ErroTaint('taint web não foi persistido')
            headers = [{'name': 'Content-Type', 'value': 'text/plain; charset=utf-8'},
                       {'name': 'Content-Length', 'value': str(len(corpo))}]
            if destinos and 300 <= codigo < 400:
                headers.append({'name': 'Location', 'value': destinos[0]})
            self.canal.chamar('Fetch.fulfillRequest', {'requestId': request_id,
                                                       'responseCode': codigo,
                                                       'responseHeaders': headers,
                                                       'body': base64.b64encode(corpo).decode('ascii')},
                              sessao=self.sessao)
            if params.get('resourceType') == 'Document' and not (300 <= codigo < 400):
                with self._lock:
                    if geracao == self._geracao and self._geracao_falhou != geracao:
                        self._pagina_confiavel = True
                        self._pagina_url = url
        except _ErroTaint:
            raise
        except (ErroNavegador, UnicodeError, KeyError, TypeError, ValueError):
            self._bloquear(request_id)

    def _eventos(self):
        try:
            while not self._parar.is_set():
                evento = self.canal.proximo_evento(timeout=.2)
                if not evento:
                    continue
                metodo = evento.get('method')
                if metodo == 'Fetch.requestPaused':
                    self._atender(evento)
                elif metodo == 'Target.attachedToTarget':
                    params = evento.get('params') or {}
                    # Outros alvos ficam pausados; encerrar evita worker, popup ou
                    # iframe não interceptado enquanto não houver suporte completo.
                    if params.get('sessionId') != self.sessao:
                        raise ErroNavegador('alvo adicional não suportado')
        except Exception:  # noqa: BLE001 — qualquer falha de controle fecha o navegador
            with self._lock:
                self.erro = 'O controle seguro do navegador foi interrompido.'
            self._parar.set()
            self.processo.fechar()

    def navegar(self, url):
        self._sincronizar_taint()
        self.politica.validar_url(url)
        if not self._navegacao_lock.acquire(blocking=False):
            raise ErroNavegador('navegador ocupado')
        try:
            with self._lock:
                if self.canal is None or self._parar.is_set():
                    raise ErroNavegador('navegador de leitura indisponível')
                if self.politica.leu_arquivo_sensivel_ou_local:
                    raise ErroNavegador('navegação externa após leitura local bloqueada')
                self._requisicoes = 0
                self._geracao += 1
                geracao = self._geracao
                self._navegacao_iniciada = True
                self._pagina_confiavel = False
                self._pagina_url = None
                canal, sessao = self.canal, self.sessao
            try:
                resultado = canal.chamar('Page.navigate', {'url': url}, sessao=sessao)
                if resultado.get('errorText'):
                    with self._lock:
                        self._geracao_falhou = geracao
                        self._navegacao_iniciada = False
                        self._pagina_confiavel = False
                return resultado
            except Exception:
                with self._lock:
                    self._geracao_falhou = geracao
                    self._navegacao_iniciada = False
                    self._pagina_confiavel = False
                raise
        finally:
            self._navegacao_lock.release()

    def observar(self):
        with self.trava_taint:
            return self._observar_protegido()

    def _observar_protegido(self):
        with self._lock:
            if (self.canal is None or self._parar.is_set() or self._navegacao_lock.locked()
                    or not self._pagina_confiavel or not self.politica.leu_conteudo_web_externo):
                raise ErroNavegador('nenhuma página externa validada está disponível')
            canal, sessao, geracao, url = self.canal, self.sessao, self._geracao, self._pagina_url
            self._sincronizar_taint()
            self.politica.validar_url(url)
            if self.politica.leu_arquivo_sensivel_ou_local:
                raise ErroNavegador('conteúdo externo bloqueado após leitura local')
        nos = canal.chamar('Accessibility.getFullAXTree', sessao=sessao).get('nodes', [])
        def descrever(ident):
            return canal.chamar('DOM.describeNode', {'backendNodeId': ident}, sessao=sessao).get('node', {})
        itens = extrair_axtree_compacta(nos, descrever)
        with self._lock:
            if (self._parar.is_set() or self._navegacao_lock.locked() or self._geracao != geracao
                    or not self._pagina_confiavel or self._pagina_url != url):
                raise ErroNavegador('página mudou durante a observação')
            self._sincronizar_taint()
            self.politica.validar_url(url)
            if self.politica.leu_arquivo_sensivel_ou_local:
                raise ErroNavegador('conteúdo externo bloqueado após leitura local')
        return self.politica.conteudo_nao_confiavel(json.dumps(itens, ensure_ascii=False))

    def fechar(self):
        self._parar.set()
        self.processo.fechar()
        th = self._thread
        if th is not None and threading.current_thread() is not th:
            th.join(timeout=1)
        with self._lock:
            self.canal, self.sessao = None, None
            self._navegacao_iniciada = False
            self._pagina_confiavel = False
            self._pagina_url = None


class PerfisNavegador:
    """Perfis privados por existência da conversa; sem iniciar navegador.

    A remoção só pode ser chamada pelo gerenciador depois de encerrar o processo
    que usa o perfil. Nenhuma rota ou chamada do agente usa esta classe ainda.
    """
    def __init__(self, config_dir):
        if not isinstance(config_dir, str) or not os.path.isabs(config_dir):
            raise ErroNavegador('diretório de configuração inválido')
        self.config_dir = os.path.abspath(config_dir)
        if os.path.realpath(self.config_dir) != self.config_dir:
            raise ErroNavegador('diretório de configuração não pode atravessar links')

    @staticmethod
    def _nome(cid, identidade):
        if (not isinstance(cid, str) or not re.fullmatch(r'[A-Za-z0-9._-]{1,64}', cid)
                or not isinstance(identidade, str) or not re.fullmatch(r'[0-9a-f]{32}', identidade)):
            raise ErroNavegador('escopo ou identidade de perfil inválido')
        chave = hashlib.sha256(('conversa\0' + cid + '\0' + identidade).encode('utf-8')).hexdigest()
        return 'conversa-' + chave

    def _abrir_base(self, criar):
        import stat
        config_fd = base_fd = None
        try:
            config_fd = os.open(self.config_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            config_st = os.fstat(config_fd)
            if (config_st.st_uid != os.getuid() or config_st.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
                    or os.path.realpath('/proc/self/fd/' + str(config_fd)) != self.config_dir):
                raise ErroNavegador('diretório de configuração não é seguro ou foi alterado')
            if criar:
                try:
                    os.mkdir('navegador', 0o700, dir_fd=config_fd)
                except FileExistsError:
                    pass
            try:
                base_fd = os.open('navegador', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=config_fd)
            except FileNotFoundError:
                if criar:
                    raise ErroNavegador('diretório de perfis desapareceu') from None
                return None
            esperado = os.path.join(self.config_dir, 'navegador')
            st = os.fstat(base_fd)
            if (not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid()
                    or os.path.realpath('/proc/self/fd/' + str(base_fd)) != esperado):
                raise ErroNavegador('diretório de perfis não é seguro')
            os.fchmod(base_fd, 0o700)
            resultado, base_fd = base_fd, None
            return resultado
        except ErroNavegador:
            raise
        except OSError:
            raise ErroNavegador('não foi possível abrir diretório seguro de perfis') from None
        finally:
            if base_fd is not None:
                os.close(base_fd)
            if config_fd is not None:
                os.close(config_fd)

    def criar(self, cid, identidade):
        import stat
        nome = self._nome(cid, identidade)
        base_fd = self._abrir_base(True)
        if base_fd is None:
            raise ErroNavegador('diretório de perfis indisponível')
        try:
            try:
                os.mkdir(nome, 0o700, dir_fd=base_fd)
            except FileExistsError:
                pass
            fd = os.open(nome, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=base_fd)
            try:
                st = os.fstat(fd)
                esperado = os.path.join(self.config_dir, 'navegador', nome)
                if (not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid()
                        or os.path.realpath('/proc/self/fd/' + str(fd)) != esperado):
                    raise ErroNavegador('perfil não é seguro')
                os.fchmod(fd, 0o700)
            finally:
                os.close(fd)
            return esperado
        except ErroNavegador:
            raise
        except OSError:
            raise ErroNavegador('não foi possível criar perfil seguro') from None
        finally:
            os.close(base_fd)

    def travar(self, cid, identidade):
        """Reserva cooperativa do perfil; outra instância recebe conflito."""
        import stat
        nome = self._nome(cid, identidade) + '.lock'
        base = self._abrir_base(True)
        pasta = fd = None
        try:
            try:
                os.mkdir('.travas', 0o700, dir_fd=base)
            except FileExistsError:
                pass
            pasta = os.open('.travas', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=base)
            st = os.fstat(pasta)
            esperado = os.path.join(self.config_dir, 'navegador', '.travas')
            if (st.st_uid != os.getuid() or st.st_mode & (stat.S_IRWXG | stat.S_IRWXO)
                    or os.path.realpath('/proc/self/fd/' + str(pasta)) != esperado):
                raise ErroNavegador('diretório de travas inseguro')
            fd = os.open(nome, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=pasta)
            st = os.fstat(fd)
            atual = os.stat(nome, dir_fd=pasta, follow_symlinks=False)
            if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1
                    or st.st_mode & (stat.S_IRWXG | stat.S_IRWXO)
                    or (st.st_dev, st.st_ino) != (atual.st_dev, atual.st_ino)):
                raise ErroNavegador('trava de perfil insegura')
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ErroNavegador('perfil em uso por outra instância') from None
            resultado, fd = fd, None
            return resultado
        except ErroNavegador:
            raise
        except OSError:
            raise ErroNavegador('não foi possível reservar perfil seguro') from None
        finally:
            if fd is not None:
                os.close(fd)
            if pasta is not None:
                os.close(pasta)
            os.close(base)

    def remover_trava(self, cid, identidade, fd):
        """Retira a trava vazia ainda bloqueada após excluir a conversa."""
        nome = self._nome(cid, identidade) + '.lock'
        base = self._abrir_base(False)
        if base is None:
            return
        pasta = None
        try:
            pasta = os.open('.travas', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=base)
            atual = os.stat(nome, dir_fd=pasta, follow_symlinks=False)
            retido = os.fstat(fd)
            if (atual.st_dev, atual.st_ino) != (retido.st_dev, retido.st_ino):
                raise ErroNavegador('trava mudou durante exclusão')
            os.unlink(nome, dir_fd=pasta)
        except FileNotFoundError:
            pass
        except OSError:
            raise ErroNavegador('não foi possível remover trava de perfil') from None
        finally:
            if pasta is not None:
                os.close(pasta)
            os.close(base)

    def _renomear_etapa(self, cid, identidade, restaurar):
        """Move perfil para quarentena ou restaura após falha, sem seguir links."""
        nome = self._nome(cid, identidade)
        etapa = '.' + nome + '.apagando'
        origem, destino = (etapa, nome) if restaurar else (nome, etapa)
        base = self._abrir_base(False)
        if base is None:
            return False
        try:
            try:
                os.stat(origem, dir_fd=base, follow_symlinks=False)
            except FileNotFoundError:
                return False
            try:
                os.stat(destino, dir_fd=base, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise ErroNavegador('perfil e quarentena coexistem; preservados')
            os.rename(origem, destino, src_dir_fd=base, dst_dir_fd=base)
            return True
        except ErroNavegador:
            raise
        except OSError:
            raise ErroNavegador('não foi possível mover perfil para exclusão') from None
        finally:
            os.close(base)

    def existe(self, cid, identidade):
        nome = self._nome(cid, identidade)
        base = self._abrir_base(False)
        if base is None:
            return False
        try:
            try:
                os.stat(nome, dir_fd=base, follow_symlinks=False)
                return True
            except FileNotFoundError:
                return False
        finally:
            os.close(base)

    def restaurar_pendente(self, cid, identidade):
        return self._renomear_etapa(cid, identidade, True)

    def preparar_exclusao(self, cid, identidade):
        return self._renomear_etapa(cid, identidade, False)

    def concluir_exclusao(self, cid, identidade):
        """Remove quarentena após commit; diretórios não seguem links."""
        import stat
        etapa = '.' + self._nome(cid, identidade) + '.apagando'
        base = self._abrir_base(False)
        if base is None:
            return False
        try:
            try:
                st = os.stat(etapa, dir_fd=base, follow_symlinks=False)
            except FileNotFoundError:
                return False
            if stat.S_ISDIR(st.st_mode):
                if not shutil.rmtree.avoids_symlink_attacks:
                    raise ErroNavegador('remoção segura de perfis não está disponível')
                shutil.rmtree(etapa, dir_fd=base)
            else:
                os.unlink(etapa, dir_fd=base)
            return True
        except ErroNavegador:
            raise
        except (OSError, TypeError):
            raise ErroNavegador('não foi possível concluir exclusão do perfil') from None
        finally:
            os.close(base)

    def excluir(self, cid, identidade):
        """Remove somente o perfil identificado; não segue links simbólicos."""
        import stat
        nome = self._nome(cid, identidade)
        base_fd = self._abrir_base(False)
        if base_fd is None:
            return False
        try:
            try:
                st = os.stat(nome, dir_fd=base_fd, follow_symlinks=False)
            except FileNotFoundError:
                return False
            if stat.S_ISDIR(st.st_mode):
                if not shutil.rmtree.avoids_symlink_attacks:
                    raise ErroNavegador('remoção segura de perfis não está disponível')
                shutil.rmtree(nome, dir_fd=base_fd)
            else:
                os.unlink(nome, dir_fd=base_fd)
            return True
        except ErroNavegador:
            raise
        except (OSError, TypeError):
            raise ErroNavegador('não foi possível excluir perfil seguro') from None
        finally:
            os.close(base_fd)


class GerenciadorPerfisNavegador:
    """Gestão interna experimental; sem rotas para agente ou interface."""
    def __init__(self, estudio, perfis, consultar_modo=None, trava_modo=None):
        if (not isinstance(perfis, PerfisNavegador) or estudio.ao_apagar_conversa is not None
                or estudio.ao_finalizar_apagar_conversa is not None):
            raise ErroNavegador('gestão de perfis indisponível')
        self.estudio, self.perfis = estudio, perfis
        self.consultar_modo = consultar_modo if callable(consultar_modo) else lambda: None
        self.trava_modo = trava_modo
        self._lock = threading.RLock()
        self._sessoes, self._travas, self._excluindo, self._etapas = {}, {}, set(), set()
        self.recuperar_exclusoes_pendentes()
        estudio.ao_apagar_conversa = self._preparar_exclusao
        estudio.ao_finalizar_apagar_conversa = self._finalizar_exclusao

    def _soltar(self, chave):
        fd = self._travas.pop(chave, None)
        if fd is not None:
            os.close(fd)  # fecha e libera o flock

    def _criar_sessao_experimental(self, cid, executavel, politica):
        with self.estudio.trava_taint_navegador, self._lock:
            if not hasattr(self.trava_modo, '__enter__') or not hasattr(self.trava_modo, '__exit__'):
                raise ErroNavegador('trava do modo de privacidade é obrigatória')
            identidade = self.estudio.identidade_navegador(cid)
            chave = (cid, identidade)
            if chave in self._excluindo or chave in self._sessoes or chave in self._travas:
                raise ErroNavegador('sessão indisponível ou em exclusão')
            self._travas[chave] = self.perfis.travar(cid, identidade)
            try:
                if self.estudio.identidade_navegador_existente(cid) != identidade:
                    raise ErroNavegador('conversa alterada durante a reserva')
                self.perfis.restaurar_pendente(cid, identidade)
                caminho = self.perfis.criar(cid, identidade)
                processo = ProcessoNavegadorIsolado(executavel, caminho, reserva_fd=self._travas[chave])
                def validar_estado():
                    conversa = self.estudio.conversa(cid)
                    return (self.consultar_modo() == 'normal' and politica.modo == 'normal'
                            and conversa['destino'] != 'local' and conversa['destino'] == politica.destino
                            and conversa['regime'] == politica.regime
                            and conversa['permitir_web_externa'] is True and politica.permitir_web_externa
                            and politica.dominios.issubset(self.estudio.dominios_navegador_autorizados(cid)))
                from alfred_trava import TravaComposta
                trava_busca = TravaComposta(self.estudio.trava_taint_navegador, self.trava_modo)
                controle = NavegadorLeituraExperimental(
                    processo, politica,
                    lambda: self.estudio.marcar_taint_navegador(cid, 'web', identidade),
                    lambda: self.estudio.taint_navegador(cid, identidade), trava_busca,
                    validar_estado=validar_estado)
                self._sessoes[chave] = controle
                try:
                    controle.iniciar()
                except Exception:
                    self._excluindo.add(chave)
                    try:
                        controle.fechar()
                        if processo.processo is not None:
                            raise ErroNavegador('processo ainda ativo')
                        # Não apagar o perfil aqui: o supervisor ainda pode
                        # deter a reserva após o processo principal terminar.
                        del self._sessoes[chave]
                        self._excluindo.discard(chave)
                    except Exception:
                        pass  # sessão e trava permanecem para tentativa posterior
                    raise
                return controle
            except Exception:
                if chave not in self._sessoes:
                    self._soltar(chave)
                raise

    def _fechar_sessao_experimental(self, cid):
        """Encerra a sessão sem apagar seu perfil e libera a reserva."""
        with self.estudio.trava_taint_navegador, self._lock:
            identidade = self.estudio.identidade_navegador_existente(cid)
            chave = (cid, identidade)
            controle = self._sessoes.get(chave)
            if controle is None:
                return False
            controle.fechar()
            if controle.processo.processo is not None:
                raise ErroNavegador('processo ainda ativo')
            del self._sessoes[chave]
            self._soltar(chave)
            return True

    def _preparar_exclusao(self, cid):
        with self._lock:
            identidade = self.estudio.identidade_navegador_existente(cid)
            if identidade is None:
                return
            chave = (cid, identidade)
            if chave not in self._travas:
                self._travas[chave] = self.perfis.travar(cid, identidade)
                if self.estudio.identidade_navegador_existente(cid) != identidade:
                    self._soltar(chave)
                    raise ErroNavegador('conversa alterada durante a reserva')
            self._excluindo.add(chave)
            controle = self._sessoes.get(chave)
            if controle is not None:
                controle.fechar()
                if controle.processo.processo is not None:
                    raise ErroNavegador('processo ainda ativo')
                del self._sessoes[chave]
                # Fecha a referência local e tenta readquirir. Se o supervisor
                # ainda detém o mesmo flock, preservar o perfil e falhar fechado.
                self._soltar(chave)
                self._travas[chave] = self.perfis.travar(cid, identidade)
            self.estudio.registrar_exclusao_perfil(cid, identidade)
            self._etapas.add(chave)
            self.perfis.restaurar_pendente(cid, identidade)
            self.perfis.preparar_exclusao(cid, identidade)

    def recuperar_exclusoes_pendentes(self):
        """Recupera exclusivamente perfis marcados por exclusões já iniciadas."""
        with self.estudio.trava_taint_navegador, self._lock:
            for item in self.estudio.exclusoes_perfil_pendentes():
                cid, identidade = item['cid'], item['identidade']
                chave = (cid, identidade)
                if chave in self._sessoes or chave in self._travas:
                    raise ErroNavegador('perfil pendente ainda está em uso')
                fd = self.perfis.travar(cid, identidade)
                try:
                    if self.estudio.perfil_pertence_a_conversa(cid, identidade):
                        self.perfis.restaurar_pendente(cid, identidade)
                    else:
                        removeu = self.perfis.concluir_exclusao(cid, identidade)
                        if not removeu and self.perfis.existe(cid, identidade):
                            raise ErroNavegador('perfil pendente sem quarentena; preservado')
                    self.estudio.remover_exclusao_perfil(identidade)
                    if not self.estudio.perfil_pertence_a_conversa(cid, identidade):
                        self.perfis.remover_trava(cid, identidade, fd)
                finally:
                    os.close(fd)

    def _finalizar_exclusao(self, cid, apagada):
        # Mantém a reserva se o processo não foi comprovadamente encerrado.
        with self._lock:
            for chave in tuple(self._travas):
                if chave[0] == cid and chave not in self._sessoes:
                    try:
                        if chave in self._etapas:
                            if apagada:
                                self.perfis.concluir_exclusao(*chave)
                            else:
                                self.perfis.restaurar_pendente(*chave)
                            self.estudio.remover_exclusao_perfil(chave[1])
                            self._etapas.discard(chave)
                        if apagada:
                            self.perfis.remover_trava(*chave, self._travas[chave])
                    except Exception:
                        pass  # registro e quarentena ficam para recuperação
                    finally:
                        try:
                            self._soltar(chave)
                        except OSError:
                            pass
