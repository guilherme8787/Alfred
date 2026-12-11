#!/usr/bin/env python3
# Fase C (C1) — testes funcionais de projetos, conversas, turnos, contexto, memória e busca.
# TC1 TC2 TC3 TC5 TC6 TC7 TC8 TC9(contexto). Provedores falsos; nenhuma chamada real.
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
import teste_alfred  # noqa: E402,F401  (ambiente isolado)
import alfred  # noqa: E402
import alfred_conversas  # noqa: E402
from teste_harness_http import BaseHarness  # noqa: E402

GIT = ["git", "-c", "user.name=teste", "-c", "user.email=teste@exemplo.invalid", "-c", "commit.gpgsign=false"]


def repo_exemplo(base, nome="app"):
    r = Path(base) / nome
    (r / "src").mkdir(parents=True)
    (r / "src" / "pagamentos.py").write_text(
        "# cálculo de juros compostos\n\ndef juros_compostos(capital, taxa, meses):\n"
        "    return capital * (1 + taxa) ** meses\n")
    (r / "src" / "util.py").write_text("def soma(a, b):\n    return a + b\n")
    (r / ".env").write_text("API_KEY=sk-canaryAAAA1111BBBB2222CCCC\n")
    (r / "segredo.pem").write_text("-----BEGIN PRIVATE KEY-----\nabc\n")
    (r / "build").mkdir()
    (r / "build" / "gerado.py").write_text("juros_compostos = 'gerado e ignorado'\n")
    (r / ".gitignore").write_text("build/\n")
    (r / "AGENTS.md").write_text("# Instruções\nUse português.\n")
    (r / "TASKS.md").write_text("- [ ] [APP-01] Soma\n")
    subprocess.run(["git", "init", "-q"], cwd=r, check=True)
    subprocess.run(GIT + ["add", "-A"], cwd=r, check=True)
    subprocess.run(GIT + ["commit", "-qm", "base"], cwd=r, check=True)
    return r


class BaseConversas(BaseHarness):
    def sobe(self, *extra, **over):
        over.setdefault("validator_mode", "none")
        super().sobe(*extra, **over)
        fora = tempfile.TemporaryDirectory(prefix="alfred-alvo-")  # fora da pasta de dados do Alfred
        self.addCleanup(fora.cleanup)
        self.dados = Path(fora.name)

    def esperar_turno(self, cid, tid, prazo=30):
        fim = time.time() + prazo
        while time.time() < fim:
            st, t, _ = self.pedir("GET", f"/v1/conversas/{cid}/turnos/{tid}")
            if t.get("estado") != "executando":
                return t
            time.sleep(0.05)
        self.fail(f"turno {tid} não terminou")

    def turno(self, cid, texto, cmd, **extra):
        st, t, _ = self.pedir("POST", f"/v1/conversas/{cid}/turnos", {"command_id": cmd, "texto": texto, **extra})
        self.assertIn(st, (200, 202), t)
        return self.esperar_turno(cid, t["id"])

    def esperar_indice(self, pid, minimo=1, prazo=20):
        fim = time.time() + prazo
        while time.time() < fim:
            st, ind, _ = self.pedir("GET", f"/v1/projetos/{pid}/indice")
            if sum(r["arquivos"] for r in ind["raizes"]) >= minimo:
                return ind
            time.sleep(0.05)
        self.fail("índice não ficou pronto")

    def projeto_com_repo(self, consentir=True):
        repo = repo_exemplo(self.dados)
        st, p, _ = self.pedir("POST", "/v1/projetos", {
            "nome": "Pagamentos", "indexacao": consentir,
            "diretorios": [{"caminho": str(repo), "papel": "trabalho", "globs": ["**/*"], "indexar": True}]})
        self.assertEqual(st, 201, p)
        return repo, p


