# alfred_atalhos.py — Fase S: atalhos da conversa e classificação local de pedidos.
#
# * interpretar(texto): pedidos curtos em linguagem natural que equivalem a um comando / ("liga o
#   sandbox", "usa o claude", "desfaz isso"...). Só casa a mensagem inteira (âncoras), para nunca
#   sequestrar um pedido de verdade; o resultado é o mesmo comando /, com o mesmo registro.
# * parece_acao(texto): o pedido pede para MEXER em algo (criar/editar/rodar)? No Livre isso vira turno
#   de agente; perguntas e textos viram consulta. Heurística local, determinística, sem modelo.
# * e_pergunta(texto) / e_tarefa(texto) (2.3.1): pergunta e conversa comum são respondidas direto; só tarefa
#   delegável (produzir, corrigir, revisar) vai para a supervisora ou o agente. Na dúvida, é conversa.
# * comando_destrutivo / comando_de_consulta: proteção contra acidente (Livre) e "comandos de consulta
#   automáticos" (Equilibrado).
import os
import re
import shlex

_I = re.I | re.S

_PASTA = re.compile(r"^\s*(?:por favor,?\s*)?(?:troc[ae]|mud[ae]|us[ae]|abr[ae]|v[aá]|trabalh[ae])\s+"
                    r"(?:(?:a|de|na|para a|pra)\s+)?(?:pasta|diret[oó]rio)\s*(?:para|pra|em|:)?\s+(\S.*?)\s*\.?\s*$", _I)
_PASTA2 = re.compile(r"^\s*(?:trabalh[ae]|v[aá])\s+(?:em|na pasta|para|pra)\s+([~/]\S*)\s*\.?\s*$", _I)
_MODELOS = {"claude": "claude", "codex": "codex", "local": "local", "modelo local": "local", "só local": "local",
            "so local": "local", "somente local": "local", "automático": "auto", "automatico": "auto", "auto": "auto"}
_MODELO = re.compile(r"^\s*(?:por favor,?\s*)?(?:us[ae]|troc[ae]\s+(?:para|pra|pro)|mud[ae]\s+(?:para|pra|pro)|"
                     r"pass[ae]\s+(?:para|pra|pro)|responda\s+com|quero)\s+(?:o\s+|a\s+)?(?:modelo\s+)?"
                     r"(claude|codex|modelo local|s[oó] local|somente local|local|autom[aá]tico|auto)"
                     r"(?:\s+(?:a partir de agora|daqui pra frente|nesta conversa))?\s*\.?\s*$", _I)
_SANDBOX = re.compile(r"^\s*(?:por favor,?\s*)?(liga|ligue|ligar|ativa|ative|ativar|habilita|habilite|"
                      r"desliga|desligue|desligar|desativa|desative|desativar|tira|tire)\s+(?:o\s+)?sandbox"
                      r"(?:\s+(?:nesta conversa|agora))?\s*\.?\s*$", _I)
_MODO = re.compile(r"^\s*(?:por favor,?\s*)?(?:mud[ae]|troc[ae]|pass[ae]|coloc[ae]|us[ae]|v[aá])\s+(?:para|pra|pro|"
                   r"no|em)?\s*(?:o\s+)?modo\s+(livre|equilibrado|protegido)\s*\.?\s*$", _I)
_PROJETO = re.compile(r"^\s*(?:por favor,?\s*)?(?:transform[ae]|vir[ae]|tornar?|fa[zç]a?)\s+(?:isso|isto|esta conversa|"
                      r"essa conversa|a conversa)?\s*(?:num|em um|em|um)\s+projeto(?:\s+(?:chamado|com o nome)\s+(.+?))?"
                      r"\s*\.?\s*$", _I)
_PROJETO2 = re.compile(r"^\s*(?:vira|virar)\s+projeto\s*\.?\s*$", _I)
_DESFAZER = re.compile(r"^\s*(?:por favor,?\s*)?(?:desfa[zç]a?|desfazer|desfaz)\s*(?:isso|isto|a última(?: edição| "
                       r"alteração)?|o último|as alterações|tudo)?\s*[.!]?\s*$", _I)
