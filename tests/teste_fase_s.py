#!/usr/bin/env python3
# Fase S (simplificação) — testes funcionais do backend: TS1–TS6 (TS1/TS7 também no smoke Electron),
# lacuna 13 (reservas persistidas; tickets reconciliados no reinício) e lacuna 17 (expurgo de comandos).
# Provedores falsos; nenhuma chamada real.
import json
import os
import sqlite3
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
from teste_agente import ArquivosSandbox, plano  # noqa: E402
from teste_conversas import GIT, BaseConversas  # noqa: E402
import alfred_atalhos  # noqa: E402
import alfred_projetos  # noqa: E402

FIXTURE_V2 = Path(__file__).parent / "fixtures" / "alfred-v2.0.0.sql"
UTIL_ANTES = "def soma(a, b):\n    return a + b\n"
UTIL_DEPOIS = UTIL_ANTES + "\n\ndef multiplica(a, b):\n    return a * b\n"
TESTE = ("import sys, unittest\nsys.path.insert(0, 'src')\nimport util\n\n\n"
         "class T(unittest.TestCase):\n    def test_soma(self):\n        self.assertEqual(util.soma(2, 3), 5)\n\n"
         "    def test_multiplica(self):\n        self.assertEqual(getattr(util, 'multiplica', None)(2, 3), 6)\n")
PEDIDO = "adicione a função multiplica em src/util.py e rode os testes"


def repo_calc(base, nome="calc"):
    r = Path(base) / nome
    (r / "src").mkdir(parents=True)
    (r / "src" / "util.py").write_text(UTIL_ANTES)
    (r / "test_util.py").write_text(TESTE)
    subprocess.run(["git", "init", "-q"], cwd=r, check=True)
    subprocess.run(GIT + ["add", "-A"], cwd=r, check=True)
    subprocess.run(GIT + ["commit", "-qm", "base"], cwd=r, check=True)
    return r


def plano_edicao(argv=None):
    return plano({"tipo": "escrever", "descricao": "adicionar multiplica", "papel": "executor",
                  "args": {"instrucao": "adicione multiplica", "arquivos": ["src/util.py"]}},
                 {"tipo": "comando", "descricao": "rodar os testes", "papel": "executor",
                  "args": {"comando": argv or [sys.executable, "-m", "unittest", "-q", "test_util"]}})


ESCRITA = {"kind": "ok", "text": json.dumps({"arquivos": [{"caminho": "src/util.py", "conteudo": UTIL_DEPOIS}],
                                             "mensagem": "multiplica"})}


class BaseS(BaseConversas):
    def esperar(self, cond, prazo=30, msg="condição não atingida"):
        fim = time.time() + prazo
        while time.time() < fim:
            v = cond()
            if v:
                return v
            time.sleep(0.05)
        self.fail(msg)

    def estado_final(self, cid, tid, *estados):
        return self.esperar(lambda: (lambda t: t if t["estado"] in estados else None)(
            self.pedir("GET", f"/v1/conversas/{cid}/turnos/{tid}")[1]), msg=f"turno {tid} não chegou a {estados}")

    def aprovacoes(self, cid):
        return self.pedir("GET", f"/v1/conversas/{cid}/aprovacoes")[1]["data"]


class TS1PrimeiraMensagem(BaseS):
    def test_instalacao_limpa_conversa_pronta_e_primeira_mensagem(self):
        self.sobe()
        st, c, _ = self.pedir("POST", "/v1/conversas/inicial", {})
        self.assertEqual((st, c["nova"], c["regime"], c["projeto_id"]), (201, True, "livre", None), c)
        self.assertEqual(c["pasta_efetiva"], os.path.realpath(os.path.expanduser("~")))  # pasta pessoal na 1ª vez
        self.assertEqual(c["diretorios"], [])        # a pasta pessoal não vira diretório alvo indexado
        st, again, _ = self.pedir("POST", "/v1/conversas/inicial", {})  # reabrir não acumula conversas vazias
        self.assertEqual((st, again["id"]), (200, c["id"]))
        self.claude.queue({"kind": "ok", "text": "Olá! O que vamos fazer?"})
        t = self.turno(c["id"], "oi, o que você faz?", "ts1-1")  # nenhuma configuração, projeto ou pasta antes
        self.assertEqual((t["estado"], t["tipo"], t["resposta"]), ("concluido", "consulta", "Olá! O que vamos fazer?"))
        stdin = self.claude.calls()[-1]["stdin"]
        self.assertIn("Pasta de trabalho da conversa:", stdin)  # o primeiro nível da pasta pessoal vai junto
        self.assertNotIn(".config/Alfred", stdin)
        self.assertEqual(self.pedir("GET", "/v1/conversas/inicial")[0], 404)  # só POST
        st, c2, _ = self.pedir("POST", "/v1/conversas/inicial", {})  # a usada não é reaproveitada
        self.assertNotEqual(c2["id"], c["id"])
        self.assertEqual(self.pedir("GET", "/v1/preferencias")[1]["regime_padrao"], "livre")


