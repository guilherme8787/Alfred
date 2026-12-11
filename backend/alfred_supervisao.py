# alfred_supervisao.py — orquestração supervisora (G44).
#
# Uma supervisão é um turno da conversa: a supervisora delega o objetivo a uma IA trabalhadora com
# critérios de aceite, um juiz (de modelo diferente quando houver) avalia cada entrega contra os
# critérios em JSON estrito, e o veredito fica registrado por rodada (auditável). Reprovado: retrabalho
# com o feedback específico; duas reprovações seguidas do mesmo trabalhador trocam o trabalhador quando
# há alternativa. Limites rígidos: rodadas (máx. 10), chamadas e custo da supervisão, mais o orçamento
# da conversa no harness (compartilhado). Esgotou → escala para decisão do usuário; nunca entra em laço.
# O usuário pode pausar, intervir (feedback que entra na próxima rodada), retomar com mais rodadas ou
# cancelar.
import json
import os
import threading
import time
import uuid

from alfred_projetos import Erro, _j, _l

MAX_RODADAS = 10
# Supervisora ligada na conversa: tarefa delegável vai com estes critérios (pergunta simples responde direto).
CRITERIOS_PADRAO = ["A entrega atende diretamente ao pedido do usuário, por completo",
                    "Não inventa fatos, arquivos ou resultados que não estão no contexto"]
DESTINOS_SUP = ("auto", "local", "claude", "codex")
RUBRICAS = {
    "padrao": "Avalie precisão, completude e evidências.",
    "revisor_tecnico": "Avalie correção técnica, testes, segurança e riscos de regressão.",
    "auditor_financeiro": "Confira números, premissas, reconciliação e incertezas financeiras.",
    "critico_premissas": "Identifique premissas não demonstradas, alternativas e contraexemplos.",
}


def _json_modelo(texto):
    from alfred_agente import _json_do_modelo
    return _json_do_modelo(texto)


def motivo_humano(motivo):
    """Motivo da escalação em português claro (o técnico fica no detalhe)."""
    m = str(motivo or "")
    if m.startswith("rodadas esgotadas"):
        return "as rodadas acabaram sem o juiz aprovar a entrega"
    if "teto" in m or "custo desconhecido" in m:
        return "o limite de chamadas ou de gasto da supervisão foi atingido"
    if m.startswith("falha: "):
        import alfred_avisos
        return alfred_avisos.aviso(m[7:])["texto"].rstrip(".")
    return m


