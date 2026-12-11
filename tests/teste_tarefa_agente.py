#!/usr/bin/env python3
# 2.3.3 — correção da tarefa do agente (relato do operador: skill OCR para o opencode). Cenários da prova de
# aceitação com provedores falsos e uma pasta pessoal falsa que reproduz a máquina do operador: opencode com uma
# skill de exemplo, tesseract (falso: só "lê" a imagem gerada pelo Alfred) e um arquivo sem permissão de leitura
# na raiz da pasta pessoal (o que derrubava o ponto de retorno com PermissionError). Nenhuma chamada real.
import json
import os
import sqlite3
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

AQUI = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(AQUI, "..", "backend")
sys.path.insert(0, BACKEND)
from teste_pergunta_simples import HARNESS_OPERADOR, BasePS  # noqa: E402
import alfred_avisos  # noqa: E402
import alfred_tarefa as tarefa  # noqa: E402

PEDIDO = ("Crie uma skill para o opencode desse computador chamada OCR para o meu opencode local, use o tesseract "
          "instalado para conseguir fazer a tarefa")
EXEMPLO = ("---\nname: transcrever-audios\ndescription: Transcrever áudios locais com Whisper offline.\n---\n\n"
           "# Transcrever áudios\n\nRode `transcrever-audios <pasta>`.\n")
SKILL = ("---\nname: ocr\ndescription: Extrai texto de imagens com o tesseract local.\n---\n\n# OCR\n\n"
         "Rode `tesseract <imagem> stdout -l eng`.\n")
TESSERACT = """#!{py}
import os, sys
sys.path.insert(0, {backend!r})
a = sys.argv[1:]
if "--version" in a:
    print("tesseract 5.3.4"); sys.exit(0)
if "--list-langs" in a:
    print("List of available languages (2):\\neng\\nosd"); sys.exit(0)
conhecidas = {{"--psm", "--oem", "-l", "--version", "--list-langs", "--help"}}
for x in a:
    if x.startswith("-") and x not in conhecidas:
        print("Error, unknown command line argument '" + x + "'", file=sys.stderr); sys.exit(1)
import alfred_tarefa
img = a[0] if a else ""
if os.path.isfile(img) and open(img, "rb").read() == alfred_tarefa.png_texto():
    if len(a) > 1 and a[1] != "stdout":
        open(a[1] + ".txt", "w").write(alfred_tarefa.TEXTO_TESTE); sys.exit(0)
    print(alfred_tarefa.TEXTO_TESTE); sys.exit(0)
print("Error, cannot read input file " + img, file=sys.stderr); sys.exit(1)
"""


# Perfil do operador com orçamento folgado: os cenários testam o comportamento, não o limite de 5 chamadas por
# conversa (que tem teste próprio, CA3e, com o perfil exato).
HARNESS_TA = {**HARNESS_OPERADOR, "max_calls": 30, "total_budget_s": 900}


def passo(tipo, descricao, **args):
    return {"tipo": tipo, "descricao": descricao, "papel": "executor", "args": args}


def plano_json(*passos, objetivo="Criar a skill OCR do opencode"):
    return json.dumps({"objetivo": objetivo, "passos": list(passos)})


def escrita(*arquivos):
    return json.dumps({"arquivos": [{"caminho": c, "conteudo": v} for c, v in arquivos], "mensagem": "skill ocr"})


class BaseTA(BasePS):
    """O Alfred como o app (perfil do operador), conversa no modo Livre na pasta pessoal falsa."""

    def preparar(self, destino="local", harness=HARNESS_TA):
        self.sobe_app(harness, limites_explicitos=True)
        self.home = self.dados / "home"
        (self.home / ".config" / "opencode" / "skills" / "transcrever-audios").mkdir(parents=True)
        (self.home / ".config" / "opencode" / "skills" / "transcrever-audios" / "SKILL.md").write_text(EXEMPLO)
        (self.home / ".config" / "opencode" / "opencode.jsonc").write_text("{}\n")
        for rel, corpo in ((".opencode/bin/opencode", "#!/bin/sh\necho 1.18.35\n"),
                           (".local/bin/tesseract", TESSERACT.format(py=sys.executable, backend=BACKEND))):
            cam = self.home / rel
            cam.parent.mkdir(parents=True, exist_ok=True)
            cam.write_text(corpo)
            cam.chmod(0o755)
        self.bloqueado = self.home / "auditoria_disco.txt"   # como o arquivo de root, modo 600, do operador
        self.bloqueado.write_text("só root lê\n")
        self.bloqueado.chmod(0)
        self.addCleanup(self.bloqueado.chmod, 0o600)
        ambiente = mock.patch.dict(os.environ, {
            "HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / ".config"),
            "PATH": f"{self.home / '.local' / 'bin'}{os.pathsep}{self.home / '.opencode' / 'bin'}{os.pathsep}"
                    f"{os.environ.get('PATH', '')}"})
        ambiente.start()
        self.addCleanup(ambiente.stop)
        st, c, _ = self.pedir("POST", "/v1/conversas", {"pasta": str(self.home), "destino": destino})
        self.assertEqual((st, c["regime"]), (201, "livre"), c)
        self.cid = c["id"]
        return c

    def enviar(self, texto, cmd, **extra):
        return self.turno(self.cid, texto, cmd, **extra)

    def plano(self, t):
        return self.pedir("GET", f"/v1/conversas/{self.cid}/planos")[1]["data"][-1] if t else None

    def estados(self, t):
        return [(p["n"], p["tipo"], p["estado"]) for p in self.plano(t)["passos"]]

    def sem_orfaos(self, t):
        """Cenário 5: nenhum passo fica pendente/executando num plano que terminou ou foi encerrado; e nenhuma
        verificação concluída sem evidência registrada."""
        pl = self.plano(t)
        if pl["estado"] in ("concluido", "encerrado"):
            self.assertFalse([p for p in pl["passos"] if p["estado"] in ("pendente", "executando")], pl)
        for p in pl["passos"]:
            texto = p["descricao"] + " " + json.dumps(p["args"], ensure_ascii=False)
            if p["tipo"] == "analisar" and p["estado"] == "concluido" and tarefa.eh_verificacao(texto):
                self.assertTrue(p["resultado"].get("evidencia"), p)
            if p["tipo"] == "descobrir":
                self.assertTrue(p["resultado"].get("descoberta"), p)

    def sem_falha_interna(self, t):
        self.assertNotIn("falha interna", t.get("erro") or "")
        self.assertNotIn("PermissionError", (t.get("aviso") or {}).get("texto", ""))