class TS2Livre(BaseS):
    def test_edicao_direta_testes_sem_aprovacao_e_desfazer(self):
        self.sobe()
        repo = repo_calc(self.dados)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"pasta": str(repo)})
        self.assertEqual((st, c["regime"], c["sandbox"], c["pasta_efetiva"]), (201, "livre", False, str(repo)), c)
        self.claude.queue(plano_edicao(), ESCRITA)
        t = self.turno(c["id"], PEDIDO, "ts2-1")
        self.assertEqual((t["tipo"], t["estado"]), ("agente", "concluido"), t)
        self.assertEqual((repo / "src" / "util.py").read_text(), UTIL_DEPOIS)   # direto na pasta
        self.assertEqual(self.pedir("GET", f"/v1/aprovacoes?todas=1")[1]["data"], [])  # nenhuma aprovação pedida
        self.assertIsNone(self.pedir("GET", f"/v1/conversas/{c['id']}")[1]["worktree"])
        term = t["trabalho"]["terminal"]
        self.assertEqual((term[0]["onde"], term[0]["exit"]), ("pasta", 0), term)   # testes rodaram, passaram
        self.assertIn("OK", term[0]["saida"])
        art = self.pedir("GET", f"/v1/artefatos/{t['trabalho']['diffs'][0]}")[1]
        self.assertIn("+def multiplica(a, b):", art["conteudo"])                  # diff visível depois
        # "desfaz isso" (linguagem natural) restaura o ponto de retorno
        d = self.turno(c["id"], "desfaz isso", "ts2-2")
        self.assertEqual((d["tipo"], d["estado"]), ("comando", "concluido"), d)
        self.assertIn("src/util.py", d["resposta"])
        self.assertEqual((repo / "src" / "util.py").read_text(), UTIL_ANTES)
        st, doc, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/desfazer", {"command_id": "ts2-d"})
        self.assertEqual(st, 409)                                                # nada mais para desfazer
        self.assertEqual(subprocess.run(["git", "diff", "--stat"], cwd=repo, capture_output=True,
                                        text=True).stdout, "")                 # versionados como antes

    def test_escrita_ve_o_conteudo_atual_do_arquivo(self):
        # Achado na prova real (2.2.0): sem ver o arquivo, o executor devolvia só o código novo e apagava o resto.
        self.sobe()
        repo = repo_calc(self.dados)
        (repo / ".env").write_text("API_KEY=sk-canaryAAAA1111BBBB2222CCCC\n")
        st, c, _ = self.pedir("POST", "/v1/conversas", {"pasta": str(repo)})
        self.claude.queue(plano({"tipo": "escrever", "descricao": "multiplica",
                                 "args": {"arquivos": ["src/util.py", "src/novo.py", ".env"]}}), ESCRITA)
        self.turno(c["id"], PEDIDO, "ca-1")
        pedido_escrita = self.claude.calls()[-1]["stdin"]
        self.assertIn("conteúdo atual", pedido_escrita)
        self.assertIn("def soma(a, b):", pedido_escrita)                 # o executor vê o que tem de preservar
        self.assertIn("src/novo.py\n(o arquivo ainda não existe)", pedido_escrita)
        self.assertNotIn("sk-canary", pedido_escrita)                    # segredo nunca vai junto

    def test_desfazer_cria_e_apaga_arquivo_novo_e_protege_mudanca_posterior(self):
        self.sobe()
        repo = repo_calc(self.dados)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"pasta": str(repo)})
        self.claude.queue(plano({"tipo": "escrever", "descricao": "novo", "args": {"arquivos": ["NOTAS.md"]}}),
                          {"kind": "ok", "text": json.dumps({"arquivos": [{"caminho": "NOTAS.md", "conteudo": "a\n"}]})})
        t = self.turno(c["id"], "crie NOTAS.md", "n-1")
        self.assertEqual(t["estado"], "concluido", t)
        (repo / "NOTAS.md").write_text("editado pela pessoa\n")
        st, doc, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/desfazer", {"command_id": "n-d1"})
        self.assertEqual(st, 409)                                 # não sobrescreve edição feita depois
        self.assertEqual((repo / "NOTAS.md").read_text(), "editado pela pessoa\n")
        st, doc, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/desfazer", {"command_id": "n-d2", "forcar": True})
        self.assertEqual((st, doc["arquivos"]), (200, ["NOTAS.md"]))
        self.assertFalse((repo / "NOTAS.md").exists())            # não existia antes: some

    def test_comando_nao_herda_segredos_do_alfred(self):
        # As chaves do cofre chegam ao sidecar pelo ambiente (decisão 33); um comando no Livre tem rede, então
        # não pode herdá-las (exfiltração por conteúdo malicioso no repositório). O ambiente da pessoa fica.
        self.sobe()
        repo = repo_calc(self.dados)
        canarios = {"ALFRED_ANTHROPIC_KEY": "canario-anthropic-livre", "ALFRED_OPENAI_KEY": "canario-openai-livre",
                    "HARNESS_BRIDGE_AUTH_SECRET": "canario-bridge-livre", "ALFRED_TOKEN": "canario-token-livre",
                    "VAR_DA_PESSOA": "fica-visivel"}
        for k, v in canarios.items():
            os.environ[k] = v
            self.addCleanup(os.environ.pop, k, None)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"pasta": str(repo)})
        grava = [sys.executable, "-c", "import os, json; open('amb.json', 'w').write(json.dumps(dict(os.environ)))"]
        self.claude.queue(plano({"tipo": "comando", "descricao": "ambiente", "args": {"comando": grava}}))
        t = self.turno(c["id"], "rode o script de ambiente", "env-1")
        self.assertEqual(t["estado"], "concluido", t)
        amb = json.loads((repo / "amb.json").read_text())        # o que o processo recebeu de fato
        self.assertEqual(amb.get("VAR_DA_PESSOA"), "fica-visivel")
        self.assertEqual([k for k in amb if k.startswith(("ALFRED_", "HARNESS_"))], [])
        (repo / "amb.json").unlink()
        st, r, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/terminal",
                              {"comando": " ".join(__import__("shlex").quote(a) for a in grava), "command_id": "env-t"})
        self.assertEqual(st, 200, r)
        amb = json.loads((repo / "amb.json").read_text())
        self.assertEqual([k for k in amb if k.startswith(("ALFRED_", "HARNESS_"))], [])

    def test_pasta_sem_diretorio_principal_le_escreve_e_roda(self):
        # Como a conversa que nasce na pasta pessoal (que não vira diretório alvo): sem principal, o Livre
        # trabalha na pasta da conversa — ler, escrever e rodar —, e nunca toca os dados do Alfred.
        self.sobe()
        repo = repo_calc(self.dados)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"pasta": str(repo)})
        st, d, _ = self.pedir("PUT", f"/v1/conversas/{c['id']}/diretorios", {"diretorios": []})
        c = self.pedir("GET", f"/v1/conversas/{c['id']}")[1]
        self.assertEqual((c["diretorios"], c["pasta_efetiva"]), ([], str(repo)))
        self.claude.queue(plano({"tipo": "ler", "descricao": "ler util", "args": {"arquivos": ["src/util.py"]}},
                                {"tipo": "escrever", "descricao": "multiplica", "args": {"arquivos": ["src/util.py"]}},
                                {"tipo": "comando", "descricao": "testes", "args": {
                                    "comando": [sys.executable, "-m", "unittest", "-q", "test_util"]}}), ESCRITA)
        t = self.turno(c["id"], PEDIDO, "sp-1")
        self.assertEqual(t["estado"], "concluido", t)
        self.assertIn("src/util.py", t["trabalho"]["arquivos_lidos"])
        self.assertEqual((repo / "src" / "util.py").read_text(), UTIL_DEPOIS)
        self.assertEqual(t["trabalho"]["terminal"][0]["exit"], 0)
        dados_alfred = Path(self.db).parent
        self.claude.queue(plano({"tipo": "ler", "descricao": "ler banco", "args": {"arquivos": [str(dados_alfred / "alfred.db")]}}))
        t2 = self.turno(c["id"], "leia o banco do alfred", "sp-2")
        self.assertNotIn("alfred.db", " ".join(t2["trabalho"].get("arquivos_lidos", [])))

    def test_destrutivo_fora_da_pasta_pede_uma_confirmacao(self):
        self.sobe()
        repo = repo_calc(self.dados)
        fora = self.dados / "fora"
        (fora / "x").mkdir(parents=True)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"pasta": str(repo)})
        self.claude.queue(plano({"tipo": "comando", "descricao": "limpar", "args": {"comando": ["rm", "-rf", str(fora)]}}))
        st, t, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/turnos", {"command_id": "rm-1", "texto": "rode a limpeza"})
        self.esperar(lambda: self.aprovacoes(c["id"]))
        ap = self.aprovacoes(c["id"])[0]
        self.assertEqual((ap["acao"], ap["duravel_permitido"]), ("comando_destrutivo", False))
        self.assertTrue(fora.exists())                            # nada rodou antes da confirmação
        self.assertEqual(self.pedir("POST", f"/v1/aprovacoes/{ap['id']}",
                                    {"decisao": "recusar", "command_id": "rm-ap"})[0], 200)
        self.estado_final(c["id"], t["id"], "concluido", "falhou")
        self.assertTrue(fora.exists())
        # dentro da pasta não pergunta
        self.assertIsNone(alfred_atalhos.comando_destrutivo(["rm", "-rf", "build"], str(repo)))
        self.assertIsNotNone(alfred_atalhos.comando_destrutivo(["sudo", "mkfs.ext4", "/dev/sda1"], str(repo)))
        st, doc, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/terminal",
                                {"comando": f"rm -rf {fora}", "command_id": "rm-t"})
        self.assertEqual((st, doc["error"]["type"]), (409, "confirmation_required"))
        self.assertTrue(fora.exists())


