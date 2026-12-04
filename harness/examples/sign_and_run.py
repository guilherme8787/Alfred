"""Exemplo de chamador confiável: assina o envelope e invoca a bridge.

Uso (o segredo é do chamador; nunca vai para prompt nem para o modelo):
    HARNESS_BRIDGE_AUTH_SECRET=... python3 examples/sign_and_run.py examples/execute_request.json \
        --config examples/config.example.json --state-dir /tmp/harness-state

Não executa nada além da bridge local; a bridge só chama CLIs/runtimes já
instalados e configurados pelo operador.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from harness.integration.composition import sign_assertion  # noqa: E402


def sign(request: dict, secret: str) -> dict:
    auth = request.get("auth") or {}
    actor = auth.get("actor_id")
    if not actor:
        return request
    if request["operation"] == "execute":
        parts = ("execute", request["request_id"], actor)
    elif request["operation"] == "resume":
        c = request["choice"]
        parts = ("resume", c["choice_id"], actor, c["action"], c.get("selected_target") or "")
    else:
        parts = ("cancel", request["choice"]["choice_id"], actor)
    request["auth"] = {"actor_id": actor, "assertion": sign_assertion(secret, *parts)}
    return request


def main() -> int:
    path, *bridge_args = sys.argv[1:]
    secret = os.environ.get("HARNESS_BRIDGE_AUTH_SECRET", "")
    request = sign(json.loads(Path(path).read_text(encoding="utf-8")), secret)
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    proc = subprocess.run([sys.executable, "-m", "harness.integration.bridge", *bridge_args],
                          input=json.dumps(request), text=True, capture_output=True, env=env)
    sys.stdout.write(proc.stdout)  # resposta JSON
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