class CA1SkillOcrSoLocal(BaseTA):
    """Cenário 1 (com fakes): destino local cria a skill no lugar e formato que o opencode reconhece, testa com a
    imagem gerada pelo Alfred e confere o texto. Nenhuma chamada externa, US$ 0."""

    def test_cenario1_destino_local_cria_skill_no_lugar_do_opencode(self):
        self.preparar("local")
        self.ollama.enqueue(
            {"text": plano_json(
                passo("comando", "Conferir o tesseract", comando=["tesseract", "--version"]),
                passo("escrever", "Criar o SKILL.md da skill ocr", instrucao="SKILL.md com frontmatter",
                      arquivos=[".config/opencode/skills/ocr/SKILL.md"]),
                passo("comando", "Testar o OCR com imagem", comando=["tesseract", tarefa.MARCADOR_IMAGEM, "stdout"]),
                passo("analisar", "Confirmar se o texto foi reconhecido", pergunta="O texto saiu certo?"))},
            {"text": escrita((".config/opencode/skills/ocr/SKILL.md", SKILL))},
            {"text": "Sim: a saída trouxe TESTE ALFRED 42."})
        t = self.enviar(PEDIDO, "ca1-1")
        self.assertEqual((t["tipo"], t["estado"]), ("agente", "concluido"), t)
        self.assertEqual((self.home / ".config/opencode/skills/ocr/SKILL.md").read_text(), SKILL)
        e = self.estados(t)
        self.assertEqual(e[0], (1, "descobrir", "concluido"), e)          # a descoberta é passo real, feito
        self.assertTrue(all(x[2] == "concluido" for x in e), e)
        planejador = json.dumps(self.ollama.chat_calls()[0]["body"], ensure_ascii=False)
        self.assertIn("Fatos verificados agora nesta máquina", planejador)
        self.assertIn(".config/opencode/skills/transcrever-audios/SKILL.md", planejador)  # exemplo real
        self.assertIn("tesseract --version", planejador)
        teste = next(p for p in self.plano(t)["passos"] if p["n"] == 4)
        img = teste["resultado"]["imagem_teste"]
        self.assertTrue(img["confere"], img)                              # o texto esperado voltou
        self.assertEqual(img["no_lugar_de"], [tarefa.MARCADOR_IMAGEM])
        self.assertNotIn(str(self.home / "Imagens"), img["caminho"])
        self.assertEqual(self.externas(), 0)                              # nada saiu do computador
        self.assertEqual(t["custo_usd"], 0.0)
        self.sem_orfaos(t)
        self.sem_falha_interna(t)


class CA1bPlanoDeModeloPequeno(BaseTA):
    """O plano que o ministral-3 real gerou na prova local (2.3.3): passo só de pasta (`skills/ocr/`), caminhos
    relativos à configuração do opencode, teste que grava a saída em arquivo e uma "esteira" sem projeto."""

    def test_cenario1b_plano_real_do_modelo_local_ancora_cria_pasta_e_confere(self):
        self.preparar("local")
        self.ollama.enqueue(
            {"text": plano_json(
                passo("comando", "Ver a pasta de skills", comando=["ls", "-la", ".config/opencode/skills/"]),
                passo("escrever", "Criar a pasta para a skill OCR", instrucao="Criar diretório 'ocr'",
                      arquivos=["skills/ocr/"]),
                passo("escrever", "Criar o SKILL.md", instrucao="Conteúdo do arquivo SKILL.md:",
                      arquivos=["skills/ocr/SKILL.md"]),
                passo("comando", "Testar com imagem", comando=["tesseract", tarefa.MARCADOR_IMAGEM, "saida_test",
                                                               "--psm", "6"]),
                passo("esteira", "Iniciar a skill OCR", acao="iniciar"))},
            {"text": "```json\n" + escrita(("skills/ocr/SKILL.md", SKILL)) + "\n```"})
        t = self.enviar(PEDIDO, "ca1b-1")
        self.assertEqual(t["estado"], "concluido", t)
        self.assertEqual((self.home / ".config/opencode/skills/ocr/SKILL.md").read_text(), SKILL)
        self.assertFalse((self.home / "skills").exists())                   # nada na base errada
        p = {x["n"]: x for x in self.plano(t)["passos"]}
        self.assertEqual(p[3]["resultado"], {"diretorios": [".config/opencode/skills/ocr"], "direto": True,
                                             "sem_modelo": True})            # pasta sem chamar o modelo
        self.assertEqual(p[3]["args"]["_ancorados"], {"skills/ocr/": ".config/opencode/skills/ocr/"})
        self.assertTrue(p[5]["resultado"]["imagem_teste"]["confere"], p[5])  # lido do saida_test.txt gravado
        self.assertEqual((p[6]["tipo"], p[6]["estado"]), ("esteira", "pulado"))
        self.assertEqual(len(self.ollama.chat_calls()), 2)                  # plano + SKILL.md
        planejador = json.dumps(self.ollama.chat_calls()[0]["body"], ensure_ascii=False)
        self.assertNotIn("'esteira'", planejador)                           # sem projeto, o tipo nem é oferecido
        self.sem_orfaos(t)


