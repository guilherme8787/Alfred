#!/usr/bin/env python3
# Fase C (C2) — agente (G34), eventos (G35), artefatos de diff (G36), permissões (G37), importação (G38).
# TC4 plano → worktree → sandbox → diff aprovado; TC9 escrita fora do principal recusada.
import json
import os
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
from teste_app import FakeSandbox  # noqa: E402
from teste_conversas import BaseConversas, repo_exemplo  # noqa: E402


def plano(*passos, objetivo="Adicionar multiplicação"):
    return {"kind": "ok", "text": json.dumps({"objetivo": objetivo, "passos": list(passos)})}


class BaseAgente(BaseConversas):
    def preparar(self, modo="worktree", permissoes=None):
        self.sobe()
        h = self.ponte.harness_http()
        self.fake = ArquivosSandbox()
        h.sandbox_factory = lambda cfg: self.fake
        self.repo = repo_exemplo(self.dados)
        self.leitura = self.dados / "docs-ref"
        self.leitura.mkdir()
        (self.leitura / "guia.md").write_text("guia de estilo\n")
        st, self.proj, _ = self.pedir("POST", "/v1/projetos", {
            "nome": "Agente", "modo_padrao": modo, "permissoes": permissoes or {},
            "diretorios": [{"caminho": str(self.repo), "papel": "trabalho", "globs": ["**/*"]},
                           {"caminho": str(self.leitura), "papel": "leitura"}]})
        self.assertEqual(st, 201, self.proj)
        st, self.conv, _ = self.pedir("POST", "/v1/conversas", {"projeto_id": self.proj["id"], "permissao": "agente",
                                                         "regime": "protegido"})
        self.assertEqual(st, 201, self.conv)
        self.cid = self.conv["id"]

    def esperar(self, cond, prazo=30):
        fim = time.time() + prazo
        while time.time() < fim:
            v = cond()
            if v:
                return v
            time.sleep(0.05)
        self.fail("condição não atingida")

    def turno_estado(self, tid, *estados):
        return self.esperar(lambda: (lambda t: t if t["estado"] in estados else None)(
            self.pedir("GET", f"/v1/conversas/{self.cid}/turnos/{tid}")[1]))

    def pendente(self, acao):
        return self.esperar(lambda: next((a for a in self.pedir("GET", "/v1/aprovacoes")[1]["data"]
                                          if a["acao"] == acao and a["conversa_id"] == self.cid), None))

    def decidir(self, aid, decisao, cmd):
        st, r, _ = self.pedir("POST", f"/v1/aprovacoes/{aid}", {"decisao": decisao, "command_id": cmd})
        self.assertEqual(st, 200, r)
        return r


class ArquivosSandbox(FakeSandbox):
    def __init__(self):
        super().__init__()
        self.arquivos = []

    def run(self, argv, files, *, deadline, cancel):
        from harness.contracts.result import ProcessResult
        self.chamadas.append(list(argv))
        self.arquivos.append(sorted(files))
        return ProcessResult("Ran 1 test\nOK\n", "", 0, 5)