class TC1ProjetoEIndice(BaseConversas):
    def test_teto_invalido_nao_remove_limite_existente(self):
        self.sobe()
        _, c, _ = self.pedir("POST", "/v1/conversas", {"teto_usd": 2})
        for valor in (False, float("nan"), float("inf")):
            self.assertEqual(self.pedir("PUT", f"/v1/conversas/{c['id']}", {"teto_usd": valor})[0], 400)
            self.assertEqual(self.pedir("GET", f"/v1/conversas/{c['id']}")[1]["teto_usd"], 2)

    def test_dica_para_instalacao_existente_sem_harness_personalizado(self):
        self.sobe()
        pasta = Path(self.tmp.name) / "config"
        pasta.mkdir(exist_ok=True)
        (pasta / "app.json").write_text(json.dumps({"onboarding_concluido": True}))
        self.ponte.cfg.harness_config = ""
        st, c, _ = self.pedir("POST", "/v1/conversas", {})
        self.assertEqual(st, 201)
        dicas = self.pedir("GET", f"/v1/conversas/{c['id']}/dicas")[1]["data"]
        self.assertIn("orcamento_liberado", [d["id"] for d in dicas])

    def test_dica_de_limites_omitidos_aparece_uma_vez(self):
        self.sobe()
        pasta = Path(self.tmp.name) / "config"
        pasta.mkdir(exist_ok=True)
        (pasta / "harness.json").write_text(json.dumps({"schema_version": 2, "validator_mode": "none"}))
        self.ponte.cfg.harness_config = ""
        st, c, _ = self.pedir("POST", "/v1/conversas", {})
        self.assertEqual(st, 201)
        rota = f"/v1/conversas/{c['id']}/dicas"
        self.assertIn("orcamento_liberado", [d["id"] for d in self.pedir("GET", rota)[1]["data"]])
        self.assertEqual(self.pedir("POST", "/v1/dicas/orcamento_liberado", {"acao": "dispensar"})[0], 200)
        self.assertNotIn("orcamento_liberado", [d["id"] for d in self.pedir("GET", rota)[1]["data"]])

    def test_custo_desconhecido_da_conversa_nao_vira_zero(self):
        self.sobe()
        st, c, _ = self.pedir("POST", "/v1/conversas", {})
        self.assertEqual(st, 201)
        self.claude.queue({"kind": "ok", "text": "Resposta.", "cost": 0.002})
        t = self.turno(c["id"], "Uma pergunta", "custo-desconhecido")
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE turnos SET custo_conhecido=0, custo_usd=NULL WHERE id=?", (t["id"],))
        st, detalhe, _ = self.pedir("GET", f"/v1/conversas/{c['id']}")
        self.assertEqual(st, 200)
        self.assertIsNone(detalhe["gasto_usd"])
        self.assertEqual(detalhe["gasto_usd_conhecido"], 0)
        self.assertEqual(detalhe["turnos_sem_custo"], 1)
        custo = self.turno(c["id"], "/custo", "consultar-custo")
        self.assertIn("custo desconhecido", custo["resposta"])

    def test_criar_projeto_e_indexar_com_consentimento(self):
        self.sobe()
        repo, p = self.projeto_com_repo(consentir=False)
        st, doc, _ = self.pedir("POST", f"/v1/projetos/{p['id']}/indexar", {})
        self.assertEqual((st, doc["error"]["type"]), (409, "conflict"))  # sem consentimento, nada indexa
        self.assertEqual(sqlite3.connect(self.db).execute("SELECT COUNT(*) FROM fontes").fetchone()[0], 0)
        st, p2, _ = self.pedir("PUT", f"/v1/projetos/{p['id']}", {"indexacao": True})
        self.assertTrue(p2["indexacao"])
        self.assertEqual(self.pedir("POST", f"/v1/projetos/{p['id']}/indexar", {})[0], 202)
        ind = self.esperar_indice(p["id"], 4)
        arquivos = {r[0] for r in sqlite3.connect(self.db).execute("SELECT arquivo FROM fontes")}
        self.assertIn("src/pagamentos.py", arquivos)
        self.assertNotIn(".env", arquivos)            # segredo nunca entra
        self.assertNotIn("segredo.pem", arquivos)
        self.assertNotIn("build/gerado.py", arquivos)  # .gitignore respeitado
        self.assertFalse(ind["embeddings"])            # embeddings desligados por padrão (D4)
        st, achados, _ = self.pedir("GET", "/v1/busca?q=juros&projeto=" + p["id"])
        self.assertTrue(any(a["titulo"].startswith("src/pagamentos.py:") for a in achados["data"]))
        trechos = " ".join(r[0] for r in sqlite3.connect(self.db).execute("SELECT texto FROM trechos"))
        self.assertNotIn("sk-canary", trechos)

    def test_diretorio_proibido_e_dados_do_alfred(self):
        self.sobe()
        for ruim in ("/", "/etc", os.path.expanduser("~"), str(Path(self.db).parent)):
            st, doc, _ = self.pedir("POST", "/v1/projetos", {"nome": "x", "diretorios": [{"caminho": ruim}]})
            self.assertEqual(st, 400, ruim)


