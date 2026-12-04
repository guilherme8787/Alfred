"""Executor genérico de subprocessos (FRT-01).

argv separado (shell=False), prompt somente via stdin, cwd autorizado,
ambiente mínimo por allowlist, captura limitada e relógio monotônico. O
processo roda em nova sessão para que timeout/cancelamento encerrem a árvore.
"""
from __future__ import annotations

import os
import signal
import subprocess
import threading
from pathlib import Path
from typing import Callable, List, Mapping, Optional, Sequence

from harness.contracts.errors import ErrorCode, HarnessError
from harness.contracts.protocols import CancelToken, Clock, SystemClock
from harness.contracts.result import ProcessResult

DEFAULT_ENV_ALLOWLIST = ("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TMPDIR", "USER",
                         "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME")
_POLL_S = 0.02


def _default_terminate(proc: subprocess.Popen, grace_s: float = 0.5) -> None:
    """Encerra o grupo de processos: SIGTERM, espera curta, SIGKILL."""
    try:
        pgid = os.getpgid(proc.pid)
    except (ProcessLookupError, PermissionError, OSError):
        pgid = None
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            if pgid is not None:
                os.killpg(pgid, sig)
            else:
                proc.send_signal(sig)
        except (ProcessLookupError, PermissionError, OSError):
            return
        try:
            proc.wait(timeout=grace_s)
            if sig == signal.SIGTERM and pgid is not None:
                # o líder saiu; garante que descendentes do grupo também morram
                try:
                    os.killpg(pgid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError, OSError):
                    pass
            return
        except subprocess.TimeoutExpired:
            continue


class _Capture:
    def __init__(self, stream, limit: int, on_overflow: Callable[[], None]):
        self.stream, self.limit, self.on_overflow = stream, limit, on_overflow
        self.chunks: List[bytes] = []
        self.size = 0
        self.overflow = False
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        try:
            while True:
                chunk = self.stream.read1(65536) if hasattr(self.stream, "read1") else self.stream.read(65536)
                if not chunk:
                    break
                room = self.limit - self.size
                if len(chunk) > room:
                    if room > 0:
                        self.chunks.append(chunk[:room])
                        self.size += room
                    if not self.overflow:
                        self.overflow = True
                        self.on_overflow()
                    continue  # drena sem guardar
                self.chunks.append(chunk)
                self.size += len(chunk)
        except (OSError, ValueError):
            pass

    def data(self) -> bytes:
        self.thread.join(timeout=2)
        return b"".join(self.chunks)


def decode_output(raw: bytes) -> tuple:
    try:
        return raw.decode("utf-8"), False
    except UnicodeDecodeError:
        return raw.decode("utf-8", errors="replace"), True


