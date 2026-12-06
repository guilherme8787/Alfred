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


def aviso(erro, turno=None, conv=None):
    """{tipo, texto, saidas[, comando]} para um erro técnico. `turno`/`conv` dão contexto (destino, supervisão)."""
    e = str(erro or "")
    b = e.lower()
    turno = turno or {}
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
    if m:
        return _sem(f"O {m.group(1).capitalize()} não aceitou o modelo '{m.group(2)}'. Escolha outro modelo (ou o "
                    "padrão) no seletor ao lado do destino e envie de novo.", OPCOES, TENTAR, tipo="modelo_recusado")
    if "não respondeu em" in b or ("ollama" in b and ("indisponível" in b or "connection" in b or "recusad" in b)):
        return _sem("O Ollama não está respondendo, então o modelo local não pode conversar agora. Abra o Ollama "
                    "(no terminal: ollama serve) e tente de novo, ou troque o destino.", TENTAR, trocar, desligar_sup,
                    tipo="sem_ollama", comando="ollama serve")
    if ("nenhum modelo local de conversa" in b or "nenhum modelo compatível" in b or "nenhum runtime local" in b
            or "memória estimada desconhecida" in b):
        return _sem("Não há um modelo local pronto para conversar neste computador. Para baixar um, rode no "
                    f"terminal: {COMANDO_BAIXAR_MODELO} — depois envie de novo. Ou troque o destino.",
                    TENTAR, trocar, desligar_sup, tipo="sem_modelo", comando=COMANDO_BAIXAR_MODELO)
    if "resource_exhausted" in b or "memória livre" in b or "não cabe" in b or "out of memory" in b:
        return _sem("O modelo local não coube na memória livre agora. Feche outros programas ou escolha um modelo "
                    "menor (ou o automático) e tente de novo.", TENTAR, OPCOES, trocar, tipo="sem_memoria")
    if "teto desta conversa" in b or "budget" in b or "orçamento" in b or "insufficient_quota" in b:
        return _sem("O limite de chamadas ou de gasto desta conversa foi atingido, então nada mais foi enviado. "
                    "Aumente ou tire o limite em Opções → Custo, ou comece uma conversa nova.", OPCOES,
                    _destino("local", "Usar Só local") if destino != "local" else None, desligar_sup,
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
