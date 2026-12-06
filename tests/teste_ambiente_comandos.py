#!/usr/bin/env python3
# 2.2.0, item 5 — nenhuma variável ALFRED_*/HARNESS_* (token, chaves de API do cofre, segredo do bridge) chega a
# processo nenhum que o Alfred roda, caminho por caminho. O comando do Livre já é coberto em
# teste_fase_s.TS2Livre.test_comando_nao_herda_segredos_do_alfred; aqui: Equilibrado, terminal do Livre, terminal
# do Protegido (sandbox real ContainerSandbox com um motor falso que grava o que recebeu) e esteiras.
import json
import os
import stat
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
from teste_agente import plano  # noqa: E402
from teste_fase_s import BaseS, repo_calc  # noqa: E402

CANARIOS = {"ALFRED_ANTHROPIC_KEY": "canario-ant", "ALFRED_OPENAI_KEY": "canario-oai",
            "ALFRED_OPENROUTER_KEY": "canario-or", "HARNESS_BRIDGE_AUTH_SECRET": "canario-bridge",
            "ALFRED_TOKEN": "canario-token"}
GRAVA = [sys.executable, "-c", "import os, json; open('amb.json', 'w').write(json.dumps(dict(os.environ)))"]


def vazou(amb):
    return [k for k, v in amb.items() if k.startswith(("ALFRED_", "HARNESS_")) or str(v).startswith("canario-")]


class AmbienteDosComandos(BaseS):
    def sobe(self, *a, **kw):
        super().sobe(*a, **kw)   # canários só depois: ALFRED_TOKEN no ambiente ligaria o token do servidor de teste
        for k, v in CANARIOS.items():
            os.environ[k] = v
            self.addCleanup(os.environ.pop, k, None)

    def test_caminho_equilibrado_comando_do_agente(self):
        self.sobe()
        repo = repo_calc(self.dados)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"pasta": str(repo), "regime": "equilibrado"})
        self.claude.queue(plano({"tipo": "comando", "descricao": "ambiente", "args": {"comando": GRAVA}}))
        st, t, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/turnos", {"command_id": "eq", "texto": "rode o script"})
        self.esperar(lambda: self.aprovacoes(c["id"]))
        ap = self.aprovacoes(c["id"])[0]
        self.pedir("POST", f"/v1/aprovacoes/{ap['id']}", {"decisao": "aprovar_uma_vez", "command_id": "eq-ap"})
        self.estado_final(c["id"], t["id"], "concluido", "falhou")
        self.assertEqual(vazou(json.loads((repo / "amb.json").read_text())), [])

    def test_caminho_terminal_do_livre(self):
        self.sobe()
        repo = repo_calc(self.dados)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"pasta": str(repo)})
        import shlex
        st, r, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/terminal",
                              {"comando": shlex.join(GRAVA), "command_id": "tl"})
        self.assertEqual((st, r["onde"]), (200, "pasta"), r)
        self.assertEqual(vazou(json.loads((repo / "amb.json").read_text())), [])

    def test_caminho_terminal_do_protegido_sandbox(self):
        self.sobe()
        from harness.execution.isolation import ContainerSandbox, ExecutionLimits
        registro = self.dados / "motor.json"
        motor = self.dados / "docker"
        motor.write_text("#!%s\nimport json, os, sys\nopen(%r, 'w').write(json.dumps({'argv': sys.argv[1:], "
                         "'env': dict(os.environ)}))\nprint('ok')\n" % (sys.executable, str(registro)))
        motor.chmod(motor.stat().st_mode | stat.S_IXUSR)
        self.ponte.harness_http().sandbox_factory = lambda cfg: ContainerSandbox(
            "python:3.12-slim", engine=str(motor), limits=ExecutionLimits(timeout_s=20))
        repo = repo_calc(self.dados)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"pasta": str(repo)})
        self.pedir("PUT", f"/v1/conversas/{c['id']}", {"regime": "protegido"})
        st, r, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/terminal", {"comando": "env", "command_id": "tp"})
        self.assertEqual((st, r["exit_code"], r["rede"]), (200, 0, False), r)
        got = json.loads(registro.read_text())
        self.assertEqual(vazou(got["env"]), [])                       # o motor de container não recebe segredo
        self.assertFalse([a for a in got["argv"] if a in ("-e", "--env", "--env-file") or a.startswith("--env")])
        self.assertIn("--network=none", got["argv"])                  # e o isolamento continua o mesmo
        self.assertIn("--cap-drop=ALL", got["argv"])

    def test_caminho_esteira(self):
        self.sobe()
        import subprocess
        import alfred_harness as ah
        h = self.ponte.harness_http()
        repo = repo_calc(self.dados)
        h.app = {**h.app, "esteiras": [str(repo)]}
        capturado = {}
        real = subprocess.run

        def falso(argv, **kw):
            capturado.update(kw)
            return real([sys.executable, "-c", "print('{}')"], capture_output=True, text=True)
        ah.subprocess.run = falso
        self.addCleanup(setattr, ah.subprocess, "run", real)
        try:
            ah.esteira(h, "status", {}, {"repo": [str(repo)]})
        except ah.ErroPedido:
            pass
        self.assertIn("env", capturado, "a esteira não foi chamada")
        self.assertEqual(vazou(capturado["env"]), [])
        self.assertTrue(set(capturado["env"]) <= {"PATH", "HOME", "LANG", "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL",
                                                  "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"})


if __name__ == "__main__":
    unittest.main()