class TC2Contexto(BaseConversas):
    def test_contexto_de_codigo_respeita_orcamento_de_6000_tokens(self):
        self.sobe()
        _, c, _ = self.pedir("POST", "/v1/conversas", {})
        extras = [{"tipo": "teste", "ref": str(i), "titulo": "código", "fonte": {},
                   "texto": "def exemplo():\n    return {'valor': 42}\n" * 80} for i in range(12)]
        pacote = self.ponte.estudio.montar_contexto(c["id"], "pergunta", extras=extras)
        self.assertLessEqual(sum(i["tokens"] for i in pacote["itens"]), 6000)
        self.assertTrue(any(i["motivo"] == "orçamento de tokens" for i in pacote["omitidos"]))

    def test_turno_com_contexto_usado_e_snapshot_reproduzivel(self):
        self.sobe()
        repo, p = self.projeto_com_repo()
        self.pedir("POST", f"/v1/projetos/{p['id']}/indexar", {})
        self.esperar_indice(p["id"], 4)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"projeto_id": p["id"]})
        self.assertEqual((st, c["modo"], c["diretorios"][0]["origem"]), (201, "local", "projeto"))
        st, previa, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/contexto", {"texto": "como calcula juros?"})
        self.assertTrue(previa["previa"])
        self.assertTrue(any(i["tipo"] == "trecho" and i["titulo"].startswith("src/pagamentos.py:")
                            for i in previa["itens"]))
        self.claude.queue({"kind": "ok", "text": "Usa juros compostos.", "cost": 0.002})
        t = self.turno(c["id"], "como calcula juros?", "cmd-1")
        self.assertEqual(t["estado"], "concluido", t)
        self.assertEqual(t["resposta"], "Usa juros compostos.")
        ctx = t["trabalho"]["contexto"]
        self.assertGreater(ctx["itens"], 0)
        self.assertIn("src/pagamentos.py", t["trabalho"]["arquivos_lidos"])
        st, snap, _ = self.pedir("GET", f"/v1/conversas/{c['id']}/turnos/{t['id']}/contexto")
        self.assertTrue(snap["reproduzivel"])
        self.assertEqual(snap["digest"], ctx["digest"])
        prompt = self.claude.calls()[-1]["stdin"]
        self.assertIn(snap["texto"].splitlines()[0], prompt)   # o que foi enviado é o snapshot
        self.assertIn("juros_compostos", prompt)
        self.assertNotIn("sk-canary", prompt)
        st, snap2, _ = self.pedir("GET", "/v1/contexto/" + snap["id"])
        self.assertEqual((snap2["digest"], snap2["texto"]), (snap["digest"], snap["texto"]))
        # artefato do resultado, versionado com hash (G36)
        st, arts, _ = self.pedir("GET", f"/v1/conversas/{c['id']}/artefatos")
        self.assertEqual([(a["tipo"], a["versao"], len(a["hash"])) for a in arts["data"]], [("resultado", 1, 64)])


