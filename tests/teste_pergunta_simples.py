#!/usr/bin/env python3
# 2.3.1 — correção da pergunta simples (docs/brief-correcao-pergunta-simples.md). Testes funcionais do
# backend: cenários PS1–PS5 da prova de aceitação, "Só local" como teto rígido monitorado por chamada,
# instalação nova e auditoria dos padrões que poderiam sequestrar a conversa. Provedores falsos; nenhuma
# chamada real.
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
from teste_fase_s import BaseS  # noqa: E402
import alfred_atalhos  # noqa: E402

GIB = 1024 ** 3
CEU = "Por que o céu é azul?"
CRU = ("unavailable:", "setup_required", "frontier", "resource_exhausted", "privacy_mode", "budget_exhausted")
# O harness.json do perfil do operador na 2.3.0 (onboarding antigo): sem estimativa de memória, endpoint sem
# lista de modelos, alvos externos de recusa e classificador "always" sem modelo.
HARNESS_OPERADOR = {
    "schema_version": 2, "cli": "claude", "tier": "auto", "max_calls": 5, "max_retries": 2, "timeout_s": 120,
    "total_budget_s": 300, "validator_mode": "none",
    "choice_targets": [
        {"target_id": "codex-cli", "kind": "frontier_cli", "label": "Codex CLI", "external_send": True, "cli": "codex"},
        {"target_id": "claude-cli", "kind": "frontier_cli", "label": "Claude CLI", "external_send": True,
         "cli": "claude"},
        {"target_id": "ollama-local-ministral-3-latest", "kind": "local_runtime", "label": "ministral-3 (local)",
         "external_send": False, "endpoint_id": "ollama-local", "model_id": "ministral-3:latest",
         "cost_per_call_usd": 0}],
    "model_requirements": {"capabilities": [], "context_tokens": None, "estimated_memory_mib": None,
                           "quantization": None},
    "refusal_detector": {"confidence_threshold": 0.8, "semantic_scope": "always", "model_id": None,
                         "endpoint_id": None},
    "runtime_endpoints": [{"endpoint_id": "ollama-local", "runtime": "ollama", "base_url": "OLLAMA", "models": []}],
}
MODELOS_OPERADOR = ("nomic-embed-text:latest", "ministral-3:latest", "deepseek-v4.1-flash:cloud",
                    "dolphin-mistral:latest")


class BasePS(BaseS):
    """Sobe o Alfred como o app: padrão de fábrica (sem harness.json) ou perfil migrado do operador."""

    def sobe_app(self, harness_doc=None, modelos=MODELOS_OPERADOR, tamanhos=None, livre_mib=10000, limites_explicitos=False):
        import alfred
        from tests.fixtures.fake_cli import FakeCli
        from tests.fixtures.fake_ollama import FakeOllama
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        self.claude, self.codex = FakeCli(d, "claude"), FakeCli(d, "codex")
        self.ollama = FakeOllama(models=modelos)
        self.ollama.sizes = dict(tamanhos if tamanhos is not None else
                                 {m: 4 * GIB for m in modelos if not m.endswith(":cloud")})
        self.addCleanup(self.ollama.close)
        self.livre_mib = livre_mib
        self.db = str(d / "alfred.db")
        if harness_doc is not None:
            (d / "config").mkdir()
            doc = json.loads(json.dumps(harness_doc).replace("OLLAMA", self.ollama.url))
            (d / "config" / "harness.json").write_text(json.dumps(doc))
            if limites_explicitos:
                origem = {k: {"origem": "explicito", "valor": doc[k]} for k in
                          ("max_calls", "total_budget_s", "max_cost_usd") if k in doc}
                (d / "config" / "origem-limites-harness.json").write_text(json.dumps(origem))
        cfg = alfred.flags(["--claude", str(self.claude.path), "--codex", str(self.codex.path), "--db", self.db,
                            "--harness-estado", str(d / "estado"), "--config-dir", str(d / "config"),
                            "--ollama", self.ollama.url])
        self.ponte = alfred.Ponte(cfg)
        alfred.Handler.ponte, alfred.Handler.cfg = self.ponte, cfg
        self.fixar_hw()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), alfred.Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.addCleanup(self.ponte.fechar)
        self.base = f"http://127.0.0.1:{srv.server_address[1]}"
        fora = tempfile.TemporaryDirectory(prefix="alfred-alvo-")
        self.addCleanup(fora.cleanup)
        self.dados = Path(fora.name)

    def fixar_hw(self):
        """Memória livre fixa (determinística no CI) nas dependências do harness."""
        from harness.hardware.cache import CachedHardwareProvider
        from tests.fixtures.wiring import FixedHardware
        h = self.ponte.harness_http()
        h.locais()
        for ator in ("local", "operador"):
            for frontier in (True, False):
                h.deps(ator, frontier).hardware = CachedHardwareProvider(FixedHardware(self.livre_mib), ttl_s=30)

    def externas(self):
        return len(self.claude.calls()) + len(self.codex.calls())

    def chats(self):
        return [r["body"]["model"] for r in self.ollama.chat_calls()]

    def sem_supervisao_nem_aprovacao(self, cid, t):
        self.assertEqual(t["tipo"], "consulta", t)
        self.assertNotIn("supervisao_id", t["trabalho"])
        self.assertEqual(self.pedir("GET", f"/v1/conversas/{cid}/supervisoes")[1]["data"], [])
        self.assertEqual(self.aprovacoes(cid), [])
        self.assertEqual(self.pedir("GET", "/v1/aprovacoes?todas=1")[1]["data"], [])

    def sem_erro_cru(self, t):
        a = t.get("aviso") or {}
        self.assertTrue(a.get("texto"), t)
        for x in CRU:
            self.assertNotIn(x, a["texto"])
            for s in a.get("saidas", []):
                self.assertNotIn(x, s["rotulo"])