class Supervisora:
    def __init__(self, ponte, estudio, executor, log=None):
        self.ponte, self.e, self.ex = ponte, estudio, executor
        self.log = log or (lambda *_: None)
        self.ativas = set()
        self.lock = threading.Lock()

    # ------------------------------------------------------------- criação
    def opcoes(self, so_local=False):
        h = self.ponte.harness_http()
        return ["claude", "codex", "local"] if h.modo == "normal" and not so_local else ["local"]

    def resolver(self, trabalhador, juiz, so_local=False):
        """(trabalhador, juiz, aviso). 2.3.1: com "Só local" (ou modo privado/offline) os dois são locais — juiz
        externo vira local com aviso; trabalhador externo é recusado antes de qualquer chamada."""
        h = self.ponte.harness_http()
        so_local = so_local or h.modo != "normal"
        ops = self.opcoes(so_local)
        aviso = None
        if trabalhador in (None, "auto"):
            trabalhador = "local" if so_local else getattr(h.config.cli, "value", "claude")
        if trabalhador not in ops:
            raise Erro(403, f"supervisao_invalida: trabalhador {trabalhador} externo numa conversa Só local "
                            f"(ou modo {h.modo}); nada foi enviado", "supervisao_invalida")
        if so_local and juiz in ("claude", "codex"):
            aviso = (f"O juiz estava como {juiz.capitalize()}, mas esta conversa é Só local: o juiz passou a ser o "
                     "modelo local. Nada sai do seu computador.")
            juiz = "local"
        if juiz in (None, "auto"):
            juiz = next((o for o in ops if o != trabalhador), trabalhador)
        if juiz not in ops:
            raise Erro(403, f"supervisao_invalida: juiz {juiz} indisponível no modo {h.modo}; nada foi enviado",
                       "supervisao_invalida")
        return trabalhador, juiz, aviso

    def checar(self, conv, trab, juiz):
        """2.3.1: configuração inválida é detectada ANTES da primeira chamada (nunca depois de escalar)."""
        import shutil
        h = self.ponte.harness_http()
        if "local" in (trab, juiz):
            prob = h.problema_local(conv.get("modelos"))
            if prob is not None:
                raise Erro(503, prob["msg"], "local_" + prob["tipo"])
        for papel, quem in (("trabalhador", trab), ("juiz", juiz)):
            if quem in ("claude", "codex"):
                exe = getattr(h.cfg, quem, "") or quem
                if not (shutil.which(exe) or os.path.isfile(exe)):
                    raise Erro(503, f"supervisao_invalida: o {papel} ({quem}) não está instalado ({exe})",
                               "supervisao_invalida")

    def criar(self, cid, doc):
        if not isinstance(doc, dict):
            raise Erro(400, "corpo deve ser objeto JSON")
        objetivo = doc.get("objetivo")
        criterios = doc.get("criterios")
        if criterios is None and doc.get("criterios_padrao"):
            criterios = list(CRITERIOS_PADRAO)
        if not isinstance(objetivo, str) or not objetivo.strip() or len(objetivo) > 8000:
            raise Erro(400, "objetivo obrigatório (até 8000 caracteres)")
        if not isinstance(criterios, list) or not 1 <= len(criterios) <= 10 or \
                not all(isinstance(c, str) and c.strip() and len(c) <= 500 for c in criterios):
            raise Erro(400, "criterios: lista de 1 a 10 critérios de aceite (texto até 500)")
        max_r = doc.get("max_rodadas", 3)
        if not isinstance(max_r, int) or not 1 <= max_r <= MAX_RODADAS:
            raise Erro(400, f"max_rodadas deve ser inteiro de 1 a {MAX_RODADAS}")
        teto_ch = doc.get("teto_chamadas")
        if teto_ch is not None and (not isinstance(teto_ch, int) or teto_ch < 2):
            raise Erro(400, "teto_chamadas deve ser inteiro >= 2 (uma entrega e um julgamento)")
        teto_usd = doc.get("teto_usd")
        if teto_usd is not None and (not isinstance(teto_usd, (int, float)) or teto_usd <= 0):
            raise Erro(400, "teto_usd deve ser número > 0")
        conv = self.e.conversa(cid)
        so_local = conv["destino"] == "local" or doc.get("trabalhador") == "local"
        trab, juiz, aviso = self.resolver(doc.get("trabalhador"), doc.get("juiz"), so_local)
        if aviso and conv["supervisora"].get("juiz") in ("claude", "codex"):
            # corrigido na origem: a conversa passa a guardar o juiz local
            self.e.atualizar_conversa(cid, {"supervisora": {**conv["supervisora"], "juiz": "local"}}, origem="sistema")
        self.checar(conv, trab, juiz)
        perfil = doc.get("perfil") or conv["supervisora"].get("perfil") or "padrao"
        if not isinstance(perfil, str) or perfil not in RUBRICAS:
            raise Erro(400, "perfil de juiz desconhecido")
        modelo_trab = modelo_juiz = None
        mesmo_local = False
        if trab == juiz == "local":
            import alfred_harness as ah
            h = self.ponte.harness_http()
            ep = ah._ollama_do_config(h.config)
            tags = ah.tags_ollama(ep.base_url) if ep else []
            disponiveis = [nome for nome, _ in ah.modelos_ollama(ep.base_url, tags)] if ep else []
            digests = {m.get("name"): m.get("digest") for m in (tags or []) if isinstance(m, dict)}
            def identidade(nome):
                return digests.get(nome) or nome
            escolhido = conv.get("modelos", {}).get("local")
            modelo_trab = escolhido or (disponiveis[0] if disponiveis else None)
            solicitado = doc.get("modelo_juiz_local") or conv["supervisora"].get("modelo_juiz_local")
            if solicitado and solicitado not in disponiveis:
                raise Erro(400, "modelo local do juiz não está disponível")
            modelo_juiz = solicitado or next((m for m in disponiveis if identidade(m) != identidade(modelo_trab)), modelo_trab)
            mesmo_local = identidade(modelo_trab) == identidade(modelo_juiz)
        t, novo = self.e.criar_turno(cid, {"command_id": doc.get("command_id"), "texto": objetivo.strip(),
                                           "destino": trab, "tipo": "supervisao"})
        if not novo:
            return self.da_turno(t["id"]), False
        sid = "sv-" + uuid.uuid4().hex[:12]
        agora = time.time()
        with self.e.lock:
            self.e.db.execute(
                "INSERT INTO supervisoes (id, conversa_id, turno_id, estado, objetivo, criterios, trabalhador, juiz,"
                " max_rodadas, teto_chamadas, teto_usd, gasto, criado, atualizado) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (sid, cid, t["id"], "executando", objetivo.strip(), _j([c.strip() for c in criterios]), trab, juiz,
                 max_r, teto_ch, teto_usd, _j({"chamadas": 0, "usd_conhecido": 0.0, "sem_custo": 0,
                                               "juiz_mesmo_modelo": (mesmo_local if trab == juiz == "local" else trab == juiz),
                                               "autoavaliacao": (mesmo_local if trab == juiz == "local" else trab == juiz),
                                               "modelo_trabalhador": modelo_trab, "modelo_juiz": modelo_juiz,
                                               "perfil_juiz": perfil,
                                               "so_local": trab == "local" and juiz == "local" and so_local}),
                 agora, agora))
        self.e.atualizar_trabalho(t["id"], supervisao_id=sid, **({"aviso_supervisao": aviso} if aviso else {}))
        return self.supervisao(sid), True

    # ------------------------------------------------------------- leitura
    def supervisao(self, sid):
        with self.e.lock:
            l = self.e.db.execute("SELECT * FROM supervisoes WHERE id=?", (sid,)).fetchone()
            if l is None:
                raise Erro(404, f"supervisão {sid} não existe", "not_found")
            rs = [dict(r) for r in self.e.db.execute(
                "SELECT * FROM supervisao_rodadas WHERE supervisao_id=? ORDER BY n", (sid,))]
        d = dict(l)
        d["criterios"] = _l(d["criterios"], [])
        d["gasto"] = _l(d["gasto"], {})
        for r in rs:
            r["julgamento"] = _l(r["julgamento"], None)
        d["rodadas"] = rs
        return d

    def da_turno(self, tid):
        with self.e.lock:
            l = self.e.db.execute("SELECT id FROM supervisoes WHERE turno_id=?", (tid,)).fetchone()
        if l is None:
            raise Erro(404, "turno sem supervisão", "not_found")
        return self.supervisao(l[0])

    def da_conversa(self, cid):
        with self.e.lock:
            ids = [r[0] for r in self.e.db.execute("SELECT id FROM supervisoes WHERE conversa_id=? ORDER BY criado",
                                                   (cid,))]
        return [self.supervisao(i) for i in ids]

    def _mudar(self, sid, **campos):
        campos["atualizado"] = time.time()
        if "gasto" in campos:
            campos["gasto"] = _j(campos["gasto"])
        with self.e.lock:
            self.e.db.execute("UPDATE supervisoes SET " + ", ".join(f"{k}=?" for k in campos) + " WHERE id=?",
                              (*campos.values(), sid))

    def _publicar(self, s, **extra):
        self.ex.publicar("supervisao", {"conversa_id": s["conversa_id"], "supervisao_id": s["id"],
                                        "estado": s["estado"], **extra})

    # ------------------------------------------------------------ execução
    def rodar_turno(self, t):
        self.rodar(self.da_turno(t["id"])["id"])

    def rodar(self, sid):
        with self.lock:
            if sid in self.ativas:
                return
            self.ativas.add(sid)
        try:
            self._laco(sid)
        except Erro as e:
            s = self.supervisao(sid)
            if any(r.get("entrega") for r in s["rodadas"]):
                self._escalar(s, f"falha: {e.msg}")  # há entrega real: a pessoa decide se aceita
            else:
                self._falhar(s, e.msg)  # 2.3.1: sem entrega não há nada para aprovar
        finally:
            with self.lock:
                self.ativas.discard(sid)

    def _chamar(self, s, t, sufixo, destino, tarefa, contexto, json_estrito=False):
        import alfred_harness as ah
        h = self.ponte.harness_http()
        if self.supervisao(s["id"])["gasto"].get("so_local") and destino != "local":
            raise Erro(403, f"Só local: chamada externa ({destino}) recusada; nada foi enviado", "privacy_mode")
        doc = {"request_id": f"{t['request_id']}-{sufixo}", "subtask": tarefa, "clean_context": contexto,
               "conversation_id": s["conversa_id"], "destino": destino,
               "modelos": self.e.conversa(s["conversa_id"])["modelos"]}  # trabalhador e juiz: o modelo de cada provedor
        g = self.supervisao(s["id"])["gasto"]
        if destino == "local" and g.get("modelo_trabalhador"):
            modelo = g.get("modelo_juiz") if sufixo.endswith("-j") else g.get("modelo_trabalhador")
            if modelo:
                doc["modelos"] = {**doc["modelos"], "local": modelo}
        if json_estrito and h.preset("json-estrito") is not None:
            doc["preset"] = "json-estrito"
        try:
            res, _ = h.executar(doc, self.ex.ator(), ah.CancelToken())
        except ah.ErroPedido as e:
            raise Erro(e.codigo, e.msg, e.tipo)
        g = self.supervisao(s["id"])["gasto"]
        g["chamadas"] = g.get("chamadas", 0) + max(1, res.attempts)
        if res.cost_usd is None and res.attempts:
            g["sem_custo"] = g.get("sem_custo", 0) + 1
        elif res.cost_usd:
            g["usd_conhecido"] = round(g.get("usd_conhecido", 0.0) + res.cost_usd, 6)
        self._mudar(s["id"], gasto=g)
        if res.status is ah.HarnessStatus.AWAITING_USER_CHOICE:
            raise Erro(409, f"o provedor ({destino}) recusou; decida na conversa", "awaiting_user_choice")
        if not (res.valid or res.status.value in ("success", "produced_unchecked")):
            raise Erro(502, "; ".join(f"{e.code.value}: {e.message_sanitized}" for e in res.errors) or res.status.value,
                       "server_error")
        return res.output or ""

    def _cabe(self, s):
        g = s["gasto"]
        if s["teto_chamadas"] is not None and g.get("chamadas", 0) + 2 > s["teto_chamadas"]:
            return f"teto de chamadas da supervisão ({s['teto_chamadas']}) não comporta outra rodada"
        if s["teto_usd"] is not None:
            if g.get("sem_custo"):
                return "custo desconhecido em chamadas anteriores: não dá para provar que outra rodada cabe no teto"
            if g.get("usd_conhecido", 0.0) >= s["teto_usd"]:
                return f"teto de custo da supervisão (US$ {s['teto_usd']}) atingido"
        return None

    def _laco(self, sid):
        s = self.supervisao(sid)
        t = self.e.turno(s["turno_id"])
        if s["estado"] not in ("executando",):
            return
        snap = self.ex.contexto_do_turno(t, t["trabalho"].get("anexos") or ())
        criterios = "\n".join(f"{i}. {c}" for i, c in enumerate(s["criterios"], 1))
        feedback = ""
        if s["rodadas"]:
            ult = s["rodadas"][-1]
            feedback = ult.get("feedback") or ""
        while True:
            s = self.supervisao(sid)
            if s["estado"] == "pausada":
                self.e.concluir_turno(t["id"], estado="aguardando_aprovacao", resposta="Supervisão pausada pelo usuário.")
                return
            if s["estado"] != "executando":
                return
            n = s["rodada"] + 1
            if n > s["max_rodadas"]:
                return self._escalar(s, f"rodadas esgotadas ({s['max_rodadas']}) sem entrega aprovada")
            motivo = self._cabe(s)
            if motivo:
                return self._escalar(s, motivo)
            g = s["gasto"]
            intervencao = g.pop("intervencao", None)
            if intervencao:
                self._mudar(sid, gasto=g)
            trab = s["trabalhador"]
            tarefa = (f"Objetivo:\n{s['objetivo']}\n\nCritérios de aceite (a entrega será julgada contra eles):\n{criterios}"
                      + (f"\n\nFeedback do julgamento anterior (corrija isto):\n{feedback}" if feedback else "")
                      + (f"\n\nOrientação do usuário:\n{intervencao}" if intervencao else ""))
            entrega = self._chamar(s, t, f"r{n}-t", trab, tarefa, snap["texto"])
            art = self.e.gravar_artefato(conversa_id=s["conversa_id"], turno_id=t["id"], request_id=f"{t['request_id']}-r{n}-t",
                                         tipo="resultado", nome=f"supervisao-rodada-{n}.md", conteudo=entrega,
                                         meta={"trabalhador": trab, "rodada": n})
            rid = "sr-" + uuid.uuid4().hex[:12]
            with self.e.lock:
                self.e.db.execute("INSERT INTO supervisao_rodadas (id, supervisao_id, n, trabalhador, request_id, entrega,"
                                  " juiz, criado) VALUES (?,?,?,?,?,?,?,?)",
                                  (rid, sid, n, trab, f"{t['request_id']}-r{n}-t", entrega[:64000], s["juiz"], time.time()))
            self._mudar(sid, rodada=n)
            if s["teto_chamadas"] is not None and \
                    self.supervisao(sid)["gasto"].get("chamadas", 0) + 1 > s["teto_chamadas"]:
                return self._escalar(self.supervisao(sid), "teto de chamadas atingido antes do julgamento")
            julgar = (f"Você é o juiz. Avalie a ENTREGA contra cada critério de aceite. Responda SOMENTE com JSON "
                      f"{{\"aprovado\": true|false, \"criterios\": [{{\"criterio\": texto, \"ok\": true|false, "
                      f"\"motivo\": texto}}], \"feedback\": texto específico do que corrigir}}.\n\n"
                      f"Rubrica do juiz: {RUBRICAS.get(s['gasto'].get('perfil_juiz'), RUBRICAS['padrao'])}\n\n"
                      f"Critérios:\n{criterios}\n\nENTREGA (rodada {n}, trabalhador {trab}):\n{entrega}")
            bruto = self._chamar(s, t, f"r{n}-j", s["juiz"], julgar, "", json_estrito=True)
            doc = _json_modelo(bruto)
            if not isinstance(doc, dict) or not isinstance(doc.get("aprovado"), bool):
                doc = {"aprovado": False, "criterios": [], "feedback": "o juiz devolveu um julgamento inválido",
                       "invalido": True}
            itens = [c for c in (doc.get("criterios") if isinstance(doc.get("criterios"), list) else [])
                     if isinstance(c, dict)]
            # Aprovação exige um resultado ok para CADA critério cadastrado (julgamento incompleto reprova).
            def _n(x):
                return " ".join(str(x or "").lower().split())
            por_crit = {}
            for c in itens:
                por_crit.setdefault(_n(c.get("criterio")), []).append(c)
            faltando = [c for c in s["criterios"] if len(por_crit.get(_n(c), [])) != 1]
            aprovado = doc["aprovado"] and not faltando and all(bool(por_crit[_n(c)][0].get("ok"))
                                                                 for c in s["criterios"])
            falhos = [c for c in itens if not c.get("ok")]
            if faltando:
                doc["incompleto"] = faltando
                falhos += [{"criterio": c, "ok": False, "motivo": "o juiz não avaliou (ou avaliou mais de uma vez)"}
                           for c in faltando]
            feedback = str(doc.get("feedback") or "")[:2000]
            if falhos:
                feedback += "\nCritérios não atendidos: " + "; ".join(f"{c.get('criterio')}: {c.get('motivo')}"
                                                                     for c in falhos)[:2000]
            with self.e.lock:
                self.e.db.execute("UPDATE supervisao_rodadas SET julgamento=?, veredito=?, feedback=? WHERE id=?",
                                  (_j({**doc, "artefato": art["id"]}), "aprovado" if aprovado else "retrabalho",
                                   feedback, rid))
            self._publicar(self.supervisao(sid), rodada=n, veredito="aprovado" if aprovado else "retrabalho")
            self.e.atualizar_trabalho(t["id"], fases=[{"etapa": f"rodada {n}", "trabalhador": trab, "juiz": s["juiz"],
                                                      "status": "aprovado" if aprovado else "retrabalho"}])
            if aprovado:
                self._mudar(sid, estado="concluida", motivo=f"aprovada na rodada {n}")
                g = self.supervisao(sid)["gasto"]
                self.e.concluir_turno(t["id"], estado="concluido", resposta=entrega,
                                      custo=g.get("usd_conhecido", 0.0), custo_conhecido=not g.get("sem_custo"))
                self._publicar(self.supervisao(sid))
                return
            # troca de trabalhador: duas reprovações seguidas do mesmo e há alternativa
            s = self.supervisao(sid)
            ult2 = s["rodadas"][-2:]
            if len(ult2) == 2 and all(r["veredito"] == "retrabalho" and r["trabalhador"] == trab for r in ult2):
                alt = next((o for o in self.opcoes(s["gasto"].get("so_local", False)) if o not in (trab, s["juiz"])),
                           None)
                if alt:
                    self._mudar(sid, trabalhador=alt)

    def _falhar(self, s, motivo):
        """Falha antes de qualquer entrega: o turno falha com a explicação (em português na conversa), sem card
        de aprovação — não existe entrega para aprovar."""
        self._mudar(s["id"], estado="falhou", motivo=motivo)
        self.e.concluir_turno(s["turno_id"], estado="falhou", erro=motivo)
        self._publicar(self.supervisao(s["id"]))

    def _escalar(self, s, motivo):
        """Esgotou rodadas ou orçamento: decisão do usuário (aceitar a última entrega, mais rodadas ou encerrar)."""
        self._mudar(s["id"], estado="escalada", motivo=motivo)
        s = self.supervisao(s["id"])
        conv = self.e.conversa(s["conversa_id"])
        ag = self.ex.agente
        ult = s["rodadas"][-1] if s["rodadas"] else None
        humano = motivo_humano(motivo)
        if ag is not None:
            ag.pedir_aprovacao(conv, acao="supervisao", resumo=f"A supervisão parou: {humano}",
                               detalhe={"supervisao_id": s["id"], "motivo": humano, "motivo_tecnico": motivo,
                                        "rodadas": s["rodada"],
                                        "ultima_entrega": (ult or {}).get("entrega", "")[:2000],
                                        "opcoes": ["aprovar_uma_vez = aceitar a última entrega", "recusar = encerrar",
                                                   "retomar com mais rodadas"]},
                               turno_id=s["turno_id"])
        self.e.concluir_turno(s["turno_id"], estado="aguardando_aprovacao",
                              resposta=f"A supervisão parou e precisa de você: {humano}. A última entrega está "
                                       "no bloco da supervisão; aceite, peça mais rodadas ou encerre.")
        self._publicar(s)

    def apos_aprovacao(self, ap, estado):
        sid = ap["detalhe"].get("supervisao_id")
        s = self.supervisao(sid)
        if s["estado"] != "escalada":
            return {"supervisao": s["estado"]}
        ult = s["rodadas"][-1] if s["rodadas"] else None
        if estado == "aprovada" and ult and ult.get("entrega"):
            self._mudar(sid, estado="aceita_pelo_usuario", motivo="última entrega aceita pelo usuário sem aprovação do juiz")
            self.e.concluir_turno(s["turno_id"], estado="concluido", resposta=ult["entrega"])
        else:
            self._mudar(sid, estado="encerrada", motivo="encerrada pelo usuário após escalação")
            self.e.concluir_turno(s["turno_id"], estado="cancelado", erro="supervisão encerrada pelo usuário")
        self._publicar(self.supervisao(sid))
        return {"supervisao": self.supervisao(sid)["estado"]}

    # ----------------------------------------------------- intervenção
    def comando(self, sid, acao, doc):
        cmd = doc.get("command_id")
        with self.e.lock:
            feito = self.e._comando_feito(cmd, f"supervisao:{acao}", sid)
        if feito:
            return feito
        s = self.supervisao(sid)
        if acao == "pausar":
            if s["estado"] != "executando":
                raise Erro(409, f"supervisão {s['estado']}: só pausa em execução", "conflict")
            self._mudar(sid, estado="pausada")
        elif acao == "intervir":
            fb = doc.get("feedback")
            if not isinstance(fb, str) or not fb.strip():
                raise Erro(400, "feedback obrigatório")
            g = s["gasto"]
            g["intervencao"] = fb.strip()[:2000]
            self._mudar(sid, gasto=g)
        elif acao == "retomar":
            extra = doc.get("rodadas_extra", 0)
            if not isinstance(extra, int) or extra < 0:
                raise Erro(400, "rodadas_extra deve ser inteiro >= 0")
            if s["estado"] not in ("pausada", "escalada"):
                raise Erro(409, f"supervisão {s['estado']}: nada a retomar", "conflict")
            novo_max = min(MAX_RODADAS, s["max_rodadas"] + extra)
            if s["estado"] == "escalada" and novo_max <= s["rodada"] and self._cabe(s) is None:
                raise Erro(400, "para retomar uma supervisão escalada por rodadas, peça rodadas_extra")
            for k in ("teto_chamadas", "teto_usd"):
                if k in doc and doc[k] is not None:
                    self._mudar(sid, **{k: doc[k]})
            self._mudar(sid, estado="executando", max_rodadas=novo_max)
            if s["estado"] == "escalada":
                with self.e.lock:
                    self.e.db.execute("UPDATE aprovacoes SET estado='substituida', decidido=? WHERE turno_id=? AND"
                                      " acao='supervisao' AND estado='pendente'", (time.time(), s["turno_id"]))
            with self.e.lock:
                self.e.db.execute("UPDATE turnos SET estado='executando' WHERE id=?", (s["turno_id"],))
            self.ponte.fundo.iniciar(self.rodar, sid)
        elif acao == "cancelar":
            if s["estado"] in ("concluida", "encerrada", "aceita_pelo_usuario"):
                raise Erro(409, "supervisão já terminou", "conflict")
            self._mudar(sid, estado="encerrada", motivo="cancelada pelo usuário")
            self.e.concluir_turno(s["turno_id"], estado="cancelado", erro="supervisão cancelada pelo usuário")
        else:
            raise Erro(404, f"ação desconhecida: {acao}", "not_found")
        res = self.supervisao(sid)
        with self.e.lock:
            self.e._comando_gravar(cmd, f"supervisao:{acao}", sid, res)
        self._publicar(res)
        return res


def rotas(handler, e, sup, metodo, p, corpo):
    """/v1/supervisao/<id>[/acao]."""
    import re
    if p[0] != "supervisao" or len(p) < 2 or not re.match(r"^sv-[0-9a-f]{12}$", p[1]):
        return None
    if len(p) == 2 and metodo == "GET":
        return sup.supervisao(p[1])
    if len(p) == 3 and metodo == "POST":
        return sup.comando(p[1], p[2], corpo(handler))
    return None


__all__ = ["Supervisora", "rotas", "MAX_RODADAS"]
_ = json