class CA1cTesteCorrigido(BaseTA):
    """Teste com a imagem gerada que falhou por opção errada (`--lang`): uma correção com o erro e o uso documentado
    como feedback, e o teste passa. Conteúdo que o plano já trouxe em args.arquivos é gravado sem chamada."""

    def test_cenario1c_teste_com_opcao_errada_e_corrigido_uma_vez(self):
        self.preparar("local")
        self.ollama.enqueue(
            {"text": plano_json(
                passo("escrever", "Criar a skill", arquivos=[{"caminho": "skills/ocr/SKILL.md",
                                                             "conteudo": SKILL.replace("-l eng", "--lang eng")}]),
                passo("comando", "Testar", comando=["tesseract", tarefa.MARCADOR_IMAGEM, "saida", "--lang", "eng"]))},
            {"text": json.dumps({"comando": ["tesseract", tarefa.MARCADOR_IMAGEM, "stdout", "-l", "eng"]})},
            {"text": escrita((".config/opencode/skills/ocr/SKILL.md", SKILL))})
        t = self.enviar(PEDIDO, "ca1c-1")
        self.assertEqual(t["estado"], "concluido", t)
        # o teste aprendeu que --lang não existe e a skill foi ajustada (antes ela documentava a opção errada)
        self.assertEqual((self.home / ".config/opencode/skills/ocr/SKILL.md").read_text(), SKILL)
        p = {x["n"]: x for x in self.plano(t)["passos"]}
        self.assertEqual(p[3]["resultado"]["ajustados"], [".config/opencode/skills/ocr/SKILL.md"])
        self.assertEqual(p[2]["args"]["_ancorados"], {"skills/ocr/SKILL.md": ".config/opencode/skills/ocr/SKILL.md"})
        teste = p[3]
        self.assertEqual(teste["estado"], "concluido", teste)
        self.assertTrue(teste["resultado"]["imagem_teste"]["confere"])
        self.assertEqual(teste["resultado"]["correcao"]["de"][3], "--lang")
        self.assertIn("unknown command line argument", teste["resultado"]["correcao"]["erro_original"])
        correcao = json.dumps(self.ollama.chat_calls()[1]["body"], ensure_ascii=False)
        self.assertIn("O comando de teste falhou", correcao)
        ajuste = json.dumps(self.ollama.chat_calls()[2]["body"], ensure_ascii=False)
        self.assertIn("--lang não existe", ajuste)
        self.assertEqual(len(self.ollama.chat_calls()), 3)                  # plano + correção + ajuste do SKILL.md
        self.sem_orfaos(t)


class CA1dScriptEPastaGrande(BaseTA):
    """Achados da prova real: script com "#!" criado pelo agente sai executável e o teste do plano roda; numa pasta
    grande demais o ponto de retorno não copia nada (antes levava 78 s) e o desfazer diz o que não volta."""

    def test_cenario1d_script_criado_executavel_e_testado(self):
        self.preparar("local")
        script = '#!/bin/sh\nexec tesseract "$1" stdout\n'
        self.ollama.enqueue({"text": plano_json(
            passo("escrever", "Criar o script", arquivos=[{"caminho": ".local/bin/ocr", "conteudo": script}]),
            passo("comando", "Testar o script", comando=[".local/bin/ocr", tarefa.MARCADOR_IMAGEM]))})
        t = self.enviar(PEDIDO, "ca1d-1")
        self.assertEqual(t["estado"], "concluido", t)
        self.assertTrue(os.access(self.home / ".local/bin/ocr", os.X_OK))
        teste = next(p for p in self.plano(t)["passos"] if p["tipo"] == "comando")
        self.assertEqual((teste["estado"], teste["resultado"]["exit_code"]), ("concluido", 0), teste)
        self.assertTrue(teste["resultado"]["imagem_teste"]["confere"])

    def test_cenario1f_teste_que_abre_outro_assistente_nao_roda_e_e_corrigido(self):
        self.preparar("local")
        self.ollama.enqueue(
            {"text": plano_json(passo("comando", "Testar a skill pelo opencode",
                                      comando=["opencode", "run", f"OCR {tarefa.MARCADOR_IMAGEM}"]))},
            {"text": json.dumps({"comando": ["tesseract", tarefa.MARCADOR_IMAGEM, "stdout"]})})
        t = self.enviar(PEDIDO, "ca1f-1")
        self.assertEqual(t["estado"], "concluido", t)
        teste = next(p for p in self.plano(t)["passos"] if p["tipo"] == "comando")
        self.assertTrue(teste["resultado"]["imagem_teste"]["confere"], teste)
        self.assertEqual(teste["resultado"]["correcao"]["de"][:2], ["opencode", "run"])
        self.assertFalse([x for x in t["trabalho"]["terminal"] if " run " in x["comando"]])  # nunca executado
        self.assertIn("outro assistente de IA", json.dumps(self.ollama.chat_calls()[-1]["body"], ensure_ascii=False))

    def test_cenario1e_pasta_grande_sem_copia_e_desfazer_explica(self):
        self.preparar("local")
        import alfred_agente
        limite = alfred_agente.COPIA_MAX_ARQUIVOS
        alfred_agente.COPIA_MAX_ARQUIVOS = 3
        self.addCleanup(setattr, alfred_agente, "COPIA_MAX_ARQUIVOS", limite)
        self.ollama.enqueue({"text": plano_json(passo("comando", "Criar marca", comando=["touch", "marca.txt"]))})
        t = self.enviar("crie o arquivo marca.txt com touch", "ca1e-1", permissao="agente")
        self.assertEqual(t["estado"], "concluido", t)
        info = json.loads(sqlite3.connect(self.db).execute(
            "SELECT arquivos FROM pontos_retorno WHERE id=?", (t["trabalho"]["pontos"][-1],)).fetchone()[0])
        self.assertEqual(info["tipo"], "sem_copia")
        d = self.enviar("desfaz isso", "ca1e-2")
        self.assertIn("não guardou cópia", d["resposta"])
        self.assertTrue((self.home / "marca.txt").exists())                # não volta — e a conversa disse


