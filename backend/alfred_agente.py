# alfred_agente.py — modo agente (G34), artefatos de diff (G36), permissões (G37) e importação (G38).
#
# Regras (D2/D6):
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
import threading
import time
import uuid

import alfred_fontes as fontes
from alfred_projetos import DESTINOS, NUNCA_AUTO, PERMISSOES_PADRAO, Erro, _j, _l, limpar

TIPOS_PASSO = ("ler", "analisar", "sandbox", "escrever", "esteira", "externo")
PERMISSAO_DO_PASSO = {"ler": "ler_fontes", "sandbox": "executar_sandbox", "escrever": "escrever_worktree",
                      "esteira": "iniciar_esteira", "externo": "efeito_externo"}
# "Aprovar nesta conversa" não vale para o que sai da máquina nem para mexer no repositório do usuário.
SEM_APROVACAO_DURAVEL = ("efeito_externo", "aplicar_diff", "supervisao")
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


def git(args, cwd, timeout=60, check=True):
    r = subprocess.run(["git", "-c", "core.quotepath=false", "-c", "commit.gpgsign=false", *args], cwd=cwd,
                       capture_output=True, text=True, timeout=timeout,
                       env={**{k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "LC_ALL")},
                            "GIT_AUTHOR_NAME": "Alfred", "GIT_AUTHOR_EMAIL": "alfred@localhost.invalid",
                            "GIT_COMMITTER_NAME": "Alfred", "GIT_COMMITTER_EMAIL": "alfred@localhost.invalid",
                            "GIT_TERMINAL_PROMPT": "0"})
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