class TC3Compactacao(BaseConversas):
    def test_compactacao_preserva_decisao_anterior(self):
        self.sobe()
        st, c, _ = self.pedir("POST", "/v1/conversas", {})
        self.claude.queue({"kind": "ok", "text": "Combinado."})
        t1 = self.turno(c["id"], "Vamos começar.\nDecisão: usar PostgreSQL como banco principal", "c-1")
        self.assertEqual(t1["estado"], "concluido")
        st, mem, _ = self.pedir("GET", f"/v1/memoria?conversa={c['id']}")
        dec = [m for m in mem["data"] if m["tipo"] == "decisao"]
        self.assertEqual(len(dec), 1)
        self.assertEqual((dec[0]["fonte"]["turno"], dec[0]["fonte"]["papel"]), (1, "usuario"))
        longo = "detalhe " * 900
        self.claude.queue(*[{"kind": "ok", "text": "ok " + longo} for _ in range(4)])
        for i in range(4):
            self.assertEqual(self.turno(c["id"], f"pergunta {i} {longo}", f"c-{i + 2}")["estado"], "concluido")
        st, pac, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/contexto", {"texto": "qual banco?"})
        self.assertTrue(any(o["motivo"] == "compactado no resumo" for o in pac["omitidos"]))
        self.assertTrue(any(i["tipo"] == "resumo" for i in pac["itens"]))
        self.assertIn("PostgreSQL", pac["texto"])                 # a decisão sobrevive à compactação
        self.assertIn("fonte: turno 1", pac["texto"])
        self.assertLessEqual(pac["usados_tokens"], pac["orcamento_tokens"])


class TC5RecusaInline(BaseConversas):
    def test_recusa_inline_consulta_filha_no_mesmo_saldo(self):
        self.sobe(max_calls=3)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"regime": "protegido"})  # confirmação de envio externo
        self.claude.queue({"kind": "hard_refusal"})
        t = self.turno(c["id"], "Pergunta que o provedor recusa", "r-1")
        self.assertEqual(t["estado"], "aguardando_decisao")
        st, conv, _ = self.pedir("GET", f"/v1/conversas/{c['id']}")
        self.assertEqual(conv["estado"], "aguardando")
        alvos = {a["target_id"]: a for a in t["trabalho"]["decisao"]["alvos"]}
        self.assertTrue(alvos["codex"]["envio_externo"])
        st, doc, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/turnos/{t['id']}/decisao",
                                {"action": "consult_other", "selected_target": "codex"})
        self.assertEqual(st, 400)  # externo sem confirmação explícita: nada enviado
        self.assertEqual(self.codex.calls(), [])
        self.codex.queue({"kind": "ok", "text": "resposta do codex"})
        st, fim, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/turnos/{t['id']}/decisao",
                                {"action": "consult_other", "selected_target": "codex",
                                 "confirmar_envio_externo": True})
        self.assertEqual((st, fim["estado"], fim["resposta"]), (200, "concluido", "resposta do codex"), fim)
        self.assertEqual(len(self.codex.calls()), 1)
        self.assertEqual(len(self.claude.calls()), 1)
        # mesmo saldo: o ledger da conversa contou pai e filho
        st, orc, _ = self.pedir("GET", "/v1/harness/orcamento?conversa=" + c["id"])
        self.assertEqual(orc["chamadas"]["usadas"], 2, orc)
        st, mem, _ = self.pedir("GET", f"/v1/memoria?conversa={c['id']}&tipo=decisao")
        self.assertTrue(any("consult_other" in m["texto"] for m in mem["data"]))


