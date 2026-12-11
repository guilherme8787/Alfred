# alfred_agente.py — modo agente (G34), artefatos de diff (G36), permissões (G37) e importação (G38).
#
# Regime da conversa (Fase S, D8): Livre (padrão) executa direto na pasta — lê, escreve, roda comandos no
# computador da pessoa, sem aprovação, com ponto de retorno antes de editar ("desfaz isso"); Equilibrado pergunta
# antes de escrever e de efeitos externos (comandos de consulta são automáticos); Protegido é o comportamento
# abaixo, intacto. "negar" configurado no projeto vale em qualquer regime. Comando destrutivo óbvio fora da
# pasta pede uma confirmação mesmo no Livre (acidente, não desconfiança).
#
# Regras do Protegido (D2/D6):
# * leitura, análise e sandbox são automáticos (salvo permissão do projeto em contrário);
# * escrita em repositório só numa worktree da conversa (modo Worktree), e só vira commit com o diff aprovado;
# * aplicar o diff no diretório principal e qualquer efeito externo pedem aprovação a cada vez;
# * aprovações são "uma vez" ou "nesta conversa"; pendentes nunca expiram;
# * todo comando tem command_id (idempotente) e a resposta é o estado real depois de aplicar (sem UI otimista);
# * a worktree e o sandbox só enxergam o diretório principal incluído; o sandbox nunca tem rede.
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
import uuid

import difflib
import hashlib

import alfred_atalhos as atalhos
import alfred_fontes as fontes
import alfred_tarefa as tarefa
from alfred_projetos import DESTINOS, NUNCA_AUTO, PERMISSOES_PADRAO, REGIME_PADRAO, Erro, _j, _l, limpar

TIPOS_PASSO = ("ler", "analisar", "comando", "sandbox", "escrever", "esteira", "externo")
# 2.3.3: passo resolvido não roda de novo na retomada ("Tentar de novo" continua do passo que falhou).
RESOLVIDOS = ("concluido", "recusado", "pulado", "nao_verificado", "cancelado", "com_erro")
MAX_RECUPERACAO = 2
MAX_RECUPERACAO_TURNO = 3
TENTATIVAS_ESCRITA = 3   # 1 + 2 novas tentativas com o problema como feedback ao modelo
SO_CONSULTA = {"--version", "-v", "-V", "version", "--help", "-h", "help", "--list-langs"}
REGRAS_PLANO = (
    "\n\nRegras do plano: (1) para saber se um programa, pasta ou arquivo existe, use um passo {cmd} com um comando "
    "de consulta (ex.: [\"ls\", \"-la\", caminho] ou [\"programa\", \"--version\"]) — nunca suponha; \"analisar\" só "
    "raciocina sobre o que passos anteriores leram ou executaram. (2) \"escrever\" cria ou edita arquivos e já cria "
    "as pastas que faltam: não faça passo só para criar pasta; em args.arquivos liste os caminhos relativos à pasta "
    "de trabalho. (3) para testar com uma imagem quando a pessoa não indicou nenhuma, escreva {img} no lugar do "
    "caminho, só dentro de args.comando de um passo {cmd}: o Alfred gera uma imagem com texto conhecido (nunca "
    "escreva {img} dentro de arquivos). (4) siga o lugar e o formato dos exemplos existentes e use só o que os "
    "fatos verificados mostram (versões, idiomas, opções), quando houver; use o nome que a pessoa pediu, na forma "
    "dos exemplos (ex.: minúsculas). (5) use o mínimo de passos; se o pedido "
    "cria algo que roda (script, skill, comando), termine com um passo {cmd} que teste de verdade o programa que ele "
    "usa, chamando o programa direto com a sintaxe do uso nos fatos (nunca abra outro assistente de IA, como "
    "\"opencode run\", \"claude\" ou \"codex\", para testar); não escreva o mesmo arquivo duas vezes.")


NOMES_DESTINO = {"auto": "Automático", "claude": "Claude", "codex": "Codex", "local": "Só local"}


def _executavel_se_script(destino, conteudo):
    """Script com shebang ("#!") que o agente cria ou reescreve sai executável (x onde há r): senão o próprio passo
    de teste do plano bate em "permissão negada" (achado na prova real da 2.3.3)."""
    if isinstance(conteudo, str) and conteudo.startswith("#!"):
        modo = os.stat(destino).st_mode & 0o777
        os.chmod(destino, modo | ((modo & 0o444) >> 2))


def _erro(codigo, msg, tipo="server_error", **extra):
    e = Erro(codigo, msg, tipo)
    e.extra = extra
    return e
PERMISSAO_DO_PASSO = {"ler": "ler_fontes", "sandbox": "executar_sandbox", "comando": "executar_sandbox",
                      "escrever": "escrever_worktree", "esteira": "iniciar_esteira", "externo": "efeito_externo"}
# "Aprovar nesta conversa" não vale para o que sai da máquina nem para mexer no repositório do usuário.
SEM_APROVACAO_DURAVEL = ("efeito_externo", "aplicar_diff", "supervisao", "comando_destrutivo")
# Equilibrado: pergunta antes de escrever e antes de efeito externo.
EQUILIBRADO_PERGUNTA = ("escrever_worktree", "aplicar_diff", "efeito_externo")
RESERVA_TTL_S = 15 * 60
# N1: checkpoint da pasta antes de comando (sem git): cópia com limite; acima disso a cópia é parcial e avisada.
COPIA_MAX_BYTES = 200 * 1024 * 1024
COPIA_MAX_ARQUIVOS = 20000
FORA_COMANDO = "efeitos fora da pasta (rede, outros diretórios, processos e serviços) não são desfeitos"
PRAZO_COMANDO_S = 300
MAX_SAIDA = 6000
MAX_PASSOS = 8
MAX_SANDBOX_BYTES = 64 * 1024 * 1024
MAX_SANDBOX_ARQUIVOS = 5000
PAPEIS_PADRAO = {
    "planejador": {"instrucao": "Planeje passos pequenos e verificáveis; nada fora dos diretórios alvo.",
                   "destino": "auto", "tokens": 4000},
    "executor": {"instrucao": "Execute só o passo pedido; responda no formato exigido, sem texto extra.",
                 "destino": "auto", "tokens": 6000},
    "revisor": {"instrucao": "Revise o resultado contra o objetivo; aponte riscos objetivamente.",
                "destino": "auto", "tokens": 3000},
}
RE_FENCE = re.compile(r"^\s*```[a-zA-Z0-9]*\s*\n(.*?)\n\s*```\s*$", re.S)


def _json_do_modelo(texto):
    t = (texto or "").strip()
    m = RE_FENCE.match(t)
    if m:
        t = m.group(1)
    try:
        return json.loads(t)
    except ValueError:
        i, f = t.find("{"), t.rfind("}")
        if i >= 0 and f > i:
            try:
                return json.loads(t[i:f + 1])
            except ValueError:
                return None
    return None


def git(args, cwd, timeout=60, check=True, env_extra=None, texto=True):
    r = subprocess.run(["git", "-c", "core.quotepath=false", "-c", "commit.gpgsign=false", *args], cwd=cwd,
                       capture_output=True, text=texto, timeout=timeout,
                       env={**{k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "LC_ALL")},
                            "GIT_AUTHOR_NAME": "Alfred", "GIT_AUTHOR_EMAIL": "alfred@localhost.invalid",
                            "GIT_COMMITTER_NAME": "Alfred", "GIT_COMMITTER_EMAIL": "alfred@localhost.invalid",
                            "GIT_TERMINAL_PROMPT": "0", **(env_extra or {})})
    if check and r.returncode != 0:
        raise Erro(409, f"git {args[0]} falhou: {(r.stderr or r.stdout).strip()[:300]}", "conflict")
    return r


def partir_diff(texto):
    """[{arquivo, indice, cabecalho, linhas, mais, menos}] — um item por trecho (hunk)."""
    out, arquivo, cab, cur = [], None, [], None
    for linha in texto.splitlines(keepends=True):
        if linha.startswith("diff --git "):
            arquivo, cab, cur = None, [linha], None
            continue
        if cur is None and (linha.startswith(("index ", "--- ", "+++ ", "new file", "deleted file", "similarity",
                                              "rename ", "old mode", "new mode"))):
            cab.append(linha)
            if linha.startswith("+++ "):
                arquivo = linha[4:].strip()
                arquivo = arquivo[2:] if arquivo.startswith("b/") else arquivo
            if linha.startswith("--- ") and arquivo is None:
                a = linha[4:].strip()
                arquivo = a[2:] if a.startswith("a/") else a
            continue
        if linha.startswith("@@"):
            cur = {"arquivo": arquivo, "cabecalho": "".join(cab), "linhas": [linha]}
            cur["indice"] = sum(1 for x in out if x["arquivo"] == arquivo)
            out.append(cur)
            continue
        if cur is not None:
            cur["linhas"].append(linha)
    for h in out:
        h["texto"] = "".join(h["linhas"])
        h["mais"] = sum(1 for l in h["linhas"][1:] if l.startswith("+"))
        h["menos"] = sum(1 for l in h["linhas"][1:] if l.startswith("-"))
        h["patch"] = h["cabecalho"] + h["texto"]
        del h["linhas"]
    return out


def _sha(caminho):
    if not os.path.isfile(caminho) or os.path.islink(caminho):
        return None
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(65536), b""):
            h.update(bloco)
    return h.hexdigest()


def _diff_texto(raiz, rel, novo):
    """Diff unificado (estilo git) do arquivo atual para o conteúdo novo — visível depois, recolhível."""
    cam = os.path.join(raiz, rel)
    try:
        with open(cam, encoding="utf-8", errors="replace") as f:
            antigo = f.read()
        existia = True
    except OSError:
        antigo, existia = "", False
    linhas = list(difflib.unified_diff(antigo.splitlines(keepends=True), novo.splitlines(keepends=True),
                                       fromfile=f"a/{rel}" if existia else "/dev/null", tofile=f"b/{rel}"))
    if not linhas:
        return ""
    linhas = [l if l.endswith("\n") else l + "\n" for l in linhas]
    return f"diff --git a/{rel} b/{rel}\n" + ("" if existia else "new file mode 100644\n") + "".join(linhas)