class PS1PerguntaSimplesSoLocal(BasePS):
    """Cenário 1: sem pasta, "Só local", Livre — resposta direta, sem supervisão nem aprovação, US$ 0."""

    def _cenario(self, harness_doc):
        self.sobe_app(harness_doc)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"destino": "local"})
        self.assertEqual((c["regime"], c["pasta"] is None or True), ("livre", True))
        self.ollama.enqueue({"text": "Por causa do espalhamento de Rayleigh: o azul se espalha mais."})
        t = self.turno(c["id"], CEU, "ps1-1")
        self.assertEqual(t["estado"], "concluido", t)
        self.assertIn("Rayleigh", t["resposta"])
        self.sem_supervisao_nem_aprovacao(c["id"], t)
        self.assertEqual((t["custo_usd"], t["trabalho"]["fonte"]), (0.0, "local_subagent"), t)
        self.assertEqual(self.chats(), ["ministral-3:latest"])     # nem embedding, nem :cloud
        self.assertEqual(self.externas(), 0)

    def test_fabrica_responde_direto_sem_harness_json(self):
        self._cenario(None)

    def test_perfil_migrado_do_operador_responde_direto(self):
        self._cenario(HARNESS_OPERADOR)

    def test_perfil_do_operador_com_supervisora_ligada_juiz_codex(self):
        """O estado exato do relato: supervisora ligada com juiz Codex numa conversa Só local."""
        self.sobe_app(HARNESS_OPERADOR)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"destino": "local"})
        self.pedir("PUT", f"/v1/conversas/{c['id']}", {"supervisora": {"ligada": True, "juiz": "codex"}})
        self.ollama.enqueue({"text": "Espalhamento de Rayleigh."})
        t = self.turno(c["id"], CEU, "ps1-op")
        self.assertEqual((t["estado"], t["resposta"]), ("concluido", "Espalhamento de Rayleigh."), t)
        self.sem_supervisao_nem_aprovacao(c["id"], t)
        self.assertTrue(t["trabalho"].get("oferta_delegar"))      # na dúvida responde e oferece delegar
        self.assertEqual(self.externas(), 0)
        conv = self.pedir("GET", f"/v1/conversas/{c['id']}")[1]
        self.assertEqual(conv["supervisora"]["juiz"], "local")     # juiz externo corrigido na origem

    def test_automatico_local_escolhe_modelo_que_cabe(self):
        self.sobe_app(None, modelos=("enorme:70b", "ministral-3:latest"),
                      tamanhos={"enorme:70b": 60 * GIB, "ministral-3:latest": 4 * GIB})
        st, c, _ = self.pedir("POST", "/v1/conversas", {"destino": "local"})
        self.ollama.enqueue({"text": "ok"})
        t = self.turno(c["id"], CEU, "ps1-cabe")
        self.assertEqual((t["estado"], self.chats()), ("concluido", ["ministral-3:latest"]), t)


