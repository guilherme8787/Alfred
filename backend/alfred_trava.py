"""Exclusão mútua reentrante entre instâncias que usam o mesmo banco local.

O bloqueio cooperativo usa um arquivo dedicado privado ao lado do banco.
Falhas fecham o acesso; o arquivo não contém dados de conversa.
"""
import fcntl
import os
import stat
import threading
import time
import weakref

_registro_lock = threading.Lock()
_registro = weakref.WeakValueDictionary()


class TravaBanco:
    PRAZO_S = 15.0

    def __init__(self, caminho, identidade):
        self.caminho = caminho
        self.identidade = identidade
        self._lock = threading.RLock()
        self._profundidade = 0
        self._fd = None

    def __enter__(self):
        fim = time.monotonic() + self.PRAZO_S
        if not self._lock.acquire(timeout=self.PRAZO_S):
            raise TimeoutError('tempo esgotado aguardando trava de privacidade')
        try:
            if self._profundidade == 0:
                fd = os.open(self.caminho, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
                try:
                    st = os.fstat(fd)
                    if not stat.S_ISREG(st.st_mode) or (st.st_dev, st.st_ino) != self.identidade:
                        raise OSError('banco alterado durante a aquisição da trava')
                    while True:
                        try:
                            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            break
                        except BlockingIOError:
                            restante = fim - time.monotonic()
                            if restante <= 0:
                                raise TimeoutError('tempo esgotado aguardando trava de privacidade') from None
                            time.sleep(min(.05, restante))
                    atual = os.stat(self.caminho, follow_symlinks=False)
                    if (atual.st_dev, atual.st_ino) != self.identidade:
                        raise OSError('banco alterado durante a aquisição da trava')
                except BaseException:
                    os.close(fd)
                    raise
                self._fd = fd
            self._profundidade += 1
            return self
        except BaseException:
            self._lock.release()
            raise

    def __exit__(self, tipo, valor, traceback):
        try:
            self._profundidade -= 1
            if self._profundidade == 0:
                fd, self._fd = self._fd, None
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                finally:
                    os.close(fd)
        finally:
            self._lock.release()
        return False


class TravaComposta:
    """Adquire em ordem fixa e libera em ordem inversa, inclusive em falha."""
    def __init__(self, primeira, segunda):
        self.primeira, self.segunda = primeira, segunda

    def __enter__(self):
        self.primeira.__enter__()
        try:
            self.segunda.__enter__()
        except BaseException:
            self.primeira.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, tipo, valor, traceback):
        try:
            self.segunda.__exit__(tipo, valor, traceback)
        finally:
            self.primeira.__exit__(tipo, valor, traceback)
        return False


def trava_do_banco(caminho):
    banco = os.path.realpath(os.path.abspath(caminho))
    st_banco = os.stat(banco, follow_symlinks=False)
    if not stat.S_ISREG(st_banco.st_mode) or st_banco.st_nlink != 1:
        raise OSError('banco não é arquivo regular exclusivo')
    return _trava_de_arquivo(banco + '.taint.lock')


def trava_da_configuracao(pasta):
    pasta = os.path.realpath(os.path.abspath(pasta))
    st = os.stat(pasta, follow_symlinks=False)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise OSError('diretório de configuração inseguro')
    return _trava_de_arquivo(os.path.join(pasta, '.modo.lock'))


def _trava_de_arquivo(caminho):
    fd = os.open(caminho, os.O_CREAT | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
    try:
        st = os.fstat(fd)
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1
                or st.st_mode & (stat.S_IRWXG | stat.S_IRWXO)):
            raise OSError('arquivo de trava inseguro')
        atual = os.stat(caminho, follow_symlinks=False)
        if (st.st_dev, st.st_ino) != (atual.st_dev, atual.st_ino):
            raise OSError('arquivo de trava foi alterado')
    finally:
        os.close(fd)
    identidade = st.st_dev, st.st_ino
    with _registro_lock:
        existente = _registro.get(identidade)
        if existente is not None:
            try:
                anterior = os.stat(existente.caminho, follow_symlinks=False)
                if (anterior.st_dev, anterior.st_ino) == identidade:
                    return existente
            except FileNotFoundError:
                pass
        nova = TravaBanco(caminho, identidade)
        _registro[identidade] = nova
        return nova
