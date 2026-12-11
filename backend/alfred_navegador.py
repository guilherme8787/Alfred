"""Cliente CDP local, sem dependências externas.

Este módulo é apenas transporte e descoberta; o uso pelo agente depende da matriz
completa de segurança e não é autorizado por sua existência.
"""
import base64
import ctypes
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import threading
import time
import urllib.request
from urllib.parse import urlsplit, urlunsplit


class ErroNavegador(Exception):
    pass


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

    def receber(self):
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