class Agente:
    def __init__(self, ponte, estudio, executor, log):
        self.ponte, self.e, self.ex, self.log = ponte, estudio, executor, log
        self.reservas = {}
        self.res_lock = threading.Lock()
        self.planos_ativos = set()
        self.lock = threading.Lock()
        db = getattr(ponte.cfg, "db", "") or ""
        self.pasta_worktrees = os.path.join(os.path.dirname(os.path.abspath(db)) if db else "/tmp", "worktrees")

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
        """auto | perguntar | negar — projeto (G37) + aprovação 'nesta conversa' (D2)."""
        v = self.permissoes_base(conv).get(acao, "perguntar")
        if v == "perguntar" and acao not in SEM_APROVACAO_DURAVEL:
            with self.e.lock:
                if self.e.db.execute("SELECT 1 FROM permissoes_conversa WHERE conversa_id=? AND acao=?",
                                     (conv["id"], acao)).fetchone():
                    return "auto"
        return v

    # -------------------------------------------------------- reservas
    def reservar(self, tipo, alvo, dono):
        with self.res_lock:
            atual = self.reservas.get((tipo, alvo))
            if atual and atual["dono"] != dono:
                raise Erro(409, f"{tipo} {alvo} reservado por {atual['dono']}", "conflict")
            self.reservas[(tipo, alvo)] = {"tipo": tipo, "alvo": alvo, "dono": dono, "desde": time.time()}

    def liberar(self, tipo, alvo, dono):
        with self.res_lock:
            if (self.reservas.get((tipo, alvo)) or {}).get("dono") == dono:
                self.reservas.pop((tipo, alvo), None)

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
            self.e.db.execute("UPDATE conversas SET worktree=? WHERE id=?", (destino, conv["id"]))
        sub = os.path.relpath(p["caminho"], topo)
        return destino if sub == "." else os.path.join(destino, sub)

    def raiz_de_trabalho(self, conv):
        """Onde ler/rodar: a worktree (se existir) ou o diretório principal."""
        if conv["modo"] == "worktree":
            wt = self.worktree(conv, criar=False)
            if wt:
                return wt
        return self.principal(conv)["caminho"]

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

    def rodar_sandbox(self, conv, argv, prazo_s=None):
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
                "commit": "escrever_worktree"}.get(acao, acao)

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

    def chamar_modelo(self, t, sufixo, tarefa, contexto, papel, json_estrito=False):
        """Uma geração do agente pelo harness, com request_id derivado (idempotente na retomada)."""
        import alfred_harness as ah
        h = self.ponte.harness_http()
        pap = self.papeis()[papel]
        doc = {"request_id": f"{t['request_id']}-{sufixo}", "subtask": f"[{papel}] {pap['instrucao']}\n\n{tarefa}",
               "clean_context": contexto, "conversation_id": t["conversa_id"],
               "destino": t["destino"] if t["destino"] != "auto" else pap["destino"]}
        if json_estrito and h.preset("json-estrito") is not None:
            doc["preset"] = "json-estrito"
        try:
            res, _ = h.executar(doc, self.ex.ator(), ah.CancelToken())
        except ah.ErroPedido as e:
            raise Erro(e.codigo, e.msg, e.tipo)
        self.e.atualizar_trabalho(t["id"], fases=[{"etapa": sufixo, "papel": papel, "fonte": res.source.value,
                                                   "modelo": res.model, "tentativas": res.attempts,
                                                   "status": res.status.value}])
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
            raise Erro(502, "; ".join(f"{e.code.value}: {e.message_sanitized}" for e in res.errors) or res.status.value,
                       "server_error")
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
        snap = self.ex.contexto_do_turno(t, anexos)
        pedido = (f"Objetivo do usuário:\n{t['pedido']}\n\nResponda SOMENTE com JSON: {{\"objetivo\": texto, \"passos\": "
                  f"[{{\"tipo\": um de {list(TIPOS_PASSO)}, \"descricao\": texto, \"papel\": planejador|executor|revisor, "
                  f"\"args\": objeto}}]}}. Args: ler {{arquivos: [caminhos relativos ao diretório principal]}}, "
                  f"analisar {{pergunta}}, sandbox {{comando: [argv]}}, escrever {{instrucao, arquivos}}, "
                  f"esteira {{acao: iniciar}}, externo {{descricao}}. No máximo {MAX_PASSOS} passos.")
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
        with self.e.lock:
            self.e.db.execute("BEGIN")
            try:
                self.e.db.execute("INSERT INTO planos VALUES (?,?,?,?,?,?,?)",
                                  (pid, conv["id"], t["id"], "aguardando_aprovacao",
                                   str(doc.get("objetivo") or t["pedido"])[:500], agora, agora))
                for i, p in enumerate(passos[:MAX_PASSOS], 1):
                    tipo = p.get("tipo") if isinstance(p, dict) else None
                    if tipo not in TIPOS_PASSO:
                        raise Erro(502, f"passo {i}: tipo inválido {tipo!r}", "server_error")
                    papel = p.get("papel") if p.get("papel") in PAPEIS_PADRAO else "executor"
                    self.e.db.execute("INSERT INTO passos VALUES (?,?,?,?,?,?,?,?,?,?)",
                                      ("ps-" + uuid.uuid4().hex[:12], pid, i, tipo, str(p.get("descricao") or tipo)[:300],
                                       papel, _j(p.get("args") if isinstance(p.get("args"), dict) else {}),
                                       "pendente", None, agora))
                self.e.db.execute("COMMIT")
            except Exception:
                self.e.db.execute("ROLLBACK")
                raise
        self.e.atualizar_trabalho(t["id"], plano_id=pid)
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
        threading.Thread(target=self._executar_seguro, args=(pid,), daemon=True).start()

    def _executar_seguro(self, pid):
        try:
            self.executar_plano(pid)
        except Exception as e:  # noqa: BLE001
            self.log(f"plano {pid}: {type(e).__name__}: {e}")
            self._finalizar(pid, "falhou", erro=str(getattr(e, "msg", e))[:300])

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
            if p["estado"] in ("concluido", "recusado", "pulado"):
                continue
            perm = PERMISSAO_DO_PASSO.get(p["tipo"])
            nivel = self.permissao(conv, perm) if perm else "auto"
            if nivel == "negar":
                self._passo(p["id"], estado="recusado", resultado={"motivo": f"permissão {perm} negada no projeto"})
                return self._finalizar(pid, "recusado", erro=f"passo {p['n']} ({p['tipo']}) sem permissão")
            precisa = p["estado"] != "aprovado" and (
                (nivel == "perguntar" and p["tipo"] != "escrever") or p["tipo"] == "externo")
            if precisa:
                self._passo(p["id"], estado="aguardando_aprovacao")
                self.pedir_aprovacao(conv, acao=p["tipo"], resumo=f"Passo {p['n']}: {p['descricao']}",
                                     detalhe={"plano_id": pid, "args": p["args"]}, turno_id=t["id"], passo_id=p["id"])
                self._estado_plano(pid, "aguardando_aprovacao")
                self.e.concluir_turno(t["id"], estado="aguardando_aprovacao", resposta=t.get("resposta"))
                return
            self._passo(p["id"], estado="executando")
            try:
                if p["tipo"] == "escrever":
                    self.reservar("worktree", conv["id"], dono)
                    try:
                        res = self._passo_escrever(conv, t, p)
                    finally:
                        self.liberar("worktree", conv["id"], dono)
                    if res.get("aguardando"):
                        self._estado_plano(pid, "aguardando_aprovacao")
                        self.e.concluir_turno(t["id"], estado="aguardando_aprovacao", resposta=t.get("resposta"))
                        return
                else:
                    res = getattr(self, f"_passo_{p['tipo']}")(conv, t, p)
            except Erro as e:
                self._passo(p["id"], estado="falhou", resultado={"erro": e.msg})
                return self._finalizar(pid, "falhou", erro=f"passo {p['n']} ({p['tipo']}): {e.msg}")
            self._passo(p["id"], estado="concluido", resultado=res)
        self._finalizar(pid, "concluido")

    def _finalizar(self, pid, estado, erro=None):
        plano = self.plano(pid)
        self._estado_plano(pid, estado)
        linhas = [f"Objetivo: {plano['objetivo']}"]
        for p in plano["passos"]:
            linhas.append(f"{p['n']}. [{p['estado']}] {p['tipo']}: {p['descricao']}")
        t = self.e.turno(plano["turno_id"])
        custo = t["trabalho"].get("custo_agente", {"conhecido": 0.0, "sem_custo": 0})
        self.e.concluir_turno(plano["turno_id"], estado="concluido" if estado in ("concluido", "recusado") else "falhou",
                              resposta="\n".join(linhas), erro=erro, custo=custo["conhecido"],
                              custo_conhecido=custo["sem_custo"] == 0)
        return estado

    # -------------------------------------------------------------- passos
    def _passo_ler(self, conv, t, p):
        raiz = self.raiz_de_trabalho(conv)
        globs = self.principal(conv)["globs"]
        lidos, recusados = [], []
        for rel in (p["args"].get("arquivos") or [])[:20]:
            rel = str(rel).lstrip("./") if isinstance(rel, str) else ""
            if not rel or rel.startswith("/") or ".." in rel.split("/") or not fontes.casa_globs(rel, globs):
                recusados.append(rel)
                continue
            texto = fontes.ler_texto(raiz, rel)
            if texto is None:
                recusados.append(rel)
                continue
            lidos.append({"arquivo": rel, "linhas": texto.count("\n") + 1, "texto": texto[:8000]})
        self.e.atualizar_trabalho(t["id"], arquivos_lidos=[x["arquivo"] for x in lidos])
        return {"lidos": [x["arquivo"] for x in lidos], "recusados": recusados,
                "_conteudo": {x["arquivo"]: x["texto"] for x in lidos}}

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
        return self.e.texto_do_contexto(pacote) + "\n\n## Passos anteriores\n" + self._acumulado(p["plano_id"])

    def _passo_analisar(self, conv, t, p):
        pergunta = p["args"].get("pergunta") or p["descricao"]
        resp = self.chamar_modelo(t, f"p{p['n']}", str(pergunta), self._pacote_compacto(conv, t, p), p["papel"])
        return {"resposta": resp[:8000]}

    def _passo_sandbox(self, conv, t, p):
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
                                                                                    "artefato": art["id"]}])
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
        wt = self.worktree(conv)  # modo Local → recusado aqui
        instr = p["args"].get("instrucao") or p["descricao"]
        alvo = ", ".join(map(str, p["args"].get("arquivos") or [])) or "(escolha os arquivos)"
        pedido = (f"{instr}\nArquivos: {alvo}\nResponda SOMENTE com JSON {{\"arquivos\": [{{\"caminho\": relativo ao "
                  f"diretório principal, \"conteudo\": texto completo do arquivo}}], \"mensagem\": texto curto}}.")
        bruto = self.chamar_modelo(t, f"p{p['n']}", pedido, self._pacote_compacto(conv, t, p), p["papel"],
                                   json_estrito=True)
        doc = _json_do_modelo(bruto)
        arquivos = (doc or {}).get("arquivos") if isinstance(doc, dict) else None
        if not isinstance(arquivos, list) or not arquivos:
            raise Erro(502, "o executor não devolveu arquivos JSON válidos", "server_error")
        escritos = []
        for a in arquivos[:20]:
            rel = self.validar_escrita(conv, a.get("caminho") if isinstance(a, dict) else None)
            conteudo = a.get("conteudo")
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
            escritos.append(rel)
        git(["add", "-N", "--", *escritos], wt)
        diff = git(["diff", "--no-color", "--", *escritos], wt).stdout
        art = self.e.gravar_artefato(conversa_id=conv["id"], turno_id=t["id"], request_id=t["request_id"], tipo="diff",
                                     nome=f"diff-turno-{t['n']}-passo-{p['n']}.patch", conteudo=diff,
                                     meta={"arquivos": escritos, "worktree": True})
        self.e.atualizar_trabalho(t["id"], arquivos_editados=escritos, diffs=[art["id"]])
        self.ex.publicar("artefato", {"conversa_id": conv["id"], "turno_id": t["id"], "artefato_id": art["id"]})
        mensagem = str((doc or {}).get("mensagem") or p["descricao"])[:200]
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

    def _passo_esteira(self, conv, t, p):
        import alfred_harness as ah
        h = self.ponte.harness_http()
        repo = self.principal(conv)["caminho"]
        try:
            st, corpo, _ = ah.esteira(h, "iniciar", {"repo": repo}, {})
        except ah.ErroPedido as e:
            raise Erro(e.codigo, e.msg, e.tipo)
        return {"status": st, "saida": (corpo.get("saida") or "")[:4000] if isinstance(corpo, dict) else ""}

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
            r = self.rodar_sandbox(conv, argv)
            art = self.e.gravar_artefato(conversa_id=cid, turno_id=None, request_id=None, tipo="terminal",
                                         nome=f"terminal-{int(time.time())}.txt",
                                         conteudo=f"$ {texto}\n{r['stdout']}\n{r['stderr']}\n[exit {r['exit_code']}]",
                                         meta={"exit_code": r["exit_code"], "rede": False})
            res = {**r, "artefato_id": art["id"], "object": "alfred.terminal"}
            with self.e.lock:
                self.e._comando_gravar(cmd, "terminal", cid, res)
            return res
        if sub == ["planos"] and metodo == "GET":
            return {"object": "list", "data": self.planos(cid)}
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
                with self.res_lock:
                    return {"object": "list", "data": list(self.reservas.values())}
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
