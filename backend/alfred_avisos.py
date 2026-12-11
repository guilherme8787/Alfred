# alfred_avisos.py — 2.3.1: erro em linguagem de gente.
#
# Nenhum erro cru chega à conversa. Cada falha vira uma frase curta em português (o que aconteceu e o que
# a pessoa pode fazer) com botões de saída; o texto técnico continua no campo `erro` do turno, que a
# interface mostra recolhido em Detalhes. Determinístico, sem modelo: casa padrões do texto técnico.
import re

# Modelo de conversa pequeno sugerido quando não há nenhum (a pessoa baixa; o app nunca instala nada sozinho).
COMANDO_BAIXAR_MODELO = "ollama pull ministral-3"

NOMES = {"claude": "Claude", "codex": "Codex", "local": "Só local", "auto": "Automático"}

TENTAR = {"id": "tentar", "rotulo": "Tentar de novo"}
OPCOES = {"id": "opcoes", "rotulo": "Abrir Opções"}


def _destino(para, rotulo=None):
    return {"id": f"destino_{para}", "rotulo": rotulo or f"Usar {NOMES[para]}", "conversa": {"destino": para}}


def _sem(texto, *saidas, tipo, comando=None):
    out = {"tipo": tipo, "texto": texto, "saidas": [s for s in saidas if s]}
    if comando:
        out["comando"] = comando
    return out


