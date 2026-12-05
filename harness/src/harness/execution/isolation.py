"""Limites de execução e isolamento (EXC-05).

Interface de sandbox para testes executáveis de artefatos, com fail closed:
sem engine de container disponível, nada roda (nunca há fallback para o host).
ContainerSandbox usa podman/docker já instalado pelo operador, sem pull
automático, com rede desligada, raiz somente leitura, sem capabilities,
no-new-privileges, usuário sem privilégio e limites de memória/CPU/PIDs.
Proibido: --privileged, rede/pid do host, socket do Docker, raiz do host.
"""
from __future__ import annotations

import dataclasses
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path, PurePosixPath
from typing import Callable, List, Mapping, Optional, Sequence

from harness.contracts.errors import ErrorCode, HarnessError
from harness.contracts.protocols import CancelToken, Clock, SystemClock
from harness.contracts.result import ProcessResult

FORBIDDEN_FLAGS = ("--privileged", "--network=host", "--net=host", "--pid=host", "--ipc=host", "--userns=host",
                   "--uts=host", "--cap-add")
FORBIDDEN_MOUNT_FRAGMENTS = ("docker.sock", "podman.sock", ":/host", "/var/run", "/run/user")


@dataclasses.dataclass(frozen=True)
class ExecutionLimits:
    timeout_s: float = 30.0
    max_output_bytes: int = 65536
    memory_mib: int = 512
    pids: int = 64
    cpus: float = 1.0
    network: bool = False  # desligada por padrão; habilitar exige mandato registrado

    def __post_init__(self) -> None:
        if self.timeout_s <= 0 or self.max_output_bytes <= 0 or self.memory_mib <= 0 or self.pids <= 0 \
                or self.cpus <= 0:
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "limites de execução devem ser positivos")


def safe_relative_path(name: str) -> PurePosixPath:
    p = PurePosixPath(name)
    if not name or p.is_absolute() or any(part in ("..", "") for part in p.parts) or "\x00" in name \
            or "\\" in name:
        raise HarnessError.of(ErrorCode.PATH_NOT_ALLOWED, f"caminho não permitido no workspace: {name!r}")
    return p


class TempWorkspace:
    """Diretório temporário com escrita protegida contra traversal; limpeza garantida."""

    def __init__(self, prefix: str = "harness-sbx-") -> None:
        self.prefix = prefix
        self.path: Optional[Path] = None

    def __enter__(self) -> "TempWorkspace":
        self.path = Path(tempfile.mkdtemp(prefix=self.prefix)).resolve()
        os.chmod(self.path, 0o700)
        return self

    def write(self, files: Mapping[str, bytes]) -> None:
        assert self.path is not None
        for name, content in files.items():
            rel = safe_relative_path(name)
            target = (self.path / rel).resolve()
            if self.path not in target.parents:
                raise HarnessError.of(ErrorCode.PATH_NOT_ALLOWED, f"caminho escapa do workspace: {name!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(fd, "wb") as fh:
                fh.write(bytes(content))

    def __exit__(self, *exc: object) -> None:
        if self.path is not None:
            shutil.rmtree(self.path, ignore_errors=True)
            self.path = None


def run_worker(argv: Sequence[str], *, cwd: Optional[str], deadline: float, cancel: CancelToken,
               max_output_bytes: int, clock: Optional[Clock] = None,
               env: Optional[Mapping[str, str]] = None) -> ProcessResult:
    """Executa um worker (ex.: engine de container) com deadline e encerramento do grupo."""
    clock = clock or SystemClock()
    cancel.raise_if_cancelled()
    start = clock.monotonic()
    try:
        proc = subprocess.Popen(list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, cwd=cwd, env=dict(env or {"PATH": os.environ.get("PATH", "")}),
                                start_new_session=True, close_fds=True)
    except FileNotFoundError:
        raise HarnessError.of(ErrorCode.SANDBOX_UNAVAILABLE, "engine de sandbox ausente") from None
    out: List[bytes] = []
    err: List[bytes] = []
    over = {"flag": False}

    def reader(stream, sink: List[bytes]) -> None:
        size = 0
        for chunk in iter(lambda: stream.read(65536), b""):
            if size + len(chunk) > max_output_bytes:
                sink.append(chunk[: max(0, max_output_bytes - size)])
                over["flag"] = True
                kill()
                break
            size += len(chunk)
            sink.append(chunk)

    def kill() -> None:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass

    threads = [threading.Thread(target=reader, args=(proc.stdout, out), daemon=True),
               threading.Thread(target=reader, args=(proc.stderr, err), daemon=True)]
    for t in threads:
        t.start()
    remove = cancel.on_cancel(kill)
    timed_out = False
    try:
        while proc.poll() is None:
            if clock.monotonic() >= deadline:
                timed_out = True
                kill()
                break
            if cancel.cancelled:
                kill()
                break
            time.sleep(0.02)
        proc.wait()
    finally:
        remove()
        kill()  # garante que nenhum descendente sobreviva
    for t in threads:
        t.join(2)
    for s in (proc.stdout, proc.stderr):
        s.close()
    cancelled = cancel.cancelled and not timed_out
    return ProcessResult(b"".join(out).decode("utf-8", "replace"), b"".join(err).decode("utf-8", "replace"),
                         None if (timed_out or cancelled) else proc.returncode,
                         int((clock.monotonic() - start) * 1000), timed_out, cancelled, over["flag"])


def assert_safe_container_argv(argv: Sequence[str]) -> None:
    for a in argv:
        low = a.lower()
        if any(low == f or low.startswith(f + "=") or low.startswith(f) and f.endswith("=host") for f in FORBIDDEN_FLAGS):
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, f"flag de container proibida: {a}")
        if any(frag in low for frag in FORBIDDEN_MOUNT_FRAGMENTS):
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "montagem proibida no sandbox")
        if low.startswith("/:") or low == "/:/host":
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "montagem da raiz do host proibida")