class Agente:
    def __init__(self, ponte, estudio, executor, log):
        self.ponte, self.e, self.ex, self.log = ponte, estudio, executor, log
        self.res_lock = threading.Lock()
        self.planos_ativos = set()
        self.lock = threading.Lock()
        db = getattr(ponte.cfg, "db", "") or ""
        base = os.path.dirname(os.path.abspath(db)) if db else "/tmp"
        self.pasta_worktrees = os.path.join(base, "worktrees")
        self.pasta_pontos = os.path.join(base, "pontos")
        self.pasta_amostras = os.path.join(base, "amostras")
        self.pasta_handoff = os.path.join(base, "handoffs")
        with self.e.lock:  # reservas vencidas de uma execução anterior não seguram nada
            self.e.db.execute("DELETE FROM reservas WHERE expira < ?", (time.time(),))
        self.reconciliar()

    def reconciliar(self):
        """2.3.3: plano que ficou "executando" com o turno já encerrado (exceção que derrubou o turno antes da
        2.3.3) vira "interrompido" — retomável, com o passo do meio marcado como falho. Nada fica órfão."""
        with self.e.lock:
            orfaos = [r[0] for r in self.e.db.execute(
                "SELECT p.id FROM planos p JOIN turnos t ON t.id = p.turno_id WHERE p.estado='executando' "
                "AND t.estado <> 'executando'")]
        for pid in orfaos:
            try:
                plano = self.plano(pid)
                p = next((x for x in plano["passos"] if x["estado"] == "executando"), None) or \
                    next((x for x in plano["passos"] if x["estado"] not in RESOLVIDOS), None)
                t = self.e.turno(plano["turno_id"])
                self._interromper(pid, p, t.get("erro") or "o turno foi encerrado no meio deste passo",
                                  falha="sistema", concluir=False)
            except Exception as e:  # noqa: BLE001 — reconciliar nunca impede a subida
                self.log(f"reconciliar {pid}: {type(e).__name__}: {e}")
        # Passo com destino trocado que não terminou (o app fechou no meio): o "Só local" volta.
        with self.e.lock:
            pendurados = [(r[0], r[1], r[2], r[3]) for r in self.e.db.execute(
                "SELECT s.id, s.args, p.conversa_id, p.turno_id FROM passos s JOIN planos p ON p.id = s.plano_id "
                "WHERE s.args LIKE '%_restaurar_destino%'")]
        for sid, args, cid, tid in pendurados:
            try:
                self._restaurar_destino(cid, tid, {"id": sid, "args": _l(args, {})})
            except Exception as e:  # noqa: BLE001
                self.log(f"reconciliar destino {sid}: {type(e).__name__}: {e}")

    @staticmethod
    def regime(conv):
        return conv.get("regime") or REGIME_PADRAO

    def pasta(self, conv):
        """Onde o Livre/Equilibrado trabalha: o diretório principal, ou a pasta da conversa."""
        p = next((d for d in conv["diretorios"] if d["papel"] == "trabalho" and d.get("incluido", True)), None)
        cam = p["caminho"] if p else conv.get("pasta")
        if not cam or not os.path.isdir(cam):
            raise Erro(409, "a conversa não tem pasta de trabalho: escolha uma com /pasta ou em Opções", "conflict")
        for proib in self.e.proibidos:
            rp = os.path.realpath(proib)
            if os.path.realpath(cam) == rp or os.path.realpath(cam).startswith(rp + os.sep):
                raise Erro(403, "os dados do Alfred não são pasta de trabalho", "permission_error")
        return cam

    def usa_sandbox(self, conv):
        """Sandbox: sempre no Protegido; nos outros regimes só se a pessoa ligar (Opções ou /sandbox on)."""
        return self.regime(conv) == "protegido" or bool(conv.get("sandbox"))

    # ---------------------------------------------------------- papéis
    def papeis(self):
        h = self.ponte.harness_http()
        cfg = (h.app or {}).get("agente_papeis") or {}
        out = {k: dict(v) for k, v in PAPEIS_PADRAO.items()}
        for nome, p in cfg.items() if isinstance(cfg, dict) else []:
            if nome in out and isinstance(p, dict):
                if p.get("destino") in DESTINOS:
                    out[nome]["destino"] = p["destino"]
                if isinstance(p.get("tokens"), int) and 500 <= p["tokens"] <= 32000:
                    out[nome]["tokens"] = p["tokens"]
                if isinstance(p.get("instrucao"), str) and p["instrucao"].strip():
                    out[nome]["instrucao"] = p["instrucao"].strip()[:2000]
        return out

    # ------------------------------------------------------ permissões
    def permissoes_base(self, conv):
        if conv["projeto_id"]:
            return self.e.projeto(conv["projeto_id"])["permissoes"]
        return dict(PERMISSOES_PADRAO)

    def permissao(self, conv, acao):
        """auto | perguntar | negar — regime da conversa + projeto (G37) + aprovação 'nesta conversa' (D2)."""
        v = self.permissoes_base(conv).get(acao, "perguntar")
        reg = self.regime(conv)
        if v == "negar":
            return "negar"
        if reg == "livre":
            return "auto"
        if reg == "equilibrado":
            v = "perguntar" if acao in EQUILIBRADO_PERGUNTA else "auto"
        if v == "perguntar" and acao not in SEM_APROVACAO_DURAVEL:
            with self.e.lock:
                if self.e.db.execute("SELECT 1 FROM permissoes_conversa WHERE conversa_id=? AND acao=?",
                                     (conv["id"], acao)).fetchone():
                    return "auto"
        return v

    # -------------------------------------------------------- reservas
    def reservar(self, tipo, alvo, dono, ttl=RESERVA_TTL_S):
        """Reserva persistida no SQLite com expiração (lacuna 13): sobrevive a reinício, então o plano retomado
        (mesmo dono) continua e outro dono não escreve no mesmo alvo até a reserva vencer ou ser liberada."""
        agora = time.time()
        with self.res_lock, self.e.lock:
            l = self.e.db.execute("SELECT dono, expira FROM reservas WHERE tipo=? AND alvo=?", (tipo, alvo)).fetchone()
            if l is not None and l[0] != dono and l[1] > agora:
                raise Erro(409, f"{tipo} {alvo} reservado por {l[0]}", "conflict")
            self.e.db.execute("INSERT OR REPLACE INTO reservas VALUES (?,?,?,?,?)",
                              (tipo, alvo, dono, agora if l is None or l[0] != dono else
                               self.e.db.execute("SELECT desde FROM reservas WHERE tipo=? AND alvo=?",
                                                 (tipo, alvo)).fetchone()[0], agora + ttl))

    def liberar(self, tipo, alvo, dono):
        with self.res_lock, self.e.lock:
            self.e.db.execute("DELETE FROM reservas WHERE tipo=? AND alvo=? AND dono=?", (tipo, alvo, dono))

    def reservas_ativas(self):
        with self.e.lock:
            return [dict(zip(("tipo", "alvo", "dono", "desde", "expira"), r)) for r in self.e.db.execute(
                "SELECT tipo, alvo, dono, desde, expira FROM reservas WHERE expira >= ? ORDER BY desde", (time.time(),))]

    # -------------------------------------------------------- worktree
    def principal(self, conv):
        p = next((d for d in conv["diretorios"] if d["papel"] == "trabalho" and d.get("incluido", True)), None)
        if p is None:
            raise Erro(409, "a conversa não tem diretório principal (papel trabalho) incluído", "conflict")
        return p

    def worktree(self, conv, criar=True):
        """Worktree da conversa (modo Worktree), criada no primeiro uso em <dados>/worktrees/<conversa>."""
        if conv["modo"] != "worktree":
            raise Erro(409, "conversa em modo Local: escrita só em conversa Worktree (escolhida na criação)",
                       "permission_error")
        if conv.get("worktree") and os.path.isdir(conv["worktree"]):
            return conv["worktree"]
        if not criar:
            return None
        p = self.principal(conv)
        topo = fontes.eh_repositorio(p["caminho"])
        if not topo:
            raise Erro(409, "o diretório principal não é um repositório git", "conflict")
        os.makedirs(self.pasta_worktrees, mode=0o700, exist_ok=True)
        destino = os.path.join(self.pasta_worktrees, conv["id"])
        ramo = f"alfred/{conv['id']}"
        if not os.path.isdir(destino):
            base = git(["rev-parse", "HEAD"], p["caminho"]).stdout.strip()
            git(["worktree", "add", "-q", "-b", ramo, destino, base], p["caminho"])
        with self.e.lock:
            self.e.db.execute("UPDATE conversas SET worktree=?, modo='worktree' WHERE id=?", (destino, conv["id"]))
        sub = os.path.relpath(p["caminho"], topo)
        return destino if sub == "." else os.path.join(destino, sub)

    def raiz_de_trabalho(self, conv):
        """Onde ler/rodar: a worktree (se existir); no Protegido, o diretório principal; no Livre/Equilibrado, a
        pasta da conversa (que pode não ser diretório alvo, como a pasta pessoal)."""
        if conv["modo"] == "worktree":
            wt = self.worktree(conv, criar=False)
            if wt:
                return wt
        if self.regime(conv) != "protegido":
            return self.pasta(conv)
        return self.principal(conv)["caminho"]

    def _globs(self, conv):
        p = next((d for d in conv["diretorios"] if d["papel"] == "trabalho" and d.get("incluido", True)), None)
        return p["globs"] if p else ["**/*"]

    # --------------------------------------------------------- sandbox
    def arquivos_para_sandbox(self, raiz, globs):
        """Só arquivos do diretório principal (ou da worktree dele), respeitando .gitignore e globs, sem segredo."""
        rels = fontes._git_lista(raiz)
        if rels is None:
            rels, _ = fontes.listar(raiz, globs)
        out, total = {}, 0
        for rel in sorted(set(rels)):
            if len(out) >= MAX_SANDBOX_ARQUIVOS:
                break
            if fontes.eh_segredo(rel) or not fontes.casa_globs(rel, globs) or ".." in rel.split("/"):
                continue
            cam = os.path.join(raiz, rel)
            if not os.path.isfile(cam) or not fontes.dentro(raiz, cam):
                continue
            tam = os.path.getsize(cam)
            if total + tam > MAX_SANDBOX_BYTES:
                break
            with open(cam, "rb") as f:
                out[rel] = f.read()
            total += tam
        return out

    def _autorizar_execucao_local_sem_web(self, conv):
        # Leitura e marcação compartilham a trava com o broker. Após o retorno,
        # a marca local também impede que uma nova busca web comece.
        with self.e.trava_taint_navegador:
            if self.e.taint_navegador(conv['id'])['web']:
                raise Erro(403, 'execução bloqueada após conteúdo web externo', 'policy_blocked')
            self.e.marcar_taint_navegador(conv['id'], 'local')

    def rodar_sandbox(self, conv, argv, prazo_s=None):
        self._autorizar_execucao_local_sem_web(conv)
        h = self.ponte.harness_http()
        sandbox, problema = h._sandbox()
        if problema is not None:
            raise Erro(503, f"sandbox indisponível: {problema['motivo']} — {problema['sugestao']}", "setup_required")
        p = self.principal(conv)
        if not fontes.raiz_valida(p["caminho"], self.e.proibidos):
            raise Erro(409, "diretório principal inválido ou trocado por symlink desde o cadastro", "conflict")
        raiz = self.raiz_de_trabalho(conv)
        arquivos = self.arquivos_para_sandbox(raiz, p["globs"])
        from harness.contracts.protocols import CancelToken
        limite = (prazo_s or h.app["sandbox"]["timeout_s"]) + 10
        r = sandbox.run(list(argv), arquivos, deadline=time.monotonic() + limite, cancel=CancelToken())
        from harness.contracts.errors import sanitize_text
        return {"argv": list(argv), "exit_code": r.exit_code, "timeout": r.timed_out, "arquivos": len(arquivos),
                "stdout": sanitize_text((r.stdout or "")[-6000:], 6000),
                "stderr": sanitize_text((r.stderr or "")[-3000:], 3000), "raiz": "worktree" if raiz != p["caminho"]
                else "principal", "rede": False}

    # ------------------------------------------------------ aprovações
    def pedir_aprovacao(self, conv, *, acao, resumo, detalhe=None, turno_id=None, passo_id=None):
        aid = "ap-" + uuid.uuid4().hex[:12]
        with self.e.lock:
            self.e.db.execute("INSERT INTO aprovacoes VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                              (aid, conv["id"], turno_id, passo_id, acao, resumo[:500], _j(detalhe or {}),
                               "pendente", None, time.time(), None))
            self.e.db.execute("UPDATE conversas SET estado='aguardando', atualizada=? WHERE id=?",
                              (time.time(), conv["id"]))
        self.ex.publicar("aprovacao", {"conversa_id": conv["id"], "aprovacao_id": aid, "acao": acao,
                                       "estado": "pendente"})
        return self.aprovacao(aid)

    def aprovacao(self, aid):
        with self.e.lock:
            l = self.e.db.execute("SELECT * FROM aprovacoes WHERE id=?", (aid,)).fetchone()
        if l is None:
            raise Erro(404, f"aprovação {aid} não existe", "not_found")
        d = dict(l)
        d["detalhe"] = _l(d["detalhe"], {})
        d["duravel_permitido"] = d["acao"] not in SEM_APROVACAO_DURAVEL
        return d

    def aprovacoes(self, conversa_id=None, pendentes=True):
        onde, args = [], []
        if conversa_id:
            onde.append("conversa_id=?")
            args.append(conversa_id)
        if pendentes:
            onde.append("estado='pendente'")
        with self.e.lock:
            ls = self.e.db.execute("SELECT id FROM aprovacoes" + (" WHERE " + " AND ".join(onde) if onde else "")
                                   + " ORDER BY criado DESC LIMIT 500", args).fetchall()
        return [self.aprovacao(l[0]) for l in ls]

    def decidir_aprovacao(self, aid, doc):
        """'aprovar_uma_vez' | 'aprovar_conversa' | 'recusar', com command_id. Devolve o estado real depois."""
        cmd = doc.get("command_id")
        decisao = doc.get("decisao")
        if decisao not in ("aprovar_uma_vez", "aprovar_conversa", "recusar"):
            raise Erro(400, "decisao deve ser aprovar_uma_vez, aprovar_conversa ou recusar")
        with self.e.lock:
            feito = self.e._comando_feito(cmd, "aprovacao", aid)
        if feito:
            return feito
        ap = self.aprovacao(aid)
        if ap["estado"] != "pendente":
            raise Erro(409, f"aprovação já decidida ({ap['estado']})", "conflict")
        if decisao == "aprovar_conversa" and not ap["duravel_permitido"]:
            raise Erro(400, "esta ação exige aprovação a cada vez (efeito externo ou aplicar no repositório)")
        estado = "recusada" if decisao == "recusar" else "aprovada"
        with self.e.lock:
            n = self.e.db.execute("UPDATE aprovacoes SET estado=?, escopo=?, decidido=? WHERE id=? AND estado='pendente'",
                                  (estado, None if decisao == "recusar" else
                                   ("conversa" if decisao == "aprovar_conversa" else "uma_vez"), time.time(), aid)
                                  ).rowcount
            if n == 0:
                raise Erro(409, "aprovação já decidida", "conflict")
            if decisao == "aprovar_conversa":
                self.e.db.execute("INSERT OR IGNORE INTO permissoes_conversa VALUES (?,?,?)",
                                  (ap["conversa_id"], self._acao_permissao(ap["acao"]), time.time()))
        resultado = self._efeito_da_aprovacao(ap, estado)
        final = {**self.aprovacao(aid), "efeito": resultado}
        with self.e.lock:
            self.e._comando_gravar(cmd, "aprovacao", aid, final)
        self.ex.publicar("aprovacao", {"conversa_id": ap["conversa_id"], "aprovacao_id": aid, "acao": ap["acao"],
                                       "estado": estado})
        return final

    @staticmethod
    def _acao_permissao(acao):
        return {"plano": "plano", "diff": "escrever_worktree", "sandbox": "executar_sandbox", "ler": "ler_fontes",
                "esteira": "iniciar_esteira", "externo": "efeito_externo", "aplicar_diff": "aplicar_diff",
                "commit": "escrever_worktree", "escrever": "escrever_worktree", "comando": "comando"}.get(acao, acao)

    def _aprovado_na_conversa(self, conv, acao):
        with self.e.lock:
            return self.e.db.execute("SELECT 1 FROM permissoes_conversa WHERE conversa_id=? AND acao=?",
                                     (conv["id"], acao)).fetchone() is not None

    def _efeito_da_aprovacao(self, ap, estado):
        conv = self.e.conversa(ap["conversa_id"])
        if ap["acao"] == "supervisao" and getattr(self.ponte, "supervisora", None) is not None:
            return self.ponte.supervisora.apos_aprovacao(ap, estado)
        if ap["acao"] == "aplicar_diff":
            return self._aplicar_no_principal(conv) if estado == "aprovada" else {"aplicado": False}
        if ap["acao"] == "commit":
            return self._commit(conv, ap["detalhe"].get("mensagem") or "alfred: alterações aprovadas") \
                if estado == "aprovada" else {"commit": None}
        if ap["passo_id"]:
            self._retomar_plano_apos(ap, estado)
            return {"plano": "retomado" if estado == "aprovada" else "interrompido"}
        return {}

    # ---------------------------------------------------------- planos
    def plano(self, pid):
        with self.e.lock:
            l = self.e.db.execute("SELECT * FROM planos WHERE id=?", (pid,)).fetchone()
            if l is None:
                raise Erro(404, f"plano {pid} não existe", "not_found")
            passos = [dict(x) for x in self.e.db.execute("SELECT * FROM passos WHERE plano_id=? ORDER BY n", (pid,))]
        for p in passos:
            p["args"] = _l(p["args"], {})
            p["resultado"] = _l(p["resultado"], None)
        return {**dict(l), "passos": passos}

    def planos(self, cid):
        with self.e.lock:
            ids = [r[0] for r in self.e.db.execute("SELECT id FROM planos WHERE conversa_id=? ORDER BY criado", (cid,))]
        return [self.plano(i) for i in ids]

    def _passo(self, sid, **campos):
        campos["atualizado"] = time.time()
        if "resultado" in campos:
            campos["resultado"] = _j(campos["resultado"])
        with self.e.lock:
            self.e.db.execute("UPDATE passos SET " + ", ".join(f"{k}=?" for k in campos) + " WHERE id=?",
                              (*campos.values(), sid))
            l = self.e.db.execute("SELECT plano_id, n, tipo FROM passos WHERE id=?", (sid,)).fetchone()
        if l is not None:
            with self.e.lock:
                cid = self.e.db.execute("SELECT conversa_id FROM planos WHERE id=?", (l[0],)).fetchone()[0]
            self.ex.publicar("passo", {"conversa_id": cid, "plano_id": l[0], "passo": l[1], "tipo": l[2],
                                       "estado": campos.get("estado")})

    def _estado_plano(self, pid, estado):
        with self.e.lock:
            self.e.db.execute("UPDATE planos SET estado=?, atualizado=? WHERE id=?", (estado, time.time(), pid))

    def destino_efetivo(self, t, papel, destino=None):
        return destino or (t["destino"] if t["destino"] != "auto" else self.papeis()[papel]["destino"])

    def chamar_modelo(self, t, sufixo, pedido, contexto, papel, json_estrito=False, destino=None, preset=None):
        """Uma geração do agente pelo harness, com request_id derivado (idempotente na retomada). `destino`:
        troca escolhida pela pessoa só para este passo (2.3.3)."""
        import alfred_harness as ah
        h = self.ponte.harness_http()
        pap = self.papeis()[papel]
        doc = {"request_id": f"{t['request_id']}-{sufixo}", "subtask": f"[{papel}] {pap['instrucao']}\n\n{pedido}",
               "clean_context": contexto, "conversation_id": t["conversa_id"],
               "destino": self.destino_efetivo(t, papel, destino),
               "modelos": self.e.conversa(t["conversa_id"])["modelos"]}
        if preset and h.preset(preset) is not None:
            doc["preset"] = preset
        elif json_estrito and h.preset("json-estrito") is not None:
            doc["preset"] = "json-estrito"
        try:
            res, _ = h.executar(doc, self.ex.ator(), ah.CancelToken())
        except ah.ErroPedido as e:
            raise Erro(e.codigo, e.msg, e.tipo)
        self.e.atualizar_trabalho(t["id"], fases=[{"etapa": sufixo, "papel": papel, "fonte": res.source.value,
                                                   "modelo": res.model, "tentativas": res.attempts,
                                                   "status": res.status.value, "destino": doc["destino"]}])
        custo = res.cost_usd
        trab = self.e.turno(t["id"])["trabalho"]
        acum = trab.get("custo_agente", {"conhecido": 0.0, "sem_custo": 0})
        if custo is None and res.attempts:
            acum["sem_custo"] += 1
        elif custo:
            acum["conhecido"] = round(acum["conhecido"] + custo, 6)
        self.e.atualizar_trabalho(t["id"], custo_agente=acum)
        if res.status is ah.HarnessStatus.AWAITING_USER_CHOICE:
            raise Erro(409, "o provedor recusou um passo do agente; decida na conversa", "awaiting_user_choice")
        if not (res.valid or res.status.value in ("success", "produced_unchecked")):
            raise _erro(502, "; ".join(f"{e.code.value}: {e.message_sanitized}" for e in res.errors) or res.status.value,
                        "server_error", codigos=[e.code.value for e in res.errors], status=res.status.value)
        return res.output or ""

    def rodar_turno(self, t, anexos):
        """Turno em modo agente: planeja (planejador) e espera aprovação do plano, salvo aprovação nesta conversa."""
        conv = self.e.conversa(t["conversa_id"])
        with self.e.lock:
            existente = self.e.db.execute("SELECT id FROM planos WHERE turno_id=?", (t["id"],)).fetchone()
        if existente:  # retomada depois de reinício: continua o plano que já existe
            plano = self.plano(existente[0])
            if plano["estado"] == "executando":
                self.executar_plano(plano["id"])
            return
        reg = self.regime(conv)
        fatos = None
        if reg != "protegido":
            raiz = self.pasta(conv)
            if not os.access(raiz, os.R_OK | os.X_OK):   # nenhuma chamada gasta numa pasta que não dá para abrir
                expl = tarefa.explicar_permissao(raiz, "ler")
                self.e.atualizar_trabalho(t["id"], retomada={"explicacao": expl, "antes_do_plano": True})
                raise Erro(403, f"permissão negada: {expl['texto']}", "permission_error")
            # O plano nasce da máquina: programas citados no pedido, versões, pastas de configuração e exemplos
            # existentes (Equilibrado só olha o sistema de arquivos: rodar programa ali pergunta antes).
            fatos = tarefa.descobrir(t["pedido"], raiz, executar=reg == "livre", limpar=limpar,
                                     eh_segredo=fontes.eh_segredo, excluir=self.e.proibidos)
            if fatos["comandos"]:
                self.e.atualizar_trabalho(t["id"], comandos=[shlex.join(c["argv"]) for c in fatos["comandos"]],
                                          terminal=[{"comando": shlex.join(c["argv"]), "exit": c["exit"],
                                                     "onde": "pasta", "saida": c["saida"][-2000:]}
                                                    for c in fatos["comandos"]])
        snap = self.ex.contexto_do_turno(t, anexos)
        tipos = [x for x in TIPOS_PASSO if x != ("comando" if reg == "protegido" else "sandbox")]
        if not any(d["papel"] == "trabalho" and d.get("incluido", True) for d in conv["diretorios"]):
            tipos.remove("esteira")   # esteira é do backlog de um projeto; sem ele o planejador nem a vê
        cmd = "sandbox" if "sandbox" in tipos else "comando"
        pedido = (f"Objetivo do usuário:\n{t['pedido']}\n\nResponda SOMENTE com JSON: {{\"objetivo\": texto, \"passos\": "
                  f"[{{\"tipo\": um de {tipos}, \"descricao\": texto, \"papel\": planejador|executor|revisor, "
                  f"\"args\": objeto}}]}}. Args: ler {{arquivos: [caminhos relativos à pasta de trabalho]}}, "
                  f"analisar {{pergunta}}, {cmd} {{comando: [argv]}}, "
                  f"escrever {{instrucao, arquivos}}, esteira {{acao: iniciar}}, externo {{descricao}}. "
                  f"No máximo {MAX_PASSOS} passos." + REGRAS_PLANO.format(cmd=cmd, img=tarefa.MARCADOR_IMAGEM))
        if fatos and fatos["texto"]:
            pedido += ("\n\nFatos verificados agora nesta máquina (o Alfred executou e leu; use estes caminhos e "
                       f"formatos, não suponha outros):\n{fatos['texto']}")
        try:
            bruto = self.chamar_modelo(t, "plano", pedido, snap["texto"], "planejador", json_estrito=True)
        except Erro as e:
            if e.tipo == "awaiting_user_choice":
                self.e.concluir_turno(t["id"], estado="falhou", erro="o provedor recusou o planejamento: "
                                      "reformule ou troque o destino do turno")
                return
            raise
        doc = _json_do_modelo(bruto)
        passos = (doc or {}).get("passos") if isinstance(doc, dict) else None
        if not isinstance(passos, list) or not passos:
            raise Erro(502, "o planejador não devolveu um plano JSON válido", "server_error")
        pid = "pl-" + uuid.uuid4().hex[:12]
        agora = time.time()
        desloc = 1 if fatos and fatos["ferramentas"] else 0
        with self.e.lock:
            self.e.db.execute("BEGIN")
            try:
                self.e.db.execute("INSERT INTO planos VALUES (?,?,?,?,?,?,?)",
                                  (pid, conv["id"], t["id"], "aguardando_aprovacao",
                                   str(doc.get("objetivo") or t["pedido"])[:500], agora, agora))
                if desloc:   # a descoberta já aconteceu: entra no plano como passo feito, com a evidência
                    nomes = [f["nome"] for f in fatos["ferramentas"]]
                    self.e.db.execute("INSERT INTO passos VALUES (?,?,?,?,?,?,?,?,?,?)", (
                        "ps-" + uuid.uuid4().hex[:12], pid, 1, "descobrir",
                        f"Descobrir nesta máquina: {', '.join(nomes)} (programa, versão, configuração, exemplos)",
                        "executor", _j({"ferramentas": nomes}), "concluido",
                        _j({"descoberta": fatos["ferramentas"], "resposta": fatos["texto"][:8000],
                            "comandos": [c["argv"] for c in fatos["comandos"]]}), agora))
                for i, p in enumerate(passos[:MAX_PASSOS], 1 + desloc):
                    tipo = p.get("tipo") if isinstance(p, dict) else None
                    if tipo not in TIPOS_PASSO:
                        raise Erro(502, f"passo {i}: tipo inválido {tipo!r}", "server_error")
                    papel = p.get("papel") if p.get("papel") in PAPEIS_PADRAO else "executor"
                    args = p.get("args") if isinstance(p.get("args"), dict) else {}
                    if tipo == "escrever":
                        args = tarefa.normalizar_alvos(args)
                    self.e.db.execute("INSERT INTO passos VALUES (?,?,?,?,?,?,?,?,?,?)",
                                      ("ps-" + uuid.uuid4().hex[:12], pid, i, tipo, str(p.get("descricao") or tipo)[:300],
                                       papel, _j(args), "pendente", None, agora))
                self.e.db.execute("COMMIT")
            except Exception:
                self.e.db.execute("ROLLBACK")
                raise
        self.e.atualizar_trabalho(t["id"], plano_id=pid)
        if reg != "protegido":   # destino de escrita sem permissão: avisa antes de gastar chamadas gerando arquivos
            self._ancorar_plano(pid, self.pasta(conv))
            problema = self._checar_destinos(conv, pid)
            if problema:
                return self._interromper(pid, problema.pop("passo"), problema["texto"], explicacao=problema,
                                         falha="permissao")
        if self.permissao(conv, "plano") == "auto":
            self._estado_plano(pid, "executando")
            self.executar_plano(pid)
            return
        plano = self.plano(pid)
        self.pedir_aprovacao(conv, acao="plano", resumo=f"Plano com {len(plano['passos'])} passo(s): {plano['objetivo']}",
                             detalhe={"plano_id": pid, "passos": [(p["n"], p["tipo"], p["descricao"])
                                                                  for p in plano["passos"]]},
                             turno_id=t["id"], passo_id="plano:" + pid)
        self.e.concluir_turno(t["id"], estado="aguardando_aprovacao", resposta=f"Plano proposto: {plano['objetivo']}")

    def _retomar_plano_apos(self, ap, estado):
        sid = ap["passo_id"]
        if sid.startswith("plano:"):
            pid = sid.split(":", 1)[1]
            if estado != "aprovada":
                self._estado_plano(pid, "recusado")
                t = self.plano(pid)["turno_id"]
                self.e.concluir_turno(t, estado="concluido", resposta="Plano recusado pelo usuário; nada foi executado.")
                return
            self._estado_plano(pid, "executando")
            self._em_fundo(pid)
            return
        with self.e.lock:
            l = self.e.db.execute("SELECT plano_id FROM passos WHERE id=?", (sid,)).fetchone()
        if l is None:
            return
        pid = l[0]
        if estado != "aprovada":
            self._passo(sid, estado="recusado", resultado={"motivo": "recusado pelo usuário"})
            if ap["acao"] == "diff":
                self._descartar_worktree(self.e.conversa(ap["conversa_id"]))
            self._finalizar(pid, "recusado")
            return
        if ap["acao"] == "diff":
            r = self._commit(self.e.conversa(ap["conversa_id"]), ap["detalhe"].get("mensagem") or "alfred: diff aprovado")
            atual = next((x.get("resultado") or {} for x in self.plano(pid)["passos"] if x["id"] == sid), {})
            self._passo(sid, estado="concluido", resultado={**atual, "commit": r.get("commit"),
                                                            "diff_aprovado": self.aprovacao(ap["id"])["escopo"] or "uma_vez"})
        else:
            self._passo(sid, estado="aprovado")
        self._estado_plano(pid, "executando")
        self._em_fundo(pid)

    def _em_fundo(self, pid):
        self.ponte.fundo.iniciar(self._executar_seguro, pid)

    def _executar_seguro(self, pid):
        try:
            self.executar_plano(pid)
        except Exception as e:  # noqa: BLE001
            if self.ex.fechando():
                return
            self.log(f"plano {pid}: {type(e).__name__}: {e}")
            self._interromper(pid, None, str(getattr(e, "msg", e))[:300], falha="sistema")

    def executar_plano(self, pid):
        with self.lock:
            if pid in self.planos_ativos:
                return
            self.planos_ativos.add(pid)
        try:
            self._executar_plano(pid)
        finally:
            with self.lock:
                self.planos_ativos.discard(pid)

    def _executar_plano(self, pid):
        plano = self.plano(pid)
        t = self.e.turno(plano["turno_id"])
        if t["estado"] != "executando":
            with self.e.lock:
                self.e.db.execute("UPDATE turnos SET estado='executando' WHERE id=?", (t["id"],))
                self.e.db.execute("UPDATE conversas SET estado='rodando' WHERE id=?", (t["conversa_id"],))
            t = self.e.turno(t["id"])
        conv = self.e.conversa(t["conversa_id"])
        dono = f"plano:{pid}"
        for p in plano["passos"]:
            if p["estado"] in RESOLVIDOS:
                continue
            if p["tipo"] in ("analisar", "escrever", "esteira") and self._margem_encerramento(conv["id"], t.get("preset")):
                return self._interromper(pid, p, "limite próximo: pausa segura antes do próximo passo", falha="orcamento")
            perm = PERMISSAO_DO_PASSO.get(p["tipo"])
            nivel = self.permissao(conv, perm) if perm else "auto"
            if nivel == "negar":
                self._passo(p["id"], estado="recusado", resultado={"motivo": f"permissão {perm} negada no projeto"})
                return self._finalizar(pid, "recusado", erro=f"passo {p['n']} ({p['tipo']}) sem permissão")
            reg = self.regime(conv)
            precisa = p["estado"] != "aprovado" and (
                (nivel == "perguntar" and p["tipo"] not in ("escrever", "comando")
                 and not (p["tipo"] == "sandbox" and reg != "protegido"))
                or (p["tipo"] == "externo" and reg != "livre"))
            if precisa:
                self._passo(p["id"], estado="aguardando_aprovacao")
                self.pedir_aprovacao(conv, acao=p["tipo"], resumo=f"Passo {p['n']}: {p['descricao']}",
                                     detalhe={"plano_id": pid, "args": p["args"]}, turno_id=t["id"], passo_id=p["id"])
                self._estado_plano(pid, "aguardando_aprovacao")
                self.e.concluir_turno(t["id"], estado="aguardando_aprovacao", resposta=t.get("resposta"))
                return
            self._passo(p["id"], estado="executando")
            try:
                return_now, res = self._rodar_passo_com_teto(conv, t, p, reg, dono, pid)
            finally:
                if p["args"].get("_restaurar_destino"):
                    self._restaurar_destino(conv["id"], t["id"], p)
            if return_now:
                return res
            estado = res.pop("_estado", "concluido") if isinstance(res, dict) else "concluido"
            self._passo(p["id"], estado=estado, resultado=res)
        self._finalizar(pid, "concluido")

    def _restaurar_destino(self, cid, tid, p):
        destino = p["args"].get("_restaurar_destino")
        with self.e.lock:
            l = self.e.db.execute("SELECT args FROM passos WHERE id=?", (p["id"],)).fetchone()
            args = {k: v for k, v in _l(l[0] if l else None, {}).items() if k != "_restaurar_destino"}
            self.e.db.execute("UPDATE passos SET args=? WHERE id=?", (_j(args), p["id"]))
        p["args"] = args
        self.e.atualizar_conversa(cid, {"destino": destino}, origem="sistema", turno_id=tid)

    def _recuperar_passo(self, conv, t, p, falha, extra):
        """Micro-replano restrito a geração de formato ou análise sem efeitos laterais."""
        codigos_brutos = extra.get("codigos")
        if codigos_brutos is None:
            codigos_brutos = ()
        if isinstance(codigos_brutos, str):
            codigos_brutos = (codigos_brutos,)
        if not isinstance(codigos_brutos, (tuple, list, set)) or not all(isinstance(c, str) for c in codigos_brutos):
            return None
        codigos = set(codigos_brutos)
        proibidos = {"recusa", "policy_blocked", "policy_ambiguous", "provider_refusal", "refusal_uncertain",
                     "budget_exhausted", "cancelled", "privacy_mode", "ia_externa", "fora_da_pasta",
                     "login_necessario", "captcha_detectado"}
        status = extra.get("status")
        if status is not None and not isinstance(status, str):
            return None
        if (p.get("estado") in RESOLVIDOS or codigos & proibidos or
                status in proibidos | {"awaiting_user_choice"}):
            return None
        formato_seguro = falha == "formato" and p["tipo"] == "escrever" and p["estado"] != "aprovado"
        temporario = (falha == "modelo" and p["tipo"] == "analisar" and codigos and
                      codigos <= {"timeout", "unavailable", "rate_limit", "invalid_artifact"})
        if not (formato_seguro or temporario) or self._margem_encerramento(conv["id"], t.get("preset")):
            return None
        trabalho = self.e.turno(t["id"])["trabalho"]
        registro = trabalho.get("recuperacoes") or {"total": 0, "passos": {}}
        passos = dict(registro.get("passos") or {})
        numero = int(passos.get(str(p["n"]), 0))
        total = int(registro.get("total") or 0)
        if numero >= MAX_RECUPERACAO or total >= MAX_RECUPERACAO_TURNO:
            return None
        numero += 1
        passos[str(p["n"])] = numero
        self.e.atualizar_trabalho(t["id"], recuperacoes={"total": total + 1, "passos": passos})
        pedido = ("Replaneje somente a instrução deste passo, sem trocar tipo, arquivos, destino ou permissões. "
                  "Responda JSON com o campo instrucao, curto e específico. "
                  f"Passo: {p['descricao']}. Problema: {falha}.")
        try:
            bruto = self.chamar_modelo(t, f"recuperacao-p{p['n']}-{numero}", pedido,
                                       self._pacote_compacto(conv, t, p), "planejador", json_estrito=True,
                                       destino=self.destino_efetivo(t, p["papel"], p["args"].get("_destino")))
        except Erro:
            return None
        doc = _json_do_modelo(bruto)
        instrucao = doc.get("instrucao") if isinstance(doc, dict) else None
        if not isinstance(instrucao, str) or not instrucao.strip() or len(instrucao) > 1000:
            return None
        args = dict(p["args"])
        campo = "instrucao" if p["tipo"] == "escrever" else "pergunta"
        original = str(args.get(campo) or p["descricao"])
        args[campo] = original + "\nAjuste para esta tentativa: " + instrucao.strip()
        args["_rodada"] = int(args.get("_rodada") or 0) + 1
        with self.e.lock:
            self.e.db.execute("UPDATE passos SET args=?, atualizado=? WHERE id=?", (_j(args), time.time(), p["id"]))
        return {**p, "args": args}

    def _rodar_passo_com_teto(self, conv, t, p, reg, dono, pid):
        """(encerrar_agora, valor): roda um passo; falha vira interrupção retomável, nunca abandona o plano."""
        try:
            if p["tipo"] in ("escrever", "esteira", "externo"):
                # Escrita e esteiras também podem acionar ferramentas ou código.
                self._autorizar_execucao_local_sem_web(conv)
            if p["tipo"] == "escrever":
                direto = reg != "protegido"
                alvo_res = ("pasta", self.pasta(conv)) if direto else ("worktree", conv["id"])
                self.reservar(*alvo_res, dono)
                try:
                    res = self._passo_escrever_direto(conv, t, p) if direto else self._passo_escrever(conv, t, p)
                finally:
                    self.liberar(*alvo_res, dono)
            elif p["tipo"] in ("comando", "sandbox"):
                res = self._passo_comando(conv, t, p)
            else:
                res = getattr(self, f"_passo_{p['tipo']}")(conv, t, p)
            if res.get("aguardando"):
                self._estado_plano(pid, "aguardando_aprovacao")
                self.e.concluir_turno(t["id"], estado="aguardando_aprovacao", resposta=t.get("resposta"))
                return True, None
        except Erro as e:
            extra = getattr(e, "extra", None) or {}
            b = (e.msg or "").lower()
            falha = extra.get("falha") or (
                "permissao" if e.tipo == "permission_error" else
                "recusa" if e.tipo == "awaiting_user_choice" else
                "orcamento" if e.tipo == "budget_exceeded" or "budget" in b or "max_calls" in b else
                "modelo" if e.codigo == 502 or e.tipo.startswith("local_") else "passo")
            if falha in ("modelo", "formato") and self._saldo_esgotado(conv["id"]):
                # Com o tempo da conversa no fim, o harness ainda tenta listar os modelos com prazo ~0 e devolve
                # "nenhum runtime/modelo local" — a causa real é o limite, e é ele que a conversa explica.
                falha = "orcamento"
            recuperado = self._recuperar_passo(conv, t, p, falha, extra)
            if recuperado is not None:
                return self._rodar_passo_com_teto(conv, t, recuperado, reg, dono, pid)
            return True, self._interromper(pid, p, e.msg, explicacao=extra.get("explicacao"), falha=falha,
                                           tentativas=extra.get("tentativas"))
        except OSError as e:  # 2.3.3: erro do sistema vira explicação com saída, nunca "falha interna"
            if tarefa.eh_permissao(e):
                expl = tarefa.explicar_permissao(e.filename, "gravar" if p["tipo"] == "escrever" else "ler", e)
                return True, self._interromper(pid, p, f"permissão negada: {expl['texto']}", explicacao=expl,
                                               falha="permissao")
            return True, self._interromper(pid, p, f"{type(e).__name__}: {e}"[:300], falha="sistema")
        return False, res

    def _finalizar(self, pid, estado, erro=None):
        plano = self.plano(pid)
        self._estado_plano(pid, estado)
        t = self.e.turno(plano["turno_id"])
        conv = self.e.conversa(t["conversa_id"])
        trab = t["trabalho"]
        reconhecimentos, limpeza, raiz = [], None, None
        try:
            raiz = self.pasta(conv) if self.regime(conv) != "protegido" else self.raiz_de_trabalho(conv)
        except Erro:
            raiz = None
        if raiz and estado == "concluido":
            reconhecimentos = self._reconhecer(plano, raiz)
        if raiz:
            limpeza = self._limpar(plano)
        plano = self.plano(pid)
        # tempo real do turno: do envio (ou da retomada) ao fim, somando as retomadas
        desde = trab.get("exec_desde") or t.get("criado") or time.time()
        dur = int((trab.get("duracao_ms") or 0) + max(0.0, time.time() - desde) * 1000)
        fases = trab.get("fases") or []
        externos = sorted({f.get("destino") for f in fases if f.get("fonte") == "frontier_cli"} - {None})
        custo = trab.get("custo_agente", {"conhecido": 0.0, "sem_custo": 0})
        resposta = tarefa.resumo_tarefa(plano["passos"], estado if estado != "recusado" else "concluido", raiz or "",
                                        reconhecimentos=reconhecimentos, limpeza=limpeza, custo=custo["conhecido"],
                                        externo=", ".join(NOMES_DESTINO.get(x, x) for x in externos) or None)
        if estado == "recusado":
            resposta = "**Tarefa recusada; nada mais foi executado.**"
        # listas são somadas por atualizar_trabalho: o log de uma execução anterior (retomada) é trocado, não somado
        self.e.atualizar_trabalho(t["id"], passos_log=None, reconhecimento=None)
        self.e.atualizar_trabalho(t["id"], duracao_ms=dur, exec_desde=None, objetivo=plano["objetivo"],
                                  reconhecimento=reconhecimentos, limpeza=limpeza,
                                  passos_log=[self._passo_log(p, raiz) for p in plano["passos"]])
        self.e.concluir_turno(plano["turno_id"], estado="concluido" if estado in ("concluido", "recusado") else "falhou",
                              resposta=resposta, erro=erro, custo=custo["conhecido"],
                              custo_conhecido=custo["sem_custo"] == 0, dur_ms=dur)
        return estado

    @staticmethod
    def _passo_log(p, raiz):
        """Uma linha do log recolhido (Detalhes da execução), em português — sem códigos internos."""
        r = p.get("resultado") if isinstance(p.get("resultado"), dict) else {}
        out = {"n": p["n"], "tipo": tarefa.TIPOS_PT.get(p["tipo"], p["tipo"]), "descricao": p["descricao"],
               "estado": tarefa.ESTADOS_PT.get(p["estado"], p["estado"]),
               "falha": p["estado"] in ("falhou", "com_erro") or bool(r.get("correcao"))
               or (r.get("exit_code") not in (None, 0))}
        if r.get("argv"):
            out["comando"] = shlex.join(r["argv"])
        if r.get("exit_code") is not None:
            out["exit"] = r["exit_code"]
        for k in ("explicacao", "motivo", "erro"):
            if r.get(k):
                v = r[k]
                out["explicacao"] = str(v.get("texto") if isinstance(v, dict) else v)[:400]
                break
        if r.get("correcao"):
            c = r["correcao"]
            out["recuperacao"] = (f"o comando {' '.join(c['de']) if isinstance(c['de'], list) else c['de']} falhou "
                                  f"({(c.get('erro_original') or '').strip()[-160:]}); corrigido para "
                                  f"{' '.join(c['para'])}")
        if r.get("imagem_teste"):
            it = r["imagem_teste"]
            out["evidencia"] = (f"texto lido da imagem de teste: \"{it.get('texto_lido') or ''}\" (esperado "
                                f"\"{it.get('texto_esperado')}\") — " + ("verificado" if it.get("confere") else
                                                                         "não verificado"))
        arquivos = [a for k in ("arquivos", "ajustados") if isinstance(r.get(k), list) for a in r[k]]
        if arquivos:
            out["arquivos"] = [tarefa._abreviar(a, raiz or "") for a in arquivos]
        if r.get("diretorios"):
            out["pastas"] = r["diretorios"]
        if r.get("evidencia"):
            out["com_base_em"] = [f"passo {n}" for n in r["evidencia"]]
        return out

    def _reconhecer(self, plano, raiz):
        """Arquivo criado numa pasta de extensão descoberta de uma ferramenta com listagem própria (ex.: skill do
        opencode → `opencode debug skill`): confere que a ferramenta reconhece, sem invocar modelo."""
        out = []
        descoberta = []
        for p in plano["passos"]:
            if p["tipo"] == "descobrir":
                descoberta += (p.get("resultado") or {}).get("descoberta") or []
        criados = []
        for p in plano["passos"]:
            r = p.get("resultado") or {}
            if p["tipo"] == "escrever":
                criados += r.get("arquivos") or []
        for f in descoberta:
            if f.get("nome") not in tarefa.RECONHECIMENTO or not f.get("binario"):
                continue
            sub, _ = tarefa.RECONHECIMENTO[f["nome"]]
            for ext in f.get("extensoes") or []:
                if os.path.basename(ext["pasta"]) != sub:
                    continue
                for rel in dict.fromkeys(criados):
                    destino = os.path.realpath(os.path.join(raiz, rel))
                    if os.path.basename(destino) == "SKILL.md" and \
                            os.path.dirname(os.path.dirname(destino)) == os.path.realpath(ext["pasta"]):
                        item = tarefa.frontmatter_de(destino).get("name") or os.path.basename(os.path.dirname(destino))
                        res = tarefa.reconhecer(f["binario"], f["nome"], item, destino)
                        out.append({"ferramenta": f["nome"], "item": item, "arquivo": tarefa._abreviar(destino, raiz),
                                    **res})
        return out

    def _limpar(self, plano):
        """Resíduo da tarefa: o que os testes gravaram na pasta da pessoa sai; a imagem de teste gerada (fora da pasta
        pessoal, em <dados>/amostras) também. Devolve o que saiu e o que ficou."""
        removidos, ficou = [], []
        for p in plano["passos"]:
            for cam in (p.get("resultado") or {}).get("saidas_teste") or []:
                try:
                    if os.path.isfile(cam) and not os.path.islink(cam):
                        os.unlink(cam)
                        removidos.append(cam)
                except OSError:
                    ficou.append(cam)
            img = ((p.get("resultado") or {}).get("imagem_teste") or {}).get("caminho")
            if img and os.path.realpath(img).startswith(os.path.realpath(self.pasta_amostras) + os.sep):
                try:
                    os.unlink(img)
                except OSError:
                    pass
        return {"removidos": removidos, "ficou": ficou} if (removidos or ficou) else None

    # ------------------------------------------------- 2.3.3: interrupção e retomada
    def _pausar_esteira_por_limite(self, conv, plano, handoff):
        """Registra checkpoint na esteira apenas se este plano a iniciou."""
        iniciadas = {(p.get("resultado") or {}).get("tarefa_ativa") for p in plano["passos"]
                     if p["tipo"] == "esteira" and p["estado"] == "concluido"}
        iniciadas.discard(None)
        if not iniciadas:
            return None
        import alfred_harness as ah
        h = self.ponte.harness_http()
        repo = self.principal(conv)["caminho"]
        status, doc, _ = ah.esteira(h, "status", {"repo": repo}, {})
        ativo = ((doc.get("status") or {}).get("active") if isinstance(doc, dict) else None)
        if status != 200 or ativo not in iniciadas:
            return {"estado": "sem_tarefa_ativa"}
        status, _, _ = ah.esteira(h, "pausar", {"repo": repo, "id": ativo,
                                                "motivo": limpar("Limite próximo; retomar a partir do handoff " + handoff["caminho"])[0]}, {})
        return {"estado": "checkpoint_salvo" if status == 200 else "falhou", "tarefa": ativo}

    def gerar_handoff_limite(self, pid):
        """Projeção local redigida do plano; não pede outra geração ao modelo."""
        plano = self.plano(pid)
        t = self.e.turno(plano["turno_id"])
        conv = self.e.conversa(t["conversa_id"])
        linhas = ["# Handoff por limite", "", "## Objetivo", plano["objetivo"], "",
                  "## Estado atual", f"Plano {pid}: {plano['estado']}; destino {t['destino']}.", "",
                  "## Passos e evidências"]
        pendentes = []
        arquivos = []
        comandos = []
        try:
            raiz = self.pasta(conv)
        except Erro:
            raiz = ""
        for p in plano["passos"]:
            log = self._passo_log(p, raiz)
            linhas.append(f"- {p['n']}. {p['descricao']} — {p['estado']}")
            for chave in ("comando", "exit", "evidencia", "explicacao", "arquivos"):
                if chave in log:
                    linhas.append(f"  - {chave}: {log[chave]}")
            arquivos.extend(log.get("arquivos") or [])
            if log.get("comando"):
                comandos.append(f"- {log['comando']} — saída: {log.get('exit', 'não registrada')}")
            if p["estado"] not in RESOLVIDOS:
                pendentes.append(p)
        linhas += ["", "## O que falta, em ordem"]
        linhas += [f"- {p['n']}. {p['descricao']} ({p['estado']})" for p in pendentes] or ["- Nenhum passo pendente."]
        linhas += ["", "## Arquivos alterados"]
        arquivos.extend((t.get("trabalho") or {}).get("arquivos_editados", []))
        if raiz:
            linhas.append(f"Pasta de trabalho: {raiz}")
        linhas += [f"- {a}" for a in dict.fromkeys(arquivos)] or ["- Nenhum registrado."]
        linhas += ["", "## Comandos e testes registrados"]
        linhas += comandos or ["- Nenhum registrado."]
        linhas += ["", "## Decisões registradas"]
        memorias = self.e.memorias(escopo=conv["escopo"], conversa_id=conv["id"])
        linhas += [f"- {m['texto']}" for m in memorias if m.get("tipo") == "decisao" and m.get("estado", "ativo") == "ativo"] or ["- Nenhuma registrada."]
        linhas += ["", "## Próximo passo", pendentes[0]["descricao"] if pendentes else "Nenhum passo pendente.",
                   "", "## Retomada", "Na mesma conversa, ajuste o limite e retome o plano a partir do passo pendente.",
                   "", "## Limites e destino", f"Destino: {t['destino']}."]
        try:
            import alfred_harness as ah
            h = self.ponte.harness_http()
            cfg = h.config_conversa(conv["id"])
            preset = h.preset(t["preset"]) if t.get("preset") else None
            if preset:
                cfg, _ = ah.aplicar_preset(cfg, preset, h.modo)
            saldo = h.deps(self.ex.ator()).budget_ledger.budget_for(conv["id"], cfg).snapshot()
            linhas.append(f"Chamadas: {saldo.calls_used} / {saldo.max_calls}; "
                          f"tempo observado: {saldo.seconds_used:.3f} s; tempo debitado: {saldo.seconds_debited} / {saldo.total_budget_s} s; "
                          f"custo debitado conhecido: {saldo.cost_usd_debited}; chamadas com custo desconhecido: {saldo.unknown_cost_calls}; teto de custo: {saldo.max_cost_usd}; "
                          f"preset: {t.get('preset') or 'nenhum'}.")
        except Exception:  # noqa: BLE001 — não inventar saldo quando indisponível
            linhas.append("Saldo indisponível; confira em Opções.")
        texto = limpar("\n".join(linhas) + "\n")[0]
        os.makedirs(self.pasta_handoff, mode=0o700, exist_ok=True)
        if os.path.realpath(self.pasta_handoff) != os.path.abspath(self.pasta_handoff):
            raise OSError("diretório de handoff não pode ser um link simbólico")
        os.chmod(self.pasta_handoff, 0o700)
        nome = f"handoff-{pid}.md"
        caminho = os.path.join(self.pasta_handoff, nome)
        fd, temporario = tempfile.mkstemp(prefix=".handoff-", dir=self.pasta_handoff)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(texto)
            os.replace(temporario, caminho)
        finally:
            if os.path.exists(temporario):
                os.unlink(temporario)
        art = self.e.gravar_artefato(conversa_id=conv["id"], turno_id=t["id"], request_id=t["request_id"],
                                     tipo="handoff_limite", nome=nome, conteudo=texto)
        return {"artefato_id": art["id"], "caminho": caminho}

    def _interromper(self, pid, p, msg, explicacao=None, falha="passo", tentativas=None, concluir=True):
        """Passo falho não abandona o plano: o que foi feito fica, o passo fica "falhou", o plano "interrompido" e
        o turno leva `retomada` (o que a conversa oferece: tentar de novo deste passo, outro destino para ele,
        outra pasta, ajustar permissão, pular quando faz sentido, encerrar)."""
        plano = self.plano(pid)
        if isinstance(p, int):
            p = next((x for x in plano["passos"] if x["n"] == p), None)
        if p is None:
            p = next((x for x in plano["passos"] if x["estado"] == "executando"), None)
        if p is not None:
            atual = p.get("resultado") if isinstance(p.get("resultado"), dict) else {}
            self._passo(p["id"], estado="falhou", resultado={**{k: v for k, v in atual.items() if k != "erro"},
                                                             "erro": msg, **({"explicacao": explicacao}
                                                                             if explicacao else {})})
        t = self.e.turno(plano["turno_id"])
        conv = self.e.conversa(t["conversa_id"])
        destino = ((p or {}).get("args") or {}).get("_destino") or t["destino"]
        retomada = {"plano_id": pid, "passo": p["n"] if p else None, "tipo": p["tipo"] if p else None,
                    "falha": falha, "explicacao": explicacao, "destino": destino, "tentativas": tentativas,
                    "feitos": [x["n"] for x in plano["passos"] if x["estado"] == "concluido"],
                    "pendentes": [x["n"] for x in plano["passos"] if x["estado"] not in RESOLVIDOS],
                    "pular": bool(p) and p["tipo"] in ("ler", "analisar", "comando", "sandbox", "externo", "esteira"),
                    "alternativas": self._alternativas(conv, destino) if falha in ("formato", "modelo", "recusa")
                    else []}
        if explicacao and explicacao.get("pasta_sugerida"):
            retomada["pasta_sugerida"] = explicacao["pasta_sugerida"]
        if falha == "orcamento":   # qual limite acabou, com os números reais do saldo da conversa
            try:
                import alfred_harness as ah
                h = self.ponte.harness_http()
                cfg = h.config_conversa(conv["id"])
                preset = h.preset(t["preset"]) if t.get("preset") else None
                if preset:
                    cfg, _ = ah.aplicar_preset(cfg, preset, h.modo)
                saldo = h.deps(self.ex.ator()).budget_ledger.budget_for(conv["id"], cfg).snapshot()
                retomada["limite"] = {"chamadas": [saldo.calls_used, saldo.max_calls],
                                      "tempo_s": [round(saldo.seconds_debited if saldo.seconds_debited is not None else saldo.seconds_used),
                                                  round(saldo.total_budget_s) if saldo.total_budget_s is not None else None],
                                      "custo_usd": [saldo.cost_usd_debited if saldo.cost_usd_debited is not None else saldo.cost_usd_known, saldo.max_cost_usd]}
            except Exception:  # noqa: BLE001 — sem o saldo, o aviso fica genérico
                pass
        self.e.atualizar_trabalho(t["id"], retomada=retomada)
        if falha == "orcamento":
            self._estado_plano(pid, "interrompido")
            try:
                handoff = self.gerar_handoff_limite(pid)
                self.e.atualizar_trabalho(t["id"], handoff_limite=handoff)
                try:
                    estado_esteira = self._pausar_esteira_por_limite(conv, self.plano(pid), handoff)
                    if estado_esteira:
                        self.e.atualizar_trabalho(t["id"], esteira_limite=estado_esteira)
                except Exception:  # noqa: BLE001 — handoff permanece disponível mesmo se a esteira falhar
                    self.e.atualizar_trabalho(t["id"], esteira_limite={"estado": "falhou"})
            except Exception as exc:  # noqa: BLE001 — preservar pausa mesmo se o handoff falhar
                self.log(f"handoff de limite não foi gravado: {type(exc).__name__}")
                self.e.atualizar_trabalho(t["id"], handoff_erro="Não foi possível salvar o handoff; confira os detalhes do plano antes de retomar.")
        if not concluir:
            self._estado_plano(pid, "interrompido")
            return "interrompido"
        onde = f"passo {p['n']} ({p['tipo']}): " if p else ""
        return self._finalizar(pid, "interrompido", erro=f"{onde}{msg}"[:600])

    def _saldo_esgotado(self, cid):
        try:
            import alfred_harness as ah
            o = ah.orcamento(self.ponte.harness_http(), self.ex.ator(), cid)
        except Exception:  # noqa: BLE001
            return False
        chamadas, tempo = o["chamadas"]["restantes"], o["tempo_s"]["restante"]
        return (chamadas is not None and chamadas <= 0) or (tempo is not None and tempo < 10)

    def _margem_encerramento(self, cid, preset_id=None):
        try:
            import alfred_harness as ah
            h = self.ponte.harness_http()
            cfg = h.config_conversa(cid)
            preset = h.preset(preset_id) if preset_id else None
            if preset:
                cfg, _ = ah.aplicar_preset(cfg, preset, h.modo)
            snap = h.deps(self.ex.ator()).budget_ledger.budget_for(cid, cfg).snapshot()
        except Exception:  # noqa: BLE001 — a checagem do harness continua obrigatória
            return False
        chamadas = None if snap.max_calls is None else snap.max_calls - snap.calls_used
        tempo_usado = snap.seconds_debited if snap.seconds_debited is not None else snap.seconds_used
        tempo = None if snap.total_budget_s is None else snap.total_budget_s - tempo_usado
        custo = snap.cost_usd_debited if snap.cost_usd_debited is not None else snap.cost_usd_known
        return ((chamadas is not None and chamadas <= 1) or (tempo is not None and tempo < 10) or
                (snap.max_cost_usd is not None and custo >= snap.max_cost_usd * 0.9))

    def _alternativas(self, conv, atual):
        """Outro destino só para o passo que falhou, com o custo à vista. Só oferece: em "Só local" nada sai do
        computador sem a pessoa escolher o botão."""
        out = []
        if atual != "local":
            h = self.ponte.harness_http()
            try:
                locais = h.locais() or []
            except Exception:  # noqa: BLE001
                locais = []
            if locais:
                out.append({"destino": "local", "rotulo": "Só local", "externo": False,
                            "custo": "US$ 0, não sai do computador"})
        if atual in ("local", "claude", "codex"):
            out.append({"destino": "auto", "rotulo": "Automático", "externo": True, "custo": self._custo_externo()})
        return out

    def _custo_externo(self):
        try:
            with self.e.lock:
                v = self.e.db.execute("SELECT AVG(custo_usd), COUNT(*) FROM (SELECT custo_usd FROM chamadas WHERE "
                                      "custo_usd > 0 ORDER BY criada DESC LIMIT 20)").fetchone()
        except Exception:  # noqa: BLE001 — sem a tabela de chamadas o custo só é conhecido depois
            v = None
        if v and v[1]:
            return f"envia para fora; cerca de US$ {v[0]:.3f} por chamada, média de {v[1]} recentes"
        return "envia para fora; o custo só aparece depois da chamada"

    def _pastas_descobertas(self, pid):
        out = []
        for p in self.plano(pid)["passos"]:
            if p["tipo"] == "descobrir":
                for f in (p.get("resultado") or {}).get("descoberta") or []:
                    out += [x for x in f.get("pastas") or [] if x not in out]
        return out

    def _exemplos(self, pid):
        out = []
        for p in self.plano(pid)["passos"]:
            if p["tipo"] == "descobrir":
                for f in (p.get("resultado") or {}).get("descoberta") or []:
                    out += [e["exemplo"] for e in f.get("extensoes") or [] if e.get("exemplo")]
        return out

    def _ancorar_plano(self, pid, raiz):
        """Destinos de escrita relativos à pasta de configuração de uma ferramenta (o modelo escreveu
        `skills/ocr/SKILL.md` pensando na configuração do opencode) passam a apontar para lá, com base no que a
        descoberta achou. A troca fica registrada em args._ancorados."""
        pastas = self._pastas_descobertas(pid)
        if not pastas:
            return
        for p in self.plano(pid)["passos"]:
            if p["tipo"] != "escrever" or not isinstance(p["args"].get("arquivos"), list):
                continue
            mapa, novos = {}, []
            for a in p["args"]["arquivos"]:
                ancorado = tarefa.ancorar(a, raiz, pastas)
                if ancorado:
                    mapa[a] = ancorado
                novos.append(ancorado or a)
            if mapa:
                args = {**p["args"], "arquivos": novos, "_ancorados": mapa}
                if isinstance(args.get("_conteudos"), dict):
                    args["_conteudos"] = {mapa.get(k, k): v for k, v in args["_conteudos"].items()}
                with self.e.lock:
                    self.e.db.execute("UPDATE passos SET args=? WHERE id=?", (_j(args), p["id"]))

    def _checar_destinos(self, conv, pid):
        """Antes de gerar arquivos: cada destino de escrita do plano existe ou pode ser criado e é gravável, e fica
        dentro da pasta da conversa (regra do Livre/Equilibrado). Devolve o primeiro problema (com o passo)."""
        raiz = self.pasta(conv)
        real = os.path.realpath(raiz)
        for p in self.plano(pid)["passos"]:
            if p["tipo"] != "escrever" or p["estado"] in RESOLVIDOS:
                continue
            alvos = [a for a in (p["args"].get("arquivos") or []) if isinstance(a, str) and a.strip()]
            alvos += tarefa.diretorios_do_mkdir(p["args"].get("instrucao"))
            for a in alvos:
                cam = os.path.expanduser(a)
                destino = cam if os.path.isabs(cam) else os.path.join(raiz, cam)
                destino = os.path.normpath(destino)
                if not fontes.dentro(raiz, destino) and not os.path.normpath(destino).startswith(real + os.sep):
                    base = tarefa._existente(os.path.dirname(destino))
                    prob = {"tipo": "fora_da_pasta", "caminho": destino, "existente": base, "operacao": "gravar",
                            "texto": f"O plano quer gravar em {destino}, fora da pasta desta conversa ({raiz}). "
                                     "Aqui o Alfred só grava dentro da pasta da conversa.", "comando": None}
                    if base and os.path.isdir(base) and os.access(base, os.W_OK | os.X_OK):
                        prob["pasta_sugerida"] = base
                    return {**prob, "passo": p["n"]}
                prob = tarefa.destino_gravavel(destino)
                if prob:
                    return {**prob, "passo": p["n"]}
        return None

    def retomar(self, conv, pid, doc):
        """"Tentar de novo" de um plano interrompido: continua do passo que falhou (os feitos não repetem), com
        outro destino só para ele, pulando-o, ou encerra a tarefa marcando o que faltava como cancelado."""
        plano = self.plano(pid)
        if plano["conversa_id"] != conv["id"]:
            raise Erro(404, f"plano {pid} não é desta conversa", "not_found")
        if plano["estado"] not in ("interrompido", "falhou"):
            raise Erro(409, f"o plano está {plano['estado']}; não há o que retomar", "conflict")
        t = self.e.turno(plano["turno_id"])
        if doc.get("liberar_limite") is True:
            if ((t.get("trabalho") or {}).get("retomada") or {}).get("falha") != "orcamento" or t.get("preset"):
                raise Erro(409, "não há limite de conversa a liberar neste plano", "conflict")
            if doc.get("encerrar") or doc.get("pular") or doc.get("destino") or doc.get("autorizar_ia"):
                raise Erro(400, "liberar limite não pode ser combinado com outra ação")
            self.e.definir_pref("limites_liberados:" + conv["id"], True)
            self.e.atualizar_conversa(conv["id"], {"teto_usd": None}, origem="opcoes", turno_id=t["id"])
        destino = doc.get("destino")
        if destino is not None and destino not in DESTINOS:
            raise Erro(400, f"destino inválido: {destino!r}")
        falho = next((x for x in plano["passos"] if x["estado"] in ("falhou", "executando")), None)
        if doc.get("encerrar") is True:
            for x in plano["passos"]:
                if x["estado"] not in RESOLVIDOS:
                    atual = x.get("resultado") if isinstance(x.get("resultado"), dict) else {}
                    self._passo(x["id"], estado="cancelado", resultado={**atual, "motivo": "tarefa encerrada"})
            self._estado_plano(pid, "encerrado")
            self.e.atualizar_trabalho(t["id"], retomada=None)
            feitos = [x["n"] for x in self.plano(pid)["passos"] if x["estado"] == "concluido"]
            self.e.concluir_turno(t["id"], estado="cancelado", resposta=t.get("resposta"),
                                  erro="Tarefa encerrada a seu pedido. " + (
                                      f"Ficou feito: passo(s) {', '.join(map(str, feitos))}." if feitos else
                                      "Nada foi feito."), custo=t.get("custo_usd"),
                                  custo_conhecido=t.get("custo_conhecido", True) is not False)
            return {"object": "alfred.plano", "plano_id": pid, "estado": "encerrado"}
        if falho is not None:
            args = dict(falho["args"])
            args["_rodada"] = int(args.get("_rodada") or 0) + 1   # request_id novo: não devolve a resposta ruim
            if destino:
                args["_destino"] = destino
                if destino != "local" and conv.get("destino") == "local":
                    # "Só local" é teto central (decisão 154): a escolha explícita da pessoa tira a conversa dele
                    # só durante este passo (ajuste registrado) e o teto volta ao fim do passo, com ou sem sucesso.
                    args["_restaurar_destino"] = "local"
                    self.e.atualizar_conversa(conv["id"], {"destino": destino}, origem="opcoes", turno_id=t["id"])
            if doc.get("autorizar_ia") is True:
                args["_ia_autorizada"] = True   # escolha explícita da pessoa, só para este passo
            if doc.get("pular") is True:
                atual = falho.get("resultado") if isinstance(falho.get("resultado"), dict) else {}
                self._passo(falho["id"], estado="pulado", resultado={**atual, "motivo": "pulado a seu pedido"})
            else:
                with self.e.lock:
                    self.e.db.execute("UPDATE passos SET args=?, estado='pendente', atualizado=? WHERE id=?",
                                      (_j(args), time.time(), falho["id"]))
        if self.regime(conv) != "protegido":
            problema = self._checar_destinos(conv, pid)
            if problema:
                n = problema.pop("passo")
                self._interromper(pid, n, problema["texto"], explicacao=problema, falha="permissao")
                return {"object": "alfred.plano", "plano_id": pid, "estado": "interrompido", "problema": problema}
        with self.e.lock:
            self.e.db.execute("UPDATE turnos SET estado='executando', erro=NULL, atualizado=? WHERE id=?",
                              (time.time(), t["id"]))
            self.e.db.execute("UPDATE conversas SET estado='rodando' WHERE id=?", (conv["id"],))
        self.e.atualizar_trabalho(t["id"], exec_desde=time.time(), retomada=None, retomadas=[{
            "em": time.time(), "passo": falho["n"] if falho else None, "destino": destino,
            "pular": doc.get("pular") is True}])
        self._estado_plano(pid, "executando")
        self.ex.publicar("turno", {"conversa_id": conv["id"], "turno_id": t["id"], "estado": "executando"})
        self._em_fundo(pid)
        return {"object": "alfred.plano", "plano_id": pid, "estado": "executando",
                "passo": falho["n"] if falho else None}

    def interromper_turno(self, turno, exc):
        """Exceção que escapou do turno do agente: o plano (se existe) fica interrompido e retomável."""
        with self.e.lock:
            l = self.e.db.execute("SELECT id FROM planos WHERE turno_id=?", (turno["id"],)).fetchone()
        if l is None:
            return False
        if tarefa.eh_permissao(exc):
            expl = tarefa.explicar_permissao(getattr(exc, "filename", None), "ler", exc)
            self._interromper(l[0], None, f"permissão negada: {expl['texto']}", explicacao=expl, falha="permissao")
        else:
            self._interromper(l[0], None, f"{type(exc).__name__}: {exc}"[:300], falha="sistema")
        return True

    # -------------------------------------------------------------- passos
    def _passo_ler(self, conv, t, p):
        raiz = self.raiz_de_trabalho(conv)
        globs = self._globs(conv)
        lidos, recusados, listados, inexistentes = [], [], [], []
        for item in (p["args"].get("arquivos") or [])[:20]:
            rel = os.path.expanduser(item) if isinstance(item, str) else ""
            if os.path.isabs(rel):   # 2.3.3: absoluto dentro da pasta vale (antes virava "home/..." e sumia)
                rel = os.path.relpath(os.path.realpath(rel), os.path.realpath(raiz)) \
                    if fontes.dentro(raiz, rel) else "/" + rel
            rel = rel.replace(os.sep, "/")
            while rel.startswith("./"):
                rel = rel[2:]
            rel = rel or "."
            cam = os.path.normpath(os.path.join(raiz, rel))
            if rel.startswith("/") or ".." in rel.split("/") or \
                    any(pr and fontes.dentro(pr, cam) for pr in self.e.proibidos):
                recusados.append(str(item))
                continue
            if not os.path.lexists(cam):
                inexistentes.append(rel)   # verificado de verdade: não existe (o plano não pode supor que existe)
                continue
            if os.path.isdir(cam):
                try:
                    nomes = sorted(os.listdir(cam))
                except OSError as e:
                    if tarefa.eh_permissao(e):
                        raise
                    recusados.append(rel)
                    continue
                nomes = [n + ("/" if os.path.isdir(os.path.join(cam, n)) else "") for n in nomes
                         if not fontes.eh_segredo(n)][:200]
                listados.append({"pasta": rel, "itens": nomes})
                continue
            if not fontes.casa_globs(rel, globs):
                recusados.append(rel)
                continue
            texto = fontes.ler_texto(raiz, rel)
            if texto is None:
                recusados.append(rel)
                continue
            lidos.append({"arquivo": rel, "linhas": texto.count("\n") + 1, "texto": texto[:8000]})
        if lidos or listados:
            self.e.marcar_taint_navegador(conv["id"], 'local')
        self.e.atualizar_trabalho(t["id"], arquivos_lidos=[x["arquivo"] for x in lidos])
        conteudo = {x["arquivo"]: x["texto"] for x in lidos}
        for x in listados:
            conteudo[f"{x['pasta']}/ (listagem)"] = "\n".join(x["itens"]) or "(vazia)"
        for x in inexistentes:
            conteudo[x] = "(não existe nesta máquina)"
        res = {"lidos": [x["arquivo"] for x in lidos], "recusados": recusados,
               "listados": [x["pasta"] for x in listados], "inexistentes": inexistentes, "_conteudo": conteudo}
        if not (lidos or listados or inexistentes):
            res["_estado"] = "nao_verificado"
            res["motivo"] = "nada pôde ser lido" + (f" (recusado: {', '.join(recusados[:5])})" if recusados else "")
        return res

    def _acumulado(self, pid):
        partes = []
        for p in self.plano(pid)["passos"]:
            r = p.get("resultado") or {}
            for arq, txt in (r.get("_conteudo") or {}).items():
                partes.append(f"### {arq}\n```\n{txt}\n```")
            if r.get("resposta"):
                partes.append(f"### resultado do passo {p['n']} ({p['tipo']})\n{r['resposta']}")
            if r.get("stdout") or r.get("stderr"):
                partes.append(f"### saída do sandbox (passo {p['n']})\n{r.get('stdout', '')}\n{r.get('stderr', '')}")
        return "\n\n".join(partes)

    def _pacote_compacto(self, conv, t, p):
        """Pacote compacto por papel: contexto do turno limitado ao orçamento do papel + saídas dos passos."""
        pap = self.papeis()[p["papel"]]
        pacote = self.e.montar_contexto(conv["id"], p["descricao"] + " " + json.dumps(p["args"], ensure_ascii=False),
                                        turno_id=t["id"], orcamento_tokens=pap["tokens"],
                                        recuperar=self.ex.recuperador())
        self.e.marcar_taint_contexto(conv["id"], pacote)
        return self.e.texto_do_contexto(pacote) + "\n\n## Passos anteriores\n" + self._acumulado(p["plano_id"])

    @staticmethod
    def _sufixo(p):
        rodada = int((p.get("args") or {}).get("_rodada") or 0)
        return f"p{p['n']}" + (f"-v{rodada}" if rodada else "")

    def _passo_analisar(self, conv, t, p):
        pergunta = p["args"].get("pergunta") or p["descricao"]
        evidencia = None
        if tarefa.eh_verificacao(p["descricao"], str(pergunta)):
            # Verificação só conclui sobre evidência deste turno; sem ela o modelo não é chamado para "supor".
            evidencia = [x["n"] for x in self.plano(p["plano_id"])["passos"]
                         if x["n"] < p["n"] and tarefa.tem_evidencia(x.get("resultado"))]
            if not evidencia:
                return {"_estado": "nao_verificado", "verificado": False,
                        "motivo": "nenhum comando ou leitura deste turno confirmou isto; nada foi suposto"}
        resp = self.chamar_modelo(t, self._sufixo(p), str(pergunta), self._pacote_compacto(conv, t, p), p["papel"],
                                  destino=p["args"].get("_destino"))
        return {"resposta": resp[:8000], **({"evidencia": evidencia} if evidencia else {})}

    def _passo_sandbox(self, conv, t, p):
        self._autorizar_execucao_local_sem_web(conv)
        argv = p["args"].get("comando")
        if isinstance(argv, str):
            argv = shlex.split(argv)
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv) or len(argv) > 64:
            raise Erro(400, "comando do sandbox inválido")
        r = self.rodar_sandbox(conv, argv)
        art = self.e.gravar_artefato(conversa_id=conv["id"], turno_id=t["id"], request_id=t["request_id"],
                                     tipo="terminal", nome=f"sandbox-turno-{t['n']}-passo-{p['n']}.txt",
                                     conteudo=f"$ {shlex.join(argv)}\n{r['stdout']}\n{r['stderr']}\n[exit {r['exit_code']}]",
                                     meta={"exit_code": r["exit_code"], "rede": False})
        self.e.atualizar_trabalho(t["id"], comandos=[shlex.join(argv)], sandbox=[{"exit": r["exit_code"],
                                                                                    "artefato": art["id"]}],
                                  terminal=[{"comando": shlex.join(argv), "exit": r["exit_code"], "onde": "sandbox",
                                             "saida": (r["stdout"] + r["stderr"])[-2000:], "artefato": art["id"]}])
        return {**r, "artefato": art["id"]}

    def validar_escrita(self, conv, rel):
        """TC9: escrita só dentro do principal, na worktree, dentro dos globs, nunca em segredo."""
        p = self.principal(conv)
        if not isinstance(rel, str) or not rel.strip() or "\x00" in rel:
            raise Erro(400, "caminho de escrita inválido")
        if os.path.isabs(rel):
            if not fontes.dentro(p["caminho"], rel):
                raise Erro(403, f"escrita fora do diretório principal recusada: {rel}", "permission_error")
            rel = os.path.relpath(os.path.realpath(rel), os.path.realpath(p["caminho"]))
        rel = rel.replace(os.sep, "/")
        if rel.startswith("../") or ".." in rel.split("/") or rel.startswith("/"):
            raise Erro(403, f"escrita fora do diretório principal recusada: {rel}", "permission_error")
        if rel.split("/")[0] == ".git" or fontes.eh_segredo(rel):
            raise Erro(403, f"escrita recusada em {rel}", "permission_error")
        if not fontes.casa_globs(rel, p["globs"]):
            raise Erro(403, f"{rel} fora dos padrões incluídos do diretório principal", "permission_error")
        return rel

    @staticmethod
    def caminho_seguro(wt, rel):
        """Destino dentro da worktree: nenhum componente existente do caminho pode sair dela por symlink
        (inclusive diretórios intermediários ainda não criados) e o arquivo final não pode ser symlink."""
        destino = os.path.join(wt, rel)
        if os.path.islink(destino):
            raise Erro(403, f"escrita recusada: {rel} é symlink", "permission_error")
        atual = os.path.dirname(destino)
        while not os.path.exists(atual) and atual not in ("", "/") and atual != wt:
            atual = os.path.dirname(atual)
        if not fontes.dentro(wt, atual):
            raise Erro(403, f"escrita fora da worktree recusada: {rel}", "permission_error")
        if os.path.exists(destino) and not fontes.dentro(wt, destino):
            raise Erro(403, f"escrita fora da worktree recusada: {rel}", "permission_error")
        return destino

    def _passo_escrever(self, conv, t, p):
        wt = self.worktree(conv)  # modo Local → recusado aqui (trocar para Protegido pelo menu ativa a worktree)
        arquivos, mensagem = self._gerar_arquivos(conv, t, p, "diretório principal", wt)
        escritos = []
        for a in arquivos:
            rel = self.validar_escrita(conv, a.get("caminho") if isinstance(a, dict) else None)
            conteudo = tarefa.sem_marcador(a.get("conteudo"))
            if not isinstance(conteudo, str) or len(conteudo) > fontes.MAX_ARQUIVO:
                raise Erro(400, f"conteúdo inválido para {rel}")
            _, red = limpar(conteudo)
            if red:
                raise Erro(403, f"o conteúdo proposto para {rel} contém segredo; escrita recusada", "permission_error")
            destino = self.caminho_seguro(wt, rel)
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            # O_NOFOLLOW: nem o próprio arquivo pode ser symlink (versionado no repositório) para fora.
            fd = os.open(destino, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(conteudo)
            _executavel_se_script(destino, conteudo)
            escritos.append(rel)
        git(["add", "-N", "--", *escritos], wt)
        diff = git(["diff", "--no-color", "--", *escritos], wt).stdout
        art = self.e.gravar_artefato(conversa_id=conv["id"], turno_id=t["id"], request_id=t["request_id"], tipo="diff",
                                     nome=f"diff-turno-{t['n']}-passo-{p['n']}.patch", conteudo=diff,
                                     meta={"arquivos": escritos, "worktree": True})
        self.e.atualizar_trabalho(t["id"], arquivos_editados=escritos, diffs=[art["id"]])
        self.ex.publicar("artefato", {"conversa_id": conv["id"], "turno_id": t["id"], "artefato_id": art["id"]})
        if self.permissao(conv, "escrever_worktree") == "auto":
            r = self._commit(conv, mensagem)
            return {"arquivos": escritos, "diff": art["id"], "commit": r.get("commit"), "diff_aprovado": "conversa"}
        self._passo(p["id"], estado="aguardando_aprovacao", resultado={"arquivos": escritos, "diff": art["id"]})
        self.pedir_aprovacao(conv, acao="diff", resumo=f"Diff em {len(escritos)} arquivo(s): {', '.join(escritos)[:200]}",
                             detalhe={"artefato_id": art["id"], "arquivos": escritos, "mensagem": mensagem,
                                      "mais": sum(h["mais"] for h in partir_diff(diff)),
                                      "menos": sum(h["menos"] for h in partir_diff(diff))},
                             turno_id=t["id"], passo_id=p["id"])
        return {"aguardando": True}

    # --------------------------------------------- Livre/Equilibrado: direto na pasta
    def validar_escrita_direta(self, raiz, rel):
        """Escrita na pasta da conversa: dentro dela, fora de .git e dos dados do Alfred, nunca em segredo."""
        if not isinstance(rel, str) or not rel.strip() or "\x00" in rel:
            raise Erro(400, "caminho de escrita inválido")
        if os.path.isabs(rel):
            if not fontes.dentro(raiz, rel):
                raise Erro(403, f"escrita fora da pasta da conversa recusada: {rel}", "permission_error")
            rel = os.path.relpath(os.path.realpath(rel), os.path.realpath(raiz))
        rel = rel.replace(os.sep, "/")
        while rel.startswith("./"):
            rel = rel[2:]
        if rel.startswith("../") or ".." in rel.split("/") or rel.startswith("/"):
            raise Erro(403, f"escrita fora da pasta da conversa recusada: {rel}", "permission_error")
        if rel.split("/")[0] == ".git" or fontes.eh_segredo(rel):
            raise Erro(403, f"escrita recusada em {rel}", "permission_error")
        destino = os.path.join(raiz, rel)
        if any(proib and fontes.dentro(proib, destino) for proib in self.e.proibidos):
            raise Erro(403, "escrita recusada nos dados do Alfred", "permission_error")
        return rel

    def criar_ponto(self, conv, t, raiz, rels):
        """Ponto de retorno antes de editar: cópia dos arquivos como estavam (ou 'não existia')."""
        pid = "pr-" + uuid.uuid4().hex[:12]
        pasta = os.path.join(self.pasta_pontos, pid)
        os.makedirs(pasta, mode=0o700, exist_ok=True)
        itens = []
        for i, rel in enumerate(rels):
            cam = os.path.join(raiz, rel)
            if os.path.isfile(cam) and not os.path.islink(cam):
                shutil.copy2(cam, os.path.join(pasta, str(i)))
                itens.append({"rel": rel, "existia": True, "copia": str(i)})
            else:
                itens.append({"rel": rel, "existia": False})
        with self.e.lock:
            self.e.db.execute("INSERT INTO pontos_retorno VALUES (?,?,?,?,?,?,?)",
                              (pid, conv["id"], t["id"] if t else None, raiz, _j(itens), time.time(), None))
        return pid

    def _fechar_ponto(self, pid, raiz):
        with self.e.lock:
            itens = _l(self.e.db.execute("SELECT arquivos FROM pontos_retorno WHERE id=?", (pid,)).fetchone()[0], [])
        for it in itens:
            cam = os.path.join(raiz, it["rel"])
            it["sha_depois"] = _sha(cam)
        with self.e.lock:
            self.e.db.execute("UPDATE pontos_retorno SET arquivos=? WHERE id=?", (_j(itens), pid))

    def pontos(self, cid):
        with self.e.lock:
            ls = [dict(r) for r in self.e.db.execute(
                "SELECT * FROM pontos_retorno WHERE conversa_id=? ORDER BY criado DESC LIMIT 50", (cid,))]
        for d in ls:
            d["arquivos"] = _l(d["arquivos"], [])
        return ls

    # ------------------------------------------------ N1: checkpoint antes de comando
    def _arvore(self, topo, sub):
        """Árvore git do estado ATUAL da pasta (rastreados + não rastreados, respeitando .gitignore), feita num
        índice temporário: o índice, a árvore de trabalho, os ramos e as refs da pessoa ficam intocados."""
        import tempfile
        fd, idx = tempfile.mkstemp(prefix="alfred-idx-")
        os.close(fd)
        os.unlink(idx)
        try:
            env = {"GIT_INDEX_FILE": idx}
            git(["add", "-A", "--", sub or "."], topo, env_extra=env, timeout=300)
            return git(["write-tree"], topo, env_extra=env).stdout.strip()
        finally:
            if os.path.exists(idx):
                os.unlink(idx)

    def checkpoint_pasta(self, conv, t, raiz):
        """Ponto de retorno antes de um comando do agente (Livre/Equilibrado): árvore git quando a pasta está num
        repositório; senão cópia dos arquivos com limite. Devolve o id do ponto."""
        pid = "pr-" + uuid.uuid4().hex[:12]
        topo = fontes.eh_repositorio(raiz)
        if topo:
            sub = os.path.relpath(os.path.realpath(raiz), os.path.realpath(topo))
            sub = "" if sub == "." else sub
            info = {"tipo": "git", "topo": topo, "sub": sub, "arvore": self._arvore(topo, sub)}
        else:
            contagem = 0
            for atual, dirs, arqs in os.walk(raiz):
                dirs[:] = [d for d in dirs if d not in fontes.PODA and not any(
                    pr and fontes.dentro(pr, os.path.join(atual, d)) for pr in self.e.proibidos)]
                contagem += len(arqs)
                if contagem > COPIA_MAX_ARQUIVOS:
                    break
            if contagem > COPIA_MAX_ARQUIVOS:
                # 2.3.3: numa pasta como a pessoal (milhões de arquivos) uma cópia parcial de 20 mil arquivos
                # quaisquer levava minutos e não garantia nada; o ponto fica registrado sem cópia, e o desfazer diz.
                info = {"tipo": "sem_copia", "parcial": True, "limite_arquivos": COPIA_MAX_ARQUIVOS,
                        "motivo": f"a pasta tem mais de {COPIA_MAX_ARQUIVOS} arquivos"}
                with self.e.lock:
                    self.e.db.execute("INSERT INTO pontos_retorno VALUES (?,?,?,?,?,?,?)",
                                      (pid, conv["id"], t["id"] if t else None, raiz, _j(info), time.time(), None))
                return pid
            base = os.path.join(self.pasta_pontos, pid, "copia")
            os.makedirs(base, mode=0o700, exist_ok=True)
            copiados, total, fora, pulados, sem_permissao, parou = [], 0, 0, [], [], False
            for atual, dirs, arqs in os.walk(raiz):
                if parou:
                    break
                dirs[:] = [d for d in dirs if d not in fontes.PODA and not any(
                    pr and fontes.dentro(pr, os.path.join(atual, d)) for pr in self.e.proibidos)]
                for nome in arqs:
                    cam = os.path.join(atual, nome)
                    rel = os.path.relpath(cam, raiz)
                    try:
                        if os.path.islink(cam) or not os.path.isfile(cam):
                            continue
                        tam = os.path.getsize(cam)
                    except OSError:
                        continue
                    if len(copiados) >= COPIA_MAX_ARQUIVOS:
                        # 2.3.3: chegou ao limite, para de varrer (a pasta pessoal tem milhões de arquivos)
                        fora, parou = fora + 1, True
                        break
                    if total + tam > COPIA_MAX_BYTES:
                        fora += 1
                        continue
                    destino = os.path.join(base, rel)
                    try:
                        os.makedirs(os.path.dirname(destino), mode=0o700, exist_ok=True)
                        shutil.copy2(cam, destino)
                    except OSError as e:
                        # 2.3.3: arquivo que a pessoa não pode ler (ex.: de root, modo 600) não derruba o comando:
                        # fica fora do ponto de retorno, com o caminho registrado.
                        if not tarefa.eh_permissao(e):
                            raise
                        if os.path.exists(destino):
                            os.unlink(destino)
                        sem_permissao.append(rel)
                        continue
                    copiados.append(rel)
                    total += tam
            pulados = sorted({d for d in os.listdir(raiz) if d in fontes.PODA and os.path.isdir(os.path.join(raiz, d))})
            info = {"tipo": "copia", "arquivos": copiados, "bytes": total,
                    "parcial": fora > 0 or bool(sem_permissao) or parou, "fora_do_limite": fora,
                    "varredura_interrompida": parou, "sem_permissao": sem_permissao[:50],
                    "sem_permissao_total": len(sem_permissao),
                    "limite_bytes": COPIA_MAX_BYTES, "limite_arquivos": COPIA_MAX_ARQUIVOS, "pastas_ignoradas": pulados}
        with self.e.lock:
            self.e.db.execute("INSERT INTO pontos_retorno VALUES (?,?,?,?,?,?,?)",
                              (pid, conv["id"], t["id"] if t else None, raiz, _j(info), time.time(), None))
        return pid

    def _fechar_checkpoint(self, pid):
        with self.e.lock:
            l = self.e.db.execute("SELECT arquivos FROM pontos_retorno WHERE id=?", (pid,)).fetchone()
        info = _l(l[0], {})
        if info.get("tipo") == "git":
            info["arvore_depois"] = self._arvore(info["topo"], info["sub"])
            with self.e.lock:
                self.e.db.execute("UPDATE pontos_retorno SET arquivos=? WHERE id=?", (_j(info), pid))

    def _restaurar_git(self, info, raiz):
        """Volta a pasta para a árvore do checkpoint: grava o conteúdo de cada arquivo dela e apaga o que surgiu
        depois (não ignorado). Devolve (restaurados, notas do que ficou de fora)."""
        topo, sub, arv = info["topo"], info["sub"], info["arvore"]
        agora = self._arvore(topo, sub)
        listar = lambda t: {l.split("\t", 1)[1]: l.split("\t", 1)[0].split() for l in  # noqa: E731
                            git(["ls-tree", "-r", "-z", t], topo).stdout.split("\0") if "\t" in l}
        antes, depois = listar(arv), listar(agora)
        mexidos, fora = [], []
        for caminho, (modo, _tipo, obj) in antes.items():
            if depois.get(caminho, [None, None, None])[2] == obj:
                continue
            destino = os.path.join(topo, caminho)
            if modo == "120000" or not fontes.dentro(raiz, destino):
                fora.append(f"{caminho} (symlink ou fora da pasta)")
                continue
            if os.path.islink(destino):
                os.unlink(destino)
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            with open(destino, "wb") as f:
                f.write(git(["cat-file", "blob", obj], topo, texto=False).stdout)
            os.chmod(destino, 0o755 if modo == "100755" else 0o644)
            mexidos.append(os.path.relpath(destino, raiz))
        for caminho in depois:
            if caminho not in antes:
                destino = os.path.join(topo, caminho)
                if fontes.dentro(raiz, destino) and (os.path.isfile(destino) or os.path.islink(destino)):
                    os.unlink(destino)
                    mexidos.append(os.path.relpath(destino, raiz))
        fora.append("arquivos ignorados pelo .gitignore não entram no ponto de retorno")
        return mexidos, fora

    def _restaurar_copia(self, pid, info, raiz):
        base = os.path.join(self.pasta_pontos, pid, "copia")
        mexidos, fora = [], []
        guardados = set(info["arquivos"])
        for rel in guardados:
            destino = os.path.join(raiz, rel)
            origem = os.path.join(base, rel)
            if os.path.isfile(destino) and not os.path.islink(destino) and _sha(destino) == _sha(origem):
                continue
            if os.path.islink(destino):
                os.unlink(destino)
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            shutil.copy2(origem, destino)
            mexidos.append(rel)
        if info.get("parcial"):
            if info.get("fora_do_limite") or info.get("varredura_interrompida"):
                fora.append(f"cópia parcial: {'mais de ' if info.get('varredura_interrompida') else ''}"
                            f"{info['fora_do_limite']} arquivo(s) acima do limite de "
                            f"{info['limite_bytes'] // (1024 * 1024)} MiB/{info['limite_arquivos']} arquivos não foram "
                            "guardados e não voltam; arquivos novos não foram apagados")
            if info.get("sem_permissao_total"):
                fora.append(f"{info['sem_permissao_total']} arquivo(s) sem permissão de leitura não foram guardados "
                            f"(ex.: {', '.join(info['sem_permissao'][:3])}); arquivos novos não foram apagados")
        else:  # cópia completa: o que surgiu depois (fora das pastas ignoradas) sai
            for atual, dirs, arqs in os.walk(raiz):
                dirs[:] = [d for d in dirs if d not in fontes.PODA and not any(
                    pr and fontes.dentro(pr, os.path.join(atual, d)) for pr in self.e.proibidos)]
                for nome in arqs:
                    rel = os.path.relpath(os.path.join(atual, nome), raiz)
                    if rel not in guardados and os.path.isfile(os.path.join(atual, nome)):
                        os.unlink(os.path.join(atual, nome))
                        mexidos.append(rel)
        if info.get("pastas_ignoradas"):
            fora.append("pastas de dependências/caches não guardadas: " + ", ".join(info["pastas_ignoradas"]))
        return mexidos, fora

    def desfazer(self, conv, forcar=False):
        """'Desfaz isso': volta a pasta ao estado de antes do último turno que mexeu nela — escrita direta e efeitos
        de comandos —, em ordem reversa. Diz exatamente o que ficou de fora."""
        with self.e.lock:
            l = self.e.db.execute("SELECT turno_id, MAX(criado) FROM pontos_retorno WHERE conversa_id=? AND desfeito IS"
                                  " NULL GROUP BY turno_id ORDER BY MAX(criado) DESC LIMIT 1", (conv["id"],)).fetchone()
            if l is None:
                raise Erro(409, "nada para desfazer nesta conversa", "conflict")
            ps = [dict(r) for r in self.e.db.execute(
                "SELECT * FROM pontos_retorno WHERE conversa_id=? AND desfeito IS NULL AND turno_id IS ? ORDER BY criado"
                " DESC", (conv["id"], l[0]))]
        # mudou depois do Alfred? conferido contra o ponto mais recente (os anteriores seguem por construção)
        mudados = []
        ultimo = ps[0]
        info = _l(ultimo["arquivos"], [])
        if isinstance(info, list):
            for it in info:
                cam = os.path.join(ultimo["raiz"], it["rel"])
                if it.get("sha_depois") is not None and _sha(cam) != it["sha_depois"]:
                    mudados.append(it["rel"])
        elif info.get("tipo") == "git" and info.get("arvore_depois") and \
                self._arvore(info["topo"], info["sub"]) != info["arvore_depois"]:
            mudados.append("a pasta (depois do último comando do Alfred)")
        if mudados and not forcar:
            raise Erro(409, "mudaram depois da edição do Alfred (desfazer sobrescreveria): " + ", ".join(mudados[:5]),
                       "conflict")
        restaurados, fora, com_comando = [], [], False
        for pr in ps:
            info = _l(pr["arquivos"], [])
            if isinstance(info, dict):
                com_comando = True
                if info["tipo"] == "git":
                    mexidos, notas = self._restaurar_git(info, pr["raiz"])
                elif info["tipo"] == "sem_copia":
                    mexidos, notas = [], [f"{info['motivo']}: o ponto de retorno não guardou cópia, então os efeitos "
                                          "desse comando não voltam"]
                else:
                    mexidos, notas = self._restaurar_copia(pr["id"], info, pr["raiz"])
                restaurados += mexidos
                fora += notas
            else:
                base = os.path.join(self.pasta_pontos, pr["id"])
                for it in reversed(info):
                    cam = os.path.join(pr["raiz"], it["rel"])
                    if os.path.islink(cam):
                        raise Erro(403, f"{it['rel']} virou symlink; desfazer recusado", "permission_error")
                    if it["existia"]:
                        os.makedirs(os.path.dirname(cam), exist_ok=True)
                        shutil.copy2(os.path.join(base, it["copia"]), cam)
                    elif os.path.isfile(cam):
                        os.unlink(cam)
                    restaurados.append(it["rel"])
            with self.e.lock:
                self.e.db.execute("UPDATE pontos_retorno SET desfeito=? WHERE id=?", (time.time(), pr["id"]))
        if com_comando:
            fora.append(FORA_COMANDO)
        return {"object": "alfred.desfazer", "turno_id": l[0], "arquivos": sorted(set(restaurados)),
                "pontos": [p["id"] for p in ps], "fora": list(dict.fromkeys(fora))}

    def conteudo_atual(self, raiz, arquivos):
        """Conteúdo atual dos arquivos-alvo de uma escrita (2.2.0): sem isso o executor, que devolve o arquivo
        INTEIRO, reescrevia do zero e apagava o que já existia (achado na prova real com Claude)."""
        partes = []
        for rel in (arquivos or [])[:20]:
            if not isinstance(rel, str) or not rel.strip() or os.path.isabs(rel) or ".." in rel.split("/") \
                    or fontes.eh_segredo(rel):
                continue
            cam = os.path.join(raiz, rel)
            if any(pr and fontes.dentro(pr, cam) for pr in self.e.proibidos) or not fontes.dentro(raiz, cam):
                continue
            if not os.path.exists(cam):
                partes.append(f"### {rel}\n(o arquivo ainda não existe)")
                continue
            texto = fontes.ler_texto(raiz, rel)
            if texto is None:
                continue
            texto, _ = limpar(texto[:32000])
            partes.append(f"### {rel} (conteúdo atual — preserve tudo o que o pedido não manda mudar)\n```\n{texto}\n```")
        return ("\n\nConteúdo atual dos arquivos:\n" + "\n\n".join(partes)) if partes else ""

    def _gerar_arquivos(self, conv, t, p, raiz_rotulo, raiz=None, validar=None):
        """Arquivos do executor robustos a saída imperfeita (2.3.3): extração tolerante e reparo local; se nada
        servir (ou o formato não confere com o exemplo existente), nova tentativa com o problema como feedback —
        até TENTATIVAS_ESCRITA chamadas no passo. `validar(caminho, conteudo)` → problema ou None."""
        instr = p["args"].get("instrucao") or p["descricao"]
        alvos = [a for a in (p["args"].get("arquivos") or []) if isinstance(a, str)]
        problemas, inicio, amostras = [], "", []

        def conferir(arquivos):
            if validar is None:
                return None
            return next((x for x in (validar(a["caminho"], a["conteudo"]) for a in arquivos) if x), None)

        def registrar(tentativas, reparo, sem_modelo=False):
            self.e.atualizar_trabalho(t["id"], escrita=[{"passo": p["n"], "tentativas": tentativas, "reparo": reparo,
                                                         "problemas": problemas, "amostras": amostras,
                                                         **({"sem_modelo": True} if sem_modelo else {})}])
        dados = p["args"].get("_conteudos") if isinstance(p["args"].get("_conteudos"), dict) else {}
        if alvos and all(a in dados for a in alvos):
            dado_plano = [{"caminho": a, "conteudo": dados[a]} for a in alvos]
        else:
            dado = tarefa.conteudo_da_instrucao(p["args"].get("instrucao")) if len(alvos) == 1 else None
            dado_plano = [{"caminho": alvos[0], "conteudo": dado}] if dado else None
        if dado_plano:   # o plano já escreveu o arquivo inteiro: grava sem chamada (se o formato confere)
            problema = conferir(dado_plano)
            if problema is None:
                registrar(0, "conteúdo dado no plano", sem_modelo=True)
                return dado_plano, p["descricao"][:200]
            problemas.append(f"o conteúdo dado no plano não confere: {problema}")
        alvo = ", ".join(alvos) or "(escolha os arquivos)"
        atual = self.conteudo_atual(raiz, alvos) if raiz else ""
        base = (f"{instr}\nArquivos: {alvo}{atual}\nResponda SOMENTE com JSON {{\"arquivos\": [{{\"caminho\": relativo à "
                f"{raiz_rotulo}, \"conteudo\": texto completo do arquivo}}], \"mensagem\": texto curto}}. "
                "As pastas que faltam são criadas pelo Alfred.")
        contexto = self._pacote_compacto(conv, t, p)
        # No modelo local o Alfred recebe a saída crua (preset sem validação): a validação JSON do harness tentaria
        # de novo por conta própria e devolveria só a última saída, perdendo a que dava para reparar aqui. No
        # frontier fica o "json-estrito", cujo reparo é local e barato.
        local = self.destino_efetivo(t, p["papel"], p["args"].get("_destino")) == "local"
        preset = "rapido" if local else None
        for k in range(TENTATIVAS_ESCRITA):
            if self._margem_encerramento(conv["id"], t.get("preset")):
                raise _erro(429, "budget da conversa próximo do limite; pausa segura", falha="orcamento")
            pedido = base if not problemas else (
                f"{base}\n\nSua resposta anterior não pôde ser usada: {problemas[-1]}."
                + (f" Ela começava assim: «{inicio}»." if inicio else "")
                + " Responda de novo SOMENTE com o objeto JSON pedido, sem texto antes ou depois, com pelo menos um "
                "arquivo e o conteúdo completo de cada um.")
            try:
                bruto = self.chamar_modelo(t, self._sufixo(p) + (f"-r{k}" if k else ""), pedido, contexto,
                                           p["papel"], json_estrito=not local, destino=p["args"].get("_destino"),
                                           preset=preset)
            except Erro as e:
                if e.tipo != "server_error" or e.codigo != 502 or "invalid_artifact" not in e.msg:
                    registrar(k, None)
                    raise
                bruto = ""   # o frontier esgotou o reparo do harness: conta como tentativa sem arquivos
                problemas.append(f"o harness rejeitou a resposta ({e.msg[:160]})")
                continue
            # Suspeita de recusa nunca vira erro de formato recuperável automaticamente.
            from harness.frontier.failures import soft_refusal_evidence
            if soft_refusal_evidence(bruto or "") is not None:
                registrar(k + 1, None)
                raise _erro(409, "o modelo pode ter recusado este passo; escolha como continuar",
                            "awaiting_user_choice", falha="recusa")
            r = tarefa.extrair_arquivos(bruto, alvos)
            inicio = " ".join((bruto or "").split())[:160]
            if r["arquivos"]:
                problema = conferir(r["arquivos"])
                if problema is None:
                    registrar(k + 1, r["reparo"])
                    return r["arquivos"][:20], str(r["mensagem"] or p["descricao"])[:200]
                problemas.append(problema)
            else:
                problemas.append("a lista \"arquivos\" veio vazia" if r["vazio"] else r["problema"])
            amostras.append(inicio[:120])
            # A resposta recusada inteira fica como artefato do turno (local, segredos redigidos): diagnóstico
            # sem precisar reproduzir; aparece nos Detalhes da conversa.
            self.e.gravar_artefato(conversa_id=conv["id"], turno_id=t["id"], request_id=t["request_id"],
                                   tipo="resposta_recusada",
                                   nome=f"resposta-recusada-turno-{t['n']}-passo-{p['n']}-{k + 1}.txt",
                                   conteudo=(bruto or "")[:20000], meta={"problema": problemas[-1][:300]})
        registrar(TENTATIVAS_ESCRITA, None)
        raise _erro(502, f"o executor não devolveu arquivos utilizáveis em {TENTATIVAS_ESCRITA} tentativas "
                         f"(último problema: {problemas[-1]})", falha="formato", tentativas=TENTATIVAS_ESCRITA)

    def _passo_escrever_direto(self, conv, t, p):
        raiz = self.pasta(conv)
        anterior = p.get("resultado") or {}
        alvos = [a for a in (p["args"].get("arquivos") or []) if isinstance(a, str) and a.strip()]
        # Pasta não é arquivo: "mkdir -p x", "x/" ou uma pasta que já existe são criadas pelo Alfred, sem modelo.
        dirs = tarefa.diretorios_do_mkdir(p["args"].get("instrucao")) if not alvos else []
        dirs += [a for a in alvos if a.endswith("/") or os.path.isdir(os.path.join(raiz, os.path.expanduser(a)))]
        arquivos_alvo = [a for a in alvos if a not in dirs]
        criados = []
        if dirs and self.permissao(conv, "escrever_worktree") == "auto":
            for d in dirs:
                rel = self.validar_escrita_direta(raiz, os.path.expanduser(d).rstrip("/"))
                os.makedirs(self.caminho_seguro(raiz, rel), exist_ok=True)
                criados.append(rel)
            if not arquivos_alvo:
                return {"diretorios": criados, "direto": True, "sem_modelo": True}
            p = {**p, "args": {**p["args"], "arquivos": arquivos_alvo}}
        if p["estado"] == "aprovado" and anterior.get("_pendente"):
            propostos = anterior["_pendente"]   # Equilibrado: aprovado, escreve exatamente o que foi mostrado
            mensagem = anterior.get("mensagem") or p["descricao"]
        else:
            pastas = self._pastas_descobertas(p["plano_id"])
            exemplos = self._exemplos(p["plano_id"])

            def validar(cam, conteudo):
                cam = tarefa.ancorar(cam, raiz, pastas) or cam
                destino = cam if os.path.isabs(cam) else os.path.join(raiz, os.path.expanduser(cam))
                return tarefa.conferir_formato(destino, conteudo, exemplos)
            arquivos, mensagem = self._gerar_arquivos(conv, t, p, "pasta de trabalho", raiz,
                                                      validar=validar if exemplos else None)
            propostos = {}
            for a in arquivos:
                cam = a.get("caminho") if isinstance(a, dict) else None
                cam = tarefa.ancorar(cam, raiz, pastas) or cam   # o mesmo erro de base, agora na resposta
                rel = self.validar_escrita_direta(raiz, cam)
                conteudo = tarefa.sem_marcador(a.get("conteudo"))
                if not isinstance(conteudo, str) or len(conteudo) > fontes.MAX_ARQUIVO:
                    raise Erro(400, f"conteúdo inválido para {rel}")
                if limpar(conteudo)[1]:
                    raise Erro(403, f"o conteúdo proposto para {rel} contém segredo; escrita recusada", "permission_error")
                propostos[rel] = conteudo
        diff = "".join(_diff_texto(raiz, rel, c) for rel, c in propostos.items())
        if self.permissao(conv, "escrever_worktree") == "perguntar" and p["estado"] != "aprovado":
            mais = sum(h["mais"] for h in partir_diff(diff))
            menos = sum(h["menos"] for h in partir_diff(diff))
            self._passo(p["id"], estado="aguardando_aprovacao",
                        resultado={"arquivos": sorted(propostos), "_pendente": propostos, "mensagem": mensagem,
                                   "diff_previo": diff[:20000]})
            self.pedir_aprovacao(conv, acao="escrever", resumo=f"Escrever {len(propostos)} arquivo(s) na pasta: "
                                 f"{', '.join(sorted(propostos))[:200]}",
                                 detalhe={"arquivos": sorted(propostos), "mais": mais, "menos": menos,
                                          "diff": diff[:20000], "pasta": raiz}, turno_id=t["id"], passo_id=p["id"])
            return {"aguardando": True}
        ponto = self.criar_ponto(conv, t, raiz, sorted(propostos))
        for rel, conteudo in propostos.items():
            destino = self.caminho_seguro(raiz, rel)
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            fd = os.open(destino, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(conteudo)
            _executavel_se_script(destino, conteudo)
        self._fechar_ponto(ponto, raiz)
        art = self.e.gravar_artefato(conversa_id=conv["id"], turno_id=t["id"], request_id=t["request_id"], tipo="diff",
                                     nome=f"diff-turno-{t['n']}-passo-{p['n']}.patch", conteudo=diff,
                                     meta={"arquivos": sorted(propostos), "worktree": False, "ponto": ponto})
        self.e.atualizar_trabalho(t["id"], arquivos_editados=sorted(propostos), diffs=[art["id"]], pontos=[ponto])
        self.ex.publicar("artefato", {"conversa_id": conv["id"], "turno_id": t["id"], "artefato_id": art["id"]})
        return {"arquivos": sorted(propostos), "diff": art["id"], "ponto": ponto, "direto": True, "mensagem": mensagem,
                **({"diretorios": criados} if criados else {})}

    def rodar_host(self, conv, argv, prazo_s=PRAZO_COMANDO_S):
        """Comando no computador da pessoa, na pasta da conversa (Livre/Equilibrado sem sandbox)."""
        self._autorizar_execucao_local_sem_web(conv)
        raiz = self.pasta(conv)
        # Nada do Alfred vaza para o comando: token, chaves de API do cofre (ALFRED_*_KEY), segredo do bridge
        # (HARNESS_*) e configuração interna. O ambiente da própria pessoa continua (é o computador dela).
        env = {k: v for k, v in os.environ.items() if not k.startswith(("ALFRED_", "HARNESS_"))}
        from harness.contracts.errors import sanitize_text
        inicio = time.time()
        try:
            r = subprocess.run(list(argv), cwd=raiz, capture_output=True, text=True, timeout=prazo_s, env=env,
                               stdin=subprocess.DEVNULL, errors="replace")
            codigo, out, err, estourou = r.returncode, r.stdout or "", r.stderr or "", False
        except subprocess.TimeoutExpired as e:
            codigo, estourou = None, True
            out = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
            err = e.stderr.decode(errors="replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
        except FileNotFoundError:
            codigo, out, err, estourou = 127, "", f"comando não encontrado: {argv[0]}", False
        except PermissionError:
            alvo = os.path.join(raiz, argv[0]) if not os.path.isabs(argv[0]) and "/" in argv[0] else argv[0]
            codigo, out, estourou = 126, "", False
            err = (f"permissão negada para executar {argv[0]} (falta o bit de execução; para ajustar: "
                   f"chmod u+x {shlex.quote(alvo)})")
        except OSError as e:
            if e.errno != 8:   # ENOEXEC: arquivo sem shebang/formato executável
                raise
            codigo, out, estourou = 126, "", False
            err = f"{argv[0]} não é um executável (falta a linha #! no início do script)"
        return {"argv": list(argv), "exit_code": codigo, "timeout": estourou, "onde": "pasta", "pasta": raiz,
                "stdout": sanitize_text(out[-MAX_SAIDA:], MAX_SAIDA), "stderr": sanitize_text(err[-3000:], 3000),
                "dur_ms": int((time.time() - inicio) * 1000), "rede": True}

    def _passo_comando(self, conv, t, p):
        self._autorizar_execucao_local_sem_web(conv)
        argv = p["args"].get("comando")
        if isinstance(argv, str):
            argv = shlex.split(argv)
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv) or len(argv) > 64:
            raise Erro(400, "comando inválido")
        if self.usa_sandbox(conv):
            return self._passo_sandbox(conv, t, {**p, "args": {**p["args"], "comando": argv}})
        if p["estado"] != "aprovado":
            motivo = atalhos.comando_destrutivo(argv, self.pasta(conv))
            pergunta = None
            if motivo:
                pergunta = ("comando_destrutivo", f"Confirmar comando destrutivo: {shlex.join(argv)[:200]} — {motivo}")
            elif (self.regime(conv) == "equilibrado" and not atalhos.comando_de_consulta(argv)
                  and not self._aprovado_na_conversa(conv, "comando")):
                pergunta = ("comando", f"Rodar na pasta: {shlex.join(argv)[:200]}")
            if pergunta:
                self._passo(p["id"], estado="aguardando_aprovacao")
                self.pedir_aprovacao(conv, acao=pergunta[0], resumo=pergunta[1],
                                     detalhe={"comando": argv, "motivo": motivo, "pasta": self.pasta(conv)},
                                     turno_id=t["id"], passo_id=p["id"])
                return {"aguardando": True}
        # 2.3.3: imagem de teste suposta pelo plano (ou o marcador IMAGEM_DE_TESTE) → imagem gerada pelo Alfred,
        # com texto conhecido; nunca um caminho inventado como ~/Imagens/teste.png.
        trocas = tarefa.imagens_supostas(argv, t["pedido"], self.pasta(conv))
        imagem = None
        if trocas:
            imagem = tarefa.gerar_imagem_teste(self.pasta_amostras, f"teste-{p['id']}.png")
            argv = tarefa.trocar_imagens(argv, trocas, imagem)
        # 2.3.4: comando que invoca outra IA respeita o destino da conversa (essa IA pode chamar modelo externo).
        ia = tarefa.assistente_ia(argv)
        if ia:
            registro = {"passo": p["n"], "comando": shlex.join(argv)[:300], "ferramenta": ia["nome"],
                        "destino": "local (comprovado)" if ia["local"] else "pode sair do computador",
                        "custo": "US$ 0" if ia["local"] else "desconhecido"}
            if imagem or tarefa.eh_verificacao(p["descricao"]):
                # Testar abrindo outra IA não é teste de uso real (prompt com caminho de programa/imagem): não roda.
                self.e.atualizar_trabalho(t["id"], subprocessos_ia=[{**registro, "executado": False,
                                                                     "motivo": "teste por outra IA não é prova"}])
                if imagem and not p["args"].get("_corrigido"):
                    pulado = {"exit_code": None, "stdout": "", "stderr": f"teste não executado: {shlex.join(argv[:2])} "
                              "abriria outro assistente de IA; chame o programa da skill direto"}
                    corrigido = self._corrigir_teste(conv, t, p, pulado)
                    if corrigido is not None:
                        return corrigido
                if imagem:
                    return {"argv": argv, "exit_code": None, "_estado": "nao_verificado", "nao_executado": True,
                            "motivo": "o teste abriria outro assistente de IA e não foi executado",
                            "imagem_teste": {"caminho": imagem, "no_lugar_de": trocas,
                                             "texto_esperado": tarefa.TEXTO_TESTE, "confere": False}}
                return {"argv": argv, "exit_code": None, "_estado": "pulado", "nao_executado": True,
                        "motivo": f"testar abrindo outra IA ({ia['nome']}) não é teste de uso real; o Alfred confere "
                                  "o reconhecimento pela listagem da própria ferramenta"}
            if conv.get("destino") == "local" and not ia["local"] and not p["args"].get("_ia_autorizada"):
                self.e.atualizar_trabalho(t["id"], subprocessos_ia=[{**registro, "executado": False,
                                                                     "motivo": "Só local: esperando sua escolha"}])
                raise _erro(409, f"o passo abriria {ia['nome']}, outra IA que pode usar modelo fora do computador; "
                                 "em Só local isso só roda se você escolher", "ia_externa", falha="ia_externa")
            self.e.atualizar_trabalho(t["id"], subprocessos_ia=[{**registro, "executado": True,
                                                                 "autorizado": bool(p["args"].get("_ia_autorizada"))}])
        # Comando que só consulta (ls, cat, --version, --help…) não tem efeito a desfazer: sem cópia da pasta.
        so_consulta = atalhos.comando_de_consulta(argv) or (len(argv) >= 2 and all(a in SO_CONSULTA for a in argv[1:]))
        ponto = None if so_consulta else self.checkpoint_pasta(conv, t, self.pasta(conv))
        novos = tarefa.saidas_possiveis(argv, self.pasta(conv)) if imagem else []
        inicio = time.time()
        self.e.marcar_taint_navegador(conv["id"], 'local')
        r = self.rodar_host(conv, argv)
        if ponto:
            self._fechar_checkpoint(ponto)
            self.e.atualizar_trabalho(t["id"], pontos=[ponto])
        texto = f"$ {shlex.join(argv)}\n{r['stdout']}\n{r['stderr']}\n[exit {r['exit_code']}]"
        art = self.e.gravar_artefato(conversa_id=conv["id"], turno_id=t["id"], request_id=t["request_id"],
                                     tipo="terminal", nome=f"comando-turno-{t['n']}-passo-{p['n']}.txt", conteudo=texto,
                                     meta={"exit_code": r["exit_code"], "onde": "pasta"})
        self.e.atualizar_trabalho(t["id"], comandos=[shlex.join(argv)], terminal=[{
            "comando": shlex.join(argv), "exit": r["exit_code"], "onde": "pasta", "saida": (r["stdout"] + r["stderr"])[-2000:],
            "artefato": art["id"], "passo": p["n"]}])
        res = {**r, "artefato": art["id"], **({"sem_ponto": "comando de consulta"} if so_consulta else {})}
        if imagem:
            criadas = [x for x in novos if os.path.isfile(x)]   # o que o teste gravou: limpo ao fim da tarefa
            lido = r["stdout"] + "\n" + r["stderr"] + "\n" + tarefa.saidas_gravadas(argv, self.pasta(conv), inicio)
            confere = r["exit_code"] == 0 and tarefa.texto_confere(lido)
            if not confere and not p["args"].get("_corrigido"):
                corrigido = self._corrigir_teste(conv, t, {**p, "_saidas": criadas}, r)
                if corrigido is not None:
                    return corrigido
            res["saidas_teste"] = criadas + [x for x in p.get("_saidas") or [] if x not in criadas]
            res["imagem_teste"] = {"caminho": imagem, "no_lugar_de": trocas, "texto_esperado": tarefa.TEXTO_TESTE,
                                   "confere": confere, "texto_lido": tarefa.texto_lido(lido)}
            if not confere:
                res["_estado"] = "nao_verificado"
                res["motivo"] = f"a saída não trouxe o texto da imagem de teste ({tarefa.TEXTO_TESTE})"
        elif r["exit_code"] != 0:
            # 2.3.4: exit diferente de zero nunca fica escondido num passo "concluído": o passo diz que terminou com
            # erro, em português, e a tarefa segue (como na 2.3.3) — o detalhe abre sozinho na tela.
            erro = (r["stderr"] or r["stdout"] or "").strip().splitlines()
            res["_estado"] = "com_erro"
            res["explicacao"] = ("passou do tempo e foi interrompido" if r.get("timeout") else
                                 f"o comando terminou com erro (código {r['exit_code']})"
                                 + (f": {erro[-1][:200]}" if erro else "")) + "; a tarefa seguiu para o próximo passo."
        return res

    def _corrigir_teste(self, conv, t, p, r):
        """Teste com a imagem gerada que falhou por uso errado do programa (ex.: `--lang` no lugar de `-l`): uma
        única correção pelo modelo, com o erro e o uso documentado (nos fatos) como feedback, e roda de novo."""
        original = p["args"].get("comando")
        motivo = (f"exit {r['exit_code']}\n{(r['stderr'] or r['stdout'])[-800:]}" if r.get("exit_code") not in (0, None)
                  else (r.get("stderr") or f"a saída não trouxe o texto da imagem de teste ({tarefa.TEXTO_TESTE})"))
        programas = []   # 2.3.4: os programas da tarefa, com o uso — o modelo não cai no programa do exemplo
        for x in self.plano(p["plano_id"])["passos"]:
            for f in ((x.get("resultado") or {}).get("descoberta") or []) if x["tipo"] == "descobrir" else []:
                if f.get("binario") and tarefa.assistente_ia([f["binario"], "run", "x"]) is None:
                    uso = "\n    ".join((f.get("uso") or "").splitlines()[:4])
                    programas.append(f"- {f['nome']}: {f['binario']}" + (f"\n    {uso}" if uso else ""))
        pedido = (f"O comando de teste falhou.\n$ {shlex.join(original) if isinstance(original, list) else original}\n"
                  f"{motivo}\nCorrija só o comando: chame o programa direto (nunca outro assistente de IA), com a "
                  f"sintaxe de uso que está nos fatos verificados (passos anteriores), {tarefa.MARCADOR_IMAGEM} no "
                  "lugar da imagem e o texto reconhecido saindo na tela (stdout)."
                  + (("\nProgramas desta tarefa, descobertos nesta máquina (use um deles):\n" + "\n".join(programas))
                     if programas else "")
                  + "\nResponda SOMENTE com JSON {\"comando\": [argv]}.")
        local = self.destino_efetivo(t, p["papel"], p["args"].get("_destino")) == "local"
        try:
            bruto = self.chamar_modelo(t, self._sufixo(p) + "-c1", pedido, self._pacote_compacto(conv, t, p),
                                       p["papel"], json_estrito=not local, destino=p["args"].get("_destino"),
                                       preset="rapido" if local else None)
        except Erro as e:
            self.log(f"correção do teste (passo {p['n']}): {e.msg}")
            return None
        doc = _json_do_modelo(bruto)
        novo = doc.get("comando") if isinstance(doc, dict) else doc
        if isinstance(novo, str):
            try:
                novo = shlex.split(novo)
            except ValueError:
                novo = None
        if isinstance(novo, list) and len(novo) > 1 and novo[-1] == "--":
            novo = novo[:-1]   # "--" solto no fim não marca nada; programas como o tesseract recusam
        if not (isinstance(novo, list) and novo and all(isinstance(a, str) for a in novo)) or novo == original:
            return None
        res = self._passo_comando(conv, t, {**p, "args": {**p["args"], "comando": novo, "_corrigido": True}})
        if res.get("nao_executado"):
            return None   # a correção também não pôde rodar (ex.: outra IA): não é recuperação
        res["saidas_teste"] = (res.get("saidas_teste") or []) + [x for x in p.get("_saidas") or []
                                                                 if x not in (res.get("saidas_teste") or [])]
        res["correcao"] = {"de": original, "para": novo, "erro_original": (r.get("stderr") or "")[-300:]}
        if (res.get("imagem_teste") or {}).get("confere") and isinstance(original, list):
            removidas = [a for a in original if a.startswith("-") and a not in novo]
            if removidas and self.permissao(conv, "escrever_worktree") == "auto":
                res["ajustados"] = self._ajustar_arquivos(conv, t, p, removidas, novo, r)
        return res

    def _ajustar_arquivos(self, conv, t, p, removidas, novo, r):
        """O teste aprendeu que uma opção não existe (ex.: `--lang` no tesseract): os arquivos que este plano criou
        e que ainda mostram essa opção são corrigidos — o modelo devolve o arquivo inteiro, com a mesma conferência
        de formato; grava com ponto de retorno. Falha aqui não derruba o teste (fica registrada)."""
        raiz = self.pasta(conv)
        criados = []
        for x in self.plano(p["plano_id"])["passos"]:
            if x["tipo"] == "escrever" and x["estado"] == "concluido":
                criados += [a for a in (x.get("resultado") or {}).get("arquivos") or [] if a not in criados]
        ajustados = []
        for rel in criados:
            texto = fontes.ler_texto(raiz, rel)
            if not texto or not any(re.search(rf"(?<![\w-]){re.escape(o)}(?![\w-])", texto) for o in removidas):
                continue
            ajuste = {**p, "n": f"{p['n']}a{len(ajustados) + 1}", "tipo": "escrever", "args": {
                "arquivos": [rel], "instrucao": (
                    f"O teste mostrou que {', '.join(removidas)} não existe: {(r.get('stderr') or '')[-200:]} O comando "
                    f"que funcionou foi: {shlex.join(novo)}. Corrija só o uso desse programa neste arquivo, com a "
                    "sintaxe de uso dos fatos verificados, mantendo todo o resto igual (inclusive o frontmatter).")}}
            try:
                feito = self._passo_escrever_direto(conv, t, ajuste)
                ajustados += feito.get("arquivos") or []
            except (Erro, OSError) as e:
                self.log(f"ajuste de {rel} depois do teste: {getattr(e, 'msg', e)}")
        return ajustados

    def _passo_esteira(self, conv, t, p):
        import alfred_harness as ah
        h = self.ponte.harness_http()
        if not any(d["papel"] == "trabalho" and d.get("incluido", True) for d in conv["diretorios"]):
            return {"_estado": "pulado", "motivo": "esteira só existe num projeto com backlog; este pedido não tem um"}
        repo = self.principal(conv)["caminho"]
        try:
            st, corpo, _ = ah.esteira(h, "iniciar", {"repo": repo}, {})
        except ah.ErroPedido as e:
            raise Erro(e.codigo, e.msg, e.tipo)
        tarefa_ativa = None
        if st == 200:
            try:
                _, estado, _ = ah.esteira(h, "status", {"repo": repo}, {})
                tarefa_ativa = (estado.get("status") or {}).get("active")
            except ah.ErroPedido:
                pass
        return {"status": st, "saida": (corpo.get("saida") or "")[:4000] if isinstance(corpo, dict) else "",
                "tarefa_ativa": tarefa_ativa}

    def _passo_externo(self, conv, t, p):
        # Nenhum efeito externo é executado pelo Alfred: aprovado, vira instrução para o usuário executar.
        return {"executado": False, "instrucao": str(p["args"].get("descricao") or p["descricao"])[:1000],
                "motivo": "efeitos externos não são executados automaticamente"}

    # ---------------------------------------------------------- diff/commit
    def diff(self, conv):
        wt = self.worktree(conv, criar=False) if conv["modo"] == "worktree" else None
        if not wt:
            return {"object": "alfred.diff", "worktree": None, "trechos": [], "preparados": [], "commits": []}
        git(["add", "-N", "."], wt, check=False)
        nao = git(["diff", "--no-color"], wt).stdout
        prep = git(["diff", "--no-color", "--cached"], wt).stdout
        p = self.principal(conv)
        base = git(["rev-parse", "HEAD"], p["caminho"], check=False).stdout.strip()
        log = git(["log", "--format=%H%x09%s", f"{base}..HEAD"], wt, check=False).stdout if base else ""
        return {"object": "alfred.diff", "worktree": wt, "ramo": f"alfred/{conv['id']}",
                "trechos": [{k: v for k, v in h.items() if k != "patch"} for h in partir_diff(nao)],
                "preparados": [{k: v for k, v in h.items() if k != "patch"} for h in partir_diff(prep)],
                "commits": [dict(zip(("hash", "mensagem"), l.split("\t", 1))) for l in log.splitlines() if l]}

    def trecho(self, conv, doc):
        """Preparar (stage) ou reverter um trecho da worktree."""
        cmd = doc.get("command_id")
        with self.e.lock:
            feito = self.e._comando_feito(cmd, "trecho", conv["id"])
        if feito:
            return feito
        wt = self.worktree(conv, criar=False)
        if not wt:
            raise Erro(409, "a conversa ainda não tem worktree", "conflict")
        acao = doc.get("acao")
        if acao not in ("preparar", "reverter", "despreparar"):
            raise Erro(400, "acao deve ser preparar, despreparar ou reverter")
        fonte = git(["diff", "--no-color", "--cached"] if acao == "despreparar" else ["diff", "--no-color"], wt).stdout
        alvo = next((h for h in partir_diff(fonte) if h["arquivo"] == doc.get("arquivo")
                     and h["indice"] == doc.get("indice")), None)
        if alvo is None:
            raise Erro(404, "trecho não encontrado (o diff mudou?)", "not_found")
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".patch", delete=False) as f:
            f.write(alvo["patch"])
            patch = f.name
        try:
            args = {"preparar": ["apply", "--cached", patch], "despreparar": ["apply", "--cached", "-R", patch],
                    "reverter": ["apply", "-R", patch]}[acao]
            git(args, wt)
        finally:
            os.unlink(patch)
        res = self.diff(conv)
        with self.e.lock:
            self.e._comando_gravar(cmd, "trecho", conv["id"], res)
        return res

    def _commit(self, conv, mensagem):
        wt = self.worktree(conv, criar=False)
        if not wt:
            return {"commit": None}
        git(["add", "-A"], wt)
        if not git(["diff", "--cached", "--name-only"], wt).stdout.strip():
            return {"commit": None, "motivo": "nada para commitar"}
        git(["commit", "-q", "-m", mensagem], wt)
        h = git(["rev-parse", "HEAD"], wt).stdout.strip()
        return {"commit": h, "ramo": f"alfred/{conv['id']}"}

    def remover_worktree(self, conv):
        """Ao apagar a conversa: remove a worktree (pasta e registro no repositório). O ramo alfred/<conversa>
        fica, porque pode ter commits aprovados que o usuário queira manter."""
        wt = conv.get("worktree")
        if not wt or not os.path.isdir(wt):
            return {"removida": False}
        try:
            p = self.principal(conv)
            git(["worktree", "remove", "--force", wt], p["caminho"], check=False)
        except Erro:
            pass
        if os.path.isdir(wt) and fontes.dentro(self.pasta_worktrees, wt):
            shutil.rmtree(wt, ignore_errors=True)
        return {"removida": True, "ramo_mantido": f"alfred/{conv['id']}"}

    def _descartar_worktree(self, conv):
        wt = self.worktree(conv, criar=False)
        if wt:
            git(["checkout", "--", "."], wt, check=False)
            git(["clean", "-fdq"], wt, check=False)
            git(["reset", "-q"], wt, check=False)

    def _aplicar_no_principal(self, conv):
        """Aplica os commits da worktree (base..HEAD) como alterações no diretório principal (sem commit)."""
        wt = self.worktree(conv, criar=False)
        if not wt:
            raise Erro(409, "a conversa não tem worktree", "conflict")
        p = self.principal(conv)
        base = git(["merge-base", "HEAD", f"alfred/{conv['id']}"], p["caminho"]).stdout.strip()
        patch = git(["diff", "--no-color", "--binary", f"{base}..alfred/{conv['id']}"], p["caminho"]).stdout
        if not patch.strip():
            return {"aplicado": False, "motivo": "nenhum commit aprovado na worktree"}
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".patch", delete=False) as f:
            f.write(patch)
            nome = f.name
        try:
            git(["apply", "--check", nome], p["caminho"])
            git(["apply", nome], p["caminho"])
        finally:
            os.unlink(nome)
        arquivos = [h["arquivo"] for h in partir_diff(patch)]
        return {"aplicado": True, "arquivos": sorted(set(arquivos))}

    # ------------------------------------------------------------- rotas
    def rotas(self, h, cid, sub, metodo, consulta, corpo):
        conv = self.e.conversa(cid)
        if sub == ["diff"] and metodo == "GET":
            return self.diff(conv)
        if sub == ["diff", "trecho"] and metodo == "POST":
            return self.trecho(conv, corpo(h))
        if sub == ["diff", "commit"] and metodo == "POST":
            doc = corpo(h)
            if not self.worktree(conv, criar=False):
                raise Erro(409, "a conversa ainda não tem worktree", "conflict")
            return 202, self.pedir_aprovacao(conv, acao="commit", resumo="Commit das alterações preparadas na worktree",
                                             detalhe={"mensagem": str(doc.get("mensagem") or "")[:200]})
        if sub == ["diff", "aplicar"] and metodo == "POST":
            corpo(h)
            if not self.worktree(conv, criar=False):
                raise Erro(409, "a conversa ainda não tem worktree", "conflict")
            return 202, self.pedir_aprovacao(conv, acao="aplicar_diff",
                                             resumo="Aplicar os commits da worktree no diretório principal")
        if sub == ["diff", "pr"] and metodo == "POST":
            corpo(h)
            p = self.principal(conv)
            return 202, self.pedir_aprovacao(
                conv, acao="externo", resumo="Abrir PR (efeito externo: envia o ramo para o remoto)",
                detalhe={"comandos": [f"git -C {shlex.quote(p['caminho'])} push -u origin alfred/{cid}",
                                      f"gh pr create --head alfred/{cid}"],
                         "aviso": "o Alfred não executa efeitos externos; aprovado, mostra os comandos"})
        if sub == ["terminal"] and metodo == "POST":
            doc = corpo(h)
            cmd = doc.get("command_id")
            with self.e.lock:
                feito = self.e._comando_feito(cmd, "terminal", cid)
            if feito:
                return feito
            if self.permissao(conv, "executar_sandbox") == "negar":
                raise Erro(403, "execução em sandbox negada nas permissões do projeto", "permission_error")
            texto = doc.get("comando")
            if not isinstance(texto, str) or not texto.strip() or len(texto) > 2000:
                raise Erro(400, "comando obrigatório (até 2000 caracteres)")
            try:
                argv = shlex.split(texto)
            except ValueError as e:
                raise Erro(400, f"comando inválido: {e}")
            if self.usa_sandbox(conv):
                r = self.rodar_sandbox(conv, argv)
            else:
                motivo = atalhos.comando_destrutivo(argv, self.pasta(conv))
                if motivo and doc.get("confirmar") is not True:
                    raise Erro(409, f"comando destrutivo fora da pasta ({motivo}): confirme para rodar",
                               "confirmation_required")
                r = self.rodar_host(conv, argv)
            art = self.e.gravar_artefato(conversa_id=cid, turno_id=None, request_id=None, tipo="terminal",
                                         nome=f"terminal-{int(time.time())}.txt",
                                         conteudo=f"$ {texto}\n{r['stdout']}\n{r['stderr']}\n[exit {r['exit_code']}]",
                                         meta={"exit_code": r["exit_code"], "rede": r["rede"],
                                               "onde": r.get("onde", "sandbox")})
            res = {**r, "artefato_id": art["id"], "object": "alfred.terminal"}
            with self.e.lock:
                self.e._comando_gravar(cmd, "terminal", cid, res)
            return res
        if sub == ["desfazer"] and metodo == "POST":
            doc = corpo(h)
            cmd = doc.get("command_id")
            with self.e.lock:
                feito = self.e._comando_feito(cmd, "desfazer", cid)
            if feito:
                return feito
            res = self.desfazer(conv, forcar=doc.get("forcar") is True)
            with self.e.lock:
                self.e._comando_gravar(cmd, "desfazer", cid, res)
            self.e.registrar_ajuste(cid, "desfazer", None, ",".join(res["arquivos"])[:500], "opcoes")
            return res
        if sub == ["pontos"] and metodo == "GET":
            return {"object": "list", "data": self.pontos(cid)}
        if sub == ["planos"] and metodo == "GET":
            return {"object": "list", "data": self.planos(cid)}
        if len(sub) == 3 and sub[0] == "planos" and sub[2] == "retomar" and metodo == "POST":
            if not re.match(r"^pl-[0-9a-f]{12}$", sub[1]):
                raise Erro(400, "id de plano inválido")
            doc = corpo(h)
            cmd = doc.get("command_id")
            with self.e.lock:
                feito = self.e._comando_feito(cmd, "retomar", sub[1])
            if feito:
                return feito
            res = self.retomar(conv, sub[1], doc)
            with self.e.lock:
                self.e._comando_gravar(cmd, "retomar", sub[1], res)
            return res
        if sub == ["aprovacoes"] and metodo == "GET":
            return {"object": "list", "data": self.aprovacoes(cid, pendentes=bool(consulta.get("pendentes")))}
        if sub == ["permissoes"] and metodo == "GET":
            return {"object": "alfred.permissoes", "conversa_id": cid,
                    "efetivas": {k: self.permissao(conv, k) for k in list(PERMISSOES_PADRAO) + ["plano"]},
                    "nunca_automatico": list(NUNCA_AUTO)}
        if sub == ["permissoes"] and metodo == "DELETE":
            with self.e.lock:
                self.e.db.execute("DELETE FROM permissoes_conversa WHERE conversa_id=?", (cid,))
            return {"object": "alfred.permissoes", "conversa_id": cid, "revogadas": True}
        return None

    def rotas_globais(self, h, p, metodo, consulta, corpo):
        if p[0] == "aprovacoes":
            if len(p) == 1 and metodo == "GET":
                return {"object": "list", "data": self.aprovacoes(None, pendentes=not consulta.get("todas"))}
            if len(p) == 2 and metodo == "POST":
                if not re.match(r"^ap-[0-9a-f]{12}$", p[1]):
                    raise Erro(400, "id de aprovação inválido")
                return self.decidir_aprovacao(p[1], corpo(h))
        if p[0] == "agente":
            if p[1:] == ["papeis"] and metodo == "GET":
                return {"object": "alfred.agente.papeis", "papeis": self.papeis()}
            if p[1:] == ["reservas"] and metodo == "GET":
                return {"object": "list", "data": self.reservas_ativas()}
        return None