class TC6TrocaDeModelo(BaseConversas):
    def test_troca_de_modelo_no_fio_em_modo_privado(self):
        self.sobe("--modo", "privado")
        st, c, _ = self.pedir("POST", "/v1/conversas", {})
        self.ollama.enqueue({"text": "local responde 1"}, {"text": "local responde 2"})
        t1 = self.turno(c["id"], "primeira pergunta sobre o projeto Zeta", "m-1", destino="local")
        self.assertEqual((t1["estado"], t1["resposta"]), ("concluido", "local responde 1"))
        t2 = self.turno(c["id"], "e agora pelo claude?", "m-2", destino="claude")
        self.assertEqual(t2["estado"], "falhou")
        self.assertIn("privado", t2["erro"])
        t3 = self.turno(c["id"], "e o que eu perguntei antes?", "m-3", destino="auto")
        self.assertEqual(t3["estado"], "concluido")
        self.assertEqual(self.claude.calls(), [])                # nada saiu da máquina
        self.assertEqual(self.codex.calls(), [])
        ultimo = self.ollama.chat_calls()[-1]["body"]
        self.assertIn("projeto Zeta", json.dumps(ultimo, ensure_ascii=False))  # contexto preservado na troca


class TC7FecharReabrir(BaseConversas):
    def test_fechar_e_reabrir_no_meio_sem_duplicar(self):
        self.sobe()
        st, c, _ = self.pedir("POST", "/v1/conversas", {})
        e = alfred_conversas.montar(self.ponte, self.ponte.log)
        # "app fechou" com o turno criado e ainda executando (sem despacho)
        t, novo = e.criar_turno(c["id"], {"command_id": "x-1", "texto": "pergunta longa"})
        self.assertTrue(novo)
        # repetir o mesmo comando (reabrir e reenviar) não cria outro turno
        st, again, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/turnos", {"command_id": "x-1", "texto": "pergunta longa"})
        self.assertEqual((st, again["id"], again["novo"]), (200, t["id"], False))
        self.claude.queue({"kind": "ok", "text": "terminou"})
        self.assertEqual(self.ponte.executor.retomar_pendentes(), 1)
        fim = self.esperar_turno(c["id"], t["id"])
        self.assertEqual((fim["estado"], fim["resposta"]), ("concluido", "terminou"))
        # o harness já tinha terminado antes de "fechar": a retomada não chama o modelo de novo
        t2, _ = e.criar_turno(c["id"], {"command_id": "x-2", "texto": "segunda"})
        self.claude.queue({"kind": "ok", "text": "segunda ok"})
        snap = self.ponte.executor.contexto_do_turno(t2, ())
        h = self.ponte.harness_http()
        h.executar({"request_id": t2["request_id"], "subtask": "segunda", "clean_context": snap["texto"],
                    "conversation_id": c["id"], "destino": "auto"}, "local")
        antes = len(self.claude.calls())
        self.ponte.executor.retomar_pendentes()
        fim2 = self.esperar_turno(c["id"], t2["id"])
        self.assertEqual((fim2["estado"], fim2["resposta"]), ("concluido", "segunda ok"))
        self.assertEqual(len(self.claude.calls()), antes)
        st, conv, _ = self.pedir("GET", f"/v1/conversas/{c['id']}")
        self.assertEqual([x["n"] for x in conv["turnos"]], [1, 2])


