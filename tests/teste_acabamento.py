#!/usr/bin/env python3
# 2.3.4 — acabamento (docs/brief-acabamento.md): subprocesso de IA respeita o destino, resultado primeiro com o log
# recolhido, tempo real, prova com evidência e reconhecimento pela ferramenta, versão registrada, sem jargão, exit
# diferente de zero explicado, limpeza de resíduo e nada de banner no momento da vitória. Provedores e ferramentas
# falsos (o opencode falso lista skills como o real e deixa marca quando um modelo seria invocado).
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(AQUI, "..", "backend"))
from teste_tarefa_agente import EXEMPLO, PEDIDO, SKILL, BaseTA, escrita, passo, plano_json  # noqa: E402
import alfred_tarefa as tarefa  # noqa: E402
import alfred_versao  # noqa: E402

OPENCODE = """#!{py}
import glob, json, os, re, sys
a = sys.argv[1:]
if a[:2] == ["debug", "skill"]:
    out = []
    for f in sorted(glob.glob(os.path.expanduser("~/.config/opencode/skills/*/SKILL.md"))):
        m = re.search(r"^name:\\s*(\\S+)", open(f).read(), re.M)
        if m:
            out.append({{"name": m.group(1), "location": os.path.realpath(f)}})
    print(json.dumps(out, indent=2)); sys.exit(0)
if a[:1] == ["run"] or not a:
    open(os.path.expanduser("~/opencode-invocou-modelo"), "a").write(" ".join(a) + "\\n")
    print("resposta do modelo do opencode"); sys.exit(0)
print("1.18.35")
"""
JARGAO = ("produced_unchecked", "local_subagent", "frontier_cli", "nao_verificado", "[concluido]", "setup_required")


class BaseAcab(BaseTA):
    def preparar(self, destino="local", **kw):
        c = super().preparar(destino, **kw)
        oc = self.home / ".opencode" / "bin" / "opencode"
        oc.write_text(OPENCODE.format(py=sys.executable))
        oc.chmod(0o755)
        v = mock.patch.dict(os.environ, {"ALFRED_APP_VERSAO": alfred_versao.app_correspondente()})
        v.start()
        self.addCleanup(v.stop)
        return c

    def marca_opencode(self):
        return self.home / "opencode-invocou-modelo"

    def sem_jargao(self, t):
        visivel = (t.get("resposta") or "") + json.dumps(t["trabalho"].get("passos_log") or [], ensure_ascii=False)
        for x in JARGAO:
            self.assertNotIn(x, visivel)


class Item1SubprocessoDeIA(BaseAcab):
    def test_item1_so_local_nao_invoca_outra_ia_sem_escolha(self):
        self.preparar("local")
        self.ollama.enqueue({"text": plano_json(
            passo("comando", "Pedir ao opencode um resumo da pasta", comando=["opencode", "run", "resuma esta pasta"]))})
        t = self.enviar(PEDIDO, "a1-1")
        self.assertEqual(t["estado"], "falhou", t)
        self.assertFalse(self.marca_opencode().exists())                  # a outra IA não rodou
        self.assertEqual(self.externas(), 0)                                # e nada saiu pelo Alfred
        a = t["aviso"]
        self.assertEqual(a["tipo"], "ia_externa", a)
        self.assertIn("Só local", a["texto"])
        self.assertEqual([s["id"] for s in a["saidas"]], ["autorizar_ia", "pular", "encerrar"], a)
        reg = t["trabalho"]["subprocessos_ia"][-1]
        self.assertEqual((reg["executado"], reg["custo"]), (False, "desconhecido"))
        autorizar = next(s for s in a["saidas"] if s["id"] == "autorizar_ia")
        self.pedir("POST", f"/v1/conversas/{self.cid}/planos/{autorizar['retomar']['plano_id']}/retomar",
                   {"command_id": "a1-r", **autorizar["retomar"]})
        fim = self.esperar_turno(self.cid, t["id"])
        self.assertEqual(fim["estado"], "concluido", fim)
        self.assertTrue(self.marca_opencode().exists())                   # só depois da escolha explícita
        reg = fim["trabalho"]["subprocessos_ia"][-1]
        self.assertEqual((reg["executado"], reg["autorizado"], reg["destino"]),
                         (True, True, "pode sair do computador"))

    def test_item1_e_4_teste_por_outra_ia_nao_e_gerado_como_prova(self):
        self.preparar("auto")                                               # vale em qualquer destino
        self.claude.queue({"kind": "ok", "text": plano_json(
            passo("comando", "Testar a skill pelo opencode", comando=["opencode", "run", "use a skill ocr"]),
            passo("comando", "Testar com imagem pelo opencode", comando=["opencode", "run", "leia /x/teste.png"]))})
        t = self.enviar(PEDIDO, "a1b-1")
        self.assertEqual(t["estado"], "concluido", t)
        self.assertFalse(self.marca_opencode().exists())                   # nenhum dos dois rodou
        p1, p2 = t["trabalho"]["passos_log"][-2:]
        self.assertEqual(p1["estado"], "pulado")
        self.assertIn("não é teste de uso real", p1["explicacao"])
        self.assertEqual(p2["estado"], "não verificado")                    # prompt com caminho de imagem
        self.assertIn("outro assistente de IA", p2["explicacao"])

    def test_item1_deteccao_de_ia(self):
        self.assertEqual(tarefa.assistente_ia(["opencode", "run", "x"]), {"nome": "opencode", "local": False})
        self.assertIsNone(tarefa.assistente_ia(["opencode", "debug", "skill"]))    # listagem sem modelo
        self.assertIsNone(tarefa.assistente_ia(["claude", "--version"]))
        self.assertEqual(tarefa.assistente_ia(["ollama", "run", "qwen2.5:7b", "oi"])["local"], True)
        self.assertEqual(tarefa.assistente_ia(["ollama", "run", "deepseek-v4.1-flash:cloud"])["local"], False)
        self.assertEqual(tarefa.assistente_ia(["/usr/bin/codex", "exec", "x"])["nome"], "codex")