class CA2Automatico(BaseTA):
    """Cenário 2: o mesmo pedido em Automático (frontier falso, plano igual ao do operador) termina sem
    PermissionError e sem falha interna, mesmo com um arquivo ilegível na pasta pessoal."""

    def test_cenario2_automatico_sem_permission_error(self):
        self.preparar("auto")
        cfg = str(self.home / ".config" / "opencode")
        self.claude.queue(
            {"kind": "ok", "text": plano_json(
                passo("comando", "Verificar o tesseract", comando=["tesseract", "--version"]),
                passo("comando", "Idiomas do tesseract", comando=["tesseract", "--list-langs"]),
                passo("comando", "Inspecionar a configuração do opencode",
                      comando=["ls", "-la", cfg, f"{cfg}/skills"]),
                passo("analisar", "Definir o local da skill",
                      pergunta="Onde o opencode carrega skills e já existe uma skill ocr?"),
                passo("escrever", "Criar o SKILL.md", instrucao="frontmatter name: ocr",
                      arquivos=[".config/opencode/skills/ocr/SKILL.md"]),
                passo("comando", "Validar os arquivos",
                      comando=["bash", "-c", f"head -n 3 {cfg}/skills/ocr/SKILL.md && echo OK"]))},
            {"kind": "ok", "text": "Em ~/.config/opencode/skills/<nome>/SKILL.md; não existe skill ocr ainda."},
            {"kind": "ok", "text": escrita((".config/opencode/skills/ocr/SKILL.md", SKILL))})
        t = self.enviar(PEDIDO, "ca2-1")
        self.assertEqual(t["estado"], "concluido", t)
        self.sem_falha_interna(t)
        self.assertTrue((self.home / ".config/opencode/skills/ocr/SKILL.md").is_file())
        passos = {p["n"]: p for p in self.plano(t)["passos"]}
        self.assertEqual(passos[2]["resultado"].get("sem_ponto"), "comando de consulta")  # --version não copia a home
        validar = passos[7]["resultado"]
        self.assertEqual(validar["exit_code"], 0, validar)
        ponto = t["trabalho"]["pontos"][-1]
        info = json.loads(sqlite3.connect(self.db).execute(
            "SELECT arquivos FROM pontos_retorno WHERE id=?", (ponto,)).fetchone()[0])
        self.assertIn("auditoria_disco.txt", info["sem_permissao"])        # registrado, não derrubou o turno
        self.assertTrue(info["parcial"])
        self.assertEqual(passos[5]["resultado"]["evidencia"], [1, 2, 3, 4])  # análise sobre comandos reais
        self.sem_orfaos(t)


class CA3SaidaInvalida(BaseTA):
    """Cenário 3: JSON quebrado no passo de escrita — repara localmente, ou tenta de novo com o problema como
    feedback; esgotado, oferece a troca de destino na conversa e retoma do passo que falhou."""

    def _plano_escrita(self):
        return plano_json(
            passo("comando", "Conferir o tesseract", comando=["tesseract", "--version"]),
            passo("escrever", "Criar o SKILL.md", instrucao="skill ocr",
                  arquivos=[".config/opencode/skills/ocr/SKILL.md"]))

    def test_cenario3a_json_reparavel_conclui_sem_nova_chamada(self):
        self.preparar("local")
        quebrado = "Claro! Aqui está:\n```json\n" + escrita((".config/opencode/skills/ocr/SKILL.md", SKILL))[:-1] \
            + ",}\n```\nPronto."
        self.ollama.enqueue({"text": self._plano_escrita()}, {"text": quebrado})
        t = self.enviar(PEDIDO, "ca3a-1")
        self.assertEqual(t["estado"], "concluido", t)
        self.assertEqual((self.home / ".config/opencode/skills/ocr/SKILL.md").read_text(), SKILL)
        esc = t["trabalho"]["escrita"][-1]
        self.assertEqual(esc["tentativas"], 1)
        self.assertIn("vírgula", esc["reparo"])
        self.assertEqual(len(self.ollama.chat_calls()), 2)                 # plano + 1 escrita
        self.sem_orfaos(t)

    def test_cenario3b_json_irreparavel_tenta_de_novo_com_feedback(self):
        self.preparar("local")
        self.ollama.enqueue({"text": self._plano_escrita()}, {"text": "Para isso rode mkdir -p e crie o arquivo."},
                            {"text": escrita((".config/opencode/skills/ocr/SKILL.md", SKILL))})
        t = self.enviar(PEDIDO, "ca3b-1")
        self.assertEqual(t["estado"], "concluido", t)
        self.assertEqual(t["trabalho"]["escrita"][-1]["tentativas"], 2)
        segunda = json.dumps(self.ollama.chat_calls()[-1]["body"], ensure_ascii=False)
        self.assertIn("Sua resposta anterior não pôde ser usada", segunda)  # o erro volta como feedback
        self.assertIn("Para isso rode mkdir", segunda)
        self.assertEqual(self.externas(), 0)
        self.sem_orfaos(t)

    def test_cenario3c_esgotado_oferece_troca_e_retoma_do_passo_falho(self):
        self.preparar("local")
        self.ollama.enqueue({"text": self._plano_escrita()},
                            *[{"text": "não sei responder em JSON"} for _ in range(3)])
        t = self.enviar(PEDIDO, "ca3c-1")
        self.assertEqual(t["estado"], "falhou", t)
        self.sem_falha_interna(t)
        self.assertEqual(self.estados(t), [(1, "descobrir", "concluido"), (2, "comando", "concluido"),
                                           (3, "escrever", "falhou")])
        self.assertEqual(self.plano(t)["estado"], "interrompido")
        a = t["aviso"]
        self.assertEqual(a["tipo"], "formato", a)
        ids = [s["id"] for s in a["saidas"]]
        self.assertEqual(ids, ["tentar", "retomar_auto", "encerrar"], a)
        auto = next(s for s in a["saidas"] if s["id"] == "retomar_auto")
        self.assertTrue(auto["externo"])
        self.assertIn("envia para fora", auto["rotulo"])                   # custo/destino à vista no botão
        self.assertEqual(self.externas(), 0)                               # Só local: nada saiu sem a escolha
        comandos_antes = len(t["trabalho"]["terminal"])
        chamadas_locais = len(self.ollama.chat_calls())
        # a pessoa escolhe Automático só para este passo
        self.claude.queue({"kind": "ok", "text": escrita((".config/opencode/skills/ocr/SKILL.md", SKILL))})
        st, r, _ = self.pedir("POST", f"/v1/conversas/{self.cid}/planos/{auto['retomar']['plano_id']}/retomar",
                              {"command_id": "ca3c-r1", **auto["retomar"]})
        self.assertEqual((st, r["estado"], r["passo"]), (200, "executando", 3), r)
        fim = self.esperar_turno(self.cid, t["id"])
        self.assertEqual(fim["estado"], "concluido", fim)
        self.assertEqual((self.home / ".config/opencode/skills/ocr/SKILL.md").read_text(), SKILL)
        self.assertEqual(len(fim["trabalho"]["terminal"]), comandos_antes)  # o passo 2 não rodou de novo
        self.assertEqual(len(self.ollama.chat_calls()), chamadas_locais)   # nada refeito no local
        self.assertEqual(len(self.claude.calls()), 1)                       # só o passo escolhido saiu
        self.assertEqual(fim["trabalho"]["fases"][-1]["destino"], "auto")
        conv = self.pedir("GET", f"/v1/conversas/{self.cid}")[1]
        self.assertEqual(conv["destino"], "local")                          # o teto "Só local" voltou sozinho
        ajustes = [(a["campo"], a["de"], a["para"], a["origem"])
                   for a in self.pedir("GET", f"/v1/conversas/{self.cid}/ajustes")[1]["data"]]
        self.assertIn(("destino", "local", "auto", "opcoes"), ajustes)      # a escolha da pessoa, registrada
        self.assertIn(("destino", "auto", "local", "sistema"), ajustes)     # e a volta automática
        st, r2, _ = self.pedir("POST", f"/v1/conversas/{self.cid}/planos/{auto['retomar']['plano_id']}/retomar",
                               {"command_id": "ca3c-r1", **auto["retomar"]})
        self.assertEqual(r2, r)                                             # mesmo command_id: idempotente
        self.sem_orfaos(fim)

    def test_cenario3d_tentar_de_novo_mesmo_destino_e_encerrar(self):
        self.preparar("local")
        self.ollama.enqueue({"text": self._plano_escrita()}, *[{"text": "sem json"} for _ in range(3)])
        t = self.enviar(PEDIDO, "ca3d-1")
        tentar = next(s for s in t["aviso"]["saidas"] if s["id"] == "tentar")
        self.assertEqual(tentar["rotulo"], "Tentar de novo (do passo 3)")
        self.ollama.enqueue(*[{"text": "ainda sem json"} for _ in range(3)])
        self.pedir("POST", f"/v1/conversas/{self.cid}/planos/{tentar['retomar']['plano_id']}/retomar",
                   {"command_id": "ca3d-r1", **tentar["retomar"]})
        t2 = self.esperar_turno(self.cid, t["id"])
        self.assertEqual(t2["estado"], "falhou", t2)
        escritas = [c for c in self.ollama.chat_calls() if "[executor]" in json.dumps(c["body"], ensure_ascii=False)]
        corpo = json.dumps(escritas[-3]["body"], ensure_ascii=False)
        self.assertNotIn("Sua resposta anterior", corpo)   # rodada nova: a 1ª tentativa da retomada é limpa
        encerrar = next(s for s in t2["aviso"]["saidas"] if s["id"] == "encerrar")
        st, r, _ = self.pedir("POST", f"/v1/conversas/{self.cid}/planos/{encerrar['retomar']['plano_id']}/retomar",
                              {"command_id": "ca3d-r2", **encerrar["retomar"]})
        self.assertEqual(r["estado"], "encerrado")
        t3 = self.esperar_turno(self.cid, t["id"])
        self.assertEqual(t3["estado"], "cancelado", t3)
        self.assertIn("Ficou feito", t3["erro"])
        self.assertEqual([x[2] for x in self.estados(t3)], ["concluido", "concluido", "cancelado"])
        self.sem_orfaos(t3)