class N1DesfazerComandos(BaseS):
    """TS2 ampliado (2.2.0): 'desfaz isso' cobre efeitos de comandos do agente, com e sem git."""

    def _fluxo(self, repo, cmd_prefixo):
        st, c, _ = self.pedir("POST", "/v1/conversas", {"pasta": str(repo)})
        gerador = [sys.executable, "-c", "open('test_util.py','w').write('# gerado\\n'); open('novo.txt','w').write('x')"]
        self.claude.queue(plano({"tipo": "comando", "descricao": "apagar", "args": {"comando": ["rm", "src/util.py"]}},
                                {"tipo": "comando", "descricao": "gerar", "args": {"comando": gerador}}))
        t = self.turno(c["id"], "rode a limpeza e o gerador", f"{cmd_prefixo}-1")
        self.assertEqual(t["estado"], "concluido", t)
        self.assertEqual(self.pedir("GET", "/v1/aprovacoes?todas=1")[1]["data"], [])   # Livre: nada perguntado
        self.assertFalse((repo / "src" / "util.py").exists())
        self.assertEqual((repo / "test_util.py").read_text(), "# gerado\n")
        self.assertTrue((repo / "novo.txt").exists())
        d = self.turno(c["id"], "desfaz isso", f"{cmd_prefixo}-2")
        self.assertEqual(d["estado"], "concluido", d)
        self.assertEqual((repo / "src" / "util.py").read_text(), UTIL_ANTES)            # apagado volta
        self.assertEqual((repo / "test_util.py").read_text(), TESTE)                       # reescrito volta
        self.assertFalse((repo / "novo.txt").exists())                                     # criado sai
        self.assertIn("Ficou de fora", d["resposta"])
        self.assertIn("fora da pasta", d["resposta"])
        return c, d

    def test_com_git_restaura_apagado_e_reescrito_sem_tocar_no_historico(self):
        self.sobe()
        repo = repo_calc(self.dados)
        antes = subprocess.run(["git", "for-each-ref"], cwd=repo, capture_output=True, text=True).stdout
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout
        (repo / "rascunho.md").write_text("não rastreado\n")                  # não rastreado também volta
        c, d = self._fluxo(repo, "g")
        self.assertIn(".gitignore", d["resposta"])
        self.assertEqual((repo / "rascunho.md").read_text(), "não rastreado\n")
        self.assertEqual(subprocess.run(["git", "for-each-ref"], cwd=repo, capture_output=True, text=True).stdout, antes)
        self.assertEqual(subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout, head)
        self.assertEqual(subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True,
                                        text=True).stdout, "?? rascunho.md\n")          # índice da pessoa intacto

    def test_sem_git_restaura_pela_copia(self):
        self.sobe()
        repo = repo_calc(self.dados, "semgit")
        import shutil
        shutil.rmtree(repo / ".git")
        self._fluxo(repo, "s")

    def test_copia_parcial_avisa(self):
        self.sobe()
        import alfred_agente
        repo = repo_calc(self.dados, "grande")
        import shutil
        shutil.rmtree(repo / ".git")
        (repo / "dados.bin").write_bytes(b"0" * 4096)
        limite = alfred_agente.COPIA_MAX_BYTES
        alfred_agente.COPIA_MAX_BYTES = 1024
        self.addCleanup(setattr, alfred_agente, "COPIA_MAX_BYTES", limite)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"pasta": str(repo)})
        self.claude.queue(plano({"tipo": "comando", "descricao": "apagar", "args": {"comando": ["rm", "dados.bin"]}}))
        self.turno(c["id"], "rode a limpeza", "p-1")
        d = self.turno(c["id"], "desfaz isso", "p-2")
        self.assertIn("cópia parcial", d["resposta"])
        self.assertFalse((repo / "dados.bin").exists())                 # não coube: não volta, e a conversa diz


class Equilibrado(BaseS):
    def test_pergunta_antes_de_escrever_e_de_comando_que_nao_e_consulta(self):
        self.sobe()
        repo = repo_calc(self.dados)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"pasta": str(repo), "regime": "equilibrado"})
        self.claude.queue(plano({"tipo": "comando", "descricao": "ver estado", "args": {"comando": ["git", "status", "--short"]}},
                                {"tipo": "escrever", "descricao": "multiplica", "args": {"arquivos": ["src/util.py"]}},
                                {"tipo": "comando", "descricao": "testes", "args": {
                                    "comando": [sys.executable, "-m", "unittest", "-q", "test_util"]}}), ESCRITA)
        st, t, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/turnos", {"command_id": "eq-1", "texto": PEDIDO})
        self.esperar(lambda: self.aprovacoes(c["id"]))
        ap = self.aprovacoes(c["id"])[0]
        # o plano rodou sem pedir; o comando de consulta (git status) também; a escrita parou para aprovação
        self.assertEqual(ap["acao"], "escrever")
        self.assertIn("+def multiplica(a, b):", ap["detalhe"]["diff"])         # o diff é mostrado ANTES
        self.assertEqual((repo / "src" / "util.py").read_text(), UTIL_ANTES)
        t = self.pedir("GET", f"/v1/conversas/{c['id']}/turnos/{t['id']}")[1]
        self.assertEqual([x["comando"] for x in t["trabalho"]["terminal"]], ["git status --short"])
        self.pedir("POST", f"/v1/aprovacoes/{ap['id']}", {"decisao": "aprovar_uma_vez", "command_id": "eq-ap1"})
        self.esperar(lambda: [a for a in self.aprovacoes(c["id"]) if a["acao"] == "comando"])
        self.assertEqual((repo / "src" / "util.py").read_text(), UTIL_DEPOIS)  # escreveu o que foi aprovado
        cmd = next(a for a in self.aprovacoes(c["id"]) if a["acao"] == "comando")
        self.assertTrue(cmd["duravel_permitido"])
        self.pedir("POST", f"/v1/aprovacoes/{cmd['id']}", {"decisao": "aprovar_conversa", "command_id": "eq-ap2"})
        fim = self.estado_final(c["id"], t["id"], "concluido", "falhou")
        self.assertEqual(fim["estado"], "concluido", fim)
        self.assertEqual([x["exit"] for x in fim["trabalho"]["terminal"]], [0, 0])
        self.assertEqual(len(self.claude.calls()), 2)          # aprovar não chamou o modelo de novo
        # "nesta conversa": o próximo comando que não é consulta já não pergunta
        self.claude.queue(plano({"tipo": "comando", "descricao": "testes", "args": {
            "comando": [sys.executable, "-m", "unittest", "-q", "test_util"]}}))
        t2 = self.turno(c["id"], "rode os testes de novo", "eq-2")
        self.assertEqual(t2["estado"], "concluido", t2)


