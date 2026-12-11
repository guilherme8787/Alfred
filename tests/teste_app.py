#!/usr/bin/env python3
# teste_app.py — testes funcionais do backend do app (T1, T2, T4, T6, T7), com provedores falsos.
import json
import os
import sys
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
import teste_alfred  # noqa: E402,F401  (ambiente isolado)
import alfred  # noqa: E402
from teste_harness_http import BaseHarness, config_harness  # noqa: E402


class T1Preset(BaseHarness):
    def test_preset_na_impressao_digital(self):
        self.sobe()
        self.claude.queue({"kind": "ok", "text": "{}"}, {"kind": "ok", "text": "{}"})
        st, _, _ = self.run_(rid="p1", preset="rapido")
        self.assertEqual(st, 200)
        st, doc, _ = self.run_(rid="p1", preset="json-estrito")  # mesmo id e texto, outro preset
        self.assertEqual((st, doc["error"]["code"]), (409, "idempotency_conflict"))
        st, doc, _ = self.run_(rid="p1", preset="rapido")  # replay idêntico
        self.assertEqual((st, doc["preset"]), (200, "rapido"))
        self.assertEqual(len(self.claude.calls()), 1)

    def test_preset_nao_afrouxa(self):
        self.sobe(max_calls=3)
        h = self.ponte.harness_http()
        from alfred_config import aplicar_preset
        cfg, frontier = aplicar_preset(h.config, {"id": "x", "nome": "X", "max_calls": 50, "max_retries": 9,
                                                  "constraints_extra": ["extra"]}, "normal")
        self.assertEqual((cfg.max_calls, cfg.max_retries), (3, 0))  # limites só diminuem
        self.assertEqual(cfg.constraints[-1], "extra")
        self.assertEqual(cfg.permissions, h.config.permissions)
        self.assertTrue(frontier)
        cfg, frontier = aplicar_preset(h.config, h.preset("privado"), "normal")
        self.assertFalse(frontier)
        self.assertTrue(all(not t.external_send for t in cfg.choice_targets))
        for ruim in ({"id": "a", "nome": "A", "permissions": {"tools": True}},
                     {"id": "b", "nome": "B", "frontier": True},
                     {"id": "c", "nome": "C", "rede": True}):
            st, doc, _ = self.pedir("PUT", "/v1/config", {"presets": [ruim]})
            self.assertEqual(st, 400, ruim)
        # preset privado: nenhuma chamada ao CLI
        self.ollama.enqueue({"text": "{}"})
        st, doc, _ = self.run_(rid="p2", preset="privado")
        self.assertEqual((st, doc["result"]["frontier_attempts"]), (200, 0))
        self.assertEqual(self.claude.calls(), [])


class T2JsonEstrito(BaseHarness):
    def test_reparo_local_com_tentativas(self):
        self.sobe(max_retries=2)
        self.claude.queue({"kind": "ok", "text": "isto não é json"})
        self.ollama.enqueue({"text": '{"ok": true}'})
        st, doc, _ = self.run_(rid="j1", preset="json-estrito")
        self.assertEqual((st, doc["status"], doc["result"]["source"]), (200, "success", "local_subagent"))
        tent = doc["result"]["attempt_log"]
        self.assertEqual([(t["source"], t["outcome"]) for t in tent],
                         [("frontier_cli", "rejected"), ("local_subagent", "validated")])
        self.assertTrue(tent[0]["validation_errors"])
        self.assertEqual(len(self.claude.calls()), 1)  # o frontier não é rechamado
        info = {p["id"]: p for p in self.pedir("GET", "/v1/harness/presets")[1]["data"]}
        self.assertTrue(info["json-estrito"]["depende_reparo_local"])
        self.ollama.models = []
        info = {p["id"]: p for p in self.pedir("GET", "/v1/harness/presets")[1]["data"]}
        self.assertIn("não há modelo local", info["json-estrito"]["aviso"])