class SubprocessRunner:
    """Implementação de ProcessRunner baseada em subprocess.Popen."""

    def __init__(self, *, allowed_cwds: Sequence[str] = (), env_allowlist: Sequence[str] = DEFAULT_ENV_ALLOWLIST,
                 clock: Optional[Clock] = None,
                 terminator: Optional[Callable[[subprocess.Popen], None]] = None,
                 base_env: Optional[Mapping[str, str]] = None) -> None:
        self.allowed_cwds = tuple(Path(p).resolve() for p in allowed_cwds)
        self.env_allowlist = tuple(env_allowlist)
        self.clock = clock or SystemClock()
        self.terminator = terminator or _default_terminate
        self._base_env = dict(os.environ if base_env is None else base_env)

    # -- validações ---------------------------------------------------------
    def _check_argv(self, argv: Sequence[str]) -> List[str]:
        if isinstance(argv, (str, bytes)) or not argv:
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "argv deve ser lista não vazia (sem shell)")
        out = []
        for a in argv:
            if not isinstance(a, str) or "\x00" in a:
                raise HarnessError.of(ErrorCode.INVALID_CONFIG, "argumento inválido em argv")
            out.append(a)
        return out

    def _check_cwd(self, cwd: Optional[str]) -> Optional[str]:
        if cwd is None:
            return None
        real = Path(cwd).resolve()
        for allowed in self.allowed_cwds:
            if real == allowed or allowed in real.parents:
                if not real.is_dir():
                    raise HarnessError.of(ErrorCode.PATH_NOT_ALLOWED, "cwd inexistente")
                return str(real)
        raise HarnessError.of(ErrorCode.PATH_NOT_ALLOWED, "cwd fora dos diretórios autorizados")

    def build_env(self, extra: Optional[Mapping[str, str]]) -> dict:
        env = {k: self._base_env[k] for k in self.env_allowlist if k in self._base_env}
        for k, v in (extra or {}).items():
            if not isinstance(k, str) or not isinstance(v, str) or "\x00" in k + v:
                raise HarnessError.of(ErrorCode.INVALID_CONFIG, "variável de ambiente inválida")
            env[k] = v
        return env

    # -- execução -----------------------------------------------------------
    def run(self, argv: Sequence[str], *, stdin: bytes, cwd: Optional[str], env: Optional[Mapping[str, str]],
            deadline: float, cancel: CancelToken, max_output_bytes: int) -> ProcessResult:
        args = self._check_argv(argv)
        real_cwd = self._check_cwd(cwd)
        if not isinstance(stdin, (bytes, bytearray)):
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "stdin deve ser bytes")
        if max_output_bytes <= 0:
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "max_output_bytes deve ser > 0")
        cancel.raise_if_cancelled()
        start = self.clock.monotonic()
        if deadline - start <= 0:
            raise HarnessError.of(ErrorCode.TIMEOUT, "sem tempo para iniciar processo")
        try:
            proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    cwd=real_cwd, env=self.build_env(env), shell=False, close_fds=True,
                                    start_new_session=True)
        except FileNotFoundError:
            raise HarnessError.of(ErrorCode.SETUP_REQUIRED, f"executável não encontrado: {Path(args[0]).name}") from None
        except PermissionError:
            raise HarnessError.of(ErrorCode.SETUP_REQUIRED, f"sem permissão para executar: {Path(args[0]).name}") from None

        killed = threading.Event()

        def kill() -> None:
            if not killed.is_set():
                killed.set()
                self.terminator(proc)

        out = _Capture(proc.stdout, max_output_bytes, kill)
        err = _Capture(proc.stderr, max_output_bytes, kill)
        writer = threading.Thread(target=self._feed, args=(proc, bytes(stdin)), daemon=True)
        writer.start()
        remove = cancel.on_cancel(kill)
        timed_out = False
        try:
            while True:
                try:
                    proc.wait(timeout=_POLL_S)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if cancel.cancelled:
                    kill()
                elif self.clock.monotonic() >= deadline:
                    timed_out = True
                    kill()
        finally:
            remove()
            if proc.poll() is None:
                kill()
                proc.wait()
        writer.join(timeout=2)
        stdout_raw, stderr_raw = out.data(), err.data()
        for stream in (proc.stdout, proc.stderr):
            try:
                stream.close()
            except OSError:
                pass
        stdout, lossy_out = decode_output(stdout_raw)
        stderr, lossy_err = decode_output(stderr_raw)
        cancelled = cancel.cancelled and not timed_out
        truncated = out.overflow or err.overflow
        return ProcessResult(
            stdout=stdout, stderr=stderr,
            exit_code=None if (timed_out or cancelled or (killed.is_set() and not truncated)) else proc.returncode,
            duration_ms=int(max(0.0, self.clock.monotonic() - start) * 1000),
            timed_out=timed_out, cancelled=cancelled, truncated=truncated,
            stdout_lossy=lossy_out, stderr_lossy=lossy_err)

    @staticmethod
    def _feed(proc: subprocess.Popen, data: bytes) -> None:
        try:
            if data:
                proc.stdin.write(data)
            proc.stdin.close()
        except (BrokenPipeError, OSError, ValueError):
            pass


def truncation_error(result: ProcessResult) -> Optional[HarnessError]:
    """Erro explícito para captura excedida (nunca silenciosa)."""
    if result.truncated:
        return HarnessError.of(ErrorCode.OUTPUT_TRUNCATED, "saída excedeu max_output_bytes e foi truncada")
    return None


__all__ = ["SubprocessRunner", "DEFAULT_ENV_ALLOWLIST", "decode_output", "truncation_error"]