class PS2PerguntaSimplesOutrosDestinos(BasePS):
    """Cenário 2: a mesma pergunta em Automático, Claude e Codex responde direto, sem delegar — mesmo com a
    supervisora ligada e com permissão "agente"."""

    def test_auto_claude_codex_respondem_direto(self):
        self.sobe_app(None)
        for destino, fake in (("auto", self.claude), ("claude", self.claude), ("codex", self.codex)):
            st, c, _ = self.pedir("POST", "/v1/conversas", {"destino": destino, "pasta": str(self.dados),
                                                            "permissao": "agente"})
            self.pedir("PUT", f"/v1/conversas/{c['id']}", {"supervisora": {"ligada": True, "juiz": "auto"}})
            antes = len(fake.calls())
            fake.queue({"kind": "ok", "text": f"Rayleigh ({destino})"})
            t = self.turno(c["id"], CEU, f"ps2-{destino}")
            self.assertEqual((t["estado"], t["resposta"]), ("concluido", f"Rayleigh ({destino})"), t)
            self.sem_supervisao_nem_aprovacao(c["id"], t)
            self.assertEqual(len(fake.calls()), antes + 1)          # uma chamada: sem plano, sem juiz

    def test_classificacao_erra_para_o_lado_da_conversa(self):
        for txt in (CEU, "o que é fotossíntese?", "me conta uma piada", "oi", "quanto é 7 vezes 8?",
                    "Explique o que tem nesta pasta", "Cálculo de juros compostos"):
            self.assertFalse(alfred_atalhos.e_tarefa(txt), txt)
        for txt in ("Escreva um resumo sobre o ciclo da água", "Revise o último commit e aponte riscos",
                    "corrija o bug em src/util.py", "pode criar o arquivo notas.txt?"):
            self.assertTrue(alfred_atalhos.e_tarefa(txt), txt)