class T4Orcamento(BaseHarness):
    def test_diario_e_conversa_bloqueiam_sem_enviar(self):
        self.sobe(max_calls=1)
        self.claude.queue({"kind": "ok", "text": "{}"}, {"kind": "ok", "text": "{}"})
        self.assertEqual(self.run_(rid="c1", conversation_id="conv")[0], 200)
        st, doc, _ = self.run_(rid="c2", conversation_id="conv")  # conversa esgotada
        self.assertEqual((st, doc["error"]["code"]), (429, "budget_exhausted"))
        st, _, _ = self.pedir("PUT", "/v1/config", {"app": {"orcamento_diario_chamadas": 1}})
        self.assertEqual(st, 200)
        st, doc, _ = self.run_(rid="c3", conversation_id="outra")  # dia esgotado (1 chamada já feita)
        self.assertEqual((st, doc["error"]["type"]), (429, "insufficient_quota"))
        self.assertEqual(len(self.claude.calls()), 1)


class T6Job(BaseHarness):
    def test_listar_fase_cancelar_reabrir(self):
        self.sobe("--timeout", "1")
        self.claude.queue({"kind": "sleep", "seconds": 4})
        self.ollama.enqueue({"kind": "sleep", "seconds": 3}, {"text": "{}"})
        st, t, _ = self.run_(rid="longo", agendar=True)
        self.assertEqual((st, t["object"], t["request_id"]), (202, "alfred.job", "longo"))
        st, lista, _ = self.pedir("GET", "/v1/jobs")
        self.assertEqual([j["id"] for j in lista["data"]], [t["id"]])
        fase = None
        for _ in range(30):
            st, j, _ = self.pedir("GET", t["consultar_em"])
            fase = j.get("fase") or fase
            if fase:
                break
            time.sleep(0.1)
        self.assertIsNotNone(fase)
        st, c, _ = self.pedir("DELETE", t["consultar_em"])
        self.assertEqual(c["status"], "cancelado")
        for _ in range(100):
            st, fim, _ = self.pedir("GET", "/v1/harness/run/longo")
            if st != 202:
                break
            time.sleep(0.1)
        self.assertEqual((st, fim["error"]["code"]), (409, "cancelled"))
        self.assertEqual(self.pedir("GET", "/v1/harness/run/nao-existe")[0], 404)
        self.claude.queue({"kind": "ok", "text": "{}"})
        self.run_(rid="curto")
        st, r, _ = self.pedir("GET", "/v1/harness/run/curto")
        self.assertEqual((st, r["status"], r["request_id"]), (200, "success", "curto"))