_SUPERV = re.compile(r"^\s*(?:por favor,?\s*)?(liga|ligue|ativa|ative|desliga|desligue|desativa|desative)\s+(?:a\s+)?"
                     r"(?:ia\s+)?supervisora(?:\s+com\s+(?:o\s+)?juiz\s+(claude|codex|local|auto))?\s*\.?\s*$", _I)
_RAG = re.compile(r"^\s*(?:por favor,?\s*)?(liga|ligue|ativa|ative|desliga|desligue|desativa|desative)\s+(?:o\s+|a\s+)?"
                  r"(?:rag|busca sem[aâ]ntica|embeddings)\s*\.?\s*$", _I)
_SKILLS = re.compile(r"^\s*(?:por favor,?\s*)?(liga|ligue|ativa|ative|desliga|desligue|desativa|desative)\s+(?:as\s+)?"
                     r"skills(?:\s+nesta conversa)?\s*\.?\s*$", _I)
_CUSTO = re.compile(r"^\s*(?:quanto\s+(?:eu\s+)?(?:j[aá]\s+)?gastei(?:\s+hoje)?|qual\s+(?:[eé]\s+)?o\s+gasto(?:\s+de\s+hoje)?|"
                    r"gasto\s+de\s+hoje)\s*\??\s*$", _I)
_JULGAR = re.compile(r"^\s*(?:por favor,?\s*)?(?:julgue|julgar|avalia|avalie|avaliar)\s+"
                     r"(?:(?:a|o)\s+)?(?:(?:[uú]ltima|anterior)\s+resposta|resposta\s+(?:anterior|[uú]ltima))"
                     r"(?:\s+com\s+(?:o\s+)?(claude|codex|(?:modelo\s+)?local))?\s*[.!]?\s*$", _I)
_LIGA = ("liga", "ligue", "ligar", "ativa", "ative", "ativar", "habilita", "habilite")


def interpretar(texto):
    """Comando / equivalente a um pedido curto em linguagem natural, ou None."""
    if not isinstance(texto, str):
        return None
    t = texto.strip()
    if not t or len(t) > 200 or "\n" in t:
        return None
    m = _JULGAR.match(t)
    if m:
        destino = m.group(1)
        return "/julgar" + ((" " + ("local" if "local" in destino.lower() else destino.lower())) if destino else "")
    if _DESFAZER.match(t):
        return "/desfazer"
    m = _PASTA.match(t) or _PASTA2.match(t)
    if m:
        return "/pasta " + m.group(1).strip().strip("\"'`")
    m = _MODELO.match(t)
    if m:
        return "/modelo " + _MODELOS[m.group(1).lower().replace("ó", "ó")]
    m = _SANDBOX.match(t)
    if m:
        return "/sandbox " + ("on" if m.group(1).lower() in _LIGA else "off")
    m = _MODO.match(t)
    if m:
        return "/modo " + m.group(1).lower()
    m = _PROJETO.match(t) or _PROJETO2.match(t)
    if m:
        nome = m.group(1).strip().strip("\"'") if m.groups() and m.group(1) else ""
        return ("/projeto " + nome).strip()
    m = _SUPERV.match(t)
    if m:
        liga = m.group(1).lower() in _LIGA
        return "/supervisora " + ("on" if liga else "off") + (f" {m.group(2).lower()}" if liga and m.group(2) else "")
    m = _RAG.match(t)
    if m:
        return "/rag " + ("on" if m.group(1).lower() in _LIGA else "off")
    m = _SKILLS.match(t)
    if m:
        return "/skills " + ("on" if m.group(1).lower() in _LIGA else "off")
    if _CUSTO.match(t):
        return "/custo"
    return None


_ACAO = re.compile(
    r"^\s*(?:(?:por favor|pfv|pf)[,\s]+)?(?:(?:voc[eê]\s+)?(?:pode|poderia|consegue)\s+|(?:please|can you|could you)\s+)?"
    r"(?:cri[ea]r?|cria|edit[ea]r?|alter[ea]r?|mud[ae]r?|modifi(?:que|car|ca)|corrij[ae]|corrig(?:e|ir)|consert[ae]r?|"
    r"implement[ea]r?|refator[ea]r?|adicion[ea]r?|inclu(?:a|ir|i)|remov[ea]r?|apag[ae]r?|exclu(?:a|ir|i)|delet[ea]r?|"
    r"renomei[ea]|renomear|rod[ea]r?|execut[ea]r?|instal[ea]r?|atualiz[ea]r?|test[ea]r?|compil[ea]r?|format[ea]r?|"
    r"commit(?:e|ar|a)?|escrev[ae]r?\s+(?:o|um|no|num|a|uma)\s+(?:arquivo|teste|script|fun[cç][aã]o|m[oó]dulo|classe)|"
    r"gere\s+(?:o|um)\s+(?:arquivo|script|teste)|"
    r"create|edit|modify|change|fix|implement|refactor|add|remove|delete|rename|run|execute|install|update|"
    r"test|build|compile|format|commit|write\s+(?:a|the)\s+(?:file|test|script|function))\b", _I)