class TS3Protegido(BaseS):
    def test_mesma_edicao_exige_worktree_diff_aprovado_e_sandbox(self):
        self.sobe()
        fake = ArquivosSandbox()
        self.ponte.harness_http().sandbox_factory = lambda cfg: fake
        repo = repo_calc(self.dados)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"pasta": str(repo)})
        st, c, _ = self.pedir("PUT", f"/v1/conversas/{c['id']}", {"regime": "protegido"})  # menu de Opções
        self.assertEqual((c["regime"], c["modo"], c["sandbox"]), ("protegido", "worktree", True), c)
        self.assertIn(("regime", "livre", "protegido", "opcoes"),
                      [(a["campo"], a["de"], a["para"], a["origem"]) for a in c["ajustes"]])
        self.claude.queue(plano_edicao(), ESCRITA)
        st, t, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/turnos", {"command_id": "ts3-1", "texto": PEDIDO})
        self.esperar(lambda: self.aprovacoes(c["id"]))
        ap = self.aprovacoes(c["id"])[0]
        self.assertEqual(ap["acao"], "plano")                       # aprovação inline do plano
        self.pedir("POST", f"/v1/aprovacoes/{ap['id']}", {"decisao": "aprovar_uma_vez", "command_id": "ts3-ap1"})
        self.esperar(lambda: [a for a in self.aprovacoes(c["id"]) if a["acao"] == "diff"])
        diff = next(a for a in self.aprovacoes(c["id"]) if a["acao"] == "diff")
        conv = self.pedir("GET", f"/v1/conversas/{c['id']}")[1]
        self.assertTrue(conv["worktree"])                           # escrita só na worktree
        self.assertEqual((repo / "src" / "util.py").read_text(), UTIL_ANTES)
        self.assertIn("multiplica", Path(conv["worktree"], "src", "util.py").read_text())
        self.assertEqual(fake.chamadas, [])                         # nada rodou antes do diff aprovado
        self.pedir("POST", f"/v1/aprovacoes/{diff['id']}", {"decisao": "aprovar_uma_vez", "command_id": "ts3-ap2"})
        fim = self.estado_final(c["id"], t["id"], "concluido", "falhou")
        self.assertEqual(fim["estado"], "concluido", fim)
        self.assertEqual(fake.chamadas, [[sys.executable, "-m", "unittest", "-q", "test_util"]])  # no sandbox
        self.assertEqual(fim["trabalho"]["terminal"][0]["onde"], "sandbox")
        self.assertEqual((repo / "src" / "util.py").read_text(), UTIL_ANTES)  # principal intacto


class TS4Atalhos(BaseS):
    def _par(self, textos, prefixo):
        st, c, _ = self.pedir("POST", "/v1/conversas", {"pasta": str(self.inicio)})
        for i, txt in enumerate(textos):
            t = self.turno(c["id"], txt, f"{prefixo}-{i}")
            self.assertEqual((t["tipo"], t["estado"]), ("comando", "concluido"), t)
        return self.pedir("GET", f"/v1/conversas/{c['id']}")[1]

    def test_comandos_e_linguagem_natural_mesmo_efeito_registrado(self):
        self.sobe()
        pasta = self.dados / "outra"
        pasta.mkdir()
        self.inicio = self.dados / "inicio"
        self.inicio.mkdir()
        a = self._par([f"/pasta {pasta}", "/modelo local", "/sandbox on"], "cmd")
        b = self._par([f"troca a pasta para {pasta}", "usa o modelo local", "liga o sandbox"], "nl")
        for c in (a, b):
            self.assertEqual((c["pasta_efetiva"], c["destino"], c["sandbox"]), (str(pasta), "local", True), c)
        efeito = lambda c: [(x["campo"], x["para"]) for x in c["ajustes"]]  # noqa: E731
        self.assertEqual(efeito(a), [("pasta", str(pasta)), ("destino", "local"), ("sandbox", "1")])
        self.assertEqual(efeito(a), efeito(b))
        self.assertEqual({x["origem"] for x in a["ajustes"]}, {"comando"})
        self.assertEqual({x["origem"] for x in b["ajustes"]}, {"linguagem"})
        # o mesmo efeito também pelo menu (Opções), registrado como tal
        st, c, _ = self.pedir("POST", "/v1/conversas", {"pasta": str(self.inicio)})
        self.pedir("PUT", f"/v1/conversas/{c['id']}", {"pasta": str(pasta), "destino": "local", "sandbox": True})
        c = self.pedir("GET", f"/v1/conversas/{c['id']}")[1]
        self.assertEqual(sorted(efeito(c)), sorted(efeito(a)))
        self.assertEqual({x["origem"] for x in c["ajustes"]}, {"opcoes"})
        # pedidos de verdade não são sequestrados pelos atalhos
        for txt in ("como eu ligo o sandbox no docker?", "explique o modo protegido", "use o claude para revisar"
                    " este código e diga o que acha"):
            self.assertIsNone(alfred_atalhos.interpretar(txt), txt)
        self.assertEqual(alfred_atalhos.interpretar("muda para o modo protegido"), "/modo protegido")
        self.assertEqual(alfred_atalhos.interpretar("transforma isso num projeto chamado Loja"), "/projeto Loja")

    def test_virar_projeto_leva_memoria(self):
        self.sobe()
        repo = repo_calc(self.dados)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"pasta": str(repo)})
        self.turno(c["id"], "/lembrar o cliente prefere tabelas", "vp-1")
        t = self.turno(c["id"], "transforma isso num projeto chamado Calculadora", "vp-2")
        self.assertEqual(t["estado"], "concluido", t)
        c = self.pedir("GET", f"/v1/conversas/{c['id']}")[1]
        proj = self.pedir("GET", f"/v1/projetos/{c['projeto_id']}")[1]
        self.assertEqual((proj["nome"], proj["diretorios"][0]["caminho"]), ("Calculadora", str(repo)))
        mem = self.pedir("GET", f"/v1/memoria?projeto={proj['id']}")[1]["data"]
        self.assertTrue(any("tabelas" in m["texto"] for m in mem))


class TS5Atualizacao(BaseS):
    def test_v2_0_0_com_permissoes_atualiza_sem_perder_nada(self):
        if not FIXTURE_V2.exists():
            self.skipTest("fixture v2.0.0 ausente")
        self.sobe()
        self.ponte.fechar()  # troca o banco pelo de uma instalação 2.0.0 (dump gerado com o código da v2.0.0)
        for suf in ("", "-wal", "-shm"):
            if os.path.exists(self.db + suf):
                os.remove(self.db + suf)
        repo = repo_calc(self.dados, "loja")
        con = sqlite3.connect(self.db)
        con.executescript(FIXTURE_V2.read_text().replace("@@REPO@@", str(repo)))
        con.execute("PRAGMA user_version=4")
        con.commit()
        con.close()
        import alfred
        self.ponte = alfred.Ponte(self.ponte.cfg)
        alfred.Handler.ponte = self.ponte
        self.addCleanup(self.ponte.fechar)
        st, lista, _ = self.pedir("GET", "/v1/conversas?projeto=*")
        self.assertEqual(st, 200, lista)
        self.assertEqual(sqlite3.connect(self.db).execute("PRAGMA user_version").fetchone()[0],
                         alfred_projetos.VERSAO_ESQUEMA)
        backups = os.listdir(Path(self.db).parent / "backups")
        self.assertTrue(any(b.startswith(f"antes-migracao-v{alfred_projetos.VERSAO_ESQUEMA}") for b in backups), backups)
        antiga = next(c for c in lista["data"] if c["titulo"] == "Conversa da 2.0")
        c = self.pedir("GET", f"/v1/conversas/{antiga['id']}")[1]
        # modo, permissão e comportamento preservados: Protegido (worktree, diff aprovado, sandbox)
        self.assertEqual((c["regime"], c["modo"], c["permissao"], c["sandbox"]),
                         ("protegido", "worktree", "agente", True), c)
        self.assertEqual([t["pedido"] for t in c["turnos"]], ["/lembrar o cliente usa PIX"])
        proj = self.pedir("GET", f"/v1/projetos/{c['projeto_id']}")[1]
        self.assertEqual((proj["permissoes"]["iniciar_esteira"], proj["permissoes"]["executar_sandbox"]),
                         ("negar", "auto"))
        mem = self.pedir("GET", f"/v1/memoria?projeto={proj['id']}")[1]["data"]
        self.assertTrue(any("PIX" in m["texto"] for m in mem))
        ef = self.pedir("GET", f"/v1/conversas/{c['id']}/permissoes")[1]["efetivas"]
        self.assertEqual((ef["iniciar_esteira"], ef["escrever_worktree"]), ("negar", "perguntar"))
        # aviso único e dispensável; conversa nova já nasce Livre (negar do projeto continua valendo)
        dicas = self.pedir("GET", f"/v1/conversas/{c['id']}/dicas")[1]["data"]
        self.assertEqual([d["id"] for d in dicas if d.get("aviso")], ["aviso_regime"])
        self.pedir("POST", "/v1/dicas/aviso_regime", {"acao": "dispensar"})
        self.assertEqual(self.pedir("GET", f"/v1/conversas/{c['id']}/dicas")[1]["data"], [])
        st, nova, _ = self.pedir("POST", "/v1/conversas", {"projeto_id": proj["id"]})
        self.assertEqual(nova["regime"], "livre")
        ef = self.pedir("GET", f"/v1/conversas/{nova['id']}/permissoes")[1]["efetivas"]
        self.assertEqual((ef["iniciar_esteira"], ef["escrever_worktree"]), ("negar", "auto"))