class T7Config(BaseHarness):
    def test_config_recusa_limites_nao_finitos(self):
        from alfred_config import ErroConfig, validar_app
        for valor in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(ErroConfig):
                validar_app({"orcamento_diario_usd": valor})

    def test_limites_nao_fingem_aplicar_com_config_externa(self):
        self.sobe()
        st, doc, _ = self.pedir("PUT", "/v1/config", {"limites_harness": {
            "max_calls": 3, "total_budget_s": None, "max_cost_usd": None}})
        self.assertEqual(st, 400)
        self.assertIn("--harness-config", doc["error"]["message"])

    def test_limites_pendentes_invalidos_nao_expoem_texto_arbitrario(self):
        self.sobe()
        self.ponte.cfg.harness_config = ""
        pasta = Path(self.tmp.name) / "config"
        pasta.mkdir(exist_ok=True)
        (pasta / "harness.json").write_text(json.dumps({"schema_version": 2, "max_calls": "api_key=sk-segredotestesecretoteste"}))
        st, doc, _ = self.pedir("GET", "/v1/config")
        self.assertEqual(st, 200)
        self.assertNotIn("sk-segredotestesecretoteste", json.dumps(doc))

    def test_limites_preservam_configuracao_pendente_e_validam_tudo(self):
        self.sobe()
        self.ponte.cfg.harness_config = ""
        self.assertEqual(self.pedir("GET", "/v1/conversas?avulsas=1")[0], 200)
        pasta = Path(self.tmp.name) / "config"
        st, _, _ = self.pedir("PUT", "/v1/config", {"harness": {"schema_version": 2, "validator_mode": "python"}})
        self.assertEqual(st, 200)
        limites = {"max_calls": 9, "total_budget_s": 300, "max_cost_usd": 1.5}
        st, doc, _ = self.pedir("PUT", "/v1/config", {"limites_harness": limites})
        self.assertEqual((st, doc["reiniciar"]), (200, True))
        salvo = json.loads((pasta / "harness.json").read_text())
        self.assertEqual(salvo["validator_mode"], "python")
        self.assertTrue(all(salvo[k] == v for k, v in limites.items()))
        st, config, _ = self.pedir("GET", "/v1/config")
        self.assertEqual((st, config["limites_harness_gravados"]), (200, limites))
        origem_arq = pasta / "origem-limites-harness.json"
        origem = json.loads(origem_arq.read_text())
        self.assertEqual(origem["max_calls"], {"origem": "explicito", "valor": 9})
        self.assertEqual(oct(origem_arq.stat().st_mode & 0o777), "0o600")
        st, _, _ = self.pedir("PUT", "/v1/config", {"limites_harness": {**limites, "max_calls": -1}})
        self.assertEqual(st, 400)
        self.assertEqual(json.loads((pasta / "harness.json").read_text()), salvo)
        self.assertEqual(json.loads(origem_arq.read_text()), origem)

    def test_config_legada_invalida_pode_ser_corrigida_sem_liberar_modelo(self):
        self.sobe()
        config = Path(self.tmp.name) / "config" / "harness.json"
        config.parent.mkdir(exist_ok=True)
        config.write_text(json.dumps({"schema_version": 2, "validator_mode": "schema"}))
        self.ponte.cfg.harness_config = ""
        self.ponte._harness = None
        st, doc, _ = self.pedir("GET", "/v1/config")
        self.assertEqual(st, 200, doc)
        self.assertTrue(doc["config_invalida"])
        self.assertEqual(doc["harness"]["validator_mode"], "schema")
        self.assertEqual(self.run_(rid="nao-executar")[0], 503)
        self.assertEqual(self.claude.calls(), [])
        doc["harness"]["validator_mode"] = "json"
        self.assertEqual(self.pedir("PUT", "/v1/config", {"harness": doc["harness"]})[0], 200)
        self.assertEqual(self.pedir("GET", "/v1/config")[1]["harness"]["validator_mode"], "json")

    def test_recuperacao_nao_expoe_nem_sobrescreve_segredo(self):
        self.sobe()
        config = Path(self.tmp.name) / "config" / "harness.json"
        config.parent.mkdir(exist_ok=True)
        original = {"schema_version": 2, "validator_mode": "schema",
                    "constraints": ["api_key=sk-segredotestesecretoteste"]}
        config.write_text(json.dumps(original))
        self.ponte.cfg.harness_config = ""
        self.ponte._harness = None
        st, doc, _ = self.pedir("GET", "/v1/config")
        self.assertEqual(st, 503)
        self.assertNotIn("sk-segredotestesecretoteste", json.dumps(doc))
        self.assertEqual(json.loads(config.read_text()), original)
    def test_orcamento_diario_mostra_tentativa_sem_debitar_limite(self):
        import tempfile
        from alfred_config import OrcamentoDiario
        with tempfile.TemporaryDirectory() as d:
            diario = OrcamentoDiario(d)
            diario.registrar(1, None, chamadas_debitadas=0)
            estado = diario.estado({"orcamento_diario_chamadas": 1, "orcamento_diario_usd": None})
            self.assertEqual((estado["chamadas"], estado["chamadas_debitadas"]), (1, 0))
            self.assertIsNone(estado["custo_usd"])
            self.assertFalse(estado["bloqueado"])
            diario.registrar(1, 0.01, chamadas_debitadas=1)
            self.assertTrue(diario.estado({"orcamento_diario_chamadas": 1, "orcamento_diario_usd": None})["bloqueado"])

    def test_custo_observado_e_custo_debitado_sao_separados(self):
        import tempfile
        from alfred_config import OrcamentoDiario
        with tempfile.TemporaryDirectory() as d:
            diario = OrcamentoDiario(d)
            diario.registrar(2, 0.03, chamadas_debitadas=1, custo_debitado=0.01)
            estado = diario.estado({"orcamento_diario_chamadas": None, "orcamento_diario_usd": 0.02})
            self.assertEqual(estado["custo_usd"], 0.03)
            self.assertEqual(estado["percentual"], 50)
            self.assertFalse(estado["bloqueado"])

    def test_custo_parcial_permanece_conhecido_com_outra_chamada_desconhecida(self):
        import tempfile
        from alfred_config import OrcamentoDiario
        with tempfile.TemporaryDirectory() as d:
            diario = OrcamentoDiario(d)
            diario.registrar(2, None, chamadas_debitadas=1, custo_debitado=0.01, custo_conhecido=0.01)
            estado = diario.estado({"orcamento_diario_chamadas": None, "orcamento_diario_usd": 0.02})
            self.assertIsNone(estado["custo_usd"])
            self.assertEqual((estado["custo_usd_conhecido"], estado["percentual"]), (0.01, 50))

    def test_resultado_misto_debita_somente_custo_da_geracao(self):
        from types import SimpleNamespace
        from harness.contracts.result import AttemptRecord
        from harness.contracts.errors import ResultSource
        self.sobe()
        h = self.ponte.harness_http()
        tentativas = (AttemptRecord(ResultSource.FRONTIER_CLI, None, "error", error_code="timeout"),
                      AttemptRecord(ResultSource.LOCAL_SUBAGENT, "m", "artifact", cost_usd=0.01))
        h.contabilizar("misto", SimpleNamespace(attempts=2, cost_usd=None, attempt_log=tentativas))
        estado = h.diario.estado({"orcamento_diario_chamadas": 2, "orcamento_diario_usd": 0.02})
        self.assertEqual((estado["chamadas"], estado["chamadas_debitadas"], estado["custo_usd_conhecido"]), (2, 1, 0.01))
        self.assertIsNone(estado["custo_usd"])
        self.assertEqual(estado["percentual"], 50)

    def test_modos_de_validador_aceitos_pela_configuracao(self):
        self.sobe()
        for modo in ("none", "json", "python", "bash", "custom"):
            config = {"schema_version": 2, "validator_mode": modo}
            if modo == "custom":
                config["validator_id"] = "registrado"
            st, doc, _ = self.pedir("PUT", "/v1/config", {"harness": config})
            self.assertEqual(st, 200, (modo, doc))
        st, _, _ = self.pedir("PUT", "/v1/config", {"harness": {"schema_version": 2, "validator_mode": "schema"}})
        self.assertEqual(st, 400)

    def test_put_invalido_nao_grava_e_modo_reinicia(self):
        self.sobe()
        pasta = Path(self.tmp.name) / "config"
        st, doc, _ = self.pedir("PUT", "/v1/config", {"app": {"modo": "turbo"}})
        self.assertEqual(st, 400)
        st, doc, _ = self.pedir("PUT", "/v1/config", {"app": {"modo": "privado"},
                                                      "harness": {"schema_version": 2, "max_calls": -1}})
        self.assertEqual(st, 400)
        self.assertFalse((pasta / "app.json").exists())  # tudo ou nada: nada gravado
        st, doc, _ = self.pedir("PUT", "/v1/config", {"app": {"orcamento_diario_usd": 2.5}})
        self.assertEqual((st, doc["reiniciar"]), (200, False))
        st, doc, _ = self.pedir("PUT", "/v1/config", {"app": {"modo": "privado"}})
        self.assertEqual((st, doc["reiniciar"]), (200, True))
        self.assertEqual(json.loads((pasta / "app.json").read_text())["modo"], "privado")
        self.assertEqual(oct((pasta / "app.json").stat().st_mode & 0o777), "0o600")
        # "reinício do sidecar": novo processo lê o modo gravado
        cfg = alfred.flags(["--config-dir", str(pasta), "--claude", str(self.claude.path), "--db", self.db,
                            "--harness-config", str(Path(self.tmp.name) / "harness.json"),
                            "--harness-estado", str(Path(self.tmp.name) / "estado")])
        self.assertEqual(cfg.modo, "privado")
        efetiva = self.pedir("GET", "/v1/config")[1]
        self.assertEqual(efetiva["app"]["orcamento_diario_usd"], 2.5)
        self.assertFalse(efetiva["token_configurado"])
        self.assertFalse([k for k in efetiva if "token" in k and k != "token_configurado"])
        st, p, _ = self.pedir("POST", "/v1/config/perfis/trabalho", {"acao": "salvar"})
        self.assertEqual((st, self.pedir("GET", "/v1/config/perfis")[1]["data"]), (200, ["trabalho"]))