class UnavailableSandbox:
    """Fail closed explícito."""

    def available(self) -> bool:
        return False

    def run(self, argv: Sequence[str], files: Mapping[str, bytes], *, deadline: float,
            cancel: CancelToken) -> ProcessResult:
        raise HarnessError.of(ErrorCode.SANDBOX_UNAVAILABLE, "sandbox indisponível; execução no host proibida")


class ContainerSandbox:
    def __init__(self, image: str, *, engine: str = "podman", limits: Optional[ExecutionLimits] = None,
                 which: Callable[[str], Optional[str]] = shutil.which, clock: Optional[Clock] = None) -> None:
        if not image or image.startswith("-"):
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "imagem de sandbox inválida")
        self.image = image
        self.engine = engine
        self.limits = limits or ExecutionLimits()
        self.which = which
        self.clock = clock or SystemClock()

    def engine_path(self) -> Optional[str]:
        return self.which(self.engine)

    def available(self) -> bool:
        return self.engine_path() is not None

    def build_argv(self, workdir: str, argv: Sequence[str], name: Optional[str] = None) -> List[str]:
        lim = self.limits
        cmd = [self.engine_path() or self.engine, "run", "--rm", "--pull=never", "--read-only",
               f"--name={name or self.new_name()}", "--label=harness.sandbox=1",
               "--network=none" if not lim.network else "--network=slirp4netns",
               "--cap-drop=ALL", "--security-opt=no-new-privileges", f"--pids-limit={lim.pids}",
               f"--memory={lim.memory_mib}m", f"--cpus={lim.cpus}", f"--user={self.container_user()}",
               *(["--userns=keep-id"] if os.path.basename(self.engine) == "podman" and os.getuid() != 0 else []),
               "--tmpfs=/tmp:rw,size=64m,mode=1777", "-v", f"{workdir}:/work:ro", "-w", "/work",
               self.image]
        assert_safe_container_argv(cmd)  # só as opções do engine; o comando roda DENTRO do container
        return cmd + list(argv)

    @staticmethod
    def container_user() -> str:
        """O uid/gid do dono do workspace (0700/0600), para o container conseguir ler
        os arquivos sem abri-los a outros usuários do host. Root no host nunca vira
        root no container: cai para nobody (65534)."""
        uid, gid = os.getuid(), os.getgid()
        return "65534:65534" if uid == 0 else f"{uid}:{gid}"

    @staticmethod
    def new_name() -> str:
        return "harness-sbx-" + uuid.uuid4().hex[:16]

    def stop(self, name: str) -> None:
        """Encerra o container pelo nome. Matar só o cliente (`docker run`) deixaria
        o container rodando depois do timeout ou do cancelamento."""
        engine = self.engine_path() or self.engine
        for args in (["kill", name], ["rm", "-f", name]):
            try:
                subprocess.run([engine, *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=15)
            except (OSError, subprocess.TimeoutExpired):
                pass

    def run(self, argv: Sequence[str], files: Mapping[str, bytes], *, deadline: float,
            cancel: CancelToken) -> ProcessResult:
        if not self.available():
            raise HarnessError.of(ErrorCode.SANDBOX_UNAVAILABLE, f"{self.engine} ausente; execução no host proibida")
        deadline = min(deadline, self.clock.monotonic() + self.limits.timeout_s)
        name = self.new_name()
        result: Optional[ProcessResult] = None
        try:
            with TempWorkspace() as ws:
                ws.write(files)
                if os.getuid() == 0:  # container como nobody: só leitura do workspace
                    for path in [ws.path, *ws.path.rglob("*")]:
                        os.chmod(path, 0o755 if path.is_dir() else 0o644)
                result = run_worker(self.build_argv(str(ws.path), argv, name), cwd=str(ws.path), deadline=deadline,
                                    cancel=cancel, max_output_bytes=self.limits.max_output_bytes, clock=self.clock)
                return result
        finally:
            if result is None or result.timed_out or result.cancelled or result.truncated:
                self.stop(name)


__all__ = ["ExecutionLimits", "TempWorkspace", "run_worker", "UnavailableSandbox", "ContainerSandbox",
           "assert_safe_container_argv", "safe_relative_path", "FORBIDDEN_FLAGS"]
