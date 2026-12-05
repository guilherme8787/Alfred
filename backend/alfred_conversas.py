# alfred_conversas.py — rotas HTTP de projetos/conversas/turnos/memória/busca e o executor de turnos.
#
# G30: um turno dispara o harness com conversation_id, preset/destino e o snapshot do contexto;
# o resultado volta como bloco da conversa. O turno é idempotente por command_id e o request_id
# do harness é derivado do turno: fechar e reabrir no meio não duplica (o turno "executando" é
# retomado com o MESMO request_id e o MESMO snapshot; se o harness já tinha terminado, o replay
# idempotente devolve o resultado sem chamar o modelo de novo).
import os
import re
import threading
import time
import urllib.parse

import alfred_projetos as ap
from alfred_projetos import Erro

RE_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
RE_MEM = re.compile(r"^[0-9]{1,12}$")


def _q(consulta, k, padrao=None):
    v = consulta.get(k)
    return v[0] if v else padrao


class Executor:
    """Despacha turnos em threads; publica eventos (G35) e grava evidências."""

    def __init__(self, ponte, estudio, log):
        self.ponte, self.e, self.log = ponte, estudio, log
        self.ativos = {}
        self.lock = threading.Lock()
        self.agente = None  # alfred_agente.Agente (C2), ligado pelo montador

    def publicar(self, tipo, dados):
        if self.ponte.barramento is not None:
            self.ponte.barramento.publicar(tipo, dados)

    def ator(self):
        import alfred_harness as ah
        return ah.ator_de(self.ponte.cfg, "127.0.0.1")

    def despachar(self, turno, anexos=()):
        with self.lock:
            if turno["id"] in self.ativos:
                return
            th = threading.Thread(target=self._rodar, args=(turno, tuple(anexos)), daemon=True)
            self.ativos[turno["id"]] = th
        self.publicar("turno", {"conversa_id": turno["conversa_id"], "turno_id": turno["id"], "estado": "executando"})
        th.start()

    def retomar_pendentes(self):
        """Na subida: turnos que estavam executando quando o app fechou continuam do mesmo ponto."""
        n = 0
        for t in self.e.turnos_pendentes():
            self.despachar(t, t["trabalho"].get("anexos") or ())
            n += 1
        return n

    def _rodar(self, turno, anexos):
        tid, cid = turno["id"], turno["conversa_id"]
        inicio = time.time()
        try:
            if turno["tipo"] == "comando":
                self._comando(turno)
            elif turno["tipo"] == "agente" and self.agente is not None:
                self.agente.rodar_turno(turno, anexos)
            elif turno["tipo"] == "supervisao" and getattr(self.ponte, "supervisora", None) is not None:
                self.ponte.supervisora.rodar_turno(turno)
            else:
                self._consulta(turno, anexos)
        except Erro as e:
            self.e.concluir_turno(tid, estado="falhou", erro=e.msg, dur_ms=int((time.time() - inicio) * 1000))
        except Exception as e:  # noqa: BLE001 — a thread não pode morrer calada
            self.log(f"turno {tid}: falha interna {type(e).__name__}: {e}")
            self.e.concluir_turno(tid, estado="falhou", erro=f"falha interna: {type(e).__name__}",
                                  dur_ms=int((time.time() - inicio) * 1000))
        finally:
            with self.lock:
                self.ativos.pop(tid, None)
            try:
                final = self.e.turno(tid)
                self.publicar("turno", {"conversa_id": cid, "turno_id": tid, "estado": final["estado"]})
            except Erro:
                pass

    # ------------------------------------------------------------ comandos
    def _comando(self, t):
        txt = t["pedido"].strip()
        nome, _, resto = txt.partition(" ")
        resto = resto.strip()
        c = self.e.conversa(t["conversa_id"])
        escopo = c["escopo"]
        conv = None if c["projeto_id"] else c["id"]
        fonte = {"turno_id": t["id"], "turno": t["n"], "papel": "usuario", "conversa_id": c["id"], "comando": nome}
        if nome in ("/lembrar", "/fato", "/decisao", "/decisão"):
            tipo = "fato" if nome in ("/lembrar", "/fato") else "decisao"
            m = self.e.lembrar(escopo=escopo, tipo=tipo, texto=resto, fonte=fonte, conversa_id=conv)
            resp = f"Anotado como {'decisão' if tipo == 'decisao' else 'fato'} #{m['id']}: {m['texto']}"
        elif nome == "/esquecer":
            if not RE_MEM.match(resto):
                raise Erro(400, "uso: /esquecer <id da memória>")
            self.e.apagar_memoria(int(resto))
            resp = f"Memória #{resto} apagada; não entra mais no contexto."
        elif nome == "/handoff":
            resp = self.e.handoff(c["id"])["markdown"]
        elif nome == "/memoria":
            ms = self.e.memorias(escopo=escopo, conversa_id=c["id"])
            resp = "\n".join(f"#{m['id']} [{m['tipo']}] {m['texto']}" for m in ms) or "Nenhuma memória ainda."
        else:
            raise Erro(400, f"comando desconhecido: {nome} (use /lembrar, /decisao, /esquecer, /memoria, /handoff)")
        self.e.concluir_turno(t["id"], estado="concluido", resposta=resp, custo=0.0, custo_conhecido=True, dur_ms=0)

    # ------------------------------------------------------------ consulta
    def contexto_do_turno(self, t, anexos):
        extras = ()
        cat = getattr(self.ponte, "catalogo", None)
        if cat is not None:
            import alfred_skills
            conv = self.e.conversa(t["conversa_id"])
            extras = cat.itens_de_contexto(conv, t, alfred_skills.destino_efetivo(self.ponte, t))
            if extras:
                self.e.atualizar_trabalho(t["id"], skills=[{"id": i["ref"], "titulo": i["titulo"],
                                                            "sha256": i["fonte"]["sha256"][:12]} for i in extras])
        pacote = self.e.montar_contexto(t["conversa_id"], t["pedido"], turno_id=t["id"], anexos=anexos,
                                        recuperar=self.recuperador(), extras=extras)
        snap = self.e.fixar_snapshot(pacote, t["request_id"], t["id"])
        self.e.atualizar_trabalho(t["id"], contexto={
            "snapshot_id": snap["id"], "digest": snap["digest"], "itens": len(snap["pacote"]["itens"]),
            "omitidos": len(snap["pacote"]["omitidos"]), "tokens": snap["pacote"]["usados_tokens"],
            "orcamento": snap["pacote"]["orcamento_tokens"], "busca": snap["pacote"].get("busca")},
            arquivos_lidos=sorted({i["fonte"].get("arquivo") for i in snap["pacote"]["itens"]
                                   if i["fonte"].get("arquivo")}))
        return snap

    def recuperador(self):
        rag = getattr(self.ponte, "rag", None)
        return rag.recuperar if rag is not None else None

    def _consulta(self, t, anexos):
        snap = self.contexto_do_turno(t, anexos)
        doc = {"request_id": t["request_id"], "subtask": t["pedido"], "clean_context": snap["texto"],
               "conversation_id": t["conversa_id"], "destino": t["destino"]}
        if t.get("preset"):
            doc["preset"] = t["preset"]
        self.executar_harness(t, doc)

    def executar_harness(self, t, doc, ator=None):
        import alfred_harness as ah
        h = self.ponte.harness_http()
        ator = ator or self.ator()
        try:
            res, extras = h.executar(doc, ator, ah.CancelToken())
        except ah.ErroPedido as e:
            self.e.concluir_turno(t["id"], estado="falhou", erro=e.msg)
            return None
        self.registrar_resultado(t, res, extras, doc)
        return res

    def registrar_resultado(self, t, res, extras=None, doc=None):
        """Mapeia um HarnessResult para o turno, grava evidências, artefato e a linha do histórico."""
        import alfred_harness as ah
        st = res.status.value
        t = self.e.turno(t["id"])  # evidências gravadas até aqui (contexto, arquivos lidos)
        trabalho = {
            "fonte": res.source.value, "modelo": res.model, "tentativas": res.attempts,
            "tentativas_frontier": res.frontier_attempts, "tentativas_locais": res.local_attempts,
            "validacao": res.validation_level.value, "valido": res.valid,
            "reparo": res.local_attempts > 0 and res.frontier_attempts > 0,
            "erros": [f"{e.code.value}: {e.message_sanitized}" for e in res.errors][-5:],
            "fases": [{"n": i, "fonte": a.source.value, "modelo": a.model, "resultado": a.outcome,
                       "erro": a.error_code, "ms": a.duration_ms}
                      for i, a in enumerate(res.attempt_log or (), 1)][-20:],
            "sandbox": (extras or {}).get("prova"), "preset": (extras or {}).get("preset"),
            "destino": (doc or {}).get("destino", "auto"), "duracao_ms": res.duration_ms,
        }
        custo_conhecido = not (res.cost_usd is None and res.attempts > 0)
        if res.status is ah.HarnessStatus.AWAITING_USER_CHOICE:
            ucr = res.user_choice_request
            trabalho["decisao"] = {
                "choice_id": ucr.choice_id, "recusa": res.refusal_presentation,
                "alvos": [{"target_id": a.target_id, "rotulo": a.label, "provedor": a.provider, "modelo": a.model,
                           "envio_externo": a.external_send, "custo_usd": a.cost_usd}
                          for a in ucr.available_targets]}
            self.e.concluir_turno(t["id"], estado="aguardando_decisao", choice_id=ucr.choice_id,
                                  resposta=None, resultado=None, custo=res.cost_usd, custo_conhecido=custo_conhecido,
                                  dur_ms=res.duration_ms, trabalho={**t.get("trabalho", {}), **trabalho})
            self.publicar("decisao_nova", {"choice_id": ucr.choice_id, "request_id": res.request_id,
                                           "conversa_id": t["conversa_id"], "turno_id": t["id"]})
        elif res.valid or st in ("success", "produced_unchecked"):
            art = self.e.gravar_artefato(conversa_id=t["conversa_id"], turno_id=t["id"], request_id=res.request_id,
                                         tipo="resultado", nome=f"turno-{t['n']}.md", conteudo=res.output or "",
                                         meta={"validacao": res.validation_level.value, "modelo": res.model})
            trabalho["artefatos"] = [art["id"]]
            self.e.concluir_turno(t["id"], estado="concluido", resposta=res.output or "", custo=res.cost_usd,
                                  custo_conhecido=custo_conhecido, dur_ms=res.duration_ms,
                                  resultado={"request_id": res.request_id, "status": st},
                                  trabalho={**t.get("trabalho", {}), **trabalho})
            self.publicar("artefato", {"conversa_id": t["conversa_id"], "turno_id": t["id"], "artefato_id": art["id"]})
        else:
            erro = "; ".join(trabalho["erros"]) or st
            self.e.concluir_turno(t["id"], estado="falhou", erro=erro, custo=res.cost_usd,
                                  custo_conhecido=custo_conhecido, dur_ms=res.duration_ms,
                                  resultado={"request_id": res.request_id, "status": st},
                                  trabalho={**t.get("trabalho", {}), **trabalho})
        # histórico completo (D: visível localmente), uma linha por request_id
        m = self.ponte.memoria
        if m is not None:
            try:
                r = self.ponte.resultado_de_harness(res, res.request_id)
                m.gravar({"rota": "/v1/conversas/turnos", "cliente": "app", "conversa_id": "", "sistema": "",
                          "entrada": t["pedido"], "novas": [], "midia": None, "criada": time.time()}, r)
                with m.lock:
                    m.db.execute("UPDATE chamadas SET conversa_id=? WHERE id=?", (t["conversa_id"], r.chamada_id))
            except Exception as e:  # noqa: BLE001
                self.log(f"histórico do turno {t['id']}: {e}")

    # ------------------------------------------------------ decisão inline
    def decidir(self, cid, tid, doc):
        """TC5: a decisão de recusa na conversa. consult_other cria a consulta filha no mesmo saldo da conversa."""
        import alfred_harness as ah
        t = self.e.turno(tid)
        if t["conversa_id"] != cid:
            raise Erro(404, "turno não pertence à conversa", "not_found")
        if t["estado"] != "aguardando_decisao" or not t.get("choice_id"):
            raise Erro(409, "este turno não está aguardando decisão", "conflict")
        h = self.ponte.harness_http()
        acao = doc.get("action") or doc.get("acao")
        alvo = doc.get("selected_target") or doc.get("alvo")
        if acao == "consult_other":
            info = next((a for a in t["trabalho"].get("decisao", {}).get("alvos", []) if a["target_id"] == alvo), None)
            if info is None:
                raise Erro(400, "destino não está entre os oferecidos nesta decisão")
            if info["envio_externo"] and doc.get("confirmar_envio_externo") is not True:
                raise Erro(400, "destino com envio externo: confirme explicitamente (confirmar_envio_externo=true)")
        try:
            res = h.retomar(t["choice_id"], {"action": acao, "selected_target": alvo}, self.ator())
        except ah.ErroPedido as e:
            raise Erro(e.codigo, e.msg, e.tipo)
        except ah.HarnessError as e:
            codigo, corpo, _ = ah.harness_erro(e)
            raise Erro(codigo, corpo["error"]["message"], corpo["error"].get("type", "invalid_request_error"))
        if acao in ("stop", "rephrase"):
            self.e.concluir_turno(tid, estado="cancelado", erro="encerrado pelo usuário" if acao == "stop"
                                  else "reformular: envie um novo turno", trabalho={**t["trabalho"],
                                                                                   "decisao_tomada": acao})
        else:
            self.e.atualizar_trabalho(tid, decisao_tomada={"acao": acao, "alvo": alvo, "filho": res.request_id})
            self.registrar_resultado(self.e.turno(tid), res, None, {"destino": alvo})
        self.e.lembrar(escopo=self.e.conversa(cid)["escopo"], tipo="decisao",
                       texto=f"após recusa no turno {t['n']}, o usuário escolheu {acao}"
                             + (f" ({alvo})" if alvo else ""),
                       fonte={"turno_id": tid, "turno": t["n"], "papel": "usuario", "choice_id": t["choice_id"]},
                       conversa_id=None if self.e.conversa(cid)["projeto_id"] else cid)
        return self.e.turno(tid)