class FakeSandbox:
    """Sandbox falso: unittest passa se nenhum teste contém FALHA; execução devolve 'executou'."""

    def __init__(self):
        self.chamadas = []

    def available(self):
        return True

    def run(self, argv, files, *, deadline, cancel):
        from harness.contracts.result import ProcessResult
        self.chamadas.append(list(argv))
        if "unittest" in argv:
            falha = any(b"FALHA" in c for n, c in files.items() if n.startswith("test_"))
            return ProcessResult("", "FAILED (failures=1)" if falha else "OK", 1 if falha else 0, 5)
        return ProcessResult("executou\n", "", 0, 5)


CODIGO = "def soma(a, b):\n    return a + b\n"
TESTE_OK = {"nome": "test_soma.py", "conteudo": "import unittest\nfrom artefato import soma\n"
            "class T(unittest.TestCase):\n    def test_s(self):\n        self.assertEqual(soma(1, 2), 3)\n"}
TESTE_RUIM = {"nome": "test_soma.py", "conteudo": "# FALHA\nimport unittest\n"}


class Backup(BaseHarness):
    def test_backup_consistente_0600(self):
        self.sobe()
        self.claude.queue({"kind": "ok", "text": "{}"})
        self.run_(rid="b1")
        st, b, _ = self.pedir("POST", "/v1/backup", {})
        self.assertEqual(st, 200)
        self.assertEqual(oct(os.stat(b["caminho"]).st_mode & 0o777), "0o600")
        import sqlite3
        n = sqlite3.connect(b["caminho"]).execute("SELECT COUNT(*) FROM chamadas").fetchone()[0]
        self.assertEqual(n, 1)
        self.assertEqual([x["arquivo"] for x in self.pedir("GET", "/v1/backup")[1]["data"]], [b["arquivo"]])