class Itens2a9ResultadoPrimeiro(BaseAcab):
    """Prova 1 com fakes: resultado primeiro, evidência do teste, reconhecimento pela ferramenta, arquivos um por
    linha, tempo real, versão registrada, sem jargão, sem resíduo na pasta pessoal e sem banner depois do sucesso."""

    def test_prova1_skill_ocr_resultado_primeiro(self):
        self.preparar("local")
        self.ollama.enqueue({"text": plano_json(
            passo("escrever", "Criar a skill", arquivos=[{"caminho": "skills/ocr/SKILL.md", "conteudo": SKILL}]),
            passo("comando", "Testar o OCR", comando=["tesseract", tarefa.MARCADOR_IMAGEM, "saida"]))})
        t = self.enviar(PEDIDO, "p1-1")
        self.assertEqual(t["estado"], "concluido", t)
        r = t["resposta"]
        self.assertTrue(r.startswith("**Skill OCR criada e testada.**"), r)              # resultado primeiro
        self.assertIn("O opencode reconheceu a skill `ocr` (`opencode debug skill`)", r)   # sem invocar modelo
        self.assertIn('virou o texto "TESTE ALFRED 42"', r)                                 # evidência, não exit 0
        self.assertIn("Arquivos:\n- `~/.config/opencode/skills/ocr/SKILL.md`", r)        # um por linha
        self.assertIn("Para usar, peça ao opencode", r)
        self.assertNotIn("Objetivo:", r)
        self.assertNotIn("[concluido]", r)
        self.sem_jargao(t)
        self.assertFalse(self.marca_opencode().exists())                   # reconhecer não invoca modelo
        self.assertFalse((self.home / "saida.txt").exists())               # resíduo do teste foi limpo
        self.assertIn("Limpeza: apaguei o que o teste criou (~/saida.txt)", r)
        self.assertEqual(list(Path(self.ponte.executor.agente.pasta_amostras).glob("*.png")), [])
        self.assertGreater(t["dur_ms"], 0)                                 # tempo real, não "0 ms"
        v = t["trabalho"]["versao"]
        self.assertEqual((v["servico"], v["app"], v["diverge"]), (alfred_versao.VERSAO,
                                                                  alfred_versao.app_correspondente(), False))
        rec = t["trabalho"]["reconhecimento"][0]
        self.assertEqual((rec["ferramenta"], rec["item"], rec["reconhecido"]), ("opencode", "ocr", True))
        log = t["trabalho"]["passos_log"]
        self.assertTrue(any("TESTE ALFRED 42" in (p.get("evidencia") or "") for p in log))
        self.assertEqual(self.pedir("GET", f"/v1/conversas/{self.cid}/dicas")[1]["data"], [])  # nada de banner

    def test_item9_sugestao_volta_em_momento_neutro_e_dispensar_e_permanente(self):
        self.preparar("local")
        self.ollama.enqueue({"text": plano_json(passo("comando", "Ver a pasta", comando=["ls", "-la"]))},
                            {"text": "Tudo certo por aqui."})
        self.enviar("liste a pasta", "a9-1", permissao="agente")
        self.assertEqual(self.pedir("GET", f"/v1/conversas/{self.cid}/dicas")[1]["data"], [])
        self.enviar("obrigado, o que mais você faz?", "a9-2")             # momento neutro: a sugestão aparece
        ids = [d["id"] for d in self.pedir("GET", f"/v1/conversas/{self.cid}/dicas")[1]["data"]]
        self.assertIn("sandbox", ids)
        self.pedir("POST", "/v1/dicas/sandbox", {"acao": "recusar"})
        self.assertNotIn("sandbox", [d["id"] for d in self.pedir("GET", f"/v1/conversas/{self.cid}/dicas")[1]["data"]])

    def test_item7_exit_diferente_de_zero_explicado_no_passo(self):
        self.preparar("local")
        self.ollama.enqueue({"text": plano_json(
            passo("comando", "Ver uma pasta que não existe", comando=["ls", "nao-existe"]),
            passo("escrever", "Criar nota", arquivos=[{"caminho": "nota.md", "conteudo": "# nota\nok\n"}]))})
        t = self.enviar("crie nota.md", "a7-1", permissao="agente")
        self.assertEqual(t["estado"], "concluido", t)
        p = t["trabalho"]["passos_log"][0]
        self.assertEqual((p["estado"], p["falha"], p["exit"]), ("terminou com erro (explicado)", True, 2), p)
        self.assertIn("o comando terminou com erro (código 2)", p["explicacao"])
        self.assertIn("Atenção, passo 1 (Ver uma pasta que não existe)", t["resposta"])
        self.sem_jargao(t)

    def test_prova2_falha_no_meio_e_recupera_explicado(self):
        self.preparar("local")
        self.ollama.enqueue({"text": plano_json(
            passo("escrever", "Criar a skill", arquivos=[{"caminho": "skills/ocr/SKILL.md", "conteudo": SKILL}]),
            passo("comando", "Testar", comando=["tesseract", tarefa.MARCADOR_IMAGEM, "saida", "--lang", "eng"]))},
            {"text": json.dumps({"comando": ["tesseract", tarefa.MARCADOR_IMAGEM, "stdout"]})})
        t = self.enviar(PEDIDO, "p2-1")
        self.assertEqual(t["estado"], "concluido", t)
        self.assertIn("Recuperação no passo 3: `tesseract IMAGEM_DE_TESTE saida --lang eng` falhou", t["resposta"])
        self.assertIn("o Alfred corrigiu para", t["resposta"])
        teste = t["trabalho"]["passos_log"][-1]
        self.assertTrue(teste["falha"])                                     # o detalhe abre sozinho na tela
        self.assertIn("unknown command line argument", teste["recuperacao"])
        self.assertFalse((self.home / "saida.txt").exists())
        self.sem_jargao(t)


class Item5Versao(unittest.TestCase):
    def test_versao_do_servico_acompanha_o_empacotamento(self):
        pacote = json.loads((Path(AQUI).parent / "app" / "package.json").read_text())["version"]
        self.assertEqual(alfred_versao.app_correspondente(), pacote)       # fonte única: package.json
        with mock.patch.dict(os.environ, {"ALFRED_APP_VERSAO": pacote}):
            self.assertFalse(alfred_versao.versoes()["diverge"])
        with mock.patch.dict(os.environ, {"ALFRED_APP_VERSAO": "2.0.0"}):
            self.assertTrue(alfred_versao.versoes()["diverge"])            # divergência vira aviso no Sobre

    def test_resumo_sem_jargao_e_exemplo_continua_reconhecido(self):
        self.assertIn("name", EXEMPLO)
        self.assertEqual(tarefa.ESTADOS_PT["nao_verificado"], "não verificado")
        self.assertEqual(tarefa.TIPOS_PT["descobrir"], "descoberta")


if __name__ == "__main__":
    unittest.main()