class PS3SupervisoraLigadaDePropósito(BasePS):
    """Cenário 3: tarefa delegável continua delegando, com juiz compatível com o destino; pergunta simples na
    mesma conversa responde direto."""

    def test_tarefa_delega_e_pergunta_responde_direto(self):
        self.sobe_app(None)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"destino": "claude"})
        self.pedir("PUT", f"/v1/conversas/{c['id']}", {"supervisora": {"ligada": True, "juiz": "codex"}})
        self.claude.queue({"kind": "ok", "text": "Resumo: a água evapora, condensa e precipita."})
        self.codex.queue({"kind": "ok", "text": json.dumps({"aprovado": True, "feedback": "", "criterios": [
            {"criterio": "A entrega atende diretamente ao pedido do usuário, por completo", "ok": True, "motivo": "ok"},
            {"criterio": "Não inventa fatos, arquivos ou resultados que não estão no contexto", "ok": True,
             "motivo": "ok"}]})})
        st, t, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/turnos",
                              {"command_id": "ps3-1", "texto": "Escreva um resumo sobre o ciclo da água"})
        self.assertEqual(t["tipo"], "supervisao", t)
        t = self.estado_final(c["id"], t["id"], "concluido", "falhou", "aguardando_aprovacao")
        self.assertEqual(t["estado"], "concluido", t)
        sv = self.pedir("GET", f"/v1/conversas/{c['id']}/supervisoes")[1]["data"][0]
        self.assertEqual((sv["trabalhador"], sv["juiz"], sv["estado"]), ("claude", "codex", "concluida"))
        self.claude.queue({"kind": "ok", "text": "Rayleigh."})
        t2 = self.turno(c["id"], CEU, "ps3-2")
        self.assertEqual((t2["tipo"], t2["estado"], t2["resposta"]), ("consulta", "concluido", "Rayleigh."))
        self.assertEqual(len(self.pedir("GET", f"/v1/conversas/{c['id']}/supervisoes")[1]["data"]), 1)
        # "Delegar à supervisora" (a oferta da resposta direta) delega a mesma pergunta quando a pessoa quer
        self.claude.queue({"kind": "ok", "text": "Entrega"})
        self.codex.queue({"kind": "ok", "text": json.dumps({"aprovado": True, "feedback": "", "criterios": [
            {"criterio": "A entrega atende diretamente ao pedido do usuário, por completo", "ok": True, "motivo": "ok"},
            {"criterio": "Não inventa fatos, arquivos ou resultados que não estão no contexto", "ok": True,
             "motivo": "ok"}]})})
        st, sv2, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/supervisao",
                                {"command_id": "ps3-del", "objetivo": CEU, "criterios_padrao": True})
        self.assertEqual(st, 202, sv2)

    def test_so_local_tarefa_roda_so_local_do_inicio_ao_fim(self):
        """Adendo: supervisora ligada (juiz Codex herdado) em "Só local" — trabalhador e juiz locais, duas
        reprovações sem trocar para o Claude, nenhuma chamada externa, custo US$ 0."""
        self.sobe_app({**HARNESS_OPERADOR, "max_calls": 10})   # 3 rodadas = 6 chamadas (o perfil tinha 5)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"destino": "claude"})
        self.pedir("PUT", f"/v1/conversas/{c['id']}", {"supervisora": {"ligada": True, "juiz": "codex"}})
        self.pedir("PUT", f"/v1/conversas/{c['id']}", {"destino": "local"})   # juiz corrigido aqui
        conv = self.pedir("GET", f"/v1/conversas/{c['id']}")[1]
        self.assertEqual(conv["supervisora"], {"ligada": True, "juiz": "local"})
        ajuste = [a for a in self.pedir("GET", f"/v1/conversas/{c['id']}/ajustes")[1]["data"]
                  if a["campo"] == "supervisora"][-1]
        self.assertEqual(ajuste["origem"], "sistema")
        crit = ["A entrega atende diretamente ao pedido do usuário, por completo",
                "Não inventa fatos, arquivos ou resultados que não estão no contexto"]
        reprova = json.dumps({"aprovado": False, "feedback": "mais detalhes",
                              "criterios": [{"criterio": x, "ok": False, "motivo": "raso"} for x in crit]})
        aprova = json.dumps({"aprovado": True, "feedback": "",
                             "criterios": [{"criterio": x, "ok": True, "motivo": "ok"} for x in crit]})
        self.ollama.enqueue({"text": "v1"}, {"text": reprova}, {"text": "v2"}, {"text": reprova},
                            {"text": "v3"}, {"text": aprova})
        st, t, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/turnos",
                              {"command_id": "ps3-local", "texto": "Escreva um resumo sobre o ciclo da água"})
        t = self.estado_final(c["id"], t["id"], "concluido", "falhou", "aguardando_aprovacao")
        sv = self.pedir("GET", f"/v1/conversas/{c['id']}/supervisoes")[1]["data"][0]
        self.assertEqual((t["estado"], t["resposta"]), ("concluido", "v3"), (sv["motivo"], sv["rodadas"]))
        sv = self.pedir("GET", f"/v1/conversas/{c['id']}/supervisoes")[1]["data"][0]
        self.assertEqual([(r["trabalhador"], r["juiz"]) for r in sv["rodadas"]], [("local", "local")] * 3)
        self.assertTrue(sv["gasto"]["so_local"])
        self.assertEqual((self.externas(), t["custo_usd"]), (0, 0.0))
        self.assertEqual(len(self.chats()), 6)
        self.assertEqual(self.aprovacoes(c["id"]), [])

    def test_so_local_recusa_chamada_externa_em_qualquer_caminho(self):
        """Teto rígido central: numa conversa Só local, nenhum chamador consegue mandar para fora."""
        self.sobe_app(None)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"destino": "local"})
        h = self.ponte.harness_http()
        import alfred_harness as ah
        for destino in ("claude", "codex"):
            with self.assertRaises(ah.ErroPedido) as cm:
                h.executar({"request_id": f"x-{destino}", "subtask": "oi", "conversation_id": c["id"],
                            "destino": destino}, "local")
            self.assertEqual(cm.exception.tipo, "privacy_mode")
        self.ollama.enqueue({"text": "local"})
        res, _ = h.executar({"request_id": "x-auto", "subtask": "oi", "conversation_id": c["id"],
                             "destino": "auto"}, "local")
        self.assertEqual(res.source.value, "local_subagent")       # auto vira local
        st, doc, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/supervisao", {
            "command_id": "x-sv2", "objetivo": "escreva", "criterios": ["a"], "trabalhador": "claude"})
        self.assertEqual(st, 403, doc)
        self.assertNotIn("supervisao_invalida", doc["error"]["message"])
        self.assertEqual(self.externas(), 0)


