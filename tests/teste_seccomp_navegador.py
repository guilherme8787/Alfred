import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
import alfred_navegador as nav


class SeccompNavegador(unittest.TestCase):
    def test_arquitetura_desconhecida_falha_fechado(self):
        with patch.object(nav.os, 'uname', return_value=types.SimpleNamespace(machine='desconhecida')):
            with self.assertRaises(nav.ErroNavegador):
                nav._filtro_seccomp_navegador()

    def test_filtro_bloqueia_sockets_do_host_e_preserva_ipc_interno(self):
        bwrap = '/usr/bin/bwrap'
        if not os.path.isfile(bwrap) or not os.path.isfile('/usr/bin/python3'):
            self.skipTest('bubblewrap ou Python de sistema indisponível')
        probe = subprocess.run([bwrap, '--unshare-net', '--unshare-pid', '--ro-bind', '/', '/', '/bin/true'],
                               capture_output=True, timeout=10)
        if probe.returncode:
            self.skipTest('namespaces de usuário indisponíveis neste ambiente')
        codigo = r'''
import ctypes, errno, socket
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
try:
    s.connect('/perfil/host.sock')
    raise AssertionError('connect permitido')
except OSError as e:
    assert e.errno == errno.EPERM, e
for familia, tipo in [(socket.AF_UNIX, socket.SOCK_DGRAM), (socket.AF_INET, socket.SOCK_STREAM)]:
    try:
        socket.socket(familia, tipo)
        raise AssertionError('socket proibido permitido')
    except OSError as e:
        assert e.errno == errno.EPERM, e
s.bind('/tmp/isolado.sock'); s.listen(1); s.setblocking(False)
try:
    s.accept()
    raise AssertionError('accept permitido')
except OSError as e:
    assert e.errno == errno.EPERM, e
a, b = socket.socketpair(); a.sendall(b'ok'); assert b.recv(2) == b'ok'
libc = ctypes.CDLL(None, use_errno=True)
assert libc.syscall(425, 1, 0) == -1 and ctypes.get_errno() == errno.EPERM
'''
        with tempfile.TemporaryDirectory() as tmp, socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as servidor:
            servidor.bind(os.path.join(tmp, 'host.sock')); servidor.listen(1)
            fd = nav._filtro_seccomp_navegador()
            try:
                cmd = [bwrap, '--unshare-net', '--unshare-pid', '--die-with-parent', '--cap-drop', 'ALL',
                       '--seccomp', str(fd), '--tmpfs', '/', '--ro-bind', '/usr', '/usr',
                       '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64',
                       '--bind', tmp, '/perfil', '--dir', '/tmp', '--proc', '/proc', '--dev', '/dev',
                       '/usr/bin/python3', '-c', codigo]
                resultado = subprocess.run(cmd, pass_fds=(fd,), capture_output=True, timeout=10)
                self.assertEqual(resultado.returncode, 0, resultado.stderr.decode(errors='replace'))
            finally:
                os.close(fd)