# ------------------------------------------------------------------ rotas
PREFIXOS = ("/v1/projetos", "/v1/conversas", "/v1/memoria", "/v1/busca", "/v1/contexto/", "/v1/artefatos/",
            "/v1/aprovacoes", "/v1/agente", "/v1/turnos", "/v1/catalogo", "/v1/supervisao")


def montar(ponte, log):
    """Estúdio + executor ligados à ponte (uma vez). None sem histórico."""
    if ponte.memoria is None:
        return None
    with ponte.lock:
        if getattr(ponte, "estudio", None) is None:
            cfg = ponte.cfg
            proibidos = [os.path.dirname(os.path.abspath(cfg.db)) if getattr(cfg, "db", "") else "",
                         getattr(cfg, "config_dir", "") or "", getattr(cfg, "harness_estado", "") or ""]
            ponte.estudio = ap.Estudio(ponte.memoria, proibidos)
            ponte.executor = Executor(ponte, ponte.estudio, log)
            if ponte.estudio.backup_migracao:
                log(f"migração do banco para projetos: backup em {ponte.estudio.backup_migracao['caminho']}")
            try:
                import alfred_agente
                ponte.executor.agente = alfred_agente.Agente(ponte, ponte.estudio, ponte.executor, log)
            except ImportError:
                pass
            import alfred_skills
            ponte.catalogo = alfred_skills.Catalogo(ponte.estudio, log)
            import alfred_rag
            ponte.rag = alfred_rag.Rag(ponte, ponte.estudio, log)
            import alfred_supervisao
            ponte.supervisora = alfred_supervisao.Supervisora(ponte, ponte.estudio, ponte.executor, log)
    return ponte.estudio