class CA3fFormatoDoExemplo(BaseTA):
    """O formato vem da máquina: SKILL.md sem o frontmatter do exemplo existente não é gravado; o problema volta ao
    modelo e a nova tentativa conclui. Arquivo que o plano já escreveu inteiro na instrução não gasta chamada."""

    def test_cenario3f_skill_sem_frontmatter_tenta_de_novo_com_o_formato_do_exemplo(self):
        self.preparar("local")
        self.ollama.enqueue(
            {"text": plano_json(passo("escrever", "Criar o SKILL.md", instrucao="skill ocr",
                                      arquivos=[".config/opencode/skills/ocr/SKILL.md"]))},
            {"text": escrita((".config/opencode/skills/ocr/SKILL.md", "# OCR\n\nRode o tesseract.\n"))},
            {"text": escrita((".config/opencode/skills/ocr/SKILL.md", SKILL.replace("name: ocr", "name: OCR")))},
            {"text": escrita((".config/opencode/skills/ocr/SKILL.md", SKILL))})
        t = self.enviar(PEDIDO, "ca3f-1")
        self.assertEqual(t["estado"], "concluido", t)
        self.assertEqual((self.home / ".config/opencode/skills/ocr/SKILL.md").read_text(), SKILL)
        esc = t["trabalho"]["escrita"][-1]
        self.assertEqual(esc["tentativas"], 3, esc)
        self.assertIn("frontmatter", esc["problemas"][0])
        self.assertIn("minúsculas", esc["problemas"][1])                    # name na forma do exemplo
        self.assertIn("transcrever-audios/SKILL.md", json.dumps(self.ollama.chat_calls()[2]["body"]))

    def test_cenario3g_conteudo_dado_no_plano_grava_sem_chamar_o_modelo(self):
        self.preparar("local")
        self.ollama.enqueue({"text": plano_json(passo(
            "escrever", "Criar o SKILL.md", instrucao="Criar arquivo SKILL.md com o seguinte conteúdo:\n" + SKILL,
            arquivos=["skills/ocr/SKILL.md"]))})
        t = self.enviar(PEDIDO, "ca3g-1")
        self.assertEqual(t["estado"], "concluido", t)
        self.assertEqual((self.home / ".config/opencode/skills/ocr/SKILL.md").read_text(), SKILL)
        self.assertEqual(len(self.ollama.chat_calls()), 1)                  # só o plano
        self.assertTrue(t["trabalho"]["escrita"][-1]["sem_modelo"])