class TC8Memoria(BaseConversas):
    def test_memoria_com_fonte_e_apagar_remove_do_contexto(self):
        self.sobe()
        st, p, _ = self.pedir("POST", "/v1/projetos", {"nome": "Memória"})
        st, c, _ = self.pedir("POST", "/v1/conversas", {"projeto_id": p["id"]})
        t = self.turno(c["id"], "/lembrar o deploy é sempre às sextas, nunca em feriado", "f-1")
        self.assertIn("Anotado como fato", t["resposta"])
        st, mem, _ = self.pedir("GET", f"/v1/memoria?projeto={p['id']}")
        fato = mem["data"][0]
        self.assertEqual((fato["tipo"], fato["fonte"]["turno"]), ("fato", 1))
        st, pac, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/contexto", {"texto": "quando é o deploy?"})
        self.assertIn("sextas", pac["texto"])
        self.assertIn("fonte: turno 1", pac["texto"])
        st, achado, _ = self.pedir("GET", "/v1/busca?q=deploy&tipos=memoria")
        self.assertEqual(len(achado["data"]), 1)
        st, ed, _ = self.pedir("PUT", f"/v1/memoria/{fato['id']}", {"texto": "o deploy é às quintas"})
        self.assertTrue(ed["fonte"]["editado"])
        self.assertEqual(self.pedir("DELETE", f"/v1/memoria/{fato['id']}")[0], 200)
        st, pac, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/contexto", {"texto": "quando é o deploy?"})
        self.assertNotIn("quintas", pac["texto"])
        self.assertNotIn("sextas", pac["texto"])
        self.assertEqual(self.pedir("GET", "/v1/busca?q=deploy&tipos=memoria")[1]["data"], [])
        # segredo nunca entra em memória
        st, m, _ = self.pedir("POST", "/v1/memoria", {"projeto_id": p["id"], "texto": "a chave é sk-canaryAAAA1111BBBB2222CCCC"})
        self.assertNotIn("sk-canary", m["texto"])
        self.assertEqual(m["fonte"]["redacoes"], 1)


class TC9Diretorios(BaseConversas):
    def test_diretorios_alvo_limitam_contexto(self):
        self.sobe()
        repo, p = self.projeto_com_repo()
        outro = repo_exemplo(self.dados, "outro")
        (outro / "src" / "pagamentos.py").write_text("def juros_compostos():\n    return 'SEGREDO_DO_OUTRO'\n")
        self.pedir("POST", f"/v1/projetos/{p['id']}/indexar", {})
        self.esperar_indice(p["id"], 4)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"projeto_id": p["id"]})
        # anexo fora dos diretórios incluídos é recusado na prévia
        st, pac, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/contexto",
                                {"texto": "juros", "anexos": [str(outro / "src" / "pagamentos.py")]})
        self.assertNotIn("SEGREDO_DO_OUTRO", pac["texto"])
        self.assertTrue(any(o["motivo"] == "fora dos diretórios incluídos" for o in pac["omitidos"]))
        # excluir o diretório do projeto nesta conversa tira os trechos do contexto
        dirs = [{**d, "incluido": False} for d in c["diretorios"]]
        st, ds, _ = self.pedir("PUT", f"/v1/conversas/{c['id']}/diretorios", {"diretorios": dirs})
        self.assertEqual(st, 200, ds)
        st, pac, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/contexto", {"texto": "juros compostos"})
        self.assertFalse([i for i in pac["itens"] if i["tipo"] == "trecho"])
        # outro projeto não vê o índice deste
        st, p2, _ = self.pedir("POST", "/v1/projetos", {"nome": "Outro", "indexacao": True})
        st, c2, _ = self.pedir("POST", "/v1/conversas", {"projeto_id": p2["id"]})
        st, pac2, _ = self.pedir("POST", f"/v1/conversas/{c2['id']}/contexto", {"texto": "juros compostos"})
        self.assertFalse([i for i in pac2["itens"] if i["tipo"] == "trecho"])
        st, b, _ = self.pedir("GET", f"/v1/busca?q=juros&projeto={p2['id']}")
        self.assertEqual(b["data"], [])

    def test_modo_fixo_e_worktree_exige_repositorio(self):
        self.sobe()
        st, c, _ = self.pedir("POST", "/v1/conversas", {})
        st, doc, _ = self.pedir("PUT", f"/v1/conversas/{c['id']}", {"modo": "worktree"})
        self.assertEqual(st, 400)
        pasta = self.dados / "sem-git"
        pasta.mkdir()
        st, doc, _ = self.pedir("POST", "/v1/conversas", {"modo": "worktree", "diretorios": [
            {"caminho": str(pasta), "papel": "trabalho"}]})
        self.assertEqual(st, 400)
        self.assertIn("repositório git", doc["error"]["message"])