# ------------------------------------------------------------- importação
INSTRUCOES = ("AGENTS.md", "ALFRED.md", "CLAUDE.md", "README.md", ".agents", "TASKS.md", "backlog.json")


def detectar(caminho):
    """G38: o que existe no diretório (repositório, instruções, TASKS.md) — só leitura, nada é instalado."""
    raiz = fontes.resolver_diretorio(caminho)
    topo = fontes.eh_repositorio(raiz)
    achados = {n: os.path.exists(os.path.join(raiz, n)) for n in INSTRUCOES}
    skills = []
    for d in (".agents/skills", ".claude/skills", "skills"):
        base = os.path.join(raiz, d)
        if os.path.isdir(base):
            skills += [os.path.join(d, s) for s in sorted(os.listdir(base))
                       if os.path.isfile(os.path.join(base, s, "SKILL.md"))]
    arquivos, omitidos = fontes.listar(raiz)
    return {"caminho": raiz, "repositorio": bool(topo), "raiz_git": topo, "instrucoes": [n for n, v in achados.items() if v],
            "tasks": achados["TASKS.md"], "esteira": achados["TASKS.md"] or achados["backlog.json"],
            "skills": skills, "arquivos_texto": len(arquivos),
            "omitidos_segredo": sum(1 for _, m in omitidos if m == "segredo"),
            "instalacoes": [], "nota": "nada foi instalado nem executado; só leitura do diretório"}