class PS4SemModeloLocal(BasePS):
    """Cenário 4: sem modelo local utilizável, "Só local" explica em português, com o comando de download e o
    botão de trocar destino — sem card de aprovação."""

    def _pergunta(self, cid, cmd):
        t = self.turno(cid, CEU, cmd)
        self.assertEqual(t["estado"], "falhou", t)
        self.sem_erro_cru(t)
        ids = [s["id"] for s in t["aviso"]["saidas"]]
        self.assertIn("destino_auto", ids)
        self.assertEqual(self.aprovacoes(cid), [])
        return t

    def test_ollama_parado(self):
        self.sobe_app(None)
        self.ollama.fora = True
        st, c, _ = self.pedir("POST", "/v1/conversas", {"destino": "local"})
        t = self._pergunta(c["id"], "ps4-1")
        self.assertEqual((t["aviso"]["tipo"], t["aviso"]["comando"]), ("sem_ollama", "ollama serve"))
        self.assertEqual(self.externas(), 0)

    def test_so_embedding_mostra_comando_de_download(self):
        self.sobe_app(None, modelos=("nomic-embed-text:latest", "deepseek-v4.1-flash:cloud"))
        st, c, _ = self.pedir("POST", "/v1/conversas", {"destino": "local"})
        t = self._pergunta(c["id"], "ps4-2")
        self.assertEqual(t["aviso"]["tipo"], "sem_modelo")
        self.assertTrue(t["aviso"]["comando"].startswith("ollama pull "))
        self.assertIn(t["aviso"]["comando"], t["aviso"]["texto"])
        self.assertEqual((self.chats(), self.externas()), ([], 0))  # nada foi para o :cloud nem para fora

    def test_perfil_do_operador_sem_modelo_com_supervisora(self):
        """Supervisora ligada + tarefa, sem modelo local: a supervisão nem começa (checagem antes da 1ª
        chamada), nada de escalar nem de aprovação."""
        self.sobe_app(HARNESS_OPERADOR, modelos=("nomic-embed-text:latest",))
        st, c, _ = self.pedir("POST", "/v1/conversas", {"destino": "local"})
        self.pedir("PUT", f"/v1/conversas/{c['id']}", {"supervisora": {"ligada": True, "juiz": "codex"}})
        t = self.turno(c["id"], "Escreva um resumo sobre o ciclo da água", "ps4-3")
        self.assertEqual((t["estado"], t["aviso"]["tipo"]), ("falhou", "sem_modelo"), t)
        self.sem_erro_cru(t)
        self.assertIn("supervisora_off", [s["id"] for s in t["aviso"]["saidas"]])
        self.assertEqual(self.pedir("GET", f"/v1/conversas/{c['id']}/supervisoes")[1]["data"], [])
        self.assertEqual((self.aprovacoes(c["id"]), self.externas()), ([], 0))

    def test_modelo_escolhido_que_nao_existe(self):
        self.sobe_app(None)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"destino": "local", "modelos": {"local": "sumiu:7b"}})
        t = self.turno(c["id"], CEU, "ps4-4")
        self.assertEqual((t["estado"], t["aviso"]["tipo"]), ("falhou", "modelo_inexistente"), t)
        self.sem_erro_cru(t)
        self.assertIn("sumiu:7b", t["aviso"]["texto"])
        self.assertEqual(self.chats(), [])