class T8Sandbox(BaseHarness):
    def preparar(self, politica):
        self.sobe()
        h = self.ponte.harness_http()
        self.fake = FakeSandbox()
        h.sandbox_factory = lambda cfg: self.fake
        st, _, _ = self.pedir("PUT", "/v1/config", {"app": {"sandbox": {"politica": politica}}})
        self.assertEqual(st, 200)

    def test_manual_bloqueia_ate_aprovar(self):
        self.preparar("manual")
        self.claude.queue({"kind": "ok", "text": CODIGO})
        st, doc, _ = self.run_(rid="m1", preset="gerar-provar", testes=[TESTE_OK])
        self.assertEqual((st, doc["prova"]["estado"]), (200, "aguardando_aprovacao"))
        self.assertEqual(self.fake.chamadas, [])  # nada executou sem aprovação
        st, ap, _ = self.pedir("POST", doc["prova"]["aprovar_em"], {})
        self.assertEqual((st, ap["prova"]["estado"], ap["prova"]["execucao"]["estado"]), (200, "verde", "executada"))
        self.assertEqual(self.pedir("GET", "/v1/harness/run/m1")[1]["prova"]["estado"], "verde")

    def test_automatica_executa_isolada(self):
        self.preparar("automatica")
        self.claude.queue({"kind": "ok", "text": CODIGO})
        st, doc, _ = self.run_(rid="a1", preset="gerar-provar", testes=[TESTE_RUIM])
        self.assertEqual(doc["prova"]["estado"], "vermelho")
        self.assertEqual(doc["prova"]["execucao"]["estado"], "executada")  # automática não barra
        self.assertEqual(len(self.fake.chamadas), 2)

    def test_testes_verdes_barra_com_teste_vermelho(self):
        self.preparar("testes_verdes")
        self.claude.queue({"kind": "ok", "text": CODIGO}, {"kind": "ok", "text": CODIGO})
        doc = self.run_(rid="v1", preset="gerar-provar", testes=[TESTE_RUIM])[1]
        self.assertEqual((doc["prova"]["estado"], doc["prova"]["execucao"]["estado"]), ("vermelho", "barrada"))
        self.assertEqual(len(self.fake.chamadas), 1)
        doc = self.run_(rid="v2", preset="gerar-provar", testes=[TESTE_OK])[1]
        self.assertEqual((doc["prova"]["estado"], doc["prova"]["execucao"]["estado"]), ("verde", "executada"))

    def test_rede_desligada_no_docker_real(self):
        import shutil
        import subprocess
        imagem = os.environ.get("HARNESS_E2E_SANDBOX_IMAGE", "alpine:3.21")
        if not shutil.which("docker") or subprocess.run(["docker", "image", "inspect", imagem],
                                                         capture_output=True).returncode != 0:
            self.skipTest(f"docker ou a imagem {imagem} ausente (não instalado automaticamente)")
        from harness.contracts.protocols import CancelToken
        from harness.execution.isolation import ContainerSandbox, ExecutionLimits
        sb = ContainerSandbox(imagem, engine="docker", limits=ExecutionLimits(timeout_s=20))
        r = sb.run(["sh", "-c", "ls /sys/class/net; (wget -T 3 -q -O- http://1.1.1.1 >/dev/null 2>&1 && echo REDE)"
                    " || echo SEMREDE"], {}, deadline=time.monotonic() + 30, cancel=CancelToken())
        self.assertEqual(r.stdout.split(), ["lo", "SEMREDE"])