def _aviso_retomada(r, erro="", permite_liberar=True):
    """2.3.3: tarefa do agente que parou num passo. Nada recomeça do zero: "Tentar de novo" continua do passo que
    falhou; as outras saídas são as reais para a causa (destino com custo, pasta, permissão, pular, encerrar)."""
    pid, n, expl = r.get("plano_id"), r.get("passo"), r.get("explicacao") or {}
    feitos = r.get("feitos") or []
    guardado = f" Os passos já feitos ({', '.join(map(str, feitos))}) ficaram guardados." if feitos else ""

    def ret(**k):
        return {"plano_id": pid, **k} if pid else None
    tentar = ({"id": "tentar", "rotulo": f"Tentar de novo (do passo {n})" if n else "Tentar de novo",
               "retomar": ret()} if pid else TENTAR)
    saidas, comando = [], None
    if expl.get("tipo") in ("permissao", "caminho", "fora_da_pasta"):
        tipo = "permissao" if expl.get("tipo") != "fora_da_pasta" else "fora_da_pasta"
        texto = expl.get("texto", "Não consegui acessar um caminho.") + guardado + (
            " Escolha outra pasta, ajuste a permissão ou continue sem este passo." if r.get("pular") else
            " Escolha outra pasta ou ajuste a permissão; depois é só tentar de novo.")
        comando = expl.get("comando")
        if r.get("pasta_sugerida"):
            saidas.append({"id": "pasta_sugerida", "rotulo": f"Usar {r['pasta_sugerida']} como pasta e continuar",
                           "conversa": {"pasta": r["pasta_sugerida"]}, "retomar": ret()})
        saidas.append({"id": "pasta", "rotulo": "Escolher outra pasta", **({"retomar": ret()} if pid else {})})
        saidas.append(tentar)
        if r.get("pular") and pid:
            saidas.append({"id": "pular", "rotulo": "Continuar sem este passo", "retomar": ret(pular=True)})
    elif r.get("falha") == "formato":
        tipo = "formato"
        texto = (f"O passo {n} não conseguiu gerar os arquivos: o modelo respondeu num formato que não deu para usar, "
                 f"mesmo depois de {r.get('tentativas') or 3} tentativas com correção.{guardado} Dá para continuar deste "
                 "passo, com o mesmo modelo ou com outro.")
        saidas.append(tentar)
    elif r.get("falha") == "recusa":
        tipo = "recusa"
        texto = (f"O provedor recusou o passo {n}.{guardado} Você pode fazer só este passo com outro destino ou "
                 "encerrar a tarefa.")
    elif r.get("falha") == "ia_externa":
        tipo = "ia_externa"
        texto = (f"O passo {n} abriria outra ferramenta de IA, que pode usar um modelo fora do computador — e esta "
                 f"conversa está em Só local, então nada rodou.{guardado} Você escolhe: rodar mesmo assim (o custo dessa "
                 "ferramenta é desconhecido), continuar sem este passo ou encerrar.")
        if pid:
            saidas.append({"id": "autorizar_ia", "externo": True,
                           "rotulo": "Rodar mesmo assim (pode sair do computador; custo desconhecido)",
                           "retomar": ret(autorizar_ia=True)})
            saidas.append({"id": "pular", "rotulo": "Continuar sem este passo", "retomar": ret(pular=True)})
    elif r.get("falha") == "orcamento":
        tipo = "limite_gasto"
        lim = r.get("limite") or {}
        ch, tp = lim.get("chamadas") or [None, None], lim.get("tempo_s") or [None, None]
        custo = lim.get("custo_usd") or [None, None]
        if ch[1] and ch[0] is not None and ch[0] >= ch[1]:
            qual = f"o limite de chamadas desta conversa acabou ({ch[0]} de {ch[1]})"
            onde = "em Opções → Configurações → Harness, \"Chamadas por conversa\""
        elif ch[1] and ch[0] is not None and ch[0] >= ch[1] - 1:
            qual = f"o limite de chamadas desta conversa está próximo ({ch[0]} de {ch[1]})"
            onde = "em Opções → Configurações → Harness, \"Chamadas por conversa\""
        elif tp[1] and tp[0] is not None and tp[0] >= tp[1] * 0.9:
            estado = "acabou" if tp[0] >= tp[1] else "está próximo do fim"
            qual = f"o tempo de modelo desta conversa {estado} ({tp[0]} de {tp[1]} s)"
            onde = "em Opções → Configurações → Harness, \"Tempo por conversa (s)\""
        elif custo[1] is not None and custo[0] is not None and custo[0] >= custo[1] * 0.9:
            qual = f"o limite de gasto desta conversa está próximo (US$ {custo[0]:.4f} conhecidos de US$ {custo[1]:.4f})"
            onde = "em Opções → Configurações → Harness, \"US$ por conversa\""
        else:
            qual = "o limite de chamadas ou de tempo desta conversa acabou"
            onde = "em Opções → Configurações → Harness"
        texto = (f"A tarefa parou no passo {n}: {qual}, então nada mais foi enviado.{guardado} Aumente o limite "
                 f"{onde} e tente de novo deste passo, ou encerre a tarefa.")
        if pid and permite_liberar:
            saidas.append({"id": "liberar_limite", "rotulo": "Remover limite e continuar", "retomar": ret(liberar_limite=True)})
        saidas += [OPCOES, tentar]
    else:
        # Em "Só local" o harness acrescenta "frontier desligado… nada foi enviado" a qualquer falha local: é nota,
        # não a causa — a causa (tempo, memória, Ollama parado…) é o que sobra.
        limpo = re.sub(r"unavailable: frontier desligado[^;]*;?\s*", "", erro or "").strip()
        base = aviso(limpo) if limpo else {}
        especifico = base.get("tipo") not in (None, "generico", "interno")
        tipo = base["tipo"] if especifico else "passo"
        comando = base.get("comando")
        texto = (f"A tarefa parou no passo {n}." if n else "A tarefa parou antes de terminar.") + (
            " " + base["texto"] if especifico else "") + guardado + \
            " Dá para continuar de onde parou; o detalhe técnico está em Detalhes."
        saidas.append(tentar)
    for alt in r.get("alternativas") or []:
        if pid:
            saidas.append({"id": f"retomar_{alt['destino']}", "externo": bool(alt.get("externo")),
                           "rotulo": f"Fazer este passo com {alt['rotulo']} ({alt['custo']})",
                           "retomar": ret(destino=alt["destino"])})
    if pid:
        saidas.append({"id": "encerrar", "rotulo": "Encerrar a tarefa", "retomar": ret(encerrar=True)})
    return _sem(texto, *saidas, tipo=tipo, comando=comando)


