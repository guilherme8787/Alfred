"""Exclusão mútua reentrante entre instâncias que usam o mesmo banco local.

O bloqueio cooperativo usa um arquivo dedicado privado ao lado do banco.
Falhas fecham o acesso; o arquivo não contém dados de conversa.
"""
import fcntl
import os
import stat
import threading

_registro_lock = threading.Lock()
_registro = {}


class TravaBanco:
    def __init__(self, caminho, identidade):
        self.caminho = caminho
        self.identidade = identidade
        self._lock = threading.RLock()
        self._profundidade = 0
        self._fd = None

    def __enter__(self):
        self._lock.acquire()
        try:
            if self._profundidade == 0:
                fd = os.open(self.caminho, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
                try:
                    st = os.fstat(fd)
                    if not stat.S_ISREG(st.st_mode) or (st.st_dev, st.st_ino) != self.identidade:
                        raise OSError('banco alterado durante a aquisição da trava')
                    fcntl.flock(fd, fcntl.LOCK_EX)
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


def trava_do_banco(caminho):
    banco = os.path.realpath(os.path.abspath(caminho))
    st_banco = os.stat(banco, follow_symlinks=False)
    if not stat.S_ISREG(st_banco.st_mode) or st_banco.st_nlink != 1:
        raise OSError('banco não é arquivo regular exclusivo')
    caminho = banco + '.taint.lock'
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