class MigracaoBackup(unittest.TestCase):
    def test_migracao_com_backup_e_restauracao(self):
        with tempfile.TemporaryDirectory() as td:
            db = os.path.join(td, "alfred.db")
            con = sqlite3.connect(db)
            con.executescript(alfred.ESQUEMA)
            con.execute("INSERT INTO conversas VALUES ('antiga','Conversa antiga',1,1)")
            con.execute("INSERT INTO mensagens (conversa_id, papel, conteudo, criada) VALUES "
                        "('antiga','user','pergunta antiga',1)")
            con.execute("PRAGMA user_version=2")
            con.commit()
            con.close()
            m = alfred.Memoria(db)
            import alfred_projetos
            e = alfred_projetos.Estudio(m)
            self.assertIsNotNone(e.backup_migracao)
            bk = e.backup_migracao["caminho"]
            self.assertEqual(os.stat(bk).st_mode & 0o777, 0o600)
            self.assertEqual(m.db.execute("PRAGMA user_version").fetchone()[0], alfred_projetos.VERSAO_ESQUEMA)
            c = e.conversa("antiga")
            self.assertEqual((c["modo"], c["projeto_id"], c["mensagens"][0]["conteudo"]), ("local", None,
                                                                                            "pergunta antiga"))
            self.assertEqual(e.buscar("antiga")[0]["ref"], "antiga")
            m.fechar()
            # restaurar o backup devolve o banco pré-migração, e a migração roda de novo sem perda
            os.replace(bk, db)
            for suf in ("-wal", "-shm"):
                if os.path.exists(db + suf):
                    os.remove(db + suf)
            con = sqlite3.connect(db)
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], 2)
            con.close()
            m = alfred.Memoria(db)
            e = alfred_projetos.Estudio(m)
            self.assertEqual(e.conversa("antiga")["mensagens"][0]["conteudo"], "pergunta antiga")
            m.fechar()


if __name__ == "__main__":
    unittest.main()


class F1RaizTrocada(BaseConversas):
    def test_raiz_trocada_por_symlink_nao_entra(self):
        import shutil
        self.sobe()
        repo, p = self.projeto_com_repo()
        segredo = Path(tempfile.mkdtemp(prefix="alfred-outra-"))
        self.addCleanup(lambda: shutil.rmtree(segredo, ignore_errors=True))
        (segredo / "x.py").write_text("def juros_compostos():\n    return 'DADO_DE_OUTRA_PASTA'\n")
        st, c, _ = self.pedir("POST", "/v1/conversas", {"projeto_id": p["id"]})
        shutil.rmtree(repo)
        os.symlink(segredo, repo)                      # o diretório cadastrado vira symlink para outra pasta
        self.pedir("POST", f"/v1/projetos/{p['id']}/indexar", {})
        time.sleep(0.5)
        trechos = " ".join(r[0] for r in sqlite3.connect(self.db).execute("SELECT texto FROM trechos"))
        self.assertNotIn("DADO_DE_OUTRA_PASTA", trechos)
        st, pac, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/contexto",
                                {"texto": "juros", "anexos": [str(repo / "x.py")]})
        self.assertNotIn("DADO_DE_OUTRA_PASTA", pac["texto"])
        self.assertTrue(any("trocado por symlink" in o["motivo"] for o in pac["omitidos"]))

    def test_command_id_de_outra_acao_e_conflito(self):
        self.sobe()
        st, _, _ = self.pedir("POST", "/v1/projetos", {"nome": "A", "command_id": "mesmo-id"})
        self.assertEqual(st, 201)
        st, doc, _ = self.pedir("POST", "/v1/conversas", {"command_id": "mesmo-id"})
        self.assertEqual(st, 409)
