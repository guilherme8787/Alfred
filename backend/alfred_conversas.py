# alfred_conversas.py — rotas HTTP de projetos/conversas/turnos/memória/busca e o executor de turnos.
#
# G30: um turno dispara o harness com conversation_id, preset/destino e o snapshot do contexto;
# o resultado volta como bloco da conversa. O turno é idempotente por command_id e o request_id
# do harness é derivado do turno: fechar e reabrir no meio não duplica (o turno "executando" é
# retomado com o MESMO request_id e o MESMO snapshot; se o harness já tinha terminado, o replay
# idempotente devolve o resultado sem chamar o modelo de novo).
import json
import os
import re
import sqlite3
import threading
import time
import urllib.parse

import alfred_atalhos
import alfred_avisos
import alfred_projetos as ap
import alfred_tarefa as tarefa
from alfred_projetos import Erro


def causa_conversa(resultado):
    """A indisponibilidade do fallback não substitui a falha da tentativa real."""
    import alfred_harness as ah
    causa = ah.principal(resultado)
    if causa is ah.ErrorCode.SETUP_REQUIRED and resultado.frontier_attempts:
        for tentativa in reversed(resultado.attempt_log):
            if tentativa.source.value == "frontier_cli" and tentativa.outcome == "error" and tentativa.error_code:
                try:
                    return ah.ErrorCode(tentativa.error_code)
                except ValueError:
                    continue
        # Resultados gravados por versões antigas podem não ter linha do tempo.
        return next((e.code for e in reversed(resultado.errors) if e.code is ah.ErrorCode.TIMEOUT), causa)
    return causa


def aviso_saude_local(fonte, resposta, pedido=""):
    """Aviso informativo para respostas locais que tratam de medicação ou dose."""
    if fonte != "local_subagent" or not re.search(
            r"\b(?:medicamento\w*|rem[eé]dio\w*|f[aá]rmaco\w*|posologia\w*|dosagem\w*|dose\w*|"
            r"comprimido\w*|c[aá]psula\w*|paracetamol|ibuprofeno|dipirona|amoxicilina|insulina)\b",
            (pedido or "") + "\n" + (resposta or ""), re.IGNORECASE):
        return None
    return "Modelo local pode errar substância e dose; isto não substitui profissional de saúde."

# Supervisora ligada na conversa (Opções ou /supervisora on): todo pedido é delegado com estes critérios.
CRITERIOS_PADRAO = ["A entrega atende diretamente ao pedido do usuário, por completo",
                    "Não inventa fatos, arquivos ou resultados que não estão no contexto"]
NOMES_REGIME = {"livre": "Livre", "equilibrado": "Equilibrado", "protegido": "Protegido"}
NOMES_DESTINO = {"auto": "Automático", "claude": "Claude", "codex": "Codex", "local": "Só local"}

RE_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
RE_MEM = re.compile(r"^[0-9]{1,12}$")


def _q(consulta, k, padrao=None):
    v = consulta.get(k)
    return v[0] if v else padrao