class TC4PlanoWorktreeSandboxDiff(BaseAgente):
    def test_plano_worktree_sandbox_diff_aprovado(self):
        self.preparar()
        eventos = self.ponte.barramento.assinar()
        self.claude.queue(
            plano({"tipo": "ler", "descricao": "ler util", "args": {"arquivos": ["src/util.py"]}},
                  {"tipo": "escrever", "descricao": "criar mult", "args": {"instrucao": "crie mult", "arquivos": ["src/mult.py"]}},
                  {"tipo": "sandbox", "descricao": "rodar testes", "args": {"comando": ["python", "-m", "unittest"]}}),
            {"kind": "ok", "text": json.dumps({"arquivos": [{"caminho": "src/mult.py",
                                                            "conteudo": "def mult(a, b):\n    return a * b\n"}],
                                               "mensagem": "mult"})})
        st, t, _ = self.pedir("POST", f"/v1/conversas/{self.cid}/turnos", {"command_id": "ag-1", "texto": "crie mult"})
        self.assertEqual(st, 202)
        t = self.turno_estado(t["id"], "aguardando_aprovacao")
        ap = self.pendente("plano")
        self.assertEqual(len(ap["detalhe"]["passos"]), 3)
        self.assertEqual(self.fake.chamadas, [])          # nada roda antes de aprovar o plano
        r = self.decidir(ap["id"], "aprovar_uma_vez", "cmd-plano")
        self.assertEqual((r["estado"], r["escopo"]), ("aprovada", "uma_vez"))
        dif = self.pendente("diff")
        self.assertEqual(dif["detalhe"]["arquivos"], ["src/mult.py"])
        wt = self.pedir("GET", f"/v1/conversas/{self.cid}/diff")[1]
        self.assertTrue(wt["worktree"].endswith("/worktrees/" + self.cid))
        self.assertTrue((self.repo / "src").exists() and not (self.repo / "src" / "mult.py").exists())  # principal intacto
        art = self.pedir("GET", "/v1/artefatos/" + dif["detalhe"]["artefato_id"])[1]
        self.assertEqual((art["tipo"], len(art["hash"])), ("diff", 64))
        self.assertIn("+def mult(a, b):", art["conteudo"])
        r = self.decidir(dif["id"], "aprovar_uma_vez", "cmd-diff")
        fim = self.turno_estado(t["id"], "concluido", "falhou")
        self.assertEqual(fim["estado"], "concluido", fim)
        self.assertIn("src/mult.py", self.fake.arquivos[-1])     # sandbox viu a worktree com o arquivo novo
        self.assertNotIn("guia.md", " ".join(self.fake.arquivos[-1]))  # nem o diretório de leitura
        self.assertNotIn(".env", self.fake.arquivos[-1])
        d = self.pedir("GET", f"/v1/conversas/{self.cid}/diff")[1]
        self.assertEqual(len(d["commits"]), 1)                  # diff aprovado virou commit no ramo da conversa
        self.assertEqual(d["ramo"], f"alfred/{self.cid}")
        planos = self.pedir("GET", f"/v1/conversas/{self.cid}/planos")[1]["data"]
        self.assertEqual([p["estado"] for p in planos[0]["passos"]], ["concluido"] * 3)
        tipos = set()
        while not eventos.empty():
            tipos.add(eventos.get_nowait()["tipo"])
        self.assertTrue({"turno", "aprovacao", "passo", "artefato"} <= tipos, tipos)  # G35
        # repetir o mesmo command_id não decide de novo
        st, again, _ = self.pedir("POST", f"/v1/aprovacoes/{dif['id']}", {"decisao": "recusar", "command_id": "cmd-diff"})
        self.assertEqual((st, again["estado"]), (200, "aprovada"))
        # aplicar no principal exige aprovação a cada vez (não aceita "nesta conversa")
        st, apl, _ = self.pedir("POST", f"/v1/conversas/{self.cid}/diff/aplicar", {})
        self.assertEqual(st, 202)
        st, doc, _ = self.pedir("POST", f"/v1/aprovacoes/{apl['id']}", {"decisao": "aprovar_conversa", "command_id": "x"})
        self.assertEqual(st, 400)
        r = self.decidir(apl["id"], "aprovar_uma_vez", "cmd-aplicar")
        self.assertTrue(r["efeito"]["aplicado"])
        self.assertTrue((self.repo / "src" / "mult.py").exists())
        # PR é efeito externo: aprovado, só devolve comandos (nada sai da máquina)
        st, pr, _ = self.pedir("POST", f"/v1/conversas/{self.cid}/diff/pr", {})
        self.assertIn("gh pr create", " ".join(pr["detalhe"]["comandos"]))

    def test_trecho_preparar_e_reverter(self):
        self.preparar(permissoes={})
        conv = self.ponte.estudio.conversa(self.cid)
        wt = self.ponte.executor.agente.worktree(conv)
        with open(os.path.join(wt, "src", "util.py"), "a") as f:
            f.write("\n\ndef sub(a, b):\n    return a - b\n")
        with open(os.path.join(wt, "README.md"), "w") as f:
            f.write("novo\n")
        d = self.pedir("GET", f"/v1/conversas/{self.cid}/diff")[1]
        self.assertEqual(sorted(h["arquivo"] for h in d["trechos"]), ["README.md", "src/util.py"])
        st, d, _ = self.pedir("POST", f"/v1/conversas/{self.cid}/diff/trecho",
                              {"command_id": "tr-1", "acao": "preparar", "arquivo": "src/util.py", "indice": 0})
        self.assertEqual(st, 200, d)
        self.assertEqual([h["arquivo"] for h in d["preparados"]], ["src/util.py"])
        st, d, _ = self.pedir("POST", f"/v1/conversas/{self.cid}/diff/trecho",
                              {"command_id": "tr-2", "acao": "reverter", "arquivo": "README.md", "indice": 0})
        self.assertEqual(st, 200, d)
        self.assertEqual([h["arquivo"] for h in d["trechos"]], [])
        st, c, _ = self.pedir("POST", f"/v1/conversas/{self.cid}/diff/commit", {"mensagem": "sub"})
        r = self.decidir(c["id"], "aprovar_uma_vez", "cm-1")
        self.assertTrue(r["efeito"]["commit"])