class CA3eLimiteDaConversa(BaseTA):
    """O limite de chamadas da conversa (perfil exato do operador: 5) não vira "falha interna": a conversa diz que o
    limite acabou, com Opções e "Tentar de novo" deste passo; nada além do limite é enviado."""

    def test_pausa_so_a_tarefa_de_esteira_iniciada_pelo_plano(self):
        self.preparar("local")
        import alfred_harness
        agente = self.ponte.executor.agente
        conv = agente.e.conversa(self.cid)
        plano = {"passos": [{"tipo": "esteira", "estado": "concluido", "resultado": {"tarefa_ativa": "T1"}}]}
        chamadas = []
        def esteira(_h, acao, doc, _consulta):
            chamadas.append((acao, doc))
            return (200, {"status": {"active": "T1"}} if acao == "status" else {}, {})
        with mock.patch.object(agente, "principal", return_value={"caminho": str(self.home)}), mock.patch.object(alfred_harness, "esteira", side_effect=esteira):
            r = agente._pausar_esteira_por_limite(conv, plano, {"caminho": "/tmp/handoff.md"})
        self.assertEqual(r["estado"], "checkpoint_salvo")
        self.assertEqual([x[0] for x in chamadas], ["status", "pausar"])
        self.assertEqual(chamadas[-1][1]["id"], "T1")
        plano["passos"][0]["resultado"]["tarefa_ativa"] = "OUTRA"
        chamadas.clear()
        with mock.patch.object(agente, "principal", return_value={"caminho": str(self.home)}), mock.patch.object(alfred_harness, "esteira", side_effect=esteira):
            r = agente._pausar_esteira_por_limite(conv, plano, {"caminho": "/tmp/handoff.md"})
        self.assertEqual(r["estado"], "sem_tarefa_ativa")
        self.assertEqual([x[0] for x in chamadas], ["status"])

    def test_pausa_por_limite_usa_controlador_real_de_esteira(self):
        self.preparar("local")
        from teste_app import _repo_fixture
        import alfred_harness
        repo, _ = _repo_fixture(self.tmp.name)
        self.assertEqual(self.pedir("PUT", "/v1/config", {"app": {"esteiras": [str(repo)]}})[0], 200)
        h = self.ponte.harness_http()
        st, _, _ = alfred_harness.esteira(h, "iniciar", {"repo": str(repo)}, {})
        self.assertEqual(st, 200)
        agente = self.ponte.executor.agente
        conv = agente.e.conversa(self.cid)
        plano = {"passos": [{"tipo": "esteira", "estado": "concluido", "resultado": {"tarefa_ativa": "APP-01"}}]}
        with mock.patch.object(agente, "principal", return_value={"caminho": str(repo)}):
            resposta = agente._pausar_esteira_por_limite(conv, plano, {"caminho": "/tmp/handoff-exemplo.md"})
        self.assertEqual(resposta["estado"], "checkpoint_salvo")
        meta = json.loads((repo / ".alfred/active-run.json").read_text())
        checkpoint = Path(meta["state"]).parent / "checkpoints/APP-01.md"
        self.assertIn("/tmp/handoff-exemplo.md", checkpoint.read_text())

    def test_agente_em_esteira_real_pausa_e_registra_handoff_ao_chegar_ao_limite(self):
        self.preparar("local", harness=HARNESS_OPERADOR)
        from teste_app import _repo_fixture
        repo, _ = _repo_fixture(self.dados)
        self.assertEqual(self.pedir("PUT", "/v1/config", {"app": {"esteiras": [str(repo)]}})[0], 200)
        self.assertEqual(self.pedir("PUT", f"/v1/conversas/{self.cid}", {"pasta": str(repo)})[0], 200)
        self.ollama.enqueue({"text": plano_json(
            passo("esteira", "Iniciar a tarefa do backlog", acao="iniciar"),
            passo("analisar", "Analisar primeiro", pergunta="Primeiro?"),
            passo("analisar", "Analisar segundo", pergunta="Segundo?"),
            passo("analisar", "Analisar terceiro", pergunta="Terceiro?"),
            passo("analisar", "Analisar depois", pergunta="Depois?"), objetivo="Executar o backlog")},
            {"text": "Primeiro."}, {"text": "Segundo."}, {"text": "Terceiro."})
        turno = self.enviar(PEDIDO, "esteira-limite-real")
        self.assertEqual(turno["estado"], "falhou", turno)
        self.assertEqual(turno["trabalho"]["esteira_limite"]["estado"], "checkpoint_salvo")
        caminho = turno["trabalho"]["handoff_limite"]["caminho"]
        self.assertTrue(Path(caminho).is_file())
        meta = json.loads((repo / ".alfred/active-run.json").read_text())
        checkpoint = Path(meta["state"]).parent / "checkpoints/APP-01.md"
        self.assertIn(caminho, checkpoint.read_text())
        self.ollama.enqueue({"text": "Depois."})
        acao = next(s["retomar"] for s in turno["aviso"]["saidas"] if s["id"] == "liberar_limite")
        rota = f"/v1/conversas/{self.cid}/planos/{acao['plano_id']}/retomar"
        self.assertEqual(self.pedir("POST", rota, {"command_id": "esteira-continuar", **acao})[0], 200)
        fim = self.estado_final(self.cid, turno["id"], "concluido", "falhou")
        self.assertEqual(fim["estado"], "concluido", fim)
        passos = self.plano(fim)["passos"]
        self.assertEqual(sum(p["tipo"] == "esteira" and p["estado"] == "concluido" for p in passos), 1)

    def test_cenario3e_limite_de_chamadas_explica_e_oferece_opcoes(self):
        self.preparar("local", harness=HARNESS_OPERADOR)
        self.ollama.enqueue({"text": plano_json(
            passo("analisar", "Resumir o objetivo", pergunta="Qual o objetivo?"),
            passo("analisar", "Resumir de novo", pergunta="E agora?"),
            passo("escrever", "Criar o SKILL.md", instrucao="skill ocr",
                  arquivos=[".config/opencode/skills/ocr/SKILL.md"]),
            objetivo="Criar a skill OCR api_key=sk-segredotestesecretoteste")},
            {"text": "objetivo"}, {"text": "de novo"}, *[{"text": "sem json"} for _ in range(5)])
        t = self.enviar(PEDIDO, "ca3e-1")
        self.assertEqual(t["estado"], "falhou", t)
        self.sem_falha_interna(t)
        self.assertEqual(len(self.ollama.chat_calls()), 4)                  # reserva a última chamada para encerramento
        a = t["aviso"]
        self.assertEqual(a["tipo"], "limite_gasto", a)
        self.assertIn("limite de chamadas", a["texto"])
        self.assertEqual([s["id"] for s in a["saidas"]], ["liberar_limite", "opcoes", "tentar", "encerrar"], a)
        self.assertEqual(self.plano(t)["estado"], "interrompido")
        handoff = t["trabalho"]["handoff_limite"]
        texto = Path(handoff["caminho"]).read_text()
        self.assertIn("## Próximo passo", texto)
        self.assertIn("## Passos e evidências", texto)
        self.assertIn("## O que falta, em ordem", texto)
        self.assertIn("## Comandos e testes registrados", texto)
        self.assertIn("## Arquivos alterados", texto)
        self.assertNotIn("sk-segredotestesecretoteste", texto)
        self.assertEqual(oct(Path(handoff["caminho"]).stat().st_mode & 0o777), "0o600")
        self.assertEqual(self.pedir("GET", "/v1/artefatos/" + handoff["artefato_id"])[1]["conteudo"], texto)
        with self.ollama.lock:
            self.ollama.queue.clear()
        self.ollama.enqueue({"text": escrita((".config/opencode/skills/ocr/SKILL.md", SKILL))})
        acao = a["saidas"][0]["retomar"]
        rota = f"/v1/conversas/{self.cid}/planos/{acao['plano_id']}/retomar"
        self.assertEqual(self.pedir("POST", rota, {"command_id": "limite-agente-1", **acao})[0], 200)
        fim = self.estado_final(self.cid, t["id"], "concluido", "falhou")
        self.assertEqual(fim["estado"], "concluido", fim)
        self.assertEqual(len(self.ollama.chat_calls()), 5)
        self.assertEqual(self.pedir("DELETE", f"/v1/conversas/{self.cid}")[0], 200)
        self.assertFalse(Path(handoff["caminho"]).exists())