def tratar(handler, metodo, rota, consulta):
    """True se a rota é daqui (respondida ou recusada)."""
    if not rota.startswith(PREFIXOS):
        return False
    # Rotas antigas do histórico (lista simples) continuam no alfred.py.
    if rota == "/v1/conversas" and metodo == "GET" and not ({"projeto", "avulsas"} & set(consulta)):
        return False
    if not handler.harness_liberado():
        return True
    e = montar(handler.ponte, handler.ponte.log)
    if e is None:
        handler.erro(409, "histórico desligado: projetos e conversas precisam do banco local", tipo="setup_required")
        return True
    ex = handler.ponte.executor
    try:
        r = _rotear(handler, e, ex, metodo, rota, consulta)
    except Erro as err:
        handler.erro(err.codigo, err.msg, tipo=err.tipo)
        return True
    if isinstance(r, _Silencio):
        return True
    if r is None:
        handler.erro(404, f"rota {metodo} {rota} não existe", tipo="not_found")
    else:
        handler.responder(*r) if isinstance(r, tuple) else handler.responder(200, r)
    return True


def _corpo(handler):
    doc = handler.corpo()
    if doc is None:
        raise _JaRespondido()
    return doc


class _JaRespondido(Exception):
    pass


def _rotear(h, e, ex, metodo, rota, consulta):
    try:
        return _rotear_(h, e, ex, metodo, rota, consulta)
    except _JaRespondido:
        return _Silencio()