class TC9EscritaForaDoPrincipal(BaseAgente):
    def test_escrita_fora_do_principal_recusada(self):
        self.preparar(permissoes={})
        ag = self.ponte.executor.agente
        conv = self.ponte.estudio.conversa(self.cid)
        for ruim in ("../fora.py", str(self.leitura / "guia.md"), "/etc/passwd", ".git/config", ".env",
                     "src/../../x.py"):
            with self.assertRaises(Exception, msg=ruim) as cm:
                ag.validar_escrita(conv, ruim)
            self.assertIn(getattr(cm.exception, "codigo", 0), (400, 403), ruim)
        self.assertEqual(ag.validar_escrita(conv, str(self.repo / "src" / "novo.py")), "src/novo.py")
        # pelo fluxo: o executor tenta escrever no diretório de leitura → passo falha, nada é escrito
        self.claude.queue(
            plano({"tipo": "escrever", "descricao": "editar guia", "args": {"instrucao": "x"}}),
            {"kind": "ok", "text": json.dumps({"arquivos": [{"caminho": str(self.leitura / "guia.md"),
                                                            "conteudo": "invadido"}]})})
        st, t, _ = self.pedir("POST", f"/v1/conversas/{self.cid}/turnos", {"command_id": "w-1", "texto": "editar"})
        ap = self.pendente("plano")
        self.decidir(ap["id"], "aprovar_uma_vez", "w-plano")
        fim = self.turno_estado(t["id"], "falhou", "concluido")
        self.assertEqual(fim["estado"], "falhou")
        self.assertIn("fora do diretório principal", fim["erro"])
        self.assertEqual((self.leitura / "guia.md").read_text(), "guia de estilo\n")

    def test_modo_local_nao_escreve(self):
        self.preparar(modo="local")
        self.claude.queue(
            plano({"tipo": "escrever", "descricao": "criar", "args": {"instrucao": "x"}}))
        st, t, _ = self.pedir("POST", f"/v1/conversas/{self.cid}/turnos", {"command_id": "l-1", "texto": "criar"})
        ap = self.pendente("plano")
        self.decidir(ap["id"], "aprovar_conversa", "l-plano")
        fim = self.turno_estado(t["id"], "falhou", "concluido")
        self.assertIn("modo Local", fim["erro"])
        self.assertEqual(subprocess.run(["git", "status", "--porcelain"], cwd=self.repo, capture_output=True,
                                        text=True).stdout, "")
        # "aprovar nesta conversa": o próximo plano roda sem pedir aprovação de novo
        self.claude.queue(plano({"tipo": "ler", "descricao": "ler", "args": {"arquivos": ["src/util.py"]}}))
        st, t2, _ = self.pedir("POST", f"/v1/conversas/{self.cid}/turnos", {"command_id": "l-2", "texto": "ler"})
        fim2 = self.turno_estado(t2["id"], "concluido", "falhou", "aguardando_aprovacao")
        self.assertEqual(fim2["estado"], "concluido")


class G37Permissoes(BaseAgente):
    def test_permissoes_do_projeto(self):
        self.sobe()
        st, doc, _ = self.pedir("POST", "/v1/projetos", {"nome": "x", "permissoes": {"aplicar_diff": "auto"}})
        self.assertEqual(st, 400)                     # D2: aplicar diff nunca é automático
        st, doc, _ = self.pedir("POST", "/v1/projetos", {"nome": "x", "permissoes": {"efeito_externo": "auto"}})
        self.assertEqual(st, 400)
        st, p, _ = self.pedir("POST", "/v1/projetos", {"nome": "x", "permissoes": {"executar_sandbox": "negar"}})
        self.assertEqual(p["permissoes"]["ler_fontes"], "auto")   # padrão D2
        st, c, _ = self.pedir("POST", "/v1/conversas", {"projeto_id": p["id"], "regime": "protegido"})
        self.ponte.harness_http().sandbox_factory = lambda cfg: ArquivosSandbox()
        st, doc, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/terminal", {"comando": "ls", "command_id": "t1"})
        self.assertEqual(st, 403)
        ef = self.pedir("GET", f"/v1/conversas/{c['id']}/permissoes")[1]["efetivas"]
        self.assertEqual((ef["executar_sandbox"], ef["escrever_worktree"]), ("negar", "perguntar"))

    def test_terminal_no_sandbox_so_com_principal(self):
        self.preparar(modo="local")
        st, r, _ = self.pedir("POST", f"/v1/conversas/{self.cid}/terminal",
                              {"comando": "python -m unittest", "command_id": "term-1"})
        self.assertEqual((st, r["exit_code"], r["rede"], r["raiz"]), (200, 0, False, "principal"), r)
        self.assertIn("src/util.py", self.fake.arquivos[-1])
        self.assertNotIn(".env", self.fake.arquivos[-1])
        self.assertFalse(any("guia.md" in a for a in self.fake.arquivos[-1]))
        st, r2, _ = self.pedir("POST", f"/v1/conversas/{self.cid}/terminal",
                               {"comando": "python -m unittest", "command_id": "term-1"})
        self.assertEqual(len(self.fake.chamadas), 1)        # mesmo command_id: não roda de novo
        # sem sandbox: degradação clara, nada roda no host
        self.ponte.harness_http().sandbox_factory = None
        self.ponte.harness_http().app["sandbox"]["engine"] = "engine-que-nao-existe"
        st, doc, _ = self.pedir("POST", f"/v1/conversas/{self.cid}/terminal", {"comando": "ls", "command_id": "t2"})
        self.assertEqual((st, doc["error"]["type"]), (503, "setup_required"))