def parece_acao(texto):
    """True se o pedido é para agir na pasta (criar, editar, rodar...), não só responder."""
    return bool(isinstance(texto, str) and _ACAO.match(texto.strip()))


_PERGUNTA = re.compile(
    r"^\s*(?:e\s+|mas\s+|ent[aã]o,?\s+)?(?:por\s*qu[eê]|porque|pq|o\s+que|oque|o\s+q|que\s|qual|quais|quem|quando|onde|aonde|"
    r"como|quant[oa]s?|ser[aá]\s+que|[eé]\s+verdade|existe|h[aá]\s|tem\s+como|d[aá]\s+pra|voc[eê]\s+(?:sabe|acha|conhece|"
    r"lembra|gosta)|me\s+(?:explica|explique|conta|conte|diz|diga|fala|fale|ajuda\s+a\s+entender)|explique|explica|conte|"
    r"defina|o\s+significado|significado|diferen[cç]a\s+entre|oi|ol[aá]|bom\s+dia|boa\s+tarde|boa\s+noite|obrigad[oa]|valeu|"
    r"tudo\s+bem|what|why|how|who|when|where|which|is\s|are\s|do\s|does\s|tell\s+me|explain|hi|hello)\b", _I)
_DELEGAVEL = re.compile(
    r"^\s*(?:(?:por favor|pfv|pf)[,\s]+)?(?:(?:voc[eê]\s+)?(?:pode|poderia|consegue)\s+|(?:please|can you|could you)\s+)?"
    r"(?:escrev[ae]r?|redij[ae]|redigir|elabor[ea]r?|produz(?:a|ir)?|ger[ea]r?|fa[cç]a|fazer|prepar[ea]r?|revis[ea]r?|"
    r"analis[ea]r?|avali[ea]r?|traduz(?:a|ir)?|resum[ae]r?|planej[ea]r?|list[ea]r?|compar[ea]r?|document[ea]r?|"
    r"write|draft|produce|generate|prepare|review|analy[sz]e|translate|summari[sz]e|plan|document)\b", _I)


def e_investigativa(texto):
    """Pergunta analítica explicitamente sobre fontes locais; conversa comum segue direta."""
    if not isinstance(texto, str):
        return False
    t = texto.strip()
    # Pedidos mistos que incluem alteração devem continuar no fluxo de agente.
    partes = re.split(r"\b(?:e|depois|ent[aã]o|and|then)\b|[;,]", t, flags=re.I)
    if any(parece_acao(parte.strip()) for parte in partes[1:]):
        return False
    return bool(re.match(r"^(?:investigue|investigar|analise|analisa|analisar|explique como funciona|como funciona|por que|por quê|quais)\b", t, re.I)
                and re.search(r"\b(?:c[oó]digo|reposit[oó]rio|projeto|arquivos?|c[oó]digo-fonte)\b", t, re.I))


def e_pergunta(texto):
    """True se é pergunta ou conversa comum ("Por que o céu é azul?", "me conta uma piada", "oi"): resposta
    direta, nunca tarefa delegada. Pedido de ação em forma de pergunta ("pode criar X?") não conta."""
    if not isinstance(texto, str) or not texto.strip():
        return False
    t = texto.strip()
    return bool(_PERGUNTA.match(t)) or (t.endswith("?") and not parece_acao(t) and not _DELEGAVEL.match(t))


def e_tarefa(texto):
    """True só para tarefa delegável clara (produzir, corrigir, revisar, rodar algo). Na dúvida, False."""
    if not isinstance(texto, str) or not texto.strip() or e_pergunta(texto):
        return False
    return parece_acao(texto) or bool(_DELEGAVEL.match(texto.strip()))