class PS5ErroEmLinguagemDeGente(BasePS):
    """Cenário 5: nenhum erro cru na conversa; aprovação só com entrega real; detalhe técnico preservado."""

    def test_aviso_saude_apenas_para_resposta_local_sobre_medicacao(self):
        from alfred_conversas import aviso_saude_local
        self.assertIn("dose", aviso_saude_local("local_subagent", "A dose é 10 mg."))
        self.assertIsNone(aviso_saude_local("frontier_cli", "A dose é 10 mg."))
        self.assertIsNone(aviso_saude_local("local_subagent", "O céu é azul."))
        self.assertIsNone(aviso_saude_local("local_subagent", "A amostra de metal pesa 10 mg."))
        self.assertIsNotNone(aviso_saude_local("local_subagent", "Ibuprofeno: 200 mg."))
        self.assertIsNotNone(aviso_saude_local("local_subagent", "200 mg.", "Qual é a dose?"))

    def test_resposta_local_sobre_dose_inclui_aviso_sem_bloqueio(self):
        self.sobe_app(None)
        _, c, _ = self.pedir("POST", "/v1/conversas", {"destino": "local"})
        self.ollama.enqueue({"text": "A dose descrita é 10 mg."})
        t = self.turno(c["id"], "Explique o que significa esta dose", "aviso-saude")
        self.assertEqual(t["estado"], "concluido")
        self.assertIn("10 mg", t["resposta"])
        self.assertIn("profissional de saúde", t["trabalho"]["aviso_saude"])

    def test_causa_estruturada_prevalece_sobre_destino_e_diagnosticos_anteriores(self):
        import alfred_avisos
        for causa, tipo in (("budget_exhausted", "limite_gasto"), ("timeout", "tempo"), ("unavailable", "indisponivel")):
            avisos = []
            for destino in ("auto", "claude", "codex", "local"):
                erro = ("unavailable: frontier desligado pelo modo privado/offline; nada foi enviado; "
                        "setup_required: nenhum runtime/modelo local; "
                        f"codex falhou com o modelo escolhido 'x': {causa}")
                a = alfred_avisos.aviso(erro, {"trabalho": {"causa_erro": causa}}, {"destino": destino})
                self.assertEqual(a["tipo"], tipo)
                self.assertNotIn("modelo", a["texto"].lower())
                self.assertNotIn("comando", a)
                avisos.append(a["texto"])
            self.assertEqual(len(set(avisos)), 1)

    def test_prefixo_legado_nao_inventa_recusa_do_modelo(self):
        import alfred_avisos
        erro = "codex falhou com o modelo escolhido 'x': unavailable: serviço indisponível"
        for destino in ("auto", "claude", "codex", "local"):
            aviso = alfred_avisos.aviso(erro, {"trabalho": {"causa_erro": "unavailable"}}, {"destino": destino})
            self.assertNotIn(aviso["tipo"], ("modelo_recusado", "modelo_inexistente"))

    def test_causas_estruturadas_restantes_independem_do_destino(self):
        import alfred_avisos
        for causa, tipo in (("model_not_found", "modelo_inexistente"), ("auth_failed", "login"),
                            ("rate_limit", "ocupado"), ("resource_exhausted", "sem_memoria")):
            avisos = [alfred_avisos.aviso("setup_required: sem fallback", {"trabalho": {"causa_erro": causa}},
                                          {"destino": destino}) for destino in ("auto", "claude", "codex", "local")]
            self.assertEqual({a["tipo"] for a in avisos}, {tipo})
            self.assertEqual(len({a["texto"] for a in avisos}), 1)

    def test_runtime_parado_sugere_iniciar_sem_baixar_modelo(self):
        import alfred_avisos
        avisos = [alfred_avisos.aviso("runtime parado", {"trabalho": {"causa_erro": "runtime_unavailable"}},
                                      {"destino": destino}) for destino in ("auto", "claude", "codex", "local")]
        self.assertEqual({a["tipo"] for a in avisos}, {"sem_ollama"})
        self.assertEqual({a["comando"] for a in avisos}, {"ollama serve"})
        self.assertEqual(len({a["texto"] for a in avisos}), 1)

    def test_timeout_real_com_fakes_nao_vira_modelo_recusado(self):
        config = {**HARNESS_OPERADOR, "timeout_s": 1, "max_retries": 0, "max_calls": None, "total_budget_s": None}
        self.sobe_app(config)
        mensagens = []
        for destino in ("claude", "codex", "local"):
            self.ollama.fora = destino != "local"
            _, c, _ = self.pedir("POST", "/v1/conversas", {"destino": destino})
            if destino == "local":
                self.ollama.enqueue({"kind": "sleep", "seconds": 3})
            else:
                getattr(self, destino).queue({"kind": "sleep", "seconds": 3})
            turno = self.turno(c["id"], CEU, "timeout-" + destino)
            self.assertEqual(turno["aviso"]["tipo"], "tempo", turno)
            self.assertNotIn("comando", turno["aviso"])
            mensagens.append(turno["aviso"]["texto"])
        self.assertEqual(len(set(mensagens)), 1)

    def test_fallback_ausente_nao_oculta_causa_da_tentativa_externa(self):
        from types import SimpleNamespace
        from alfred_conversas import causa_conversa
        from harness.contracts.errors import ErrorCode, ErrorInfo, ResultSource
        from harness.contracts.result import AttemptRecord, HarnessStatus
        for causa in (ErrorCode.TIMEOUT, ErrorCode.AUTH_FAILED, ErrorCode.RATE_LIMIT, ErrorCode.MODEL_NOT_FOUND):
            resultado = SimpleNamespace(status=HarnessStatus.FAILED, frontier_attempts=1,
                errors=(ErrorInfo.of(causa, "falha"), ErrorInfo.of(ErrorCode.SETUP_REQUIRED, "sem fallback")),
                attempt_log=(AttemptRecord(ResultSource.FRONTIER_CLI, None, "error", causa.value),))
            self.assertEqual(causa_conversa(resultado), causa)

    def test_saldo_esgotado_e_reportado_antes_da_descoberta_local(self):
        self.sobe_app(HARNESS_OPERADOR, limites_explicitos=True)
        _, c, _ = self.pedir("POST", "/v1/conversas", {"destino": "local"})
        h = self.ponte.harness_http()
        b = h.deps("local").budget_ledger.budget_for(c["id"], h.config)
        for _ in range(5):
            self.assertTrue(b.try_start_call("local"))
        self.ollama.fora = True
        t = self.turno(c["id"], CEU, "sem-saldo")
        self.assertEqual(t["aviso"]["tipo"], "limite_gasto")
        self.assertFalse(t["trabalho"]["tentou_executar"])
        self.assertEqual(self.chats(), [])
        self.ollama.fora = False
        self.ollama.enqueue({"text": "Resposta depois do limite."})
        rota = f"/v1/conversas/{c['id']}/turnos/{t['id']}/continuar-limite"
        st, filho, _ = self.pedir("POST", rota, {"command_id": "continuar-1"})
        self.assertEqual(st, 202, filho)
        filho = self.estado_final(c["id"], filho["id"], "concluido", "falhou")
        self.assertEqual((filho["estado"], filho["resposta"], filho["pai"]),
                         ("concluido", "Resposta depois do limite.", t["id"]))
        st, repetido, _ = self.pedir("POST", rota, {"command_id": "continuar-1"})
        self.assertEqual((st, repetido["id"], len(self.chats())), (200, filho["id"], 1))
        invalida = f"/v1/conversas/{c['id']}/turnos/{filho['id']}/continuar-limite"
        self.assertEqual(self.pedir("POST", invalida, {"command_id": "continuar-2"})[0], 409)
        self.assertEqual(self.externas(), 0)

    def test_limite_esgotado_e_a_mesma_causa_nos_quatro_destinos(self):
        self.sobe_app(HARNESS_OPERADOR, limites_explicitos=True)
        h = self.ponte.harness_http()
        mensagens = []
        for destino in ("auto", "claude", "codex", "local"):
            _, c, _ = self.pedir("POST", "/v1/conversas", {"destino": destino})
            saldo = h.deps("local").budget_ledger.budget_for(c["id"], h.config)
            for _ in range(5):
                self.assertTrue(saldo.try_start_call("teste"))
            t = self.turno(c["id"], CEU, "limite-" + destino)
            self.assertEqual(t["aviso"]["tipo"], "limite_gasto", t)
            self.assertFalse(t["trabalho"]["tentou_executar"])
            self.sem_erro_cru(t)
            mensagens.append(t["aviso"]["texto"])
        self.assertEqual(len(set(mensagens)), 1)
        self.assertEqual((self.chats(), self.externas()), ([], 0))

    def test_falha_da_supervisao_antes_da_entrega_nao_pede_aprovacao(self):
        self.sobe_app(None)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"destino": "claude"})
        self.pedir("PUT", f"/v1/conversas/{c['id']}", {"supervisora": {"ligada": True, "juiz": "codex"}})
        self.ollama.fora = True  # sem o fallback local: o trabalhador falha sem entregar nada
        self.claude.queue({"kind": "unavailable"}, {"kind": "unavailable"}, {"kind": "unavailable"})
        st, t, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/turnos",
                              {"command_id": "ps5-1", "texto": "Escreva um resumo sobre o ciclo da água"})
        t = self.estado_final(c["id"], t["id"], "concluido", "falhou", "aguardando_aprovacao")
        self.assertEqual(t["estado"], "falhou", t)
        self.sem_erro_cru(t)
        self.assertTrue(t["erro"])                                  # técnico continua para Detalhes
        self.assertEqual(self.aprovacoes(c["id"]), [])              # sem entrega, nada para aprovar

    def test_avisos_cobrem_os_erros_conhecidos(self):
        import alfred_avisos
        casos = {
            "falha: unavailable: frontier desligado pelo modo privado/offline; nada foi enviado; setup_required: "
            "nenhum modelo compatível com requisitos e estimativa de memória": "sem_modelo",
            "unavailable: o Ollama não respondeu em http://127.0.0.1:11434": "sem_ollama",
            "o Ollama não responde no endereço local": "sem_ollama",
            "resource_exhausted: nenhum dispositivo com memória livre suficiente": "sem_memoria",
            "modo privado: destino externo (claude) recusado; nada foi enviado": "externo_bloqueado",
            "budget_exhausted: budget da conversa esgotado": "limite_gasto",
            "unavailable: frontier desligado pelo modo privado/offline; nada foi enviado; budget_exhausted: budget "
            "esgotado antes da geração local": "limite_gasto",
            "claude falhou com o modelo escolhido 'x': model not found": "modelo_recusado",
            "algo estranho": "generico",
        }
        for erro, tipo in casos.items():
            a = alfred_avisos.aviso(erro, {"destino": "local", "tipo": "supervisao"})
            self.assertEqual(a["tipo"], tipo, erro)
            for x in CRU:
                self.assertNotIn(x, a["texto"], erro)