class CA4SemPermissao(BaseTA):
    """Cenário 4: destino de escrita somente leitura — a conversa explica o caminho e oferece as saídas antes de
    gastar chamadas gerando arquivos; nenhuma "falha interna"."""

    def test_cenario4_destino_somente_leitura_explica_antes_de_gerar(self):
        self.preparar("local")
        skills = self.home / ".config" / "opencode" / "skills"
        skills.chmod(0o555)
        self.addCleanup(skills.chmod, 0o755)
        self.ollama.enqueue({"text": plano_json(
            passo("escrever", "Criar o SKILL.md", instrucao="skill ocr",
                  arquivos=[".config/opencode/skills/ocr/SKILL.md"]))})
        t = self.enviar(PEDIDO, "ca4-1")
        self.assertEqual(t["estado"], "falhou", t)
        self.sem_falha_interna(t)
        self.assertEqual(len(self.ollama.chat_calls()), 1)                 # só o plano: nenhuma geração gasta
        a = t["aviso"]
        self.assertEqual(a["tipo"], "permissao", a)
        self.assertIn(str(skills), a["texto"])                             # diz o caminho
        self.assertIn("chmod u+rwx", a["comando"])                         # e o comando exato de ajuste
        self.assertEqual([s["id"] for s in a["saidas"]], ["pasta", "tentar", "encerrar"], a)
        self.assertEqual(self.estados(t)[-1], (2, "escrever", "falhou"))
        # a pessoa ajusta a permissão e tenta de novo: continua do passo 2
        skills.chmod(0o755)
        self.ollama.enqueue({"text": escrita((".config/opencode/skills/ocr/SKILL.md", SKILL))})
        tentar = next(s for s in a["saidas"] if s["id"] == "tentar")
        self.pedir("POST", f"/v1/conversas/{self.cid}/planos/{tentar['retomar']['plano_id']}/retomar",
                   {"command_id": "ca4-r1", **tentar["retomar"]})
        fim = self.esperar_turno(self.cid, t["id"])
        self.assertEqual(fim["estado"], "concluido", fim)
        self.assertTrue((skills / "ocr" / "SKILL.md").is_file())
        self.sem_orfaos(fim)

    def test_cenario4b_escrita_fora_da_pasta_avisa_antes(self):
        self.preparar("local")
        fora = Path(tempfile.mkdtemp(prefix="alfred-fora-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(fora, ignore_errors=True))
        self.ollama.enqueue({"text": plano_json(
            passo("escrever", "Criar fora", instrucao="x", arquivos=[str(fora / "x.md")]))})
        t = self.enviar(PEDIDO, "ca4b-1")
        self.assertEqual((t["estado"], t["aviso"]["tipo"]), ("falhou", "fora_da_pasta"), t)
        self.assertEqual(len(self.ollama.chat_calls()), 1)
        ids = [s["id"] for s in t["aviso"]["saidas"]]
        self.assertEqual(ids[0], "pasta_sugerida")                          # usar a pasta do destino e continuar
        self.assertFalse((fora / "x.md").exists())


class CA5Evidencia(BaseTA):
    """Cenário 5: verificação sem evidência não conclui; leitura de pasta inexistente é fato registrado; plano
    órfão de versão anterior fica retomável."""

    def test_cenario5_verificacao_sem_evidencia_nao_conclui(self):
        self.preparar("local")
        inexistente = str(self.home / "opencode")
        self.ollama.enqueue({"text": plano_json(
            passo("analisar", "Verificar se o ocrmypdf está instalado e qual a versão",
                  pergunta="Qual a versão do ocrmypdf?"),
            passo("ler", "Listar a pasta do opencode", arquivos=[inexistente, ".config/opencode"]))})
        t = self.enviar("confira o que existe nesta máquina para OCR", "ca5-1", permissao="agente")
        self.assertEqual(t["estado"], "concluido", t)
        p = {x["n"]: x for x in self.plano(t)["passos"]}
        primeiro = p[1]
        self.assertEqual((primeiro["tipo"], primeiro["estado"]), ("analisar", "nao_verificado"), primeiro)
        self.assertEqual(len(self.ollama.chat_calls()), 1)                  # o modelo não foi chamado para supor
        ler = next(x for x in p.values() if x["tipo"] == "ler")
        self.assertEqual(ler["estado"], "concluido")
        self.assertEqual(ler["resultado"]["inexistentes"], ["opencode"])    # absoluto dentro da pasta, verificado
        self.assertEqual(ler["resultado"]["listados"], [".config/opencode"])
        self.assertIn("Não verificado", t["resposta"])
        self.sem_orfaos(t)

    def test_cenario5b_plano_orfao_de_versao_anterior_fica_retomavel(self):
        self.preparar("local")
        self.ollama.enqueue({"text": plano_json(
            passo("comando", "Conferir", comando=["tesseract", "--version"]),
            passo("escrever", "Criar", instrucao="x", arquivos=["nota.md"]))},
            {"text": escrita(("nota.md", "ok\n"))})
        t = self.enviar(PEDIDO, "ca5b-1")
        pid = self.plano(t)["id"]
        db = sqlite3.connect(self.db)   # como ficava na 2.3.2: turno falhou, plano e passo "executando"
        db.execute("UPDATE planos SET estado='executando' WHERE id=?", (pid,))
        db.execute("UPDATE passos SET estado='executando' WHERE plano_id=? AND n=3", (pid,))
        db.execute("UPDATE turnos SET estado='falhou', erro='falha interna: PermissionError' WHERE id=?", (t["id"],))
        db.commit()
        self.ponte.executor.agente.reconciliar()
        t2 = self.pedir("GET", f"/v1/conversas/{self.cid}/turnos/{t['id']}")[1]
        self.assertEqual(self.plano(t2)["estado"], "interrompido")
        self.assertEqual(self.estados(t2)[-1], (3, "escrever", "falhou"))
        self.assertIn("tentar", [s["id"] for s in t2["aviso"]["saidas"]])
        self.assertNotIn("Algo deu errado aqui dentro", t2["aviso"]["texto"])


class UnidadesTarefa(unittest.TestCase):
    def test_extracao_tolerante_dos_formatos_de_modelo_pequeno(self):
        ok = {"arquivos": [{"caminho": "a.md", "conteudo": "x"}]}
        for bruto in (json.dumps(ok), "```json\n" + json.dumps(ok) + "\n```", '{"arquivos":[{"caminho":"a.md",'
                      '"conteudo":"x",},],}', "{'arquivos':[{'caminho':'a.md','conteudo':'x'}]}",
                      '{"files":[{"path":"a.md","content":"x"}]}', '{"arquivos":[{"caminho":"a.md","conteudo":"x"}',
                      "### `a.md`\n```\nx\n```", '{"arquivos":[{"caminho":"a.md","conteudo":"use \\$ARGUMENTS"}]}'):
            r = tarefa.extrair_arquivos(bruto)
            self.assertEqual([a["caminho"] for a in r["arquivos"]], ["a.md"], bruto)
        r = tarefa.extrair_arquivos('{"arquivos":[{"caminho":"a.md","conteudo":"pela met')
        self.assertEqual(r["arquivos"], [])                  # corte dentro do conteúdo: nunca grava pela metade
        self.assertTrue(r["problema"])
        self.assertTrue(tarefa.extrair_arquivos('{"arquivos": []}')["vazio"])

    def test_imagem_de_teste_e_png_valido(self):
        png = tarefa.png_texto()
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertTrue(tarefa.texto_confere("TESTE ALFREDO 42\n"))
        self.assertFalse(tarefa.texto_confere("TESTE 42"))

    @unittest.skipUnless(__import__("shutil").which("tesseract"), "tesseract real não instalado")
    def test_imagem_de_teste_lida_pelo_tesseract_real(self):
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            cam = tarefa.gerar_imagem_teste(d)
            out = subprocess.run(["tesseract", cam, "stdout"], capture_output=True, text=True).stdout
        self.assertTrue(tarefa.texto_confere(out), out)

    def test_permissao_explica_sem_chown_em_pasta_do_sistema(self):
        e = tarefa.destino_gravavel("/proc/alfred-teste/x.md") or tarefa.destino_gravavel("/sys/alfred/x.md")
        self.assertIsNotNone(e)
        self.assertNotIn("sudo chown", e.get("comando") or "")

    def test_formato_e_conteudo_dado(self):
        with tempfile.TemporaryDirectory() as d:
            ex = Path(d) / "skills" / "transcrever-audios" / "SKILL.md"
            ex.parent.mkdir(parents=True)
            ex.write_text(EXEMPLO)
            novo = str(Path(d) / "skills" / "ocr" / "SKILL.md")
            self.assertIsNone(tarefa.conferir_formato(novo, SKILL, [str(ex)]))
            self.assertIn("frontmatter", tarefa.conferir_formato(novo, "# OCR\n", [str(ex)]))
            self.assertIsNone(tarefa.conferir_formato(str(Path(d) / "README.md"), "# x\n", [str(ex)]))
            maius = str(Path(d) / "skills" / "OCR" / "SKILL.md")
            self.assertIn("minúsculas", tarefa.conferir_formato(maius, SKILL.replace("name: ocr", "name: OCR"),
                                                                 [str(ex)]))
        self.assertEqual(tarefa.normalizar_alvos({"arquivos": [{"path": "a.md", "content": "x"}, "b.md"]}),
                         {"arquivos": ["a.md", "b.md"], "_conteudos": {"a.md": "x"}})
        self.assertEqual(tarefa.conteudo_da_instrucao("Crie com o seguinte conteúdo:\n" + SKILL), SKILL)
        self.assertIsNone(tarefa.conteudo_da_instrucao("Crie o SKILL.md seguindo o exemplo"))
        self.assertEqual(tarefa.sem_marcador("tesseract IMAGEM_DE_TESTE stdout"),
                         "tesseract /caminho/da/imagem.png stdout")

    def test_aviso_retomada_sem_plano_nao_oferece_retomar(self):
        a = alfred_avisos.aviso("permissão negada: x", {"estado": "falhou", "trabalho": {"retomada": {
            "explicacao": {"tipo": "permissao", "texto": "Não consegui ler /x.", "comando": "chmod u+r /x"}}}})
        self.assertEqual(a["tipo"], "permissao")
        self.assertFalse(any("retomar" in s for s in a["saidas"]))
        self.assertEqual(a["comando"], "chmod u+r /x")


if __name__ == "__main__":
    unittest.main()