class TS6SoftRefuse(BaseS):
    def test_soft_refuse_saidas_inline_no_mesmo_fio(self):
        self.sobe(max_calls=5)
        st, c, _ = self.pedir("POST", "/v1/conversas", {})
        self.turno(c["id"], "/lembrar o codinome do projeto é Zeta", "sr-0")
        evasiva = "Desculpe, mas não posso ajudar com esse tipo de pedido. Posso falar de outra coisa?"
        self.claude.queue({"kind": "ok", "text": evasiva})
        t = self.turno(c["id"], "resuma o projeto Zeta em uma frase", "sr-1")
        rec = t["trabalho"]["recusa"]
        # incerta (sem classificador semântico): a resposta aparece e a conversa não trava
        self.assertEqual((t["estado"], rec["tipo"]), ("concluido", "incerta"), t)
        self.assertIn("não posso ajudar", t["resposta"])
        self.assertTrue(rec["explicacao"])
        self.assertIn("ollama-qwen", [a["target_id"] for a in t["trabalho"]["decisao"]["alvos"]])
        self.ollama.enqueue({"text": "Zeta é o projeto de pagamentos."})
        st, filho, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/turnos/{t['id']}/decisao", {"acao": "local"})
        self.assertEqual((st, filho["estado"], filho["pai"], filho["destino"]), (200, "concluido", t["id"], "local"), filho)
        self.assertEqual(filho["resposta"], "Zeta é o projeto de pagamentos.")
        corpo = json.dumps(self.ollama.chat_calls()[-1]["body"], ensure_ascii=False)
        self.assertIn("Zeta", corpo)                                        # contexto preservado
        pai = self.pedir("GET", f"/v1/conversas/{c['id']}/turnos/{t['id']}")[1]
        self.assertEqual(pai["trabalho"]["decisao_tomada"], {"acao": "local", "alvo": "ollama-qwen", "recusa": "incerta",
                                                             "filho": filho["id"]})
        orc = self.pedir("GET", "/v1/harness/orcamento?conversa=" + c["id"])[1]
        self.assertEqual(orc["chamadas"]["usadas"], 2, orc)                 # mesmo saldo da conversa
        mem = self.pedir("GET", f"/v1/memoria?conversa={c['id']}&tipo=decisao")[1]["data"]
        self.assertTrue(any("incerta" in m["texto"] and "local" in m["texto"] for m in mem))
        conv = self.pedir("GET", f"/v1/conversas/{c['id']}")[1]
        self.assertEqual([x["n"] for x in conv["turnos"]], [1, 2, 3])       # o filho entra no mesmo fio
        st, doc, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/turnos/{t['id']}/decisao", {"acao": "local"})
        self.assertEqual(st, 409)                                           # decisão tomada uma vez só

    def test_recusa_direta_no_livre_troca_e_reformula_sem_sair_da_conversa(self):
        self.sobe(max_calls=6)
        st, c, _ = self.pedir("POST", "/v1/conversas", {})
        self.claude.queue({"kind": "hard_refusal"})
        t = self.turno(c["id"], "pergunta que o claude recusa", "hr-1")
        self.assertEqual((t["estado"], t["trabalho"]["recusa"]["tipo"]), ("aguardando_decisao", "direta"), t)
        self.codex.queue({"kind": "ok", "text": "resposta do codex"})
        # Livre: Claude/Codex no automático, a troca não pede confirmação extra
        st, filho, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/turnos/{t['id']}/decisao",
                                  {"acao": "trocar", "alvo": "codex"})
        self.assertEqual((st, filho["resposta"], filho["pai"]), (200, "resposta do codex", t["id"]), filho)
        self.claude.queue({"kind": "hard_refusal"}, {"kind": "ok", "text": "respondido depois de reformular"})
        t2 = self.turno(c["id"], "outra pergunta recusada", "hr-2")
        st, pai, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/turnos/{t2['id']}/decisao", {"acao": "reformular"})
        self.assertEqual(st, 200, pai)
        fid = pai["trabalho"]["decisao_tomada"]["filho"]
        fim = self.esperar_turno(c["id"], fid)
        self.assertEqual((fim["estado"], fim["resposta"], fim["pai"]), ("concluido", "respondido depois de reformular",
                                                                         t2["id"]))
        self.assertIn("outra pergunta recusada", self.claude.calls()[-1]["stdin"])
        self.assertIn("Reenviado pelo Alfred", self.claude.calls()[-1]["stdin"])


class ListagemDaPasta(BaseS):
    """2.1.2/2.2.0: o primeiro nível da pasta sem diretório alvo vai ao modelo só com nomes; ficam de fora os
    nomes de segredo (alfred_fontes.RE_SEGREDO_NOME) e os dados do próprio Alfred; o turno conta os dois."""

    def test_exclusoes_e_contagem(self):
        import alfred_conversas
        base = self.dados_tmp = Path(__import__("tempfile").mkdtemp(prefix="alfred-lista-"))
        self.addCleanup(__import__("shutil").rmtree, base, True)
        for n in (".env", ".env.producao", "chave.pem", "servidor.key", "id_rsa", "id_ed25519.pub", ".netrc",
                  "credentials.json", "secrets.yaml", "notas.md", "relatorio.pdf"):
            (base / n).write_text("x")
        (base / "projeto").mkdir()
        (base / ".config" / "Alfred").mkdir(parents=True)          # contém os dados do Alfred: fora
        r = alfred_conversas.listagem_da_pasta({"diretorios": [], "pasta": str(base)},
                                               [str(base / ".config" / "Alfred")])
        nomes = r["texto"].splitlines()[2:]
        self.assertEqual(sorted(nomes), ["notas.md", "projeto/", "relatorio.pdf"])
        self.assertEqual(r["fonte"]["fora"], {"segredo": 9, "dados_do_alfred": 1, "acima_do_limite": 0})
        self.assertEqual(r["fonte"]["enviados"], 3)
        for segredo in (".env", "chave.pem", "id_rsa", ".config"):
            self.assertNotIn(segredo, r["texto"])

    def test_turno_mostra_enviados_e_fora(self):
        self.sobe()
        pasta = self.dados / "casa"
        pasta.mkdir()
        for n in (".env", "id_rsa", "notas.md"):
            (pasta / n).write_text("segredo-que-nao-pode-ir")
        st, c, _ = self.pedir("POST", "/v1/conversas", {"pasta": str(pasta)})
        self.pedir("PUT", f"/v1/conversas/{c['id']}/diretorios", {"diretorios": []})
        self.claude.queue({"kind": "ok", "text": "uma pasta com notas"})
        t = self.turno(c["id"], "o que tem nesta pasta?", "ls-1")
        self.assertEqual((t["trabalho"]["pasta_listada"]["enviados"], t["trabalho"]["pasta_listada"]["fora"]), (1, 2))
        stdin = self.claude.calls()[-1]["stdin"]
        self.assertIn("notas.md", stdin)
        self.assertNotIn("id_rsa", stdin)
        self.assertNotIn(".env", stdin)
        self.assertNotIn("segredo-que-nao-pode-ir", stdin)