class _Silencio(dict):
    """Resposta já enviada por handler.corpo() (erro de corpo)."""


def _id(parte, nome="id"):
    if not RE_ID.match(parte or ""):
        raise Erro(400, f"{nome} inválido")
    return parte


def _rotear_(h, e, ex, metodo, rota, consulta):  # noqa: C901 — tabela de rotas
    p = rota.strip("/").split("/")[1:]  # ['projetos', ...]
    raiz = p[0]
    # ---------------- projetos
    if raiz == "projetos":
        if len(p) == 1:
            if metodo == "GET":
                return {"object": "list", "data": e.projetos(bool(_q(consulta, "arquivados")))}
            if metodo == "POST":
                doc = _corpo(h)
                return 201, e.criar_projeto(doc, doc.get("command_id"))
        if len(p) == 2 and p[1] == "importar" and metodo == "POST":
            import alfred_agente
            doc = _corpo(h)
            return 201, alfred_agente.importar_projeto(e, h.ponte, doc)
        if len(p) >= 2:
            pid = _id(p[1], "projeto")
            if len(p) == 2:
                if metodo == "GET":
                    return e.projeto(pid)
                if metodo == "PUT":
                    return e.atualizar_projeto(pid, _corpo(h))
                if metodo == "DELETE":
                    if ex.agente is not None:
                        with e.lock:  # inclusive arquivadas
                            ids = [r[0] for r in e.db.execute("SELECT id FROM conversas WHERE projeto_id=?", (pid,))]
                        for c in ids:
                            try:
                                ex.agente.remover_worktree(e.conversa(c))
                            except Erro:
                                pass
                    e.apagar_projeto(pid)
                    return {"id": pid, "object": "alfred.projeto", "apagado": True}
            if len(p) == 3 and p[2] == "conversas" and metodo == "GET":
                e.projeto(pid)
                return {"object": "list", "data": e.conversas(projeto_id=pid)}
            if len(p) == 3 and p[2] == "indexar" and metodo == "POST":
                return 202, indexar_escopo(h.ponte, e, pid)
            if len(p) == 3 and p[2] == "indice" and metodo == "GET":
                proj = e.projeto(pid)
                return {"object": "alfred.indice", "projeto_id": pid, "consentido": proj["indexacao"],
                        "embeddings": proj["embeddings"], "raizes": e.estado_indice(pid),
                        "rag": _estado_rag(h.ponte, proj)}
        return None
    # ---------------- conversas
    if raiz == "conversas":
        if len(p) == 1:
            if metodo == "GET":
                proj = _q(consulta, "projeto")
                return {"object": "list", "data": e.conversas(projeto_id=None if proj == "*" else proj,
                                                                avulsas=bool(_q(consulta, "avulsas")),
                                                                limite=int(_q(consulta, "limite") or 200))}
            if metodo == "POST":
                doc = _corpo(h)
                return 201, e.criar_conversa(doc, doc.get("command_id"))
            return None
        cid = _id(p[1], "conversa")
        if len(p) == 2:
            if metodo == "GET":
                return e.conversa(cid)
            if metodo == "PUT":
                return e.atualizar_conversa(cid, _corpo(h))
            if metodo == "DELETE":
                wt = {}
                if ex.agente is not None:
                    try:
                        wt = ex.agente.remover_worktree(e.conversa(cid))
                    except Erro:
                        wt = {}
                if not e.apagar_conversa(cid):
                    raise Erro(404, f"conversa {cid} não existe", "not_found")
                return {"id": cid, "object": "alfred.conversa", "apagada": True, "worktree": wt}
            return None
        sub = p[2]
        if sub == "diretorios":
            if metodo == "GET":
                return {"object": "list", "data": e.conversa(cid)["diretorios"]}
            if metodo == "PUT":
                doc = _corpo(h)
                return {"object": "list", "data": e.definir_diretorios(cid, doc.get("diretorios"))}
        if sub == "indexar" and metodo == "POST":
            return 202, indexar_conversa(h.ponte, e, cid)
        if sub == "contexto" and metodo == "POST":
            doc = _corpo(h)
            pacote = e.montar_contexto(cid, str(doc.get("texto") or ""), anexos=_anexos(doc),
                                       recuperar=ex.recuperador())
            pacote["texto"] = e.texto_do_contexto(pacote)
            pacote["previa"] = True
            return pacote
        if sub == "skills" and len(p) == 3:
            cat = h.ponte.catalogo
            if metodo == "GET":
                conv = e.conversa(cid)
                return {"object": "list", "data": cat.listar(conv["escopo"], cid), "uso": cat.uso(cid)}
            if metodo == "PUT":
                return {"object": "list", "data": cat.fixar_conversa(cid, _corpo(h).get("fixadas"))}
        if sub == "supervisao" and len(p) == 3 and metodo == "POST":
            sup, novo = h.ponte.supervisora.criar(cid, _corpo(h))
            if novo:
                ex.despachar(e.turno(sup["turno_id"]))
            return (202 if novo else 200), {**sup, "novo": novo}
        if sub == "supervisoes" and len(p) == 3 and metodo == "GET":
            return {"object": "list", "data": h.ponte.supervisora.da_conversa(cid)}
        if sub == "handoff" and metodo == "GET":
            return e.handoff(cid)
        if sub == "artefatos" and metodo == "GET":
            return {"object": "list", "data": e.artefatos(cid)}
        if sub == "turnos":
            if len(p) == 3:
                if metodo == "GET":
                    return {"object": "list", "data": e.conversa(cid)["turnos"]}
                if metodo == "POST":
                    doc = _corpo(h)
                    anexos = _anexos(doc)
                    t, novo = e.criar_turno(cid, doc)
                    if novo:
                        if anexos:
                            e.atualizar_trabalho(t["id"], anexos=list(anexos))
                        ex.despachar(t, anexos)
                    return (202 if novo else 200), {**e.turno(t["id"]), "novo": novo}
            if len(p) >= 4:
                tid = _id(p[3], "turno")
                t = e.turno(tid)
                if t["conversa_id"] != cid:
                    raise Erro(404, "turno não pertence à conversa", "not_found")
                if len(p) == 4 and metodo == "GET":
                    return t
                if len(p) == 5 and p[4] == "decisao" and metodo == "POST":
                    return ex.decidir(cid, tid, _corpo(h))
                if len(p) == 5 and p[4] == "contexto" and metodo == "GET":
                    sid = t["trabalho"].get("contexto", {}).get("snapshot_id") or t["request_id"]
                    return e.snapshot(sid)
        if ex.agente is not None:
            r = ex.agente.rotas(h, cid, p[2:], metodo, consulta, _corpo)
            if r is not None:
                return r
        return None
    # ---------------- contexto / artefatos
    if raiz == "contexto" and len(p) == 2 and metodo == "GET":
        return e.snapshot(p[1] if re.match(r"^[A-Za-z0-9._:-]{1,160}$", p[1]) else _id("", "snapshot"))
    if raiz == "artefatos" and len(p) == 2 and metodo == "GET":
        return e.artefato(_id(p[1], "artefato"))
    # ---------------- memória
    if raiz == "memoria":
        if len(p) == 1:
            if metodo == "GET":
                escopo = _escopo(e, consulta)
                tipos = [t for t in (_q(consulta, "tipo") or "").split(",") if t] or None
                return {"object": "list", "data": e.memorias(escopo=escopo, conversa_id=_q(consulta, "conversa"),
                                                             tipos=tipos)}
            if metodo == "POST":
                doc = _corpo(h)
                escopo = _escopo(e, {k: [v] for k, v in (("projeto", doc.get("projeto_id")),
                                                          ("conversa", doc.get("conversa_id"))) if v})
                if not escopo:
                    raise Erro(400, "informe projeto_id ou conversa_id")
                conv = doc.get("conversa_id") if escopo.startswith("avulsa:") else None
                return 201, e.lembrar(escopo=escopo, tipo=doc.get("tipo") or "fato", texto=doc.get("texto"),
                                      fonte={"papel": "usuario", "manual": True}, conversa_id=conv)
        if len(p) == 2:
            if not RE_MEM.match(p[1]):
                raise Erro(400, "id de memória inválido")
            mid = int(p[1])
            if metodo == "PUT":
                return e.editar_memoria(mid, _corpo(h))
            if metodo == "DELETE":
                e.apagar_memoria(mid)
                return {"id": mid, "object": "alfred.memoria", "apagada": True}
        return None
    # ---------------- turnos (lista global)
    if raiz == "turnos" and len(p) == 1 and metodo == "GET":
        est = _q(consulta, "estado")
        if est and est not in ap.ESTADOS_TURNO:
            raise Erro(400, f"estado deve ser um de {ap.ESTADOS_TURNO}")
        return {"object": "list", "data": e.turnos_lista(est, _q(consulta, "projeto"), int(_q(consulta, "limite") or 200))}
    # ---------------- busca
    if raiz == "busca" and metodo == "GET":
        q = _q(consulta, "q") or ""
        tipos = [t for t in (_q(consulta, "tipos") or "").split(",") if t] or None
        escopo = _escopo(e, consulta)
        return {"object": "list", "q": q, "data": e.buscar(q, escopo=escopo, conversa_id=_q(consulta, "conversa"),
                                                           tipos=tipos, limite=int(_q(consulta, "limite") or 30))}
    if raiz == "supervisao":
        import alfred_supervisao
        return alfred_supervisao.rotas(h, e, h.ponte.supervisora, metodo, p, _corpo)
    if raiz == "catalogo":
        import alfred_skills
        return alfred_skills.rotas(h, e, h.ponte.catalogo, metodo, p, consulta, _corpo)
    if raiz in ("aprovacoes", "agente") and ex.agente is not None:
        return ex.agente.rotas_globais(h, p, metodo, consulta, _corpo)
    return None