# ------------------------------------------------------------------- comandos no computador da pessoa
_DESTRUTIVOS = {"mkfs", "mkfs.ext4", "mkfs.ext3", "mkfs.vfat", "mkfs.btrfs", "mkfs.xfs", "fdisk", "parted", "sfdisk",
                "wipefs", "shred", "dd", "mkswap", "shutdown", "reboot", "poweroff", "halt", "init"}
_CONSULTA = {"ls", "cat", "head", "tail", "wc", "pwd", "echo", "grep", "rg", "ag", "tree", "stat", "file", "du", "df",
             "which", "whoami", "date", "env", "printenv", "uname", "diff", "cmp", "sort", "uniq", "cut", "less",
             "more", "basename", "dirname", "realpath", "readlink", "id", "hostname", "true", "false", "sha256sum",
             "md5sum", "jq", "type"}
_GIT_CONSULTA = {"status", "log", "diff", "show", "branch", "remote", "rev-parse", "describe", "blame", "ls-files",
                 "shortlog", "tag"}


def _fora(alvo, pasta):
    if not alvo or alvo.startswith("-"):
        return False
    cam = os.path.realpath(os.path.join(pasta, os.path.expanduser(alvo)))
    raiz = os.path.realpath(pasta)
    return not (cam == raiz or cam.startswith(raiz + os.sep)) or cam == raiz


def comando_destrutivo(argv, pasta):
    """Motivo (texto) se o comando é destrutivo óbvio fora da pasta da conversa; senão None.

    Proteção contra acidente, não contra a pessoa: pede UMA confirmação mesmo no Livre."""
    if not argv:
        return None
    nome = os.path.basename(argv[0])
    if nome in ("sudo", "doas", "pkexec") and len(argv) > 1:
        r = comando_destrutivo(argv[1:], pasta)
        return r or f"{nome}: executa como administrador"
    if nome in ("sh", "bash", "zsh", "dash") and len(argv) >= 3 and argv[1] == "-c":
        try:
            return comando_destrutivo(shlex.split(argv[2]), pasta)
        except ValueError:
            return None
    if nome in _DESTRUTIVOS or nome.startswith("mkfs."):
        if nome == "dd" and not any(a.startswith("of=/dev/") for a in argv[1:]):
            return None
        return f"{nome}: formata, apaga disco ou desliga o sistema"
    if nome in ("rm", "rmdir", "unlink"):
        alvos = [a for a in argv[1:] if not a.startswith("-")]
        recursivo = any(a.startswith("-") and ("r" in a.lower() or a == "--recursive") for a in argv[1:])
        fora = [a for a in alvos if _fora(a, pasta) or a in ("/", "~", "*", "/*", "~/", "$HOME")]
        if fora:
            return f"{nome}{' -r' if recursivo else ''} fora da pasta da conversa: {', '.join(fora[:3])}"
        return None
    if nome in ("chmod", "chown") and any(a in ("-R", "--recursive") for a in argv[1:]):
        fora = [a for a in argv[2:] if not a.startswith("-") and _fora(a, pasta)]
        if fora:
            return f"{nome} -R fora da pasta da conversa: {', '.join(fora[:3])}"
    if nome == "find" and "-delete" in argv:
        fora = [a for a in argv[1:] if not a.startswith("-") and a.startswith(("/", "~")) and _fora(a, pasta)]
        if fora:
            return f"find -delete fora da pasta da conversa: {', '.join(fora[:3])}"
    if nome == "git" and len(argv) > 1 and argv[1] == "clean" and any("f" in a for a in argv[2:] if a.startswith("-")):
        return None  # dentro do repositório da pasta: desfazível só pelo próprio git, mas é da pasta
    return None


def comando_de_consulta(argv):
    """Só lê (Equilibrado roda sem perguntar)."""
    if not argv:
        return False
    nome = os.path.basename(argv[0])
    if nome == "git":
        sub = next((a for a in argv[1:] if not a.startswith("-")), "")
        return sub in _GIT_CONSULTA
    if nome == "find":
        return not any(a in ("-delete", "-exec", "-execdir", "-ok", "-fprint") for a in argv)
    if nome == "sed":
        return not any(a.startswith("-i") or a == "--in-place" for a in argv)
    return nome in _CONSULTA