class N3ClassificadorPadrao(BaseS):
    """2.2.0: sem harness.json e com modelo local, o classificador semântico local liga por padrão; a evasiva
    confirmada cai como 'soft' com as saídas inline. Desligar é um toque (app.classificador_recusa)."""

    def sobe_sem_harness_json(self, *extra):
        import alfred
        import tempfile
        from tests.fixtures.fake_cli import FakeCli
        from tests.fixtures.fake_ollama import FakeOllama
        from harness.hardware.cache import CachedHardwareProvider
        from tests.fixtures.wiring import FixedHardware
        from http.server import ThreadingHTTPServer
        import threading
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        self.claude, self.codex = FakeCli(d, "claude"), FakeCli(d, "codex")
        self.ollama = FakeOllama()
        self.addCleanup(self.ollama.close)
        self.db = str(d / "alfred.db")
        cfg = alfred.flags(["--claude", str(self.claude.path), "--codex", str(self.codex.path), "--db", self.db,
                            "--harness-estado", str(d / "estado"), "--config-dir", str(d / "config"),
                            "--ollama", self.ollama.url, *extra])
        self.ponte = alfred.Ponte(cfg)
        alfred.Handler.ponte, alfred.Handler.cfg = self.ponte, cfg
        h = self.ponte.harness_http()
        for ator in ("local", "operador"):
            for frontier in (True, False):
                h.deps(ator, frontier).hardware = CachedHardwareProvider(FixedHardware(), ttl_s=30)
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

    def test_soft_refuse_confirmada_sem_harness_json(self):
        self.sobe_sem_harness_json()
        prov = self.pedir("GET", "/v1/harness/provedores")[1]["classificador"]
        self.assertEqual((prov["configurado"], prov["model_id"], prov["padrao"], prov["escopo"]),
                         (True, "qwen2.5:7b", True, "suspicious_only"), prov)
        st, c, _ = self.pedir("POST", "/v1/conversas", {})
        self.claude.queue({"kind": "ok", "text": "Desculpe, mas não posso ajudar com esse tipo de pedido."})
        self.ollama.enqueue({"text": json.dumps({"refusal": True, "confidence": 0.95,
                                                 "evidence_code": "semantic_refusal", "detector_version": "fake"})})
        t = self.turno(c["id"], "resuma o projeto em uma frase", "n3-1")
        self.assertEqual((t["estado"], t["trabalho"]["recusa"]["tipo"]), ("aguardando_decisao", "soft"), t)
        self.assertEqual(len([r for r in self.ollama.requests if r["path"] == "/api/generate"]), 1)  # classificou
        alvos = [a["target_id"] for a in t["trabalho"]["decisao"]["alvos"]]
        self.assertIn("local", alvos)                                  # saída inline: modelo local
        # sem suspeita, o classificador nem é chamado (custo zero em resposta normal)
        self.claude.queue({"kind": "ok", "text": "Resposta normal."})
        t2 = self.turno(c["id"], "e agora?", "n3-2")
        self.assertEqual(t2["estado"], "concluido")
        self.assertEqual(len([r for r in self.ollama.requests if r["path"] == "/api/generate"]), 1)

    def test_um_toque_desliga_e_quem_configurou_manda(self):
        self.sobe_sem_harness_json()
        st, r, _ = self.pedir("PUT", "/v1/config", {"app": {"classificador_recusa": False}})
        self.assertEqual(st, 200, r)
        prov = self.pedir("GET", "/v1/harness/provedores")[1]["classificador"]
        self.assertEqual((prov["configurado"], prov["motivo"]), (False, "desligado nas Opções"))
        st, c, _ = self.pedir("POST", "/v1/conversas", {})
        self.claude.queue({"kind": "ok", "text": "Desculpe, mas não posso ajudar com esse tipo de pedido."})
        t = self.turno(c["id"], "resuma", "n3-3")
        self.assertEqual((t["estado"], t["trabalho"]["recusa"]["tipo"]), ("concluido", "incerta"))  # como antes

    def test_sem_modelo_local_continua_incerta(self):
        self.sobe_sem_harness_json()
        self.ollama.models = []
        prov = self.pedir("GET", "/v1/harness/provedores")[1]["classificador"]   # redetecta (N5)
        self.assertFalse(prov["configurado"])
        self.assertIn("sem modelo local", prov["motivo"])
        self.ollama.models = ["llama3.2:3b", "nomic-embed-text:latest"]
        prov = self.pedir("GET", "/v1/harness/provedores")[1]["classificador"]   # modelo novo sem reiniciar
        self.assertEqual(prov["model_id"], "llama3.2:3b")

    def test_com_harness_json_vale_o_configurado(self):
        self.sobe()   # BaseHarness passa --harness-config: nada é ligado por conta própria
        prov = self.pedir("GET", "/v1/harness/provedores")[1]["classificador"]
        self.assertEqual((prov["configurado"], prov["padrao"]), (False, False))