def _repo_fixture(raiz):
    import subprocess
    repo = Path(raiz) / "repo esteira"
    (repo / "plano/pacote").mkdir(parents=True)
    teste = lambda i: ["python3", "-m", "unittest", "discover", "-s", "tests", "-p", f"test_{i}.py"]
    man = {"schema_version": 1, "implementation_root": "app", "tasks": [
        {"id": "APP-01", "title": "Soma", "dependencies": [], "task_file": "APP-01.md", "test_file": "tests/test_app_01.py",
         "ownership": ["calc.py", "tests/test_app_01.py"], "test_command": teste("app_01")}],
        "verification": {"full_suite": ["python3", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"]}}
    (repo / "plano/pacote/manifest.yaml").write_text(json.dumps(man))
    (repo / "plano/pacote/APP-01.md").write_text("# APP-01\nsoma\n")
    (repo / "plano/TAREFAS.md").write_text("- [ ] [APP-01] Soma\n")
    (repo / "backlog.json").write_text(json.dumps({"pacote": "plano/pacote", "tasks": "plano/TAREFAS.md"}))
    git = ["git", "-c", "user.name=F", "-c", "user.email=f@example.invalid", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(git + ["add", "."], cwd=repo, check=True)
    subprocess.run(git + ["commit", "-qm", "base"], cwd=repo, check=True)
    return repo, git


class T9Esteira(BaseHarness):
    def test_status_iniciar_pausar_retomar_concluir(self):
        import subprocess
        self.sobe()
        repo, git = _repo_fixture(self.tmp.name)
        from urllib.parse import quote
        self.assertEqual(self.pedir("GET", "/v1/backlog/status?repo=" + quote(str(repo)))[0], 403)  # fora da lista
        self.assertEqual(self.pedir("PUT", "/v1/config", {"app": {"esteiras": [str(repo)]}})[0], 200)
        st, doc, _ = self.pedir("POST", "/v1/backlog/iniciar", {"repo": str(repo)})
        self.assertEqual(st, 200, doc)
        st, doc, _ = self.pedir("GET", "/v1/backlog/status")
        self.assertEqual((st, doc["status"]["active"], doc["status"]["total"]), (200, "APP-01", 1))
        st, doc, _ = self.pedir("POST", "/v1/backlog/pausar", {"id": "APP-01", "motivo": "aguardar revisão"})
        self.assertEqual(st, 200, doc)
        self.assertEqual(self.pedir("POST", "/v1/backlog/retomar", {})[0], 200)
        st, doc, _ = self.pedir("POST", "/v1/backlog/concluir", {"id": "APP-01"})
        self.assertEqual(st, 400)  # sem revisão humana
        st, doc, _ = self.pedir("POST", "/v1/backlog/concluir", {"id": "APP-01", "confirmacao": "REVISADO"})
        self.assertEqual(st, 409)  # checagens vermelhas: nada commitado
        clone = Path(json.loads((repo / ".alfred/active-run.json").read_text())["clone"])
        (clone / "app/tests").mkdir(parents=True)
        (clone / "app/calc.py").write_text("def soma(a, b):\n    return a + b\n")
        (clone / "app/tests/test_app_01.py").write_text(
            "import sys, unittest\nsys.path.insert(0, '.')\nfrom calc import soma\n"
            "class T(unittest.TestCase):\n    def test_s(self):\n        self.assertEqual(soma(2, 2), 4)\n")
        subprocess.run(git + ["add", "app"], cwd=clone, check=True)
        subprocess.run(git + ["commit", "-qm", "APP-01"], cwd=clone, check=True)
        st, doc, _ = self.pedir("POST", "/v1/backlog/concluir", {"id": "APP-01", "confirmacao": "REVISADO"})
        self.assertEqual(st, 200, doc)
        self.assertIn("- [x] [APP-01]", (clone / "plano/TAREFAS.md").read_text())


if __name__ == "__main__":
    unittest.main(verbosity=2)