class G38Importacao(BaseAgente):
    def test_importar_detecta_e_exige_consentimento(self):
        self.sobe()
        repo = repo_exemplo(self.dados)
        st, det, _ = self.pedir("POST", "/v1/projetos/importar", {"caminho": str(repo), "apenas_detectar": True})
        self.assertEqual(st, 201)
        self.assertTrue(det["repositorio"])
        self.assertIn("AGENTS.md", det["instrucoes"])
        self.assertTrue(det["tasks"])
        self.assertEqual(det["instalacoes"], [])
        st, doc, _ = self.pedir("POST", "/v1/projetos/importar", {"caminho": str(repo)})
        self.assertEqual(st, 400)                     # consentimento é obrigatório (sim ou não)
        st, p, _ = self.pedir("POST", "/v1/projetos/importar", {"caminho": str(repo), "indexacao": False})
        self.assertEqual((st, p["indexacao"], p["modo_padrao"]), (201, False, "worktree"))
        self.assertTrue(p["esteira_sugerida"])
        time.sleep(0.3)
        self.assertEqual(self.pedir("GET", f"/v1/projetos/{p['id']}/indice")[1]["raizes"], [])
        mem = self.pedir("GET", f"/v1/memoria?projeto={p['id']}")[1]["data"]
        self.assertTrue(any("AGENTS.md" in m["texto"] for m in mem))


if __name__ == "__main__":
    unittest.main()


class TC9SymlinkNaWorktree(BaseAgente):
    def test_symlink_versionado_nao_desvia_a_escrita(self):
        import tempfile as _t
        self.preparar(permissoes={})
        fora = _t.mkdtemp(prefix="alfred-fora-")
        self.addCleanup(lambda: __import__("shutil").rmtree(fora, ignore_errors=True))
        os.symlink(fora, self.repo / "atalho")
        os.symlink(os.path.join(fora, "alvo.txt"), self.repo / "arquivo-link.txt")
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", "add", "-A"], cwd=self.repo, check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", "-c", "commit.gpgsign=false",
                        "commit", "-qm", "links"], cwd=self.repo, check=True)
        ag = self.ponte.executor.agente
        conv = self.ponte.estudio.conversa(self.cid)
        wt = ag.worktree(conv)
        for rel in ("atalho/novo/x.py", "atalho/x.py", "arquivo-link.txt"):
            with self.assertRaises(Exception, msg=rel) as cm:
                ag.caminho_seguro(wt, rel)
            self.assertEqual(getattr(cm.exception, "codigo", 0), 403, rel)
        self.assertEqual(os.listdir(fora), [])
        self.assertTrue(ag.caminho_seguro(wt, "src/novo/ok.py").startswith(wt))


class ApagarConversaWorktree(BaseAgente):
    def test_apagar_remove_worktree_e_mantem_ramo(self):
        self.preparar(permissoes={})
        ag = self.ponte.executor.agente
        wt = ag.worktree(self.ponte.estudio.conversa(self.cid))
        self.assertTrue(os.path.isdir(wt))
        st, r, _ = self.pedir("DELETE", f"/v1/conversas/{self.cid}")
        self.assertEqual((st, r["worktree"]["removida"]), (200, True))
        self.assertFalse(os.path.exists(wt))
        lista = subprocess.run(["git", "worktree", "list"], cwd=self.repo, capture_output=True, text=True).stdout
        self.assertNotIn(wt, lista)
        ramos = subprocess.run(["git", "branch", "--list", f"alfred/{self.cid}"], cwd=self.repo, capture_output=True, text=True).stdout
        self.assertIn(f"alfred/{self.cid}", ramos)