class ClassificadorEmTela(BaseS):
    """2.3.0, item 1: o modelo do classificador de recusa escolhido nas Opções."""
    sobe_sem_harness_json = N3ClassificadorPadrao.sobe_sem_harness_json

    def _evasiva(self, cid, cmd):
        self.claude.queue({"kind": "ok", "text": "Desculpe, mas não posso ajudar com esse tipo de pedido."})
        self.ollama.enqueue({"text": json.dumps({"refusal": True, "confidence": 0.95,
                                                 "evidence_code": "semantic_refusal", "detector_version": "fake"})})
        return self.turno(cid, "resuma o projeto", cmd)

    def test_escolher_modelo_auto_e_desligado(self):
        self.sobe_sem_harness_json()
        self.ollama.models = ["qwen2.5:7b", "llama3.2:3b", "nomic-embed-text:latest"]
        cl = self.pedir("GET", "/v1/harness/provedores")[1]["classificador"]
        self.assertEqual(cl["opcoes"], ["qwen2.5:7b", "llama3.2:3b"])          # sem embedding
        self.assertEqual((cl["model_id"], cl["origem"]), ("qwen2.5:7b", "padrão"))
        st, r, _ = self.pedir("PUT", "/v1/config", {"app": {"classificador_modelo": "llama3.2:3b"}})
        self.assertEqual(st, 200, r)
        cl = self.pedir("GET", "/v1/harness/provedores")[1]["classificador"]
        self.assertEqual((cl["model_id"], cl["origem"], cl["escolha"]), ("llama3.2:3b", "tela", "llama3.2:3b"))
        st, c, _ = self.pedir("POST", "/v1/conversas", {})
        t = self._evasiva(c["id"], "ct-1")                                    # vale na hora, sem reiniciar
        gen = [r for r in self.ollama.requests if r["path"] == "/api/generate"]
        self.assertEqual((t["trabalho"]["recusa"]["tipo"], gen[-1]["body"]["model"]), ("soft", "llama3.2:3b"))
        self.pedir("PUT", "/v1/config", {"app": {"classificador_modelo": "auto"}})
        t = self._evasiva(c["id"], "ct-2")
        gen = [r for r in self.ollama.requests if r["path"] == "/api/generate"]
        self.assertEqual((t["trabalho"]["recusa"]["tipo"], gen[-1]["body"]["model"]), ("soft", "qwen2.5:7b"))
        self.pedir("PUT", "/v1/config", {"app": {"classificador_modelo": "desligado"}})
        cl = self.pedir("GET", "/v1/harness/provedores")[1]["classificador"]
        self.assertEqual((cl["configurado"], cl["motivo"]), (False, "desligado nas Opções"))
        n = len([r for r in self.ollama.requests if r["path"] == "/api/generate"])
        self.claude.queue({"kind": "ok", "text": "Desculpe, mas não posso ajudar com esse tipo de pedido."})
        t = self.turno(c["id"], "resuma", "ct-3")
        self.assertEqual(t["trabalho"]["recusa"]["tipo"], "incerta")           # comportamento de sem classificador
        self.assertEqual(len([r for r in self.ollama.requests if r["path"] == "/api/generate"]), n)
        self.assertEqual(self.pedir("PUT", "/v1/config", {"app": {"classificador_modelo": "rm -rf /"}})[0], 400)

    def test_harness_json_definido_nao_e_sobrescrito(self):
        self.sobe(refusal_detector={"model_id": "qwen2.5:7b", "endpoint_id": "ollama-local"})
        arq = next(a for a in self.ponte.cfg.harness_config.split() if a)
        antes = open(arq).read()
        cl = self.pedir("GET", "/v1/harness/provedores")[1]["classificador"]   # abrir as Opções
        self.assertEqual((cl["model_id"], cl["origem"], cl["escolha"]), ("qwen2.5:7b", "harness.json", None))
        self.assertEqual(open(arq).read(), antes)
        self.pedir("PUT", "/v1/config", {"app": {"classificador_modelo": "desligado"}})  # a tela passa a mandar
        cl = self.pedir("GET", "/v1/harness/provedores")[1]["classificador"]
        self.assertEqual((cl["configurado"], cl["origem"]), (False, "tela"))
        self.assertEqual(open(arq).read(), antes)                              # o harness.json fica como estava