def importar_projeto(e, ponte, doc):
    if not isinstance(doc, dict):
        raise Erro(400, "corpo deve ser objeto JSON")
    try:
        det = detectar(doc.get("caminho"))
        fontes.resolver_diretorio(det["caminho"], e.proibidos)
    except fontes.ErroFonte as err:
        raise Erro(400, str(err))
    if doc.get("apenas_detectar"):
        return {"object": "alfred.deteccao", **det}
    consent = doc.get("indexacao")
    if consent is None:
        raise Erro(400, "responda ao consentimento de indexação (indexacao: true ou false)")
    nome = doc.get("nome") or os.path.basename(det["caminho"]) or "Projeto"
    proj = e.criar_projeto({"nome": nome, "descricao": doc.get("descricao") or "", "indexacao": bool(consent),
                            "embeddings": bool(doc.get("embeddings")) and bool(consent),
                            "modo_padrao": doc.get("modo_padrao") or ("worktree" if det["repositorio"] else "local"),
                            "detectado": det,
                            "diretorios": [{"caminho": det["caminho"], "papel": "trabalho", "indexar": bool(consent),
                                            "globs": doc.get("globs") or ["**/*"]}]},
                           doc.get("command_id"))
    if consent:
        import alfred_conversas
        alfred_conversas.indexar_escopo(ponte, e, proj["id"])
    cat = getattr(ponte, "catalogo", None)
    if cat is not None:  # G41: descoberta é só leitura; skills entram desabilitadas
        cat.varrer(proj["id"], e.projeto(proj["id"])["diretorios"])
    # Instruções do repositório viram memória com fonte (D3), sem executar nada.
    for nome_arq in ("AGENTS.md", "ALFRED.md"):
        if nome_arq in det["instrucoes"]:
            texto = fontes.ler_texto(det["caminho"], nome_arq) or ""
            if texto.strip():
                try:
                    e.lembrar(escopo=proj["id"], tipo="fato",
                              texto=f"o repositório tem instruções em {nome_arq} (consulte antes de alterar)",
                              fonte={"arquivo": nome_arq, "importacao": True})
                except Erro:
                    pass
    res = {**e.projeto(proj["id"]), "deteccao": det, "esteira_sugerida": False}
    if det["esteira"]:
        # Sugestão só: entrar na lista de esteiras é decisão do usuário nas Configurações.
        h = ponte.harness_http()
        res["esteira_sugerida"] = det["caminho"] not in list(h.app.get("esteiras") or [])
    return res