def _escopo(e, consulta):
    pid = _q(consulta, "projeto")
    cid = _q(consulta, "conversa")
    if pid:
        e.projeto(_id(pid, "projeto"))
        return pid
    if cid:
        return e.conversa(_id(cid, "conversa"))["escopo"]
    return None


def _anexos(doc):
    a = doc.get("anexos") or []
    if not isinstance(a, list) or len(a) > 20 or not all(isinstance(x, str) and os.path.isabs(x) and len(x) < 4096
                                                          for x in a):
        raise Erro(400, "anexos deve ser lista de caminhos absolutos (até 20)")
    return tuple(a)


def _estado_rag(ponte, proj):
    rag = getattr(ponte, "rag", None)
    if rag is None:
        return {"embeddings": False, "motivo": "busca só por FTS5"}
    return rag.estado(proj)


def _indexar_em_fundo(ponte, e, escopo, dirs, rotulo):
    vetorizar = None
    rag = getattr(ponte, "rag", None)
    if rag is not None:
        vetorizar = rag.vetorizador(escopo)

    def corpo():
        totais = []
        for d in dirs:
            try:
                r = e.indexar(escopo, d["caminho"], d["globs"], vetorizar)
            except Exception as err:  # noqa: BLE001
                r = {"erro": type(err).__name__}
            totais.append({"raiz": d["caminho"], **r})
        if ponte.barramento is not None:
            ponte.barramento.publicar("indice", {"escopo": rotulo, "raizes": len(totais),
                                                 "arquivos": sum(t.get("arquivos", 0) for t in totais)})
        return totais

    th = threading.Thread(target=corpo, daemon=True)
    th.start()
    return th


def indexar_escopo(ponte, e, pid):
    proj = e.projeto(pid)
    if not proj["indexacao"]:
        raise Erro(409, "indexação sem consentimento: ligue a indexação do projeto antes", "conflict")
    dirs = [d for d in proj["diretorios"] if d["indexar"]]
    if not dirs:
        raise Erro(409, "o projeto não tem diretório com indexação ligada", "conflict")
    _indexar_em_fundo(ponte, e, pid, dirs, pid)
    return {"object": "alfred.indexacao", "projeto_id": pid, "raizes": [d["caminho"] for d in dirs],
            "estado": "indexando"}


def indexar_conversa(ponte, e, cid):
    escopo, dirs = e.escopos_de_indice(cid)
    if not dirs:
        raise Erro(409, "nenhum diretório incluído com indexação ligada e consentida nesta conversa", "conflict")
    _indexar_em_fundo(ponte, e, escopo, dirs, escopo)
    return {"object": "alfred.indexacao", "conversa_id": cid, "escopo": escopo,
            "raizes": [d["caminho"] for d in dirs], "estado": "indexando"}


def consulta_de(path):
    return urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)