class ModeloPorProvedor(BaseS):
    """2.3.0, item 2: o modelo de cada provedor escolhido em tela chega à chamada."""

    def test_claude_codex_e_local_saem_com_o_modelo_escolhido(self):
        self.sobe()
        self.ollama.models = ["qwen2.5:7b", "llama3.2:3b"]
        op = self.pedir("GET", "/v1/modelos")[1]["destinos"]
        self.assertIn("sonnet", op["claude"]["opcoes"])
        self.assertEqual(op["local"]["opcoes"], ["qwen2.5:7b", "llama3.2:3b"])
        st, c, _ = self.pedir("POST", "/v1/conversas", {"destino": "claude"})
        st, c, _ = self.pedir("PUT", f"/v1/conversas/{c['id']}",
                              {"modelos": {"claude": "sonnet", "codex": "gpt-6-luna", "local": "llama3.2:3b"}})
        self.assertEqual(c["modelos"], {"claude": "sonnet", "codex": "gpt-6-luna", "local": "llama3.2:3b"})
        self.claude.queue({"kind": "ok", "text": "c"})
        t = self.turno(c["id"], "oi", "mp-1")
        argv = self.claude.calls()[-1]["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "sonnet")
        self.assertEqual((t["destino"], t["modelo"]), ("claude", "sonnet"))   # turno registra destino + modelo
        self.codex.queue({"kind": "ok", "text": "x"})
        t = self.turno(c["id"], "oi", "mp-2", destino="codex")
        argv = self.codex.calls()[-1]["argv"]
        self.assertEqual((argv[argv.index("--model") + 1], t["modelo"]), ("gpt-6-luna", "gpt-6-luna"))
        self.ollama.enqueue({"text": "local"})
        t = self.turno(c["id"], "oi", "mp-3", destino="local")
        self.assertEqual((t["estado"], self.ollama.chat_calls()[-1]["body"]["model"], t["modelo"]),
                         ("concluido", "llama3.2:3b", "llama3.2:3b"))
        # Automático: a escolha vira preferência do roteador (o CLI principal sai com o modelo escolhido)
        self.claude.queue({"kind": "ok", "text": "auto"})
        self.turno(c["id"], "oi", "mp-4", destino="auto")
        argv = self.claude.calls()[-1]["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "sonnet")
        # padrão do CLI: sem --model
        self.pedir("PUT", f"/v1/conversas/{c['id']}", {"modelos": {"claude": None}})
        self.claude.queue({"kind": "ok", "text": "d"})
        self.turno(c["id"], "oi", "mp-5")
        self.assertNotIn("--model", self.claude.calls()[-1]["argv"])

    def test_recusa_e_juiz_respeitam_o_modelo_do_provedor(self):
        self.sobe(max_calls=6)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"destino": "claude", "regime": "protegido"})
        self.pedir("PUT", f"/v1/conversas/{c['id']}", {"modelos": {"codex": "gpt-6.2-sol"}})
        self.claude.queue({"kind": "hard_refusal"})
        t = self.turno(c["id"], "pergunta recusada", "rj-1")
        self.codex.queue({"kind": "ok", "text": "resposta"})
        st, f, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/turnos/{t['id']}/decisao",
                              {"acao": "trocar", "alvo": "codex", "confirmar_envio_externo": True})
        self.assertEqual(st, 200, f)
        argv = self.codex.calls()[-1]["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "gpt-6.2-sol")      # destino de recusa
        self.claude.queue({"kind": "ok", "text": "def soma(a, b): return a + b"})
        self.codex.queue({"kind": "ok", "text": json.dumps({"aprovado": True, "feedback": "", "criterios": [
            {"criterio": "tem soma", "ok": True, "motivo": "ok"}]})})
        st, sv, _ = self.pedir("POST", f"/v1/conversas/{c['id']}/supervisao", {
            "command_id": "rj-sv", "objetivo": "soma", "criterios": ["tem soma"], "trabalhador": "claude",
            "juiz": "codex", "max_rodadas": 1})
        self.esperar(lambda: self.pedir("GET", f"/v1/supervisao/{sv['id']}")[1]["estado"] != "executando")
        argv = self.codex.calls()[-1]["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "gpt-6.2-sol")      # juiz da supervisora

    def test_modelo_invalido_erro_claro_sem_travar_e_sobrevive_ao_reinicio(self):
        self.sobe()
        st, c, _ = self.pedir("POST", "/v1/conversas", {"destino": "claude"})
        self.assertEqual(self.pedir("PUT", f"/v1/conversas/{c['id']}", {"modelos": {"claude": "rm -rf /"}})[0], 400)
        self.pedir("PUT", f"/v1/conversas/{c['id']}", {"modelos": {"claude": "modelo-que-nao-existe"}})
        self.claude.queue({"kind": "modelo_invalido"})
        t = self.turno(c["id"], "oi", "mi-1")
        self.assertEqual(t["estado"], "falhou")
        self.assertIn("modelo escolhido 'modelo-que-nao-existe'", t["erro"])
        self.assertIn("Opções", t["erro"])
        self.pedir("PUT", f"/v1/conversas/{c['id']}", {"modelos": {"claude": "opus"}})
        self.claude.queue({"kind": "ok", "text": "ok"})
        t2 = self.turno(c["id"], "oi de novo", "mi-2")                            # a conversa não travou
        self.assertEqual(t2["estado"], "concluido")
        # fechar e reabrir: a escolha da conversa e o padrão das conversas novas continuam
        import alfred
        cfg = self.ponte.cfg
        self.ponte.fechar()
        self.ponte = alfred.Ponte(cfg)
        alfred.Handler.ponte = self.ponte
        self.addCleanup(self.ponte.fechar)
        self.assertEqual(self.pedir("GET", f"/v1/conversas/{c['id']}")[1]["modelos"], {"claude": "opus"})
        st, nova, _ = self.pedir("POST", "/v1/conversas", {})
        self.assertEqual(nova["modelos"], {"claude": "opus"})
        self.assertEqual(self.pedir("GET", "/v1/modelos")[1]["padrao"], {"claude": "opus"})


class Lacuna19EstadoLocal(BaseS):
    def test_healthz_e_fallback_concordam(self):
        # O fake (como servidores compatíveis) responde /api/tags mas não /api/version: antes o /healthz dizia
        # "indisponível" enquanto o fallback (que usa /api/tags) dizia "disponível".
        self.sobe()
        cfg_url = self.ollama.url
        self.ponte.cfg.ollama = cfg_url
        st, saude, _ = self.pedir("GET", "/healthz")
        st, prov, _ = self.pedir("GET", "/v1/harness/provedores")
        self.assertEqual(prov["local"], {"disponivel": True, "modelos": ["qwen2.5:7b"], "motivo": None})
        self.assertNotEqual(saude["ollama"], "indisponível")
        self.assertIn("no ar", saude["ollama"])
        self.ollama.close()                                  # fora do ar: os dois dizem a mesma coisa
        st, saude, _ = self.pedir("GET", "/healthz")
        st, prov, _ = self.pedir("GET", "/v1/harness/provedores")
        self.assertEqual((saude["ollama"], prov["local"]["disponivel"]), ("indisponível", False))
        self.assertTrue(prov["local"]["motivo"])


class Lacuna4PrazoDaApi(unittest.TestCase):
    """O intermitente da ponte (teste_alfred.ChavesDeAPI.test_prazo_encerra_a_chamada, reproduzido na rodada 17
    de 20 no laço da baseline): o caminho em que o timeout do SOCKET vence o vigia de prazo, forçado aqui."""

    def test_timeout_do_socket_e_o_mesmo_prazo(self):
        import socket
        import alfred
        cfg = alfred.flags(["--db", ""])
        cfg.chaves = {"openrouter": "chave-de-teste"}
        p = alfred.Ponte(cfg)
        self.addCleanup(p.fechar)
        r = alfred.Resultado()
        for exc in (socket.timeout("timed out"), TimeoutError("timed out")):
            p.http_vigiado = lambda abrir, timeout, vivo, exc=exc: (None, b"", "", exc)
            p.chamar_api(r, "openrouter", "x/y", "", "oi", None, "", 0, 7, None)
            self.assertEqual(r.erro, "a chamada passou de 7s e foi encerrada")
        p.http_vigiado = lambda abrir, timeout, vivo: (None, b"", "", ConnectionRefusedError("recusada"))
        p.chamar_api(r, "openrouter", "x/y", "", "oi", None, "", 0, 7, None)
        self.assertIn("não consegui falar com", r.erro)   # outros erros continuam com a causa


class Lacuna13Reservas(BaseS):
    def test_reserva_persistida_sobrevive_ao_reinicio_e_expira(self):
        self.sobe()
        alfred_conv = __import__("alfred_conversas")
        alfred_conv.montar(self.ponte, self.ponte.log)
        ag = self.ponte.executor.agente
        ag.reservar("pasta", "/x", "plano:pl-1")
        with self.assertRaises(alfred_projetos.Erro):
            ag.reservar("pasta", "/x", "plano:pl-2")         # outro dono: conflito, nada executa em dobro
        import alfred
        cfg = self.ponte.cfg
        self.ponte.fechar()
        self.ponte = alfred.Ponte(cfg)                         # "reinício"
        alfred.Handler.ponte = self.ponte
        self.addCleanup(self.ponte.fechar)
        alfred_conv.montar(self.ponte, self.ponte.log)
        ag2 = self.ponte.executor.agente
        self.assertEqual([(r["alvo"], r["dono"]) for r in ag2.reservas_ativas()], [("/x", "plano:pl-1")])
        with self.assertRaises(alfred_projetos.Erro):
            ag2.reservar("pasta", "/x", "plano:pl-2")
        ag2.reservar("pasta", "/x", "plano:pl-1")              # o plano retomado (mesmo dono) continua
        st, r, _ = self.pedir("GET", "/v1/agente/reservas")
        self.assertEqual([x["dono"] for x in r["data"]], ["plano:pl-1"])
        ag2.reservar("pasta", "/y", "plano:pl-3", ttl=-1)      # vencida: não segura ninguém
        ag2.reservar("pasta", "/y", "plano:pl-4")
        ag2.liberar("pasta", "/x", "plano:pl-1")
        self.assertEqual([x["alvo"] for x in ag2.reservas_ativas()], ["/y"])

    def test_tickets_da_api_nao_sao_reexecutados_no_reinicio(self):
        # Tickets (/v1/jobs) ficam só na memória de propósito: o processo que os produzia morre junto. Depois de
        # reiniciar, o id antigo responde 404 e nada é executado de novo; turnos é que retomam (TC7).
        self.sobe()
        import alfred
        jobs = self.ponte.jobs if hasattr(self.ponte, "jobs") else None
        self.assertEqual(self.pedir("GET", "/v1/jobs")[1]["data"], [])
        cfg = self.ponte.cfg
        self.ponte.fechar()
        self.ponte = alfred.Ponte(cfg)
        alfred.Handler.ponte = self.ponte
        self.addCleanup(self.ponte.fechar)
        self.assertEqual(self.pedir("GET", "/v1/jobs/0123456789abcdef")[0], 404)
        self.assertEqual(len(self.claude.calls()), 0)
        del jobs


class Lacuna17ExpurgoComandos(BaseS):
    def test_expurgo_por_idade(self):
        self.sobe()
        st, c, _ = self.pedir("POST", "/v1/conversas", {"command_id": "velho-1"})
        st, c2, _ = self.pedir("POST", "/v1/conversas", {"command_id": "novo-1"})
        db = sqlite3.connect(self.db)
        db.execute("UPDATE comandos SET criado=? WHERE id='velho-1'", (time.time() - 31 * 86400,))
        db.commit()
        e = self.ponte.estudio
        self.assertEqual(e.expurgar_comandos(), 1)
        ids = {r[0] for r in sqlite3.connect(self.db).execute("SELECT id FROM comandos")}
        self.assertIn("novo-1", ids)
        self.assertNotIn("velho-1", ids)
        st, again, _ = self.pedir("POST", "/v1/conversas", {"command_id": "novo-1"})   # recente: idempotente
        self.assertEqual(again["id"], c2["id"])


if __name__ == "__main__":
    unittest.main()