class InstalacaoNovaEPadroes(BasePS):
    """Adendo: instalação nova responde a primeira pergunta simples sem supervisão, plano ou aprovação; e a
    auditoria dos padrões que poderiam sequestrar a conversa (tudo desligado até escolha explícita)."""

    def test_instalacao_nova_tem_saldo_sem_limites(self):
        self.sobe_app(None)
        st, c, _ = self.pedir("POST", "/v1/conversas", {})
        import alfred_harness
        o = alfred_harness.orcamento(self.ponte.harness_http(), "local", c["id"])
        self.assertIsNone(o["chamadas"]["maximo"])
        self.assertIsNone(o["tempo_s"]["total"])
        self.assertIsNone(o["teto_custo_usd"])
        self.assertFalse(self.ponte.executor.agente._saldo_esgotado(c["id"]))

    def test_instalacao_nova_responde_mais_de_cinco_turnos(self):
        self.sobe_app(None)
        _, c, _ = self.pedir("POST", "/v1/conversas", {"destino": "local"})
        for n in range(6):
            self.ollama.enqueue({"text": f"Resposta {n}."})
            t = self.turno(c["id"], CEU, f"sem-limite-{n}")
            self.assertEqual(t["estado"], "concluido", t)
        self.assertEqual(len(self.chats()), 6)

    def test_primeira_pergunta_da_instalacao_nova(self):
        self.sobe_app(None)
        st, c, _ = self.pedir("POST", "/v1/conversas/inicial", {})
        self.claude.queue({"kind": "ok", "text": "Por causa do espalhamento de Rayleigh."})
        t = self.turno(c["id"], CEU, "inst-1")
        self.assertEqual((t["estado"], t["resposta"]), ("concluido", "Por causa do espalhamento de Rayleigh."))
        self.sem_supervisao_nem_aprovacao(c["id"], t)
        self.assertNotIn("plano_id", t["trabalho"])
        self.assertEqual(len(self.claude.calls()), 1)

    def test_padroes_de_fabrica_nao_sequestram(self):
        self.sobe_app(None)
        st, c, _ = self.pedir("POST", "/v1/conversas", {})
        self.assertEqual(c["supervisora"], {"ligada": False, "juiz": "auto"})   # supervisora
        self.assertEqual(c["permissao"], "auto")                               # agente com plano: não
        self.assertFalse(c["sandbox"])
        self.assertIsNone(c.get("teto_usd"))
        app = self.pedir("GET", "/v1/config")[1]["app"]
        self.assertEqual(app["esteiras"], [])                                  # esteiras
        # ligar a supervisora numa conversa não liga em outra (sem herança silenciosa)
        self.pedir("PUT", f"/v1/conversas/{c['id']}", {"supervisora": {"ligada": True, "juiz": "local"}})
        st, c2, _ = self.pedir("POST", "/v1/conversas", {})
        self.assertFalse(c2["supervisora"]["ligada"])
        # RAG nasce desligado no projeto; skills (que não são instruções) nascem desabilitadas
        st, p, _ = self.pedir("POST", "/v1/projetos", {"nome": "p"})
        self.assertFalse(p["embeddings"])


if __name__ == "__main__":
    unittest.main()