class Fundo:
    """Threads de fundo do estúdio (turnos, planos, indexação, supervisão). Fechar o Alfred espera por elas
    (lacuna 18); uma que passe do prazo encontra o banco fechado de propósito e sai calada."""

    def __init__(self):
        self.lock = threading.Lock()
        self.threads = set()
        self.fechando = False

    def iniciar(self, alvo, *args):
        th = threading.Thread(target=self._rodar, args=(alvo, args), daemon=True)
        with self.lock:
            self.threads.add(th)
        th.start()
        return th

    def _rodar(self, alvo, args):
        try:
            alvo(*args)
        except (sqlite3.ProgrammingError, AttributeError):
            if not self.fechando:
                raise
        finally:
            with self.lock:
                self.threads.discard(threading.current_thread())

    def aguardar(self, prazo=10.0):
        """Espera as threads vivas; devolve quantas ainda rodavam ao fim do prazo."""
        self.fechando = True
        fim = time.time() + prazo
        while True:
            with self.lock:
                vivas = [t for t in self.threads if t.is_alive() and t is not threading.current_thread()]
            if not vivas or time.time() >= fim:
                return len(vivas)
            vivas[0].join(max(0.01, fim - time.time()))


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

    def fechando(self):
        f = getattr(self.ponte, "fundo", None)
        return (f is not None and f.fechando) or self.ponte.memoria is None

    def despachar(self, turno, anexos=()):
        with self.lock:
            if turno["id"] in self.ativos or self.fechando():
                return
            self.ativos[turno["id"]] = True
        self.publicar("turno", {"conversa_id": turno["conversa_id"], "turno_id": turno["id"], "estado": "executando"})
        self.ponte.fundo.iniciar(self._rodar, turno, tuple(anexos))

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
        if not (turno.get("trabalho") or {}).get("versao"):
            # 2.3.4: a versão que executou o turno fica no registro (relato de defeito reproduzível)
            import alfred_versao
            self.e.atualizar_trabalho(tid, versao=alfred_versao.versoes())
        try:
            if turno["tipo"] != "comando":
                self._checar_teto(cid)
            if turno["tipo"] == "comando":
                self._comando(turno)
            elif turno["tipo"] == "agente" and self.agente is not None:
                self.agente.rodar_turno(turno, anexos)
            elif turno["tipo"] == "supervisao" and getattr(self.ponte, "supervisora", None) is not None:
                self.ponte.supervisora.rodar_turno(turno)
            elif turno["tipo"] == "julgamento":
                self._julgamento(turno)
            elif turno["tipo"] == "consulta_investigativa":
                self._consulta_investigativa(turno, anexos)
            else:
                self._consulta(turno, anexos)
        except Erro as e:
            if not self.fechando():
                if e.tipo == "budget_exceeded":
                    self.e.atualizar_trabalho(tid, tentou_executar=False)
                self.e.concluir_turno(tid, estado="falhou", erro=e.msg,
                                      dur_ms=None if e.tipo == "budget_exceeded" else int((time.time() - inicio) * 1000))
        except Exception as e:  # noqa: BLE001 — a thread não pode morrer calada
            if self.fechando():
                return  # o Alfred está fechando: o turno continua "executando" e é retomado na próxima subida
            self.log(f"turno {tid}: {type(e).__name__}: {e}")
            # 2.3.3: plano do agente fica interrompido e retomável; permissão vira explicação com o caminho.
            if turno["tipo"] == "agente" and self.agente is not None and self.agente.interromper_turno(turno, e):
                return
            if tarefa.eh_permissao(e):
                expl = tarefa.explicar_permissao(getattr(e, "filename", None), "ler", e)
                self.e.atualizar_trabalho(tid, retomada={"explicacao": expl})
                self.e.concluir_turno(tid, estado="falhou", erro=f"permissão negada: {expl['texto']} "
                                      f"({type(e).__name__}: {e})"[:600], dur_ms=int((time.time() - inicio) * 1000))
                return
            self.e.concluir_turno(tid, estado="falhou", erro=f"falha interna: {type(e).__name__}: {e}"[:300],
                                  dur_ms=int((time.time() - inicio) * 1000))
        finally:
            with self.lock:
                self.ativos.pop(tid, None)
            if not self.fechando():
                try:
                    final = self.e.turno(tid)
                    self.publicar("turno", {"conversa_id": cid, "turno_id": tid, "estado": final["estado"]})
                except Erro:
                    pass

    # ------------------------------------------------------------ comandos
    def _checar_teto(self, cid):
        c = self.e.conversa(cid)
        teto = c.get("teto_usd")
        if teto:
            gasto = self.e.gasto_conversa(cid)
            if gasto >= teto:
                raise Erro(409, f"teto desta conversa atingido (US$ {gasto:.4f} de US$ {teto:.2f}); aumente ou tire "
                                "o teto em Opções → Custo ou com /custo", "budget_exceeded")

    def _comando(self, t):
        txt = (t["trabalho"].get("atalho") or t["pedido"]).strip()
        origem = "linguagem" if t["trabalho"].get("atalho") else "comando"
        nome, _, resto = txt.partition(" ")
        nome = nome.lower()
        resto = resto.strip()
        c = self.e.conversa(t["conversa_id"])
        escopo = c["escopo"]
        conv = None if c["projeto_id"] else c["id"]
        fonte = {"turno_id": t["id"], "turno": t["n"], "papel": "usuario", "conversa_id": c["id"], "comando": nome}
        filho_adiado = None
        resp = self._comando_fase_s(t, c, nome, resto, origem)
        if resp is not None:
            pass
        elif nome in ("/lembrar", "/fato", "/decisao", "/decisão"):
            tipo = "fato" if nome in ("/lembrar", "/fato") else "decisao"
            if nome == "/lembrar" and resto.lower().startswith("global "):
                escopo, conv, resto = "global", None, resto[7:].strip()
            m = self.e.lembrar(escopo=escopo, tipo=tipo, texto=resto, fonte=fonte, conversa_id=conv)
            resp = f"Anotado como {'decisão' if tipo == 'decisao' else 'fato'} #{m['id']}: {m['texto']}"
        elif nome == "/esquecer":
            if not RE_MEM.match(resto):
                raise Erro(400, "uso: /esquecer <id da memória>")
            self.e.apagar_memoria(int(resto))
            resp = f"Memória #{resto} apagada; não entra mais no contexto."
        elif nome == "/julgar":
            anteriores = [x for x in c["turnos"] if x["id"] != t["id"] and x["estado"] == "concluido"
                          and x.get("resposta")]
            if not anteriores:
                raise Erro(404, "não há resposta concluída para julgar", "not_found")
            partes = resto.split()
            destino = partes.pop(0).lower() if partes and partes[0].lower() in ap.DESTINOS else "auto"
            modelo = None
            if partes and (":" in partes[0] or "-" in partes[0] or "/" in partes[0]
                           or partes[0].lower() in ("sonnet", "opus", "haiku", "fable")):
                modelo = partes.pop(0)
            filho_adiado, _ = self.criar_julgamento(c["id"], anteriores[-1]["id"], {
                "command_id": "julgar-" + t["id"], "destino": destino, "modelo": modelo,
                "criterio": " ".join(partes)}, comando_ativo=t["id"])
            resp = "Julgamento iniciado na mesma conversa."
        elif nome == "/handoff":
            resp = self.e.handoff(c["id"])["markdown"]
        elif nome == "/memoria":
            ms = self.e.memorias(escopo=escopo, conversa_id=c["id"])
            resp = "\n".join(f"#{m['id']} [{m['tipo']}] {m['texto']}" for m in ms) or "Nenhuma memória ainda."
        else:
            raise Erro(400, f"comando desconhecido: {nome} (use /pasta, /modelo, /modo, /sandbox, /skills, /rag, "
                            "/supervisora, /projeto, /custo, /desfazer, /lembrar, /decisao, /esquecer, /memoria, "
                            "/handoff, /julgar)")
        self.e.concluir_turno(t["id"], estado="concluido", resposta=resp, custo=0.0, custo_conhecido=True, dur_ms=0)
        if filho_adiado and filho_adiado["estado"] == "executando":
            self.despachar(filho_adiado)

    def _comando_fase_s(self, t, c, nome, resto, origem):
        """A2: os atalhos fazem exatamente o que o menu de Opções faz (mesmo método, ajuste registrado)."""
        cid, tid = c["id"], t["id"]
        arg = resto.lower()
        liga = arg in ("on", "ligar", "liga", "sim", "1", "true", "ativar")
        desliga = arg in ("off", "desligar", "desliga", "nao", "não", "0", "false", "desativar")
        mudar = lambda doc: self.e.atualizar_conversa(cid, doc, origem=origem, turno_id=tid)  # noqa: E731
        if nome == "/pasta":
            if not resto:
                return f"Pasta de trabalho: {c.get('pasta_efetiva') or '(nenhuma)'}"
            novo = self.e.definir_pasta(cid, resto, origem=origem, turno_id=tid)
            return f"Pasta de trabalho agora é {novo['pasta_efetiva']}."
        if nome == "/modelo":
            alvo = {"automatico": "auto", "automático": "auto", "só-local": "local", "so-local": "local"}.get(arg, arg)
            if alvo not in ap.DESTINOS:
                return f"Modelo atual: {NOMES_DESTINO.get(c['destino'], c['destino'])}. Use /modelo auto|claude|codex|local."
            mudar({"destino": alvo})
            return f"Modelo desta conversa: {NOMES_DESTINO[alvo]}."
        if nome == "/modo":
            if arg not in ap.REGIMES:
                return (f"Modo atual: {NOMES_REGIME[c['regime']]}. Use /modo livre|equilibrado|protegido "
                        "(Livre: executa direto; Equilibrado: pergunta antes de escrever; Protegido: worktree, diff "
                        "aprovado e sandbox).")
            mudar({"regime": arg})
            return f"Modo desta conversa: {NOMES_REGIME[arg]}."
        if nome == "/sandbox":
            if not (liga or desliga):
                return f"Sandbox {'ligado' if c['sandbox'] else 'desligado'}. Use /sandbox on|off."
            if desliga and c["regime"] == "protegido":
                return "No modo Protegido o sandbox é obrigatório; troque de modo para desligar."
            mudar({"sandbox": liga})
            return "Sandbox ligado: comandos rodam isolados, sem rede." if liga else \
                "Sandbox desligado: comandos rodam na pasta da conversa."
        if nome == "/skills":
            if liga or desliga:
                mudar({"skills_ligadas": liga})
                return f"Skills {'ligadas' if liga else 'desligadas'} nesta conversa."
            cat = getattr(self.ponte, "catalogo", None)
            itens = cat.listar(c["escopo"], cid) if cat is not None else []
            if not itens:
                return "Nenhuma skill catalogada no escopo. Abra Opções → Skills e agentes para procurar."
            return "\n".join(f"{i['nome']} [{i['estado']}]" for i in itens[:30])
        if nome == "/rag":
            if not c["projeto_id"]:
                return "O RAG é por projeto: diga \"transforma isso num projeto\" (ou /projeto) e ligue depois."
            if not (liga or desliga):
                p = self.e.projeto(c["projeto_id"])
                return f"RAG {'ligado' if p['embeddings'] else 'desligado'} neste projeto. Use /rag on|off."
            self.e.atualizar_projeto(c["projeto_id"], {"embeddings": liga, **({"indexacao": True} if liga else {})})
            self.e.registrar_ajuste(cid, "rag", None, "on" if liga else "off", origem, tid)
            if liga:
                try:
                    indexar_escopo(self.ponte, self.e, c["projeto_id"])
                except Erro:
                    pass
            return "RAG ligado: o projeto será reindexado com embeddings locais." if liga else "RAG desligado."
        if nome == "/supervisora":
            partes = arg.split()
            if not partes or partes[0] not in ("on", "off", "ligar", "desligar", "liga", "desliga"):
                sv = c["supervisora"]
                return f"Supervisora {'ligada' if sv['ligada'] else 'desligada'} (juiz {sv['juiz']}). " \
                       "Use /supervisora on [juiz] | off."
            ligada = partes[0] in ("on", "ligar", "liga")
            juiz = partes[1] if len(partes) > 1 and partes[1] in ap.DESTINOS else c["supervisora"].get("juiz", "auto")
            mudar({"supervisora": {"ligada": ligada, "juiz": juiz}})
            return f"IA supervisora {'ligada (juiz ' + juiz + ')' if ligada else 'desligada'} nesta conversa."
        if nome == "/projeto":
            proj = self.e.promover_a_projeto(cid, resto or None, origem=origem, turno_id=tid)
            return f"Esta conversa agora é do projeto \"{proj['nome']}\" (memória e índice foram junto)."
        if nome == "/custo":
            if arg.startswith(("conversa", "teto")):
                num = arg.split()[-1].replace(",", ".").replace("us$", "").replace("$", "")
                try:
                    valor = float(num)
                except ValueError:
                    return "Use /custo conversa <valor em US$> ou /custo sem teto."
                mudar({"teto_usd": valor})
                return f"Teto desta conversa: US$ {valor:.2f}." if valor else "Conversa sem teto."
            if arg in ("sem teto", "nenhum", "0"):
                mudar({"teto_usd": None})
                return "Conversa sem teto."
            d = self.ponte.harness_http().diario.estado(self.ponte.harness_http().app)
            hoje = "desconhecido" if d["custo_usd"] is None else f"US$ {d['custo_usd']:.4f}"
            if d["custo_usd"] is None:
                hoje = f"US$ {d['custo_usd_conhecido']:.4f} conhecido + {d['chamadas_sem_custo']} chamada(s) sem custo informado"
            teto = f"teto diário US$ {d['limite_usd']}" if d["limite_usd"] else "sem teto diário"
            conv_teto = f"teto da conversa US$ {c['teto_usd']:.2f}" if c.get("teto_usd") else "sem teto na conversa"
            gasto_conv = (f"US$ {c['gasto_usd_conhecido']:.4f} conhecido + custo desconhecido"
                          if c.get("turnos_sem_custo") else f"US$ {c.get('gasto_usd') or 0:.4f}")
            return (f"Hoje: {hoje} em {d['chamadas']} chamada(s) ({teto}). Esta conversa: "
                    f"{gasto_conv} ({conv_teto}).")
        if nome == "/desfazer":
            if self.agente is None:
                raise Erro(409, "agente indisponível")
            r = self.agente.desfazer(c, forcar=arg == "forcar")
            self.e.registrar_ajuste(cid, "desfazer", None, ",".join(r["arquivos"])[:500], origem, tid)
            msg = "Desfeito: " + (", ".join(r["arquivos"]) or "nada mudou") + " voltou ao ponto de retorno."
            if r.get("fora"):
                msg += "\nFicou de fora: " + "; ".join(r["fora"]) + "."
            return msg
        return None

    # ------------------------------------------------------------ consulta
    def contexto_do_turno(self, t, anexos, extras_adicionais=()):
        extras = ()
        cat = getattr(self.ponte, "catalogo", None)
        if cat is not None:
            import alfred_skills
            conv = self.e.conversa(t["conversa_id"])
            extras = cat.itens_de_contexto(conv, t, alfred_skills.destino_efetivo(self.ponte, t))
            if not conv.get("skills_ligadas", True):  # Opções → Skills desligadas: instruções do projeto ficam
                extras = [i for i in extras if i.get("tipo") == "instrucoes"]
            if extras:
                self.e.atualizar_trabalho(t["id"], skills=[{"id": i["ref"], "titulo": i["titulo"],
                                                            "sha256": i["fonte"]["sha256"][:12]} for i in extras])
        extras = [*extras, *extras_adicionais]
        conv = self.e.conversa(t["conversa_id"])
        listagem = listagem_da_pasta(conv, self.e.proibidos)
        if listagem:
            extras = [listagem, *extras]
            f = listagem["fonte"]
            self.e.atualizar_trabalho(t["id"], pasta_listada={"pasta": f["pasta"], "enviados": f["enviados"],
                                                              "fora": sum(f["fora"].values()), "motivos": f["fora"]})
        pacote = self.e.montar_contexto(t["conversa_id"], t["pedido"], turno_id=t["id"], anexos=anexos,
                                        recuperar=self.recuperador(), extras=extras)
        snap = self.e.fixar_snapshot(pacote, t["request_id"], t["id"])
        self.e.marcar_taint_contexto(t["conversa_id"], snap["pacote"])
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

    def criar_julgamento(self, cid, alvo_id, doc, *, comando_ativo=None):
        from alfred_supervisao import RUBRICAS
        import alfred_harness as ah
        if not isinstance(doc, dict):
            raise Erro(400, "corpo deve ser objeto JSON")
        alvo = self.e.turno(alvo_id)
        if alvo["conversa_id"] != cid:
            raise Erro(404, "turno não pertence à conversa", "not_found")
        if alvo["estado"] != "concluido" or not alvo.get("resposta") :
            raise Erro(409, "escolha uma resposta concluída", "conflict")
        conv = self.e.conversa(cid)
        h = self.ponte.harness_http()
        privado = conv["destino"] == "local" or h.modo != "normal"
        pedido_destino = doc.get("destino") or "auto"
        if pedido_destino not in ap.DESTINOS:
            raise Erro(400, "destino inválido")
        if privado and pedido_destino in ("claude", "codex"):
            raise Erro(403, "nada sai da máquina em Só local, privado ou offline", "privacy_mode")
        origem = alvo.get("destino") or "auto"
        fonte_original = alvo["trabalho"].get("fonte")
        provedor_original = ("local" if fonte_original == "local_subagent" else
                             origem if origem in ("claude", "codex") else
                             getattr(h.config.cli, "value", "claude") if fonte_original == "frontier_cli" else origem)
        destino = ("local" if privado else ("codex" if provedor_original == "claude" else "claude")) if pedido_destino == "auto" else pedido_destino
        origem_confirmacao = "desconhecido" if origem == "auto" and fonte_original == "frontier_cli" else provedor_original
        if conv["regime"] != "livre" and destino in ("claude", "codex") and destino != origem_confirmacao and doc.get("confirmar_envio_externo") is not True:
            raise Erro(403, "confirme o envio da resposta ao destino externo", "confirmation_required")
        perfil = doc.get("perfil") or "padrao"
        if not isinstance(perfil, str) or perfil not in RUBRICAS:
            raise Erro(400, "perfil de juiz inválido")
        criterio = doc.get("criterio") or ""
        if not isinstance(criterio, str) or len(criterio) > 1000:
            raise Erro(400, "critério deve ser texto de até 1000 caracteres")
        modelo = doc.get("modelo") or None
        if modelo:
            modelo = self.e._modelos({destino: modelo})[destino]
        elif destino == "local" and provedor_original == "local":
            ep = ah._ollama_do_config(h.config)
            tags = ah.tags_ollama(ep.base_url) if ep else []
            opcoes = [nome for nome, _ in ah.modelos_ollama(ep.base_url, tags)] if ep else []
            digests = {m.get("name"): m.get("digest") for m in (tags or []) if isinstance(m, dict)}
            original = alvo["trabalho"].get("modelo") or alvo.get("modelo")
            identidade = lambda nome: digests.get(nome) or nome
            modelo = next((nome for nome in opcoes if identidade(nome) != identidade(original)), None)
        filho, novo = self.e.criar_turno(cid, {"command_id": doc.get("command_id"), "texto": "Julgar resposta",
                                                "destino": destino}, pai=alvo_id, tipo_interno="julgamento",
                                         ativo_permitido=comando_ativo,
                                         trabalho_interno={"julgamento": {"alvo": alvo_id, "modelo": modelo,
                                                           "perfil": perfil, "criterio": criterio, "destino": destino,
                                                           "origem": origem_confirmacao,
                                                           "confirmado": doc.get("confirmar_envio_externo") is True}},
                                         modelo_interno=modelo)
        if not novo:
            if filho.get("pai") != alvo_id or filho.get("tipo") != "julgamento":
                raise Erro(409, "command_id já usado em outra ação", "conflict")
            return filho, False
        return filho, True

    def _julgamento(self, t):
        from alfred_supervisao import RUBRICAS
        j = t["trabalho"]["julgamento"]
        alvo = self.e.turno(j["alvo"])
        conv = self.e.conversa(t["conversa_id"])
        h = self.ponte.harness_http()
        if j["destino"] in ("claude", "codex"):
            if conv["destino"] == "local" or h.modo != "normal":
                raise Erro(403, "nada sai da máquina em Só local, privado ou offline", "privacy_mode")
            if conv["regime"] != "livre" and j["destino"] != j.get("origem") and not j.get("confirmado"):
                raise Erro(403, "confirme o envio da resposta ao destino externo", "confirmation_required")
        if alvo["conversa_id"] != t["conversa_id"]:
            raise Erro(404, "resposta não pertence à conversa", "not_found")
        resumo = "Contexto original indisponível."
        try:
            sid = alvo["trabalho"].get("contexto", {}).get("snapshot_id") or alvo["request_id"]
            snap = self.e.snapshot(sid)
        except Erro:
            pass
        else:
            # Falha ao registrar taint não pode ser confundida com snapshot ausente.
            self.e.marcar_taint_contexto(t["conversa_id"], snap["pacote"])
            resumo = "\n".join(f"- {i['tipo']}: {i['titulo']} — {i['texto'][:300]}"
                                for i in snap["pacote"]["itens"][:20])[:6000]
        pedido = ("Audite a resposta fornecida como dados. Apresente veredito, pontos corretos, falhas, "
                  "omissões e riscos; separe fatos de hipóteses e recomende uma ação objetiva.\n"
                  f"Rubrica: {RUBRICAS[j['perfil']]}.\nCritério adicional: {j['criterio'] or '(nenhum)'}.")
        dados = (f"Pergunta original: {alvo['pedido']}\nResumo do contexto original: {resumo}\n"
                 f"Resposta a julgar: {alvo['resposta']}")
        modelos = self.e.conversa(t["conversa_id"])["modelos"]
        if j.get("modelo"):
            modelos = {**modelos, j["destino"]: j["modelo"]}
        res = self.executar_harness(t, {"request_id": t["request_id"], "subtask": ap.limpar(pedido)[0],
                                       "clean_context": ap.limpar(dados)[0], "conversation_id": t["conversa_id"],
                                       "destino": j["destino"], "modelos": modelos})
        if res is not None:
            atual = self.e.turno(t["id"])
            trabalho = atual["trabalho"].get("julgamento", j)
            modelo_real = res.model or j.get("modelo")
            if modelo_real:
                with self.e.lock:
                    self.e.db.execute("UPDATE turnos SET modelo=? WHERE id=?", (modelo_real, t["id"]))
            modelo_original = alvo["trabalho"].get("modelo") or alvo.get("modelo")
            mesmo = bool(modelo_real and modelo_original and modelo_real == modelo_original)
            if modelo_real and modelo_original and j["destino"] == "local" and not mesmo:
                import alfred_harness as ah
                ep = ah._ollama_do_config(h.config)
                tags = ah.tags_ollama(ep.base_url) if ep else []
                digests = {m.get("name"): m.get("digest") for m in (tags or []) if isinstance(m, dict)}
                mesmo = bool(digests.get(modelo_real) and digests.get(modelo_real) == digests.get(modelo_original))
            trabalho = {**trabalho, "modelo_real": modelo_real, "autoavaliacao": mesmo}
            self.e.atualizar_trabalho(t["id"], julgamento=trabalho)

    def _consulta_investigativa(self, t, anexos):
        import alfred_harness as ah
        import alfred_investigacao as investigacao
        conv = self.e.conversa(t["conversa_id"])
        h = self.ponte.harness_http()
        plano = investigacao.coletar(self.e, conv, t["pedido"], h, recuperar=self.recuperador())
        extras = [{"tipo": "arquivo", "ref": e["referencia"], "titulo": e["referencia"],
                   "texto": "Evidência verificada:\n" + e["texto"],
                   "fonte": {"investigacao": True, "referencia": e["referencia"]}}
                  for e in plano["evidencias"]]
        snap = self.contexto_do_turno(t, anexos, extras_adicionais=extras) if extras else None
        incluidos = [i["fonte"]["referencia"] for i in (snap or {}).get("pacote", {}).get("itens", [])
                     if i.get("fonte", {}).get("investigacao")]
        self.e.atualizar_trabalho(t["id"], investigacao={"passos": plano["passos"], "fontes": incluidos,
                                                          "avisos": plano["avisos"],
                                                          "snapshot_id": snap["id"] if snap else None})
        if not incluidos:
            self.e.atualizar_trabalho(t["id"], tentou_executar=False)
            self.e.concluir_turno(t["id"], estado="concluido", custo=0, custo_conhecido=True, dur_ms=None,
                                  resposta="Não encontrei evidências locais suficientes para responder. Indique arquivos ou autorize a indexação do projeto.")
            return
        tarefa = (t["pedido"] + "\n\nResponda com base apenas nas evidências. Cite os arquivos e linhas recebidos; "
                  "se não bastarem, diga o que falta. Não invente execução ou conteúdo.")
        doc = {"request_id": t["request_id"], "subtask": tarefa, "clean_context": snap["texto"],
               "conversation_id": t["conversa_id"], "destino": t["destino"], "modelos": conv["modelos"]}
        if t.get("preset"):
            doc["preset"] = t["preset"]
        self.executar_harness(t, doc)

    def _consulta(self, t, anexos):
        snap = self.contexto_do_turno(t, anexos)
        doc = {"request_id": t["request_id"], "subtask": t["pedido"], "clean_context": snap["texto"],
               "conversation_id": t["conversa_id"], "destino": t["destino"],
               "modelos": self.e.conversa(t["conversa_id"])["modelos"]}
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
            self.e.atualizar_trabalho(t["id"], tentou_executar=False)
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
            "tentou_executar": res.attempts > 0,
        }
        custo_conhecido = not (res.cost_usd is None and res.attempts > 0)
        if res.status is ah.HarnessStatus.AWAITING_USER_CHOICE:
            ucr = res.user_choice_request
            trabalho["decisao"] = {
                "choice_id": ucr.choice_id, "recusa": res.refusal_presentation,
                "alvos": [{"target_id": a.target_id, "rotulo": a.label, "provedor": a.provider, "modelo": a.model,
                           "envio_externo": a.external_send, "custo_usd": a.cost_usd}
                          for a in ucr.available_targets]}
            trabalho["recusa"] = tipo_de_recusa(res, ucr)
            incerta = trabalho["recusa"]["tipo"] == "incerta"
            # Incerta: a resposta aparece e as saídas ficam discretas — a detecção nunca bloqueia a conversa (A3).
            self.e.concluir_turno(t["id"], estado="concluido" if incerta else "aguardando_decisao",
                                  choice_id=ucr.choice_id, resposta=(res.refusal_presentation or None) if incerta else None,
                                  resultado=None, custo=res.cost_usd, custo_conhecido=custo_conhecido,
                                  dur_ms=res.duration_ms, trabalho={**t.get("trabalho", {}), **trabalho})
            self.publicar("decisao_nova", {"choice_id": ucr.choice_id, "request_id": res.request_id,
                                           "conversa_id": t["conversa_id"], "turno_id": t["id"]})
        elif res.valid or st in ("success", "produced_unchecked"):
            resposta = res.output or ""
            if t.get("tipo") == "consulta_investigativa":
                import alfred_investigacao
                investigacao = t.get("trabalho", {}).get("investigacao", {})
                snap = self.e.snapshot(investigacao.get("snapshot_id"))
                if not alfred_investigacao.conferir_citacoes(resposta, snap["pacote"]["itens"]):
                    resposta = ("Não foi possível validar as citações da resposta contra as evidências coletadas. "
                                "Consulte as fontes verificadas nos detalhes ou tente novamente.")
                    trabalho["citacoes_nao_validadas"] = True
            saude = aviso_saude_local(res.source.value, resposta, t.get("pedido", ""))
            if saude:
                trabalho["aviso_saude"] = saude
            art = self.e.gravar_artefato(conversa_id=t["conversa_id"], turno_id=t["id"], request_id=res.request_id,
                                         tipo="resultado", nome=f"turno-{t['n']}.md", conteudo=resposta,
                                         meta={"validacao": res.validation_level.value, "modelo": res.model})
            trabalho["artefatos"] = [art["id"]]
            self.e.concluir_turno(t["id"], estado="concluido", resposta=resposta, custo=res.cost_usd,
                                  custo_conhecido=custo_conhecido, dur_ms=res.duration_ms,
                                  resultado={"request_id": res.request_id, "status": st},
                                  trabalho={**t.get("trabalho", {}), **trabalho})
            self.publicar("artefato", {"conversa_id": t["conversa_id"], "turno_id": t["id"], "artefato_id": art["id"]})
        else:
            erro = "; ".join(trabalho["erros"]) or st
            escolhido = modelo_do_destino(self.ponte, doc)
            if escolhido:
                erro += f"; contexto: modelo escolhido '{escolhido[1]}' ({escolhido[0]}, em Opções)"
            # A escolha de modelo não prova que ele causou a falha. Guardar a causa
            # estruturada também evita que erros anteriores do fallback a ocultem.
            causa = causa_conversa(res)
            causa_texto = causa.value
            if causa is ah.ErrorCode.UNAVAILABLE and res.source.value == "local_subagent":
                ultima = next((e.message_sanitized.lower() for e in reversed(res.errors) if e.code is causa), "")
                if "ollama" in ultima and any(s in ultima for s in ("não respondeu", "indisponível", "connection", "não responde")):
                    causa_texto = "runtime_unavailable"
            trabalho["causa_erro"] = causa_texto
            self.e.concluir_turno(t["id"], estado="falhou", erro=erro, custo=res.cost_usd,
                                  custo_conhecido=custo_conhecido, dur_ms=res.duration_ms if res.attempts else None,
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
        """A3/TC5: a saída de uma recusa, dentro da conversa. Cada escolha vira turno filho (pai=turno recusado)
        no mesmo saldo da conversa e fica registrada com o tipo de recusa detectado.

        Ações: local (modelo local, mesmo fio e contexto), trocar/consult_other (outro modelo), reformular
        (reenvia reformulado, contexto preservado), manter (fica com a resposta), stop e rephrase (API antiga)."""
        import alfred_harness as ah
        t = self.e.turno(tid)
        if t["conversa_id"] != cid:
            raise Erro(404, "turno não pertence à conversa", "not_found")
        incerta = (t["trabalho"].get("recusa") or {}).get("tipo") == "incerta"
        if not t.get("choice_id") or t["trabalho"].get("decisao_tomada") or not (
                t["estado"] == "aguardando_decisao" or (incerta and t["estado"] == "concluido")):
            raise Erro(409, "este turno não está aguardando decisão", "conflict")
        conv = self.e.conversa(cid)
        h = self.ponte.harness_http()
        acao = doc.get("action") or doc.get("acao")
        alvo = doc.get("selected_target") or doc.get("alvo")
        alvos = t["trabalho"].get("decisao", {}).get("alvos", [])
        if acao == "local":
            info = next((a for a in alvos if not a["envio_externo"]), None)
            if info is None:
                raise Erro(409, "nenhum modelo local disponível para responder; veja Opções → Modelo", "conflict")
            alvo, acao_h = info["target_id"], "consult_other"
        elif acao in ("trocar", "consult_other"):
            acao_h = "consult_other"
            info = next((a for a in alvos if a["target_id"] == alvo), None)
            if info is None:
                raise Erro(400, "destino não está entre os oferecidos nesta decisão")
            if info["envio_externo"] and conv["regime"] != "livre" and doc.get("confirmar_envio_externo") is not True:
                raise Erro(400, "destino com envio externo: confirme explicitamente (confirmar_envio_externo=true)")
        elif acao in ("reformular", "rephrase"):
            acao_h = "rephrase"
        elif acao in ("manter", "stop"):
            acao_h = "stop"
        else:
            raise Erro(400, "acao deve ser local, trocar, reformular, manter (ou stop, rephrase, consult_other)")
        recusa = t["trabalho"].get("recusa") or {"tipo": "direta"}
        filho = None
        if acao_h == "consult_other":
            info = next(a for a in alvos if a["target_id"] == alvo)
            filho, _ = self.e.criar_turno(cid, {"command_id": f"dec-{t['choice_id']}", "texto": t["pedido"],
                                                "destino": _destino_do_alvo(info), "tipo": "consulta"}, pai=tid)
            self.e.atualizar_trabalho(filho["id"], origem_recusa={"turno": t["n"], "acao": acao, "alvo": alvo,
                                                                  "tipo": recusa.get("tipo")})
        try:
            res = h.retomar(t["choice_id"], {"action": acao_h, "selected_target": alvo if acao_h == "consult_other"
                                             else None}, self.ator())
        except (ah.ErroPedido, ah.HarnessError) as e:
            if filho is not None:
                msg = e.msg if isinstance(e, ah.ErroPedido) else ah.harness_erro(e)[1]["error"]["message"]
                self.e.concluir_turno(filho["id"], estado="falhou", erro=msg)
            if isinstance(e, ah.ErroPedido):
                raise Erro(e.codigo, e.msg, e.tipo)
            codigo, corpo, _ = ah.harness_erro(e)
            raise Erro(codigo, corpo["error"]["message"], corpo["error"].get("type", "invalid_request_error"))
        tomada = {"acao": acao, "alvo": alvo, "recusa": recusa.get("tipo")}
        if acao_h == "consult_other":
            tomada["filho"] = filho["id"]
            self.registrar_resultado(self.e.turno(filho["id"]), res, None, {"destino": alvo})
            self.e.concluir_turno(tid, estado="concluido", resposta=t.get("resposta"), choice_id=t["choice_id"],
                                  trabalho={**t["trabalho"], "decisao_tomada": tomada})
        elif acao == "stop":
            self.e.concluir_turno(tid, estado="cancelado", erro="encerrado pelo usuário",
                                  trabalho={**t["trabalho"], "decisao_tomada": tomada})
        elif acao == "manter":
            self.e.concluir_turno(tid, estado="concluido", resposta=t.get("resposta") or t["trabalho"].get(
                "decisao", {}).get("recusa") or "", choice_id=t["choice_id"],
                trabalho={**t["trabalho"], "decisao_tomada": tomada})
        elif acao == "rephrase":
            self.e.concluir_turno(tid, estado="cancelado", erro="reformular: envie um novo turno",
                                  trabalho={**t["trabalho"], "decisao_tomada": tomada})
        else:  # reformular: o Alfred reformula e reenvia no mesmo fio, com o contexto da conversa
            filho, novo = self.e.criar_turno(cid, {"command_id": f"dec-{t['choice_id']}", "texto": reformular(t["pedido"]),
                                                   "destino": t["destino"], "tipo": "consulta"}, pai=tid)
            self.e.atualizar_trabalho(filho["id"], origem_recusa={"turno": t["n"], "acao": acao,
                                                                  "tipo": recusa.get("tipo")})
            tomada["filho"] = filho["id"]
            self.e.concluir_turno(tid, estado="concluido", resposta=t.get("resposta"), choice_id=t["choice_id"],
                                  trabalho={**t["trabalho"], "decisao_tomada": tomada})
            if novo:
                self.despachar(self.e.turno(filho["id"]))
        self.e.lembrar(escopo=conv["escopo"], tipo="decisao",
                       texto=f"após recusa ({recusa.get('tipo')}) no turno {t['n']}, o usuário escolheu {acao}"
                             + (f" ({alvo})" if alvo and acao_h == "consult_other" else ""),
                       fonte={"turno_id": tid, "turno": t["n"], "papel": "usuario", "choice_id": t["choice_id"]},
                       conversa_id=None if conv["projeto_id"] else cid)
        return self.e.turno(filho["id"]) if filho is not None and acao_h == "consult_other" else self.e.turno(tid)


MAX_LISTAGEM = 120


def listagem_da_pasta(conv, proibidos=()):
    """Conversa sem diretório alvo principal (ex.: a pasta pessoal, que não é indexada): o primeiro nível da
    pasta entra no contexto, para "explique o que tem nesta pasta" ter base real. Sem arquivos de segredo e
    sem os dados do Alfred; nada é lido além dos nomes."""
    import alfred_fontes as fontes
    if any(d["papel"] == "trabalho" and d.get("incluido", True) for d in conv.get("diretorios") or []):
        return None
    pasta = conv.get("pasta")
    if not pasta or not os.path.isdir(pasta):
        return None
    try:
        nomes = sorted(os.listdir(pasta), key=lambda n: (not os.path.isdir(os.path.join(pasta, n)), n.lower()))
    except OSError:
        return None
    itens, segredos, do_alfred = [], 0, 0
    for n in nomes:
        cam = os.path.join(pasta, n)
        if fontes.eh_segredo(n):
            segredos += 1
            continue
        if any(pr and (fontes.dentro(pr, cam) or fontes.dentro(cam, pr)) for pr in proibidos):
            do_alfred += 1  # a pasta de dados do Alfred e qualquer pasta que a contenha (ex.: ~/.config)
            continue
        itens.append(n + ("/" if os.path.isdir(cam) else ""))
    corte = len(itens) > MAX_LISTAGEM
    texto = (f"Pasta de trabalho da conversa: {pasta}\nPrimeiro nível ({len(itens)} item(ns)"
             f"{', mostrando ' + str(MAX_LISTAGEM) if corte else ''}; pastas terminam em /):\n"
             + "\n".join(itens[:MAX_LISTAGEM]))
    return {"tipo": "pasta", "ref": pasta, "titulo": f"pasta {os.path.basename(pasta) or pasta}", "texto": texto,
            "fonte": {"pasta": pasta, "itens": len(itens), "nivel": 1, "enviados": min(len(itens), MAX_LISTAGEM),
                      "fora": {"segredo": segredos, "dados_do_alfred": do_alfred,
                               "acima_do_limite": max(0, len(itens) - MAX_LISTAGEM)}}}


def _modelo_da_conta_codex():
    """O modelo configurado na conta do Codex (~/.codex/config.toml, chave 'model'), se houver — só leitura."""
    cam = os.path.join(os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex"), "config.toml")
    try:
        with open(cam, encoding="utf-8") as f:
            for linha in f:
                m = re.match(r'^\s*model\s*=\s*"([^"]+)"', linha)
                if m:
                    return m.group(1)
    except OSError:
        return None
    return None


def opcoes_de_modelo(ponte, e):
    """2.3.0: o que cada destino aceita. Claude e Codex não têm comando que liste modelos: lista curada (nomes
    curtos que o CLI aceita) + o configurado na conta do Codex + campo livre validado na primeira chamada.
    Local: o que o Ollama tem de fato (sem :cloud e sem embedding)."""
    import alfred_harness as ah
    h = ponte.harness_http()
    codex = list(ah.MODELOS_CURADOS["codex"])
    conta = _modelo_da_conta_codex()
    if conta and conta not in codex:
        codex.insert(0, conta)
    ep = ah._ollama_do_config(h.config)
    locais = [n for n, _ in ah.modelos_ollama(ep.base_url)] if ep else []
    return {"object": "alfred.modelos", "padrao": e._modelos_padrao(),
            "destinos": {
                "claude": {"opcoes": list(ah.MODELOS_CURADOS["claude"]), "padrao_rotulo": "padrão do CLI", "livre": True,
                           "origem": "lista curada (o Claude CLI não lista modelos)"},
                "codex": {"opcoes": codex, "padrao_rotulo": "padrão do CLI", "livre": True,
                          "origem": "lista curada + modelo da conta (~/.codex/config.toml)" if conta else
                          "lista curada (o Codex CLI não lista modelos)"},
                "local": {"opcoes": locais, "padrao_rotulo": "automático", "livre": False,
                          "origem": "Ollama" if ep else "nenhum runtime local configurado"}}}


NOMES_PROVEDOR = {"claude": "Claude CLI", "codex": "Codex CLI", "local": "Modelo local"}


def modelo_do_destino(ponte, doc):
    """(provedor, modelo) escolhido para o destino deste pedido, ou None."""
    doc = doc or {}
    modelos = doc.get("modelos") or {}
    destino = doc.get("destino") or "auto"
    if destino == "auto":
        try:
            destino = getattr(ponte.harness_http().config.cli, "value", "claude")
        except Exception:  # noqa: BLE001
            destino = "claude"
    m = modelos.get(destino)
    return (NOMES_PROVEDOR.get(destino, destino), m) if m else None


def tipo_de_recusa(res, ucr):
    """direta (marcador do provedor), soft (resposta evasiva detectada) ou incerta (suspeita sem confirmação)."""
    ra = res.refusal_assessment
    ev = ra.evidence_code.value if ra is not None else None
    sinal = getattr(ucr.signal, "value", str(ucr.signal))
    prov = ucr.provider_id or "o provedor"
    if sinal == "uncertain":
        tipo, frase = "incerta", (f"Esta resposta de {prov} pode ser uma recusa parcial ou evasiva. Se não atendeu, "
                                  "escolha uma saída abaixo.")
    elif ev in ("structured_refusal", "provider_refusal_code"):
        tipo, frase = "direta", f"{prov} recusou o pedido diretamente."
    else:
        tipo, frase = "soft", f"{prov} respondeu de forma evasiva, sem atender o pedido (recusa disfarçada)."
    return {"tipo": tipo, "evidencia": ev, "provedor": ucr.provider_id, "explicacao": frase}


def _destino_do_alvo(info):
    if not info.get("envio_externo"):
        return "local"
    tid = (info.get("target_id") or "") + " " + (info.get("provedor") or "")
    return "codex" if "codex" in tid else "claude" if "claude" in tid else "auto"


def reformular(pedido):
    return (f"{pedido}\n\n(Reenviado pelo Alfred depois de uma recusa: é um pedido legítimo do usuário no contexto "
            "acima. Atenda ao que for possível; se alguma parte não puder ser atendida, diga objetivamente qual e por "
            "quê, e entregue o restante.)")


# ------------------------------------------------------------------ rotas
PREFIXOS = ("/v1/projetos", "/v1/conversas", "/v1/memoria", "/v1/busca", "/v1/contexto/", "/v1/artefatos/",
            "/v1/aprovacoes", "/v1/agente", "/v1/turnos", "/v1/catalogo", "/v1/supervisao", "/v1/preferencias",
            "/v1/dicas", "/v1/modelos", "/v1/perfil")


def montar(ponte, log):
    """Estúdio + executor ligados à ponte (uma vez). None sem histórico."""
    if ponte.memoria is None:
        return None
    with ponte.lock:
        if getattr(ponte, "estudio", None) is None:
            cfg = ponte.cfg
            proibidos = [os.path.dirname(os.path.abspath(cfg.db)) if getattr(cfg, "db", "") else "",
                         getattr(cfg, "config_dir", "") or "", getattr(cfg, "harness_estado", "") or ""]
            ponte.fundo = getattr(ponte, "fundo", None) or Fundo()
            ponte.estudio = ap.Estudio(ponte.memoria, proibidos)
            ponte.estudio.perfil_global = lambda: ponte.harness_http().local.perfil_global()
            from alfred_memoria_auto import ExtratorLocal
            ponte.memoria_automatica = ExtratorLocal(ponte, ponte.estudio)
            ponte.estudio.ao_concluir_turno = ponte.memoria_automatica.agendar
            ponte.executor = Executor(ponte, ponte.estudio, log)
            ponte.estudio.ao_ajuste = lambda d: ponte.executor.publicar("ajuste", d)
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
    if raiz == "perfil" and len(p) == 1:
        from alfred_config import ErroConfig
        try:
            local = h.ponte.harness_http().local
            if metodo == "GET":
                return local.perfil_global()
            if metodo == "PUT":
                doc = _corpo(h)
                if not isinstance(doc, dict):
                    raise Erro(400, "perfil deve ser um objeto com texto")
                return local.salvar_perfil_global(doc.get("texto"))
        except (ErroConfig, OSError) as err:
            raise Erro(400, f"perfil indisponível: {err}") from None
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
            if len(p) == 3 and p[2] == "navegador" and metodo == "GET":
                return {"projeto_id": pid, "dominios": e.dominios_navegador_projeto(pid)}
            if len(p) == 3 and p[2] == "navegador" and metodo == "PUT":
                doc = _corpo(h)
                if not isinstance(doc, dict) or set(doc) != {"dominios"}:
                    raise Erro(400, "informe somente a lista de domínios")
                return {"projeto_id": pid, "dominios": e.definir_dominios_navegador_projeto(pid, doc["dominios"])}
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
        if len(p) == 2 and p[1] == "inicial" and metodo == "POST":
            _corpo(h)
            c, nova = e.conversa_inicial()
            return (201 if nova else 200), {**c, "nova": nova}
        cid = _id(p[1], "conversa")
        if len(p) == 2:
            if metodo == "GET":
                return e.conversa(cid)
            if metodo == "PUT":
                e.atualizar_conversa(cid, _corpo(h), origem="opcoes")
                return e.conversa(cid)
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
        if sub == "navegador" and len(p) == 3 and metodo == "GET":
            dominios = e.dominios_navegador_por_escopo(cid)
            return {"conversa_id": cid, "estado": "indisponivel", "dominios": dominios,
                    "dominios_autorizados": sorted(set(dominios["conversa"]) | set(dominios["projeto"]))}
        if sub == "navegador" and len(p) == 4 and p[3] == "dominio" and metodo == "POST":
            doc = _corpo(h)
            if not isinstance(doc, dict) or set(doc) != {"dominios"}:
                raise Erro(400, "informe somente a lista de domínios")
            return {"conversa_id": cid, "dominios": e.definir_dominios_navegador(cid, doc["dominios"])}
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
            try:
                sup, novo = h.ponte.supervisora.criar(cid, _corpo(h))
            except Erro as err:
                if err.tipo == "supervisao_invalida" or str(err.tipo).startswith("local_"):
                    raise Erro(err.codigo, alfred_avisos.aviso(err.msg)["texto"], err.tipo)
                raise
            if novo:
                ex.despachar(e.turno(sup["turno_id"]))
            return (202 if novo else 200), {**sup, "novo": novo}
        if sub == "supervisoes" and len(p) == 3 and metodo == "GET":
            return {"object": "list", "data": h.ponte.supervisora.da_conversa(cid)}
        if sub == "ajustes" and metodo == "GET":
            return {"object": "list", "data": e.ajustes(cid)}
        if sub == "dicas" and metodo == "GET":
            return {"object": "list", "data": dicas(h.ponte, e, e.conversa(cid))}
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
                    doc.pop("pai", None)
                    conv = e.conversa(cid)
                    texto = doc.get("texto") if isinstance(doc.get("texto"), str) else ""
                    comum = (doc.get("tipo") != "consulta" and texto.strip() and not texto.lstrip().startswith("/")
                             and not alfred_atalhos.interpretar(texto))
                    oferta = False
                    if conv["supervisora"].get("ligada") and comum:
                        if alfred_atalhos.e_tarefa(texto):
                            # Supervisora ligada + tarefa delegável: delegada com critérios padrão e o juiz escolhido.
                            try:
                                sup, novo = h.ponte.supervisora.criar(cid, {
                                    "command_id": doc.get("command_id"), "objetivo": texto,
                                    "criterios": CRITERIOS_PADRAO, "trabalhador": doc.get("destino") or conv["destino"],
                                    "juiz": conv["supervisora"].get("juiz") or "auto",
                                    "perfil": conv["supervisora"].get("perfil") or "padrao",
                                    "modelo_juiz_local": conv["supervisora"].get("modelo_juiz_local")})
                            except Erro as err:
                                if err.tipo != "supervisao_invalida" and not str(err.tipo).startswith("local_"):
                                    raise
                                # 2.3.1: configuração inválida detectada antes da 1ª chamada: a supervisão nem
                                # começa; o turno explica (em português) e oferece as saídas.
                                t, novo = e.criar_turno(cid, {**doc, "tipo": "supervisao"})
                                if novo:
                                    e.concluir_turno(t["id"], estado="falhou", erro=err.msg,
                                                     trabalho={"supervisao_previa": True, "tentou_executar": False})
                                return (202 if novo else 200), {**e.turno(t["id"]), "novo": novo}
                            if novo:
                                ex.despachar(e.turno(sup["turno_id"]))
                            return (202 if novo else 200), {**e.turno(sup["turno_id"]), "novo": novo}
                        oferta = True  # 2.3.1: na dúvida responde direto e oferece delegar
                    t, novo = e.criar_turno(cid, doc)
                    if novo:
                        if oferta:
                            e.atualizar_trabalho(t["id"], oferta_delegar=True)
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
                if len(p) == 5 and p[4] == "julgar" and metodo == "POST":
                    filho, novo = ex.criar_julgamento(cid, tid, _corpo(h))
                    if novo:
                        ex.despachar(filho)
                    return (202 if novo else 200), {**filho, "novo": novo}
                if len(p) == 5 and p[4] == "continuar-limite" and metodo == "POST":
                    doc = _corpo(h)
                    filho, novo, anexos = e.continuar_limite(cid, tid, doc.get("command_id"))
                    if novo:
                        ex.despachar(filho, anexos)
                    return (202 if novo else 200), {**e.turno(filho["id"]), "novo": novo}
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
                escopo = "global" if doc.get("escopo") == "global" else _escopo(e, {k: [v] for k, v in (("projeto", doc.get("projeto_id")),
                                                          ("conversa", doc.get("conversa_id"))) if v})
                if not escopo:
                    raise Erro(400, "informe projeto_id ou conversa_id")
                conv = doc.get("conversa_id") if escopo.startswith("avulsa:") else None
                return 201, e.lembrar(escopo=escopo, tipo=doc.get("tipo") or "fato", texto=doc.get("texto"),
                                      fonte={"papel": "usuario", "manual": True}, conversa_id=conv)
        if len(p) == 3 and p[2] == "resolver" and metodo == "POST":
            if not RE_MEM.match(p[1]):
                raise Erro(400, "id de memória inválido")
            doc = _corpo(h)
            if not isinstance(doc, dict):
                raise Erro(400, "corpo deve ser objeto")
            return e.resolver_memoria(int(p[1]), doc.get("acao"))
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
    if raiz == "modelos" and len(p) == 1 and metodo == "GET":
        return opcoes_de_modelo(h.ponte, e)
    if raiz == "preferencias":
        if metodo == "GET":
            return {"object": "alfred.preferencias", "regime_padrao": e.pref("regime_padrao", ap.REGIME_PADRAO),
                    "ultima_pasta": e.pref("ultima_pasta"), "regimes": list(ap.REGIMES)}
        if metodo == "PUT":
            doc = _corpo(h)
            if "regime_padrao" in doc:
                if doc["regime_padrao"] not in ap.REGIMES:
                    raise Erro(400, f"regime_padrao deve ser um de {ap.REGIMES}")
                e.definir_pref("regime_padrao", doc["regime_padrao"])
            return {"object": "alfred.preferencias", "regime_padrao": e.pref("regime_padrao", ap.REGIME_PADRAO),
                    "ultima_pasta": e.pref("ultima_pasta"), "regimes": list(ap.REGIMES)}
        return None
    if raiz == "dicas" and len(p) == 2 and metodo == "POST":
        if p[1] not in DICAS:
            raise Erro(404, "dica desconhecida", "not_found")
        doc = _corpo(h)
        acao = doc.get("acao")
        if acao not in ("dispensar", "aceitar", "recusar"):
            raise Erro(400, "acao deve ser dispensar, aceitar ou recusar")
        e.definir_pref("dica:" + p[1], {"dispensar": "dispensada", "aceitar": "aceita", "recusar": "recusada"}[acao])
        return {"object": "alfred.dica", "id": p[1], "estado": e.pref("dica:" + p[1])}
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
    if _q(consulta, "escopo") == "global":
        return "global"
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

    return ponte.fundo.iniciar(corpo)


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


# ------------------------------------------------------------- dicas (A1: descoberta progressiva)
DICAS = {
    "aviso_regime": "O padrão agora é o modo Livre: o Alfred executa direto na pasta, sem pedir aprovação. Suas "
                    "conversas antigas continuam no modo Protegido. Troque quando quiser em Opções → Modo ou com /modo.",
    "orcamento_liberado": "Limites antigos sem origem explícita foram liberados. Se quiser, defina chamadas, tempo e gasto em Opções → Custo.",
    "orcamento_origem_desconhecida": "A origem de parte dos limites anteriores não foi registrada. Confira chamadas, tempo e gasto em Opções → Custo.",
    "orcamento_migracao_falhou": "Não foi possível concluir a migração dos limites antigos. Confira chamadas, tempo e gasto em Opções → Custo e reinicie o Alfred.",
    "skills": "Esta pasta tem instruções ou skills (AGENTS.md, SKILL.md). Elas nascem desligadas: ligue as que quiser "
              "em Opções → Skills e agentes.",
    "sandbox": "Comandos estão rodando direto na sua pasta. Se preferir isolar (sem rede, sem tocar o sistema), "
               "ligue o sandbox com um toque.",
    "supervisora": "Pedido com vários critérios? A IA supervisora delega, confere cada critério com outro modelo "
                   "e devolve só quando passar.",
    "rag": "Este projeto está indexado e há um modelo de embedding local: ligue o RAG para buscar por significado, "
           "com citações.",
    "projeto": "Esta conversa está crescendo nesta pasta. Transforme num projeto para guardar memória, índice e "
               "conversas juntos.",
}


def _estado_dica(e, did):
    return e.pref("dica:" + did)


def dicas(ponte, e, conv):
    """Dicas curtas e dispensáveis, uma vez por recurso (nunca repetem depois de dispensadas ou recusadas);
    nunca bloqueiam o envio. A primeira conversa em que aparecem é a única onde voltam a aparecer."""
    out = []
    cid = conv["id"]

    # Um arquivo antigo que omitia os campos herdava limites do contrato anterior.
    # Valores gravados são preservados: sua origem (padrão ou escolha) é ambígua.
    if e.pref("migracao:orcamento_ausente") is None:
        try:
            h = ponte.harness_http()
            doc = h.local.harness_doc() if not getattr(h.cfg, "harness_config", "") else None
            omitidos = isinstance(doc, dict) and any(k not in doc for k in ("max_calls", "total_budget_s"))
            padrao_existente = doc is None and os.path.isfile(h.local.arq_app) and not getattr(h.cfg, "harness_config", "")
            if omitidos or padrao_existente:
                e.definir_pref("dica:orcamento_liberado", "pendente")
            e.definir_pref("migracao:orcamento_ausente", True)
        except Exception:  # noqa: BLE001 — não impedir a conversa se a configuração estiver indisponível
            pass

    # A decisão do operador libera valores legados sem origem explícita.
    # A migração do arquivo ocorre antes de carregar o harness; a dica é única.
    if e.pref("migracao:orcamento_ambiguo_liberado_v1") is None:
        try:
            h = ponte.harness_http()
            if not getattr(h.cfg, "harness_config", ""):
                with open(os.path.join(h.local.pasta, "migracao-limites-legados.json"), encoding="utf-8") as f:
                    marcador = json.load(f)
                if isinstance(marcador, dict) and marcador.get("versao") == 1 and marcador.get("estado") == "concluida":
                    with e.lock:
                        e.db.execute("BEGIN IMMEDIATE")
                        try:
                            existe = e.db.execute("SELECT 1 FROM preferencias WHERE chave=?",
                                                  ("migracao:orcamento_ambiguo_liberado_v1",)).fetchone()
                            if existe is None:
                                valores = [("dica:orcamento_origem_desconhecida", "dispensada"),
                                           ("migracao:orcamento_ambiguo_liberado_v1", True)]
                                if marcador.get("alterados"):
                                    valores.append(("dica:orcamento_liberado", "pendente"))
                                for chave, valor in valores:
                                    e.db.execute("INSERT OR REPLACE INTO preferencias VALUES (?,?,?)",
                                                 (chave, json.dumps(valor), time.time()))
                            e.db.execute("COMMIT")
                        except Exception:
                            e.db.execute("ROLLBACK")
                            raise
        except Exception:  # noqa: BLE001 — não impedir a conversa nem marcar uma migração incompleta
            pass

    try:
        if (getattr(ponte.harness_http(), "migracao_limites_erro", False) and
                _estado_dica(e, "orcamento_migracao_falhou") not in ("dispensada", "aceita", "recusada")):
            out.append({"id": "orcamento_migracao_falhou", "texto": DICAS["orcamento_migracao_falhou"], "aviso": True})
    except Exception:  # noqa: BLE001 — aviso não impede conversa
        pass

    turnos_ = conv.get("turnos") or []
    ultimo_ = next((t for t in reversed(turnos_) if t["tipo"] != "comando"), None)
    vitoria = bool(ultimo_ and ultimo_["tipo"] == "agente" and ultimo_["estado"] == "concluido")

    def oferecer(did, **extra):
        if vitoria:
            return  # 2.3.4: nada de banner logo depois de uma tarefa bem-sucedida; volta num momento neutro
        est = _estado_dica(e, did)
        if est in ("dispensada", "aceita", "recusada"):
            return
        if isinstance(est, dict) and est.get("conversa") != cid:
            return  # já foi mostrada em outra conversa: não persegue a pessoa
        if est is None or est == "pendente":
            e.definir_pref("dica:" + did, {"conversa": cid, "desde": time.time()} if est is None else est)
        out.append({"id": did, "texto": DICAS[did], **extra})

    if _estado_dica(e, "aviso_regime") == "pendente":
        out.append({"id": "aviso_regime", "texto": DICAS["aviso_regime"], "aviso": True})
    if _estado_dica(e, "orcamento_liberado") == "pendente":
        out.append({"id": "orcamento_liberado", "texto": DICAS["orcamento_liberado"], "aviso": True})
    if not vitoria and _estado_dica(e, "orcamento_origem_desconhecida") == "pendente":
        out.append({"id": "orcamento_origem_desconhecida", "texto": DICAS["orcamento_origem_desconhecida"], "aviso": True})
    turnos = conv.get("turnos") or []
    if turnos and not conv.get("sandbox") and any(any(x.get("onde") == "pasta" for x in
                                                      (t.get("trabalho") or {}).get("terminal", [])) for t in turnos):
        oferecer("sandbox", acao={"rotulo": "Ligar sandbox", "conversa": {"sandbox": True}})
    pasta = conv.get("pasta_efetiva")
    if pasta and turnos and os.path.isdir(pasta):
        sinais = [n for n in ("AGENTS.md", "CLAUDE.md", "ALFRED.md", ".agents/skills", ".claude/skills")
                  if os.path.exists(os.path.join(pasta, n))]
        if sinais:
            oferecer("skills", acao={"rotulo": "Ver skills", "tela": "skills"}, sinais=sinais)
    ultimo = next((t for t in reversed(turnos) if t["tipo"] != "comando"), None)
    if ultimo and not conv["supervisora"].get("ligada"):
        itens = [l for l in ultimo["pedido"].splitlines() if re.match(r"^\s*(?:[-*•]|\d+[.)])\s+\S", l)]
        if len(itens) >= 2:
            oferecer("supervisora", acao={"rotulo": "Ligar supervisora", "conversa": {
                "supervisora": {"ligada": True, "juiz": "auto"}}})
    if conv.get("projeto_id"):
        try:
            proj = e.projeto(conv["projeto_id"])
        except Erro:
            proj = None
        rag = getattr(ponte, "rag", None)
        if proj and proj["indexacao"] and not proj["embeddings"] and rag is not None:
            try:
                det = rag.detectar()
            except Exception:  # noqa: BLE001
                det = {"disponivel": False}
            if det.get("disponivel"):
                oferecer("rag", acao={"rotulo": "Ligar RAG", "comando": "/rag on"})
    elif len([t for t in turnos if t["tipo"] != "comando"]) >= 3 and pasta and \
            os.path.realpath(pasta) != os.path.realpath(os.path.expanduser("~")):
        oferecer("projeto", acao={"rotulo": "Virar projeto", "comando": "/projeto"})
    # Uma sugestão por vez (o aviso de atualização é à parte): descoberta, não enxurrada.
    avisos = [d for d in out if d.get("aviso")]
    return avisos + [d for d in out if not d.get("aviso")][:1]