def aviso(erro, turno=None, conv=None):
    """{tipo, texto, saidas[, comando]} para um erro técnico. `turno`/`conv` dão contexto (destino, supervisão)."""
    e = str(erro or "")
    b = e.lower()
    turno = turno or {}
    trab = turno.get("trabalho") if isinstance(turno.get("trabalho"), dict) else {}
    if trab.get("retomada"):
        return _aviso_retomada(trab["retomada"], e, not turno.get("preset"))
    # A nota sobre frontier é apenas contexto; não é a causa de uma falha local.
    b = re.sub(r"unavailable: frontier desligado[^;]*;?\s*(?:nada foi enviado;?\s*)?", "", b)
    causa = trab.get("causa_erro")
    # Resultados antigos não têm causa estruturada; reconheça os códigos explícitos
    # antes dos textos de diagnóstico ou do destino escolhido.
    if not causa:
        causa = next((c for c in ("budget_exhausted", "timeout") if re.search(r"\b" + c + r"\b", b)), None)
    navegador = {
        "sem_navegador": ("Não encontrei um navegador compatível neste computador. Configure um navegador e tente de novo.", OPCOES, TENTAR),
        "navegador_bloqueado_modo": ("A navegação externa está bloqueada pelo modo de privacidade desta conversa.", OPCOES),
        "dominio_bloqueado": ("Este domínio não está autorizado ou aponta para uma rede bloqueada.", OPCOES),
        "login_necessario": ("O site precisa de login. Continue na janela do navegador para entrar pessoalmente.",),
        "captcha_detectado": ("O site pediu uma verificação. Conclua-a pessoalmente na janela do navegador.",),
        "navegador_ocupado": ("O navegador desta conversa já está em uso. Aguarde e tente de novo.", TENTAR),
    }
    if causa in navegador:
        texto, *saidas = navegador[causa]
        return _sem(texto, *saidas, tipo=causa)
    if causa == "budget_exhausted":
        return _sem("O limite desta conversa foi atingido. Aumente ou remova o limite em Opções para continuar.",
                    {"id": "continuar_limite", "rotulo": "Remover limite e continuar"} if trab.get("tentou_executar") is False and not turno.get("preset") else None,
                    OPCOES, tipo="limite_gasto")
    if causa == "timeout":
        return _sem("A resposta demorou demais e foi interrompida. Tente de novo ou troque o destino.",
                    TENTAR, OPCOES, tipo="tempo")
    if causa == "runtime_unavailable":
        return _sem("O runtime local não está respondendo. Abra o Ollama e tente de novo ou troque o destino.",
                    TENTAR, OPCOES, tipo="sem_ollama", comando="ollama serve")
    if causa == "unavailable":
        return _sem("O serviço necessário não está disponível. Confira se o programa está em execução, tente de novo ou troque o destino.",
                    TENTAR, OPCOES, tipo="indisponivel")
    if causa == "model_not_found":
        return _sem("O modelo escolhido não foi encontrado ou aceito pelo provedor. Escolha outro modelo em Opções.",
                    OPCOES, tipo="modelo_inexistente")
    if causa == "auth_failed":
        return _sem("O provedor pediu autenticação. Entre na conta pelo diagnóstico e tente de novo.",
                    OPCOES, TENTAR, tipo="login")
    if causa == "rate_limit":
        return _sem("O serviço está ocupado agora. Espere um pouco e tente de novo.", TENTAR, tipo="ocupado")
    if causa == "resource_exhausted":
        return _sem("Não há recursos livres suficientes para executar o modelo. Feche outros programas e tente de novo.",
                    TENTAR, OPCOES, tipo="sem_memoria")
    if "permissão negada" in b or "permissionerror" in b or "permission denied" in b:
        return _sem("Não consegui acessar um arquivo ou pasta por falta de permissão. Escolha outra pasta ou ajuste "
                    "a permissão e tente de novo; o caminho está em Detalhes.", {"id": "pasta", "rotulo":
                                                                                 "Escolher outra pasta"}, TENTAR,
                    tipo="permissao")
    destino = (conv or {}).get("destino") or turno.get("destino") or "auto"
    sup = turno.get("tipo") == "supervisao"
    desligar_sup = {"id": "supervisora_off", "rotulo": "Desligar a supervisora",
                    "conversa": {"supervisora": {"ligada": False, "juiz": "auto"}}} if sup else None
    trocar = _destino("auto", "Usar Automático") if destino == "local" else None
    m = re.search(r"modelo local escolhido '([^']+)'", e)
    if m:
        return _sem(f"O modelo local escolhido ({m.group(1)}) não está instalado no Ollama. Escolha outro modelo "
                    "local (ou o automático) e envie de novo.", OPCOES, trocar, tipo="modelo_inexistente")
    m = re.search(r"(\w+) falhou com o modelo escolhido '([^']+)'", e)
    if m and re.search(r"model(?:o)? (?:not found|não encontrado|inválido|recusado)|unknown model", b):
        return _sem(f"O {m.group(1).capitalize()} não aceitou o modelo '{m.group(2)}'. Escolha outro modelo (ou o "
                    "padrão) no seletor ao lado do destino e envie de novo.", OPCOES, TENTAR, tipo="modelo_recusado")
    if "não respondeu em" in b or ("ollama" in b and ("não responde" in b or "indisponível" in b or "connection" in b or "recusad" in b)):
        return _sem("O Ollama não está respondendo, então o modelo local não pode conversar agora. Abra o Ollama "
                    "(no terminal: ollama serve) e tente de novo, ou troque o destino.", TENTAR, trocar, desligar_sup,
                    tipo="sem_ollama", comando="ollama serve")
    if "nenhum runtime local" in b:
        return _sem("O runtime local não está configurado ou disponível. Abra o Ollama e tente de novo.",
                    TENTAR, trocar, tipo="sem_ollama", comando="ollama serve")
    if "nenhum modelo compatível" in b or "memória estimada desconhecida" in b:
        return _sem("Nenhum modelo local disponível atendeu aos requisitos de execução. Confira os modelos e a memória em Opções.",
                    OPCOES, TENTAR, tipo="sem_modelo")
    if "nenhum modelo local de conversa" in b or "nenhum runtime/modelo local" in b:
        return _sem("Não há um modelo local pronto para conversar neste computador. Para baixar um, rode no "
                    f"terminal: {COMANDO_BAIXAR_MODELO} — depois envie de novo. Ou troque o destino.",
                    TENTAR, trocar, desligar_sup, tipo="sem_modelo", comando=COMANDO_BAIXAR_MODELO)
    if "resource_exhausted" in b or "memória livre" in b or "não cabe" in b or "out of memory" in b:
        return _sem("O modelo local não coube na memória livre agora. Feche outros programas ou escolha um modelo "
                    "menor (ou o automático) e tente de novo.", TENTAR, OPCOES, trocar, tipo="sem_memoria")
    if "teto desta conversa" in b or "budget" in b or "orçamento" in b or "insufficient_quota" in b:
        return _sem("O limite de chamadas ou de gasto desta conversa foi atingido, então nada mais foi enviado. "
                    "Aumente ou tire o limite em Opções → Custo, ou comece uma conversa nova.", OPCOES,
                    {"id": "continuar_limite", "rotulo": "Remover limite e continuar"}
                    if trab.get("tentou_executar") is False and not turno.get("preset") and ("budget_exhausted" in b or "teto desta conversa" in b) else None,
                    desligar_sup,
                    tipo="limite_gasto")
    if "só local" in b or "frontier desligado" in b or "privacy_mode" in b or "modo privado" in b or \
            "privado" in b or "offline" in b:
        return _sem("Esta conversa não envia nada para fora do seu computador (Só local ou modo privado), e o pedido "
                    "precisava de um modelo externo. Nada foi enviado. Use o modelo local ou troque o destino.",
                    _destino("local", "Usar Só local") if destino != "local" else None,
                    _destino("auto", "Usar Automático") if destino == "local" else None, desligar_sup,
                    tipo="externo_bloqueado")
    if "supervisao_invalida" in b:
        quem = re.search(r"o (trabalhador|juiz) \((\w+)\) não está instalado", e)
        texto = (f"A supervisora não pôde começar: o {quem.group(1)} ({quem.group(2).capitalize()}) não está "
                 "instalado neste computador." if quem else
                 "A supervisora não pôde começar com esta combinação de destino e juiz.")
        return _sem(texto + " Nada foi enviado. Desligue a supervisora ou troque o destino.",
                    desligar_sup or {"id": "supervisora_off", "rotulo": "Desligar a supervisora",
                                     "conversa": {"supervisora": {"ligada": False, "juiz": "auto"}}},
                    OPCOES, tipo="supervisao_invalida")
    if "credit balance" in b or "crédito" in b or "billing" in b:
        return _sem("A conta do provedor está sem créditos. Recarregue a conta ou use outro destino.",
                    _destino("local", "Usar Só local") if destino != "local" else None, OPCOES, tipo="sem_credito")
    if "login" in b or "auth" in b or "não autenticado" in b or "unauthorized" in b:
        return _sem("O provedor pediu login. Entre na conta pelo diagnóstico (Opções → Provedores) e tente de novo.",
                    OPCOES, TENTAR, tipo="login")
    if "não está instalado" in b or "not found" in b and "cli" in b or "executável" in b:
        return _sem("O programa desse provedor não está instalado neste computador. Instale-o ou troque o destino.",
                    OPCOES, _destino("local", "Usar Só local") if destino != "local" else None, tipo="cli_ausente")
    if "timeout" in b or "deadline" in b or "demorou" in b or "tempo" in b and "esgot" in b:
        return _sem("A resposta demorou demais e foi interrompida. Tente de novo; se repetir, use um pedido menor "
                    "ou outro destino.", TENTAR, trocar, tipo="tempo")
    if "rate" in b or "429" in b or "busy" in b or "ocupado" in b:
        return _sem("O serviço está ocupado agora. Espere um pouco e tente de novo.", TENTAR, tipo="ocupado")
    if "fora do diretório" in b or "fora da pasta" in b:
        return _sem("O pedido tentou mexer fora da pasta desta conversa, e isso foi bloqueado. Ajuste o pedido ou a "
                    "pasta em Opções.", OPCOES, tipo="fora_da_pasta")
    if "falha interna" in b:
        return _sem("Algo deu errado aqui dentro do Alfred. Tente de novo; o detalhe ficou em Detalhes.", TENTAR,
                    tipo="interno")
    if "recusou" in b:
        return _sem("O provedor recusou o pedido. Reformule ou troque o destino.", TENTAR, OPCOES, tipo="recusa")
    return _sem("Não consegui responder desta vez. Tente de novo; o detalhe técnico está em Detalhes.", TENTAR,
                trocar, desligar_sup, tipo="generico")


def no_turno(t, conv=None):
    """Acrescenta `aviso` a um turno que falhou (o campo `erro` técnico fica para Detalhes)."""
    if t.get("estado") == "falhou" and t.get("erro"):
        t["aviso"] = aviso(t["erro"], t, conv)
    return t


__all__ = ["aviso", "no_turno"]
