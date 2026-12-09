# alfred_tarefa.py — 2.3.3: a tarefa do agente acontece de verdade no computador da pessoa.
#
# Peças determinísticas (sem modelo) usadas pelo agente:
# * extrair_arquivos: lê os arquivos que o executor devolveu mesmo quando a saída não é JSON perfeito
#   (cerca de código, vírgula sobrando, aspas simples, quebra de linha crua, nomes de chave alternativos,
#   bloco markdown por arquivo) e diz o que estava errado — o diagnóstico volta ao modelo na nova tentativa;
# * imagem de teste: PNG com texto conhecido, gerado sem dependências, para validar OCR sem supor um arquivo;
# * permissão: explica em português qual caminho não pôde ser lido/gravado e o comando exato de ajuste;
# * descoberta: o que a máquina tem de verdade (binário, versão, pastas de configuração, exemplos de skills)
#   para o plano nascer da realidade, não de suposição;
# * evidência: passo que só "verifica" não conclui sem comando executado ou leitura registrada.
import ast
import errno
import json
import os
import pwd
import re
import shlex
import shutil
import struct
import subprocess
import zlib

# ------------------------------------------------------------------ 1. arquivos do executor
_LISTAS = ("arquivos", "files", "arquivo", "file", "itens", "items")
_CAMINHOS = ("caminho", "path", "arquivo", "file", "filename", "nome", "name")
_CONTEUDOS = ("conteudo", "conteúdo", "content", "texto", "text", "code", "codigo", "código", "body")
_MENSAGENS = ("mensagem", "message", "resumo", "summary")
RE_CERCA = re.compile(r"```[^\n`]*\n(.*?)\n[ \t]*```", re.S)
RE_VIRGULA = re.compile(r",\s*([}\]])")
RE_ESCAPE_INVALIDO = re.compile(r'\\(?![\\"/bfnrtu])')   # "\$ARGUMENTS" não é escape JSON: vira "\\$"
RE_MD_ARQUIVO = re.compile(
    r"(?m)^[ \t]*(?:#{1,6}[ \t]*|[-*][ \t]+|\*\*|(?:arquivo|file|caminho|path)[ \t]*:[ \t]*)*`?"
    r"(?P<p>[~\w.\-]*[/.][\w.\-/]+)`?(?:\*\*)?[ \t]*:?[ \t]*\n(?:[ \t]*\n)?[ \t]*```[^\n`]*\n(?P<c>.*?)\n[ \t]*```",
    re.S | re.I)


def _fechar(texto):
    """JSON cortado no fim (modelo sem tokens): fecha colchetes/chaves que faltam — só se o corte NÃO for dentro
    de uma string (conteúdo de arquivo pela metade nunca é gravado)."""
    pilha, dentro, esc = [], False, False
    for ch in texto:
        if dentro:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                dentro = False
            continue
        if ch == '"':
            dentro = True
        elif ch in "{[":
            pilha.append("}" if ch == "{" else "]")
        elif ch in "}]" and pilha:
            pilha.pop()
    if dentro or not pilha:
        return None
    return texto.rstrip().rstrip(",") + "".join(reversed(pilha))


def _carregar(s):
    """(objeto, reparo) — reparo diz o que precisou ser consertado; (None, erro) se nada serviu."""
    s = s.strip()
    if not s:
        return None, "resposta vazia"
    erro = None
    sem_virgula = RE_VIRGULA.sub(r"\1", s)
    for texto, reparo in ((s, None), (sem_virgula, "vírgula sobrando"),
                          (RE_ESCAPE_INVALIDO.sub(r"\\\\", sem_virgula), "escape inválido")):
        try:
            return json.loads(texto), reparo
        except ValueError as e:
            erro = erro or str(e)
        try:  # quebra de linha/tab crua dentro de string (comum em modelo pequeno)
            return json.loads(texto, strict=False), reparo or "quebra de linha crua"
        except ValueError:
            pass
    fechado = _fechar(RE_VIRGULA.sub(r"\1", s))
    if fechado:
        try:
            return json.loads(fechado, strict=False), "JSON cortado no fim"
        except ValueError:
            pass
    try:  # aspas simples / True/False/None no estilo Python
        py = re.sub(r"\btrue\b", "True", re.sub(r"\bfalse\b", "False", re.sub(r"\bnull\b", "None", s)))
        v = ast.literal_eval(py)
        if isinstance(v, (dict, list)):
            return v, "aspas simples"
    except (ValueError, SyntaxError, MemoryError, RecursionError, TypeError):
        pass
    return None, f"JSON inválido ({erro})" if erro else "JSON inválido"


def _candidatos(texto):
    t = (texto or "").strip()
    vistos = []
    for c in [t] + [m.group(1) for m in RE_CERCA.finditer(t)]:
        c = c.strip()
        if c and c not in vistos:
            vistos.append(c)
        for a, f in (("{", "}"), ("[", "]")):
            i, j = c.find(a), c.rfind(f)
            if i >= 0:
                trecho = c[i:j + 1] if j > i else c[i:]
                if trecho not in vistos:
                    vistos.append(trecho)
    return vistos


def _valor(d, chaves):
    for k in chaves:
        if k in d:
            return d[k]
    low = {str(k).lower(): v for k, v in d.items()}
    for k in chaves:
        if k in low:
            return low[k]
    return None


def _itens(doc):
    """[(caminho, conteudo)] de várias formas de resposta; None se não reconhecer; [] se lista vazia."""
    if isinstance(doc, list):
        lista = doc
    elif isinstance(doc, dict):
        lista = _valor(doc, _LISTAS)
        if isinstance(lista, dict):
            lista = [lista]
        if lista is None:
            cam, cont = _valor(doc, _CAMINHOS), _valor(doc, _CONTEUDOS)
            if isinstance(cam, str) and cont is not None:
                lista = [doc]
            elif doc and all(isinstance(k, str) and "/" in k or "." in str(k) for k in doc) and \
                    all(isinstance(v, str) for v in doc.values()):
                lista = [{"caminho": k, "conteudo": v} for k, v in doc.items()]   # {"caminho": "conteúdo"}
    else:
        return None
    if not isinstance(lista, list):
        return None
    out = []
    for i, a in enumerate(lista, 1):
        if not isinstance(a, dict):
            raise ValueError(f"item {i} da lista \"arquivos\" não é um objeto")
        cam, cont = _valor(a, _CAMINHOS), _valor(a, _CONTEUDOS)
        if isinstance(cont, list) and all(isinstance(x, str) for x in cont):
            cont = "\n".join(cont)
        if not isinstance(cam, str) or not cam.strip():
            raise ValueError(f"item {i} sem \"caminho\"")
        if not isinstance(cont, str):
            raise ValueError(f"item {i} ({cam}) sem \"conteudo\" em texto")
        out.append((cam.strip(), cont))
    return out


RE_CAMPO_CAMINHO = re.compile(r'"(?:caminho|path)"\s*:\s*"([^"\n]+)"')
RE_CAMPO_CONTEUDO = re.compile(r'"(?:conteudo|conteúdo|content)"\s*:\s*"')
RE_FIM_CONTEUDO = re.compile(r'"\s*,\s*"(?:caminho|path|mensagem|message)"|"\s*\}\s*(?:\]|,|\})')


def _reparo_campos(texto):
    """Um arquivo só, JSON quebrado por aspas/cercas internas não escapadas no conteúdo (modelo pequeno escreve
    `"$CAMINHO"` ou um bloco ```bash dentro da string): recorta caminho e conteúdo pela estrutura e escapa."""
    caminhos = RE_CAMPO_CAMINHO.findall(texto)
    inicios = list(RE_CAMPO_CONTEUDO.finditer(texto))
    if len(caminhos) != 1 or len(inicios) != 1:
        return None
    ini = inicios[0].end()
    primeiro = RE_FIM_CONTEUDO.search(texto, ini)
    fim = primeiro.start() if primeiro else None
    if fim is None or fim <= ini:
        return None
    cru = texto[ini:fim]
    cru = RE_ESCAPE_INVALIDO.sub(r"\\\\", cru)
    for tentativa in (cru, re.sub(r'(?<!\\)"', r'\\"', cru)):
        try:
            conteudo = json.loads('"' + tentativa + '"', strict=False)
            break
        except ValueError:
            continue
    else:
        return None
    if len(conteudo.strip()) < 2:
        return None
    return {"caminho": caminhos[0].strip(), "conteudo": conteudo}


def extrair_arquivos(bruto, alvos=()):
    """{"arquivos": [{caminho, conteudo}], "mensagem", "reparo": str|None, "problema": str|None, "vazio": bool}.
    `problema` preenchido = nada aproveitável (o texto vai de feedback ao modelo na próxima tentativa)."""
    texto = bruto or ""
    problema, mensagem = None, None
    for cand in _candidatos(texto):
        doc, nota = _carregar(cand)
        if doc is None:
            problema = problema or nota
            continue
        try:
            itens = _itens(doc)
        except ValueError as e:
            problema = str(e)
            continue
        if itens is None:
            problema = problema or "o JSON não tem a lista \"arquivos\" com {caminho, conteudo}"
            continue
        if isinstance(doc, dict):
            m = _valor(doc, _MENSAGENS)
            mensagem = m if isinstance(m, str) else None
        if not itens:
            return {"arquivos": [], "mensagem": mensagem, "reparo": nota, "problema": None, "vazio": True}
        reparo = nota if cand == texto.strip() else ("JSON dentro de texto/cerca" + (f", {nota}" if nota else ""))
        return {"arquivos": [{"caminho": c, "conteudo": v} for c, v in itens], "mensagem": mensagem,
                "reparo": reparo, "problema": None, "vazio": False}
    campos = _reparo_campos(texto)
    if campos:
        return {"arquivos": [campos], "mensagem": None, "problema": None, "vazio": False,
                "reparo": "aspas/cercas internas do conteúdo escapadas"}
    # sem JSON aproveitável: blocos markdown "caminho" + cerca
    md = [(m.group("p"), m.group("c")) for m in RE_MD_ARQUIVO.finditer(texto)]
    md = [(p, c) for p, c in md if " " not in p and not p.startswith(("http:", "https:"))]
    if md:
        return {"arquivos": [{"caminho": p, "conteudo": c + "\n"} for p, c in md], "mensagem": None,
                "reparo": "blocos markdown por arquivo", "problema": None, "vazio": False}
    cercas = RE_CERCA.findall(texto)
    alvos = [a for a in (alvos or []) if isinstance(a, str) and a.strip()]
    if len(alvos) == 1 and len(cercas) == 1 and not cercas[0].lstrip().startswith(("{", "[")):
        return {"arquivos": [{"caminho": alvos[0], "conteudo": cercas[0] + "\n"}], "mensagem": None,
                "reparo": "conteúdo em bloco de código para o único arquivo do passo", "problema": None,
                "vazio": False}
    cru = texto.strip()
    if len(alvos) == 1 and not cercas and cru.startswith(INICIOS_DE_ARQUIVO):
        # Modelo pequeno que devolve o próprio arquivo (frontmatter, título, shebang), sem JSON: é o conteúdo.
        # Prosa ("Para isso rode…") não começa assim e continua recusada.
        return {"arquivos": [{"caminho": alvos[0], "conteudo": cru + "\n"}], "mensagem": None,
                "reparo": "conteúdo cru para o único arquivo do passo", "problema": None, "vazio": False}
    if not texto.strip():
        problema = "resposta vazia"
    return {"arquivos": [], "mensagem": None, "reparo": None,
            "problema": problema or "não encontrei JSON nem blocos de arquivo na resposta", "vazio": False}


INICIOS_DE_ARQUIVO = ("---\n", "# ", "## ", "#!/", "<?xml", "<!DOCTYPE", "<!doctype")
RE_CONTEUDO_DADO = re.compile(r"(?:seguinte\s+conte[úu]do|conte[úu]do\s+(?:do\s+arquivo|completo)?|content)[^\n:]*:"
                              r"[ \t]*\n(?P<c>.+)$", re.S | re.I)
RE_FRONT = re.compile(r"\A---[ \t]*\n(?P<y>.*?)\n---[ \t]*(?:\n|\Z)", re.S)


def conteudo_da_instrucao(instrucao):
    """Arquivo que o plano já escreveu inteiro na instrução ("…com o seguinte conteúdo:\\n---\\nname: …"): o
    Alfred grava sem chamar o modelo. None se a instrução só descreve o que fazer."""
    if not isinstance(instrucao, str):
        return None
    m = RE_CONTEUDO_DADO.search(instrucao)
    if not m:
        return None
    c = m.group("c").strip("\n")
    cerca = RE_CERCA.fullmatch(c.strip())
    if cerca:
        c = cerca.group(1)
    if len(c.strip()) < 20 or not c.lstrip().startswith(INICIOS_DE_ARQUIVO + ("```",)):
        return None
    return c.rstrip() + "\n"


def _frontmatter(texto):
    m = RE_FRONT.match(texto or "")
    if not m:
        return None
    campos = {}
    for linha in m.group("y").splitlines():
        if ":" in linha and not linha.startswith((" ", "\t", "-")):
            k, v = linha.split(":", 1)
            campos[k.strip()] = v.strip().strip("\"'")
    return campos


def conferir_formato(destino, conteudo, exemplos):
    """Arquivo com o mesmo nome de um exemplo existente da ferramenta (ex.: SKILL.md) segue o formato dele: mesmo
    frontmatter e, se no exemplo `name` é o nome da pasta, aqui também. None = confere; senão o problema (vira
    feedback ao modelo; o arquivo não é gravado assim)."""
    nome = os.path.basename(destino)
    for ex in exemplos or []:
        if os.path.basename(ex) != nome or os.path.realpath(ex) == os.path.realpath(destino):
            continue
        try:
            with open(ex, encoding="utf-8", errors="replace") as f:
                modelo = _frontmatter(f.read(4000))
        except OSError:
            continue
        if not modelo:
            return None
        atual = _frontmatter(conteudo)
        chaves = ", ".join(sorted(modelo))
        if atual is None:
            return (f"{nome} precisa começar com o frontmatter YAML como o exemplo existente {ex} "
                    f"(entre linhas ---, com {chaves})")
        faltam = [k for k in modelo if not atual.get(k)]
        if faltam:
            return f"faltam no frontmatter de {nome}: {', '.join(faltam)} (como no exemplo {ex})"
        pasta_ex = os.path.basename(os.path.dirname(ex))
        kebab = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
        if kebab.match(modelo.get("name") or "") and not kebab.match(atual.get("name") or ""):
            return (f"o campo name de {nome} deve ser em minúsculas, com hífens (como \"{modelo['name']}\" no exemplo "
                    f"{ex}); a pasta tem o mesmo nome")
        if modelo.get("name") == pasta_ex:
            pasta = os.path.basename(os.path.dirname(destino))
            if atual.get("name") != pasta:
                return f"o campo name de {nome} deve ser \"{pasta}\" (o nome da pasta, como no exemplo {ex})"
        return None
    return None
def normalizar_alvos(args):
    """Plano que pôs o arquivo inteiro em args.arquivos ([{caminho, conteudo}]): caminhos em `arquivos` e o
    conteúdo dado em `_conteudos` (gravado sem chamar o modelo, se o formato conferir)."""
    arqs = args.get("arquivos") if isinstance(args, dict) else None
    if not isinstance(arqs, list) or all(isinstance(a, str) for a in arqs):
        return args
    caminhos, conteudos = [], {}
    for a in arqs:
        if isinstance(a, str):
            caminhos.append(a)
        elif isinstance(a, dict):
            cam, cont = _valor(a, _CAMINHOS), _valor(a, _CONTEUDOS)
            if isinstance(cam, str) and cam.strip():
                caminhos.append(cam.strip())
                if isinstance(cont, str) and cont.strip():
                    conteudos[cam.strip()] = cont
    out = {**args, "arquivos": caminhos}
    if conteudos:
        out["_conteudos"] = conteudos
    return out


RE_MKDIR = re.compile(r"^\s*mkdir(?:\s+-p|\s+--parents)*\s+(.+?)\s*$")


def diretorios_do_mkdir(instrucao):
    """Passo de escrita que é só `mkdir -p <dir>` (o modelo não tem arquivo a devolver): os diretórios."""
    if not isinstance(instrucao, str):
        return []
    m = RE_MKDIR.match(instrucao.strip().strip("`"))
    if not m:
        return []
    try:
        return [d for d in shlex.split(m.group(1)) if not d.startswith("-")]
    except ValueError:
        return []


# ------------------------------------------------------------------ 2. imagem de teste
TEXTO_TESTE = "TESTE ALFRED 42"
MARCADOR_IMAGEM = "IMAGEM_DE_TESTE"
EXT_IMAGEM = ("png", "jpg", "jpeg", "tif", "tiff", "bmp", "pgm", "ppm", "webp", "gif")
_GLIFOS = {
    "A": "01110 10001 10001 11111 10001 10001 10001", "D": "11110 10001 10001 10001 10001 10001 11110",
    "E": "11111 10000 10000 11110 10000 10000 11111", "F": "11111 10000 10000 11110 10000 10000 10000",
    "L": "10000 10000 10000 10000 10000 10000 11111", "R": "11110 10001 10001 11110 10100 10010 10001",
    "S": "01111 10000 10000 01110 00001 00001 11110", "T": "11111 00100 00100 00100 00100 00100 00100",
    "2": "01110 10001 00001 00010 00100 01000 11111", "4": "00010 00110 01010 10010 11111 00010 00010",
    " ": "00000 00000 00000 00000 00000 00000 00000",
}


def png_texto(texto=TEXTO_TESTE, escala=7, suave=1, margem=4):
    """PNG em tons de cinza com o texto em fonte 5×7 ampliada e bordas suavizadas (o tesseract 5 lê
    "TESTE ALFRED 42" em escalas de 5 a 9 com esta suavização — conferido na 2.3.3)."""
    colunas = []
    for ch in texto:
        g = _GLIFOS[ch].split()
        for x in range(5):
            colunas.append([g[y][x] == "1" for y in range(7)])
        colunas.append([False] * 7)
    w, h = (len(colunas) + 2 * margem) * escala, (7 + 2 * margem) * escala
    img = [[0 if (0 <= py // escala - margem < 7 and 0 <= px // escala - margem < len(colunas)
                  and colunas[px // escala - margem][py // escala - margem]) else 255 for px in range(w)]
           for py in range(h)]
    if suave:
        # média em janela (2r+1)² por somas acumuladas (rápido o bastante sem bibliotecas)
        r = suave
        acum = [[0] * (w + 1) for _ in range(h + 1)]
        for y in range(h):
            linha = 0
            for x in range(w):
                linha += img[y][x]
                acum[y + 1][x + 1] = acum[y][x + 1] + linha
        out = []
        for y in range(h):
            y0, y1 = max(0, y - r), min(h, y + r + 1)
            linha = []
            for x in range(w):
                x0, x1 = max(0, x - r), min(w, x + r + 1)
                s = acum[y1][x1] - acum[y0][x1] - acum[y1][x0] + acum[y0][x0]
                linha.append(s // ((y1 - y0) * (x1 - x0)))
            out.append(linha)
        img = out
    cru = b"".join(b"\x00" + bytes(l) for l in img)

    def bloco(tipo, dados):
        return struct.pack(">I", len(dados)) + tipo + dados + struct.pack(">I", zlib.crc32(tipo + dados) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + bloco(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
            + bloco(b"IDAT", zlib.compress(cru, 9)) + bloco(b"IEND", b""))


def gerar_imagem_teste(pasta, nome="imagem-teste.png", texto=TEXTO_TESTE):
    os.makedirs(pasta, mode=0o700, exist_ok=True)
    caminho = os.path.join(pasta, nome)
    with open(caminho, "wb") as f:
        f.write(png_texto(texto))
    return caminho


RE_IMAGEM = re.compile(r"(?<![\w.~/-])((?:~|\.{1,2})?/?[\w.\-/~]*\.(?:" + "|".join(EXT_IMAGEM) + r"))(?![\w.])", re.I)


def imagens_supostas(argv, pedido, raiz):
    """Caminhos de imagem nos argumentos que NÃO existem e que a pessoa não indicou (o plano supôs um arquivo
    de teste), mais o marcador IMAGEM_DE_TESTE. Devolve a lista de textos a trocar pela imagem gerada."""
    achados = []
    for a in argv:
        if MARCADOR_IMAGEM in a and MARCADOR_IMAGEM not in achados:
            achados.append(MARCADOR_IMAGEM)
        for m in RE_IMAGEM.finditer(a):
            cam = m.group(1)
            if cam in achados or cam in (pedido or ""):
                continue
            real = os.path.join(raiz, os.path.expanduser(cam))
            if not os.path.exists(real):
                achados.append(cam)
    return achados


def sem_marcador(conteudo):
    """O marcador da imagem de teste só vale em comando; dentro de um arquivo vira um caminho de exemplo."""
    return conteudo.replace(MARCADOR_IMAGEM, "/caminho/da/imagem.png") if isinstance(conteudo, str) else conteudo


def trocar_imagens(argv, trocas, imagem):
    out = []
    for a in argv:
        for t in sorted(trocas, key=len, reverse=True):
            a = a.replace(t, imagem)
        out.append(a)
    return out


def saidas_gravadas(argv, raiz, desde, limite=1024 * 1024):
    """Texto de arquivos que o comando acabou de gravar e que ele próprio nomeia (ex.: `tesseract img saida` grava
    saida.txt): a conferência do teste olha também ali, não só o stdout."""
    textos = []
    for a in argv[1:]:
        if not isinstance(a, str) or a.startswith("-") or "\n" in a:
            continue
        base = a if os.path.isabs(a) else os.path.join(raiz, os.path.expanduser(a))
        for cam in (base, base + ".txt"):
            try:
                if os.path.isfile(cam) and os.path.getmtime(cam) >= desde - 1 and os.path.getsize(cam) <= limite:
                    with open(cam, encoding="utf-8", errors="replace") as f:
                        textos.append(f.read())
            except OSError:
                continue
    return "\n".join(textos)


def ancorar(rel, raiz, pastas):
    """Caminho relativo cuja primeira pasta não existe na pasta da conversa mas existe em UMA pasta de configuração
    achada pela descoberta (o modelo escreveu `skills/ocr/SKILL.md` relativo à configuração do opencode) → o caminho
    dentro dessa pasta. None quando não se aplica ou é ambíguo."""
    if not isinstance(rel, str) or not rel.strip() or os.path.isabs(rel) or rel.startswith("~"):
        return None
    limpo = rel.replace(os.sep, "/")
    while limpo.startswith("./"):
        limpo = limpo[2:]
    if not limpo or ".." in limpo.split("/"):
        return None
    primeiro = limpo.split("/")[0]
    if os.path.lexists(os.path.join(raiz, primeiro)):
        return None
    candidatos = [p for p in pastas if os.path.isdir(os.path.join(p, primeiro))]
    if len(candidatos) != 1:
        return None
    destino = os.path.join(candidatos[0], limpo)
    r = os.path.relpath(destino, raiz)
    return None if r.startswith("..") else r + ("/" if rel.endswith("/") else "")


def texto_confere(saida, esperado=TEXTO_TESTE):
    """Cada palavra esperada aparece na saída (como palavra ou início de palavra; maiúsculas indiferentes)."""
    palavras = re.findall(r"[A-Z0-9]+", (saida or "").upper())
    return all(any(p.startswith(w) for p in palavras) for w in re.findall(r"[A-Z0-9]+", esperado.upper()))


# ------------------------------------------------------------------ 3. permissão
def eh_permissao(exc):
    return isinstance(exc, PermissionError) or (isinstance(exc, OSError) and exc.errno in
                                                (errno.EACCES, errno.EPERM, errno.EROFS))


def _dono(caminho):
    try:
        st = os.stat(caminho)
    except OSError:
        return None, None
    try:
        nome = pwd.getpwuid(st.st_uid).pw_name
    except KeyError:
        nome = str(st.st_uid)
    return nome, oct(st.st_mode & 0o777)[2:]


def _existente(caminho):
    atual = caminho
    while atual and not os.path.exists(atual):
        pai = os.path.dirname(atual)
        if pai == atual:
            break
        atual = pai
    return atual


def explicar_permissao(caminho, operacao, exc=None):
    """{tipo: "permissao", caminho, operacao, texto, comando, motivo} — o que a conversa mostra ao invés de
    "falha interna". `operacao`: ler | gravar | copiar | executar."""
    usuario = pwd.getpwuid(os.getuid()).pw_name
    caminho = str(caminho or getattr(exc, "filename", "") or "")
    alvo = caminho if os.path.exists(caminho) else _existente(caminho)
    dono, modo = _dono(alvo) if alvo else (None, None)
    verbo = {"ler": "ler", "copiar": "ler (para guardar o ponto de retorno)", "gravar": "gravar em",
             "executar": "executar"}.get(operacao, operacao)
    q = shlex.quote(alvo or caminho)
    somente_leitura = getattr(exc, "errno", None) == errno.EROFS
    if somente_leitura:
        motivo, comando = "o sistema de arquivos é somente leitura", None
    elif dono and dono != usuario:
        motivo = f"pertence ao usuário {dono} (modo {modo})"
        # Só sugere tomar posse do que está na pasta pessoal; pasta do sistema não se ajusta, troca-se a pasta.
        home = os.path.realpath(_home())
        na_home = os.path.realpath(alvo or caminho).startswith(home + os.sep)
        comando = f"sudo chown {usuario}: {q}" if na_home else None
        if not na_home:
            motivo += ", é uma pasta do sistema; escolha uma pasta sua"
    else:
        falta = "leitura" if operacao in ("ler", "copiar") else "escrita"
        motivo = f"sem permissão de {falta} para {usuario}" + (f" (modo {modo})" if modo else "")
        comando = f"chmod u+{'r' if falta == 'leitura' else 'rwx' if os.path.isdir(alvo or '') else 'w'} {q}"
    onde = caminho if alvo == caminho or not alvo else f"{caminho} (a pasta existente mais próxima é {alvo})"
    texto = f"Não consegui {verbo} {onde}: {motivo}."
    return {"tipo": "permissao", "caminho": caminho, "existente": alvo, "operacao": operacao, "motivo": motivo,
            "dono": dono, "modo": modo, "texto": texto, "comando": comando}


def destino_gravavel(destino):
    """None se dá para gravar `destino` (criando as pastas que faltam); senão a explicação."""
    if os.path.lexists(destino):
        if os.path.isdir(destino) and not os.path.islink(destino):
            ok = os.access(destino, os.W_OK | os.X_OK)
        else:
            ok = os.access(destino, os.W_OK)
        return None if ok else explicar_permissao(destino, "gravar")
    base = _existente(destino)
    if not base or not os.path.isdir(base):
        return {"tipo": "caminho", "caminho": destino, "existente": base, "operacao": "gravar",
                "texto": f"Não consigo criar {destino}: {base} existe e não é uma pasta.", "comando": None}
    if not os.access(base, os.W_OK | os.X_OK):
        return explicar_permissao(destino, "gravar")
    return None


# ------------------------------------------------------------------ 4. descoberta
# Palavras que são programas comuns mas raramente "a ferramenta" do pedido; e programas que nunca rodam
# na descoberta (nem com --version).
COMUNS = {"test", "time", "true", "false", "yes", "which", "find", "file", "make", "sort", "head", "tail", "cat",
          "echo", "env", "date", "cut", "less", "more", "join", "paste", "split", "link", "users", "watch", "top",
          "free", "info", "look", "last", "write", "wall", "script", "type", "read", "local", "python", "python3",
          "bash", "sh", "skill", "skills", "para", "pasta", "arquivo", "comando", "tarefa", "usar", "crie", "criar",
          "the", "and", "use", "with", "from", "into", "this", "that", "meu", "minha", "esse", "essa", "desse"}
NUNCA_RODAR = {"rm", "dd", "mkfs", "shutdown", "reboot", "halt", "poweroff", "init", "telinit", "kill", "killall",
               "pkill", "sudo", "su", "doas", "systemctl", "chmod", "chown", "mv", "cp", "truncate", "shred",
               "fdisk", "parted", "wipefs", "crontab", "at", "passwd", "useradd", "userdel", "mount", "umount"}
# Consultas só de leitura que dizem algo que a versão não diz (ex.: os idiomas instalados do tesseract — a skill
# não pode supor "-l por" numa máquina que só tem "eng").
CONSULTAS_EXTRAS = {"tesseract": [["--list-langs"]]}
PASTAS_EXTENSAO = ("skills", "skill", "agents", "agent", "commands", "command", "plugins", "plugin", "prompts",
                   "tools", "modes")
PODA = {"node_modules", ".git", "__pycache__", ".cache", "cache", "Cache", "logs", "log"}


def _home():
    return os.path.expanduser("~")


def _binario(nome):
    achado = shutil.which(nome)
    if achado:
        return achado
    for cand in (os.path.join(_home(), f".{nome}", "bin", nome), os.path.join(_home(), ".local", "bin", nome)):
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def _pastas_config(nome):
    h = _home()
    cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(h, ".config")
    out = []
    for p in (os.path.join(cfg, nome), os.path.join(h, f".{nome}"), os.path.join(h, ".local", "share", nome)):
        if os.path.isdir(p) and os.access(p, os.R_OK | os.X_OK) and p not in out:
            out.append(p)
    return out


def ferramentas_do_pedido(pedido, limite=4):
    """Programas citados no pedido que existem nesta máquina (binário ou pasta de configuração)."""
    out, vistos = [], set()
    for w in re.findall(r"[A-Za-z][A-Za-z0-9_+-]{2,30}", pedido or ""):
        n = w.lower()
        if n in vistos or n in COMUNS:
            continue
        vistos.add(n)
        binario = _binario(n)
        pastas = _pastas_config(n)
        if binario or pastas:
            out.append({"nome": n, "binario": binario, "pastas": pastas})
        if len(out) >= limite:
            break
    return out


def _rodar(argv, prazo=6):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ALFRED_", "HARNESS_"))}
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=prazo, stdin=subprocess.DEVNULL, env=env,
                           errors="replace")
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, f"{type(e).__name__}"


def _uso(saida, linhas=14, limite=900):
    """Primeiras linhas úteis de um --help (sem arte ASCII nem linhas vazias)."""
    out = []
    for l in (saida or "").splitlines():
        s = l.rstrip()
        letras = sum(c.isalnum() for c in s)
        if not s.strip() or letras < max(3, len(s.strip()) * 0.4):
            continue
        out.append(s)
        if len(out) >= linhas:
            break
    return "\n".join(out)[:limite]


def _rel(caminho, raiz):
    try:
        r = os.path.relpath(caminho, raiz)
    except ValueError:
        return caminho
    return caminho if r.startswith("..") else r


def _listar(pasta, maximo=40):
    try:
        nomes = sorted(os.listdir(pasta))
    except OSError:
        return []
    out = []
    for n in nomes[:maximo]:
        out.append(n + ("/" if os.path.isdir(os.path.join(pasta, n)) else ""))
    if len(nomes) > maximo:
        out.append(f"… (+{len(nomes) - maximo})")
    return out


def descobrir(pedido, raiz, *, executar=True, limpar=None, eh_segredo=None, excluir=()):
    """O que a máquina tem para o pedido. {"ferramentas": [...], "texto": markdown com as evidências,
    "comandos": [{argv, exit, saida}]}. `executar=False` (Equilibrado) só olha o sistema de arquivos.
    `excluir`: pastas que nunca entram (os dados do próprio Alfred)."""
    ferramentas, partes, comandos = [], [], []
    fora = [os.path.realpath(x) for x in excluir or () if x]
    for f in ferramentas_do_pedido(pedido):
        f["pastas"] = [p for p in f["pastas"] if not any(
            os.path.realpath(p) == x or os.path.realpath(p).startswith(x + os.sep) for x in fora)]
        linhas = [f"### {f['nome']}"]
        item = {"nome": f["nome"], "binario": f["binario"], "pastas": [], "versao": None, "extensoes": []}
        if f["binario"]:
            linha = f"- programa: `{f['binario']}`"
            if executar and f["nome"] not in NUNCA_RODAR:
                argv = [f["binario"], "--version"]
                codigo, saida = _rodar(argv)
                primeira = next((l.strip() for l in saida.splitlines() if l.strip()), "")[:160]
                comandos.append({"argv": argv, "exit": codigo, "saida": saida[-600:]})
                if codigo == 0 and primeira:
                    item["versao"] = primeira
                    linha += f" — `{f['nome']} --version`: {primeira}"
            linhas.append(linha)
            if executar and f["nome"] not in NUNCA_RODAR:
                argv = [f["binario"], "--help"]   # documentação local: como se usa (ordem dos argumentos)
                codigo, saida = _rodar(argv)
                uso = _uso(saida) if codigo == 0 else ""
                comandos.append({"argv": argv, "exit": codigo, "saida": saida[-600:]})
                if uso:
                    item["uso"] = uso
                    linhas.append(f"- uso (`{f['nome']} --help`):\n~~~~\n{uso}\n~~~~")
                for extra in CONSULTAS_EXTRAS.get(f["nome"], []):
                    argv = [f["binario"], *extra]
                    codigo, saida = _rodar(argv)
                    comandos.append({"argv": argv, "exit": codigo, "saida": saida[-600:]})
                    if codigo == 0:
                        texto = " ".join(saida.split())[:300]
                        item.setdefault("consultas", {})[" ".join(extra)] = texto
                        linhas.append(f"- `{f['nome']} {' '.join(extra)}`: {texto}")
        else:
            linhas.append("- programa: não encontrado no PATH")
        for pasta in f["pastas"]:
            conteudo = [n for n in _listar(pasta) if n.rstrip("/") not in PODA]
            item["pastas"].append(pasta)
            linhas.append(f"- configuração: `{_rel(pasta, raiz)}` contém: {', '.join(conteudo) or '(vazia)'}")
            for sub in PASTAS_EXTENSAO:
                ext = os.path.join(pasta, sub)
                if not os.path.isdir(ext):
                    continue
                dentro = _listar(ext, 20)
                registro = {"pasta": ext, "itens": dentro, "exemplo": None}
                linhas.append(f"- `{_rel(ext, raiz)}/` contém: {', '.join(dentro) or '(vazia)'}")
                exemplo = _exemplo(ext, eh_segredo)
                if exemplo:
                    cam, texto = exemplo
                    if limpar:
                        texto = limpar(texto)[0]
                    registro["exemplo"] = cam
                    linhas.append(f"- exemplo existente `{_rel(cam, raiz)}` (formato a seguir):\n~~~~\n{texto}\n~~~~")
                item["extensoes"].append(registro)
        if f["binario"] or item["pastas"]:
            ferramentas.append(item)
            partes.append("\n".join(linhas))
    return {"ferramentas": ferramentas, "comandos": comandos,
            "texto": "\n\n".join(partes)}


def _exemplo(pasta, eh_segredo=None):
    """Primeiro arquivo de definição dentro de uma pasta de extensões (SKILL.md de preferência)."""
    candidatos = []
    try:
        for n in sorted(os.listdir(pasta))[:30]:
            p = os.path.join(pasta, n)
            if os.path.isdir(p):
                for m in ("SKILL.md", "skill.md", "README.md"):
                    if os.path.isfile(os.path.join(p, m)):
                        candidatos.append(os.path.join(p, m))
                        break
            elif n.endswith((".md", ".json", ".yaml", ".yml", ".toml")):
                candidatos.append(p)
    except OSError:
        return None
    for c in candidatos:
        if eh_segredo and eh_segredo(os.path.basename(c)):
            continue
        try:
            with open(c, encoding="utf-8", errors="replace") as fh:
                texto = fh.read(2500)
        except OSError:
            continue
        return c, texto.rstrip()
    return None


# ------------------------------------------------------------------ 5. evidência
RE_VERIFICA = re.compile(r"(verific|confirm|checa|chec|confer|instalad|existe|exist[ae]|vers[aã]o|dispon[ií]ve|"
                         r"localiz|procur|descobr|identifi|lista[rd]?\b|listagem|inspecion|testa|valid)", re.I)


def eh_verificacao(*textos):
    return any(RE_VERIFICA.search(t or "") for t in textos)


def tem_evidencia(resultado):
    """O passo produziu evidência real neste turno: comando executado, leitura/listagem ou descoberta."""
    r = resultado or {}
    return bool(("exit_code" in r and r.get("exit_code") is not None) or r.get("lidos") or r.get("listados")
                or r.get("inexistentes") or r.get("descoberta"))


__all__ = ["extrair_arquivos", "diretorios_do_mkdir", "png_texto", "gerar_imagem_teste", "imagens_supostas",
           "trocar_imagens", "texto_confere", "eh_permissao", "explicar_permissao", "destino_gravavel",
           "ferramentas_do_pedido", "descobrir", "eh_verificacao", "tem_evidencia", "TEXTO_TESTE", "MARCADOR_IMAGEM"]


# ------------------------------------------------------------------ 6. 2.3.4: subprocesso de IA, prova, resumo
IAS_EXTERNAS = {"claude", "codex", "gemini", "aider", "cursor-agent", "llm", "chatgpt", "sgpt", "copilot"}


def assistente_ia(argv):
    """Comando que invoca outra ferramenta de IA (que pode chamar modelo por conta própria). None se não invoca —
    consultas sem modelo (versão, ajuda, listagem/descoberta, configuração) não contam. `local` só é True quando
    dá para provar que roda na máquina (ollama run de modelo que não é :cloud)."""
    if not argv:
        return None
    base = os.path.basename(argv[0])
    resto = [a for a in argv[1:] if not a.startswith("-")]
    if any(a in ("--version", "-v", "-V", "--help", "-h") for a in argv[1:2]):
        return None
    if base in IAS_EXTERNAS:
        if resto[:1] in (["mcp"], ["config"], ["doctor"], ["update"], ["login"], ["logout"]):
            return None
        return {"nome": base, "local": False}
    if base == "opencode":
        if not resto or resto[0] == "run":   # `opencode` sozinho abre a interface com modelo; `run` manda prompt
            return {"nome": "opencode", "local": False}
        return None                          # debug, models, agent list, mcp… só consultam
    if base == "ollama" and resto[:1] == ["run"]:
        modelo = resto[1] if len(resto) > 1 else ""
        return {"nome": "ollama", "local": bool(modelo) and not modelo.endswith(":cloud")}
    return None


ESTADOS_PT = {"concluido": "feito", "nao_verificado": "não verificado", "falhou": "falhou", "pulado": "pulado",
              "cancelado": "cancelado", "pendente": "não feito", "executando": "em andamento",
              "com_erro": "terminou com erro (explicado)", "recusado": "recusado",
              "aguardando_aprovacao": "esperando aprovação", "aprovado": "aprovado"}
TIPOS_PT = {"descobrir": "descoberta", "comando": "comando", "sandbox": "comando no sandbox", "escrever": "escrita",
            "ler": "leitura", "analisar": "análise", "esteira": "esteira", "externo": "ação externa"}


def _abreviar(caminho, raiz):
    casa = os.path.realpath(os.path.expanduser("~"))
    real = os.path.realpath(caminho if os.path.isabs(caminho) else os.path.join(raiz, caminho))
    if real == casa or real.startswith(casa + os.sep):
        return "~/" + os.path.relpath(real, casa)
    return real


RECONHECIMENTO = {
    # ferramenta: (pasta de extensão, comando de listagem sem modelo)
    "opencode": ("skills", ["debug", "skill"]),
}


def reconhecer(binario, ferramenta, item, destino, prazo=90):
    """A própria ferramenta lista o que foi criado? (sem invocar modelo). {reconhecido, comando, motivo}."""
    pasta, argv = RECONHECIMENTO[ferramenta]
    cmd = [binario, *argv]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ALFRED_", "HARNESS_"))}
    import tempfile
    try:
        # Saída num arquivo, não num pipe: o opencode (Bun) corta a listagem em ~64 KB quando escreve num pipe
        # (achado na prova real da 2.3.4 — com 50+ skills a "ocr" ficava de fora).
        with tempfile.TemporaryFile() as arq:
            subprocess.run(cmd, stdout=arq, stderr=subprocess.DEVNULL, timeout=prazo, stdin=subprocess.DEVNULL,
                           env=env, cwd=os.path.expanduser("~"))
            arq.seek(0)
            saida = arq.read().decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"reconhecido": None, "comando": " ".join([ferramenta, *argv]), "motivo": type(e).__name__}
    nome_ok = re.search(r'"name"\s*:\s*"' + re.escape(item) + '"', saida) is not None
    local_ok = re.search(r'"location"\s*:\s*"' + re.escape(os.path.realpath(destino)) + '"', saida) is not None
    return {"reconhecido": nome_ok and local_ok, "comando": " ".join([ferramenta, *argv]),
            "motivo": None if nome_ok and local_ok else
            ("o nome não aparece na listagem" if not nome_ok else "aparece com outro caminho")}


def frontmatter_de(caminho):
    try:
        with open(caminho, encoding="utf-8", errors="replace") as f:
            return _frontmatter(f.read(6000)) or {}
    except OSError:
        return {}


def _primeira_frase(texto):
    t = " ".join((texto or "").split())
    m = re.match(r"(.+?[.!?])(\s|$)", t)
    return (m.group(1) if m else t)[:200]


def resumo_tarefa(passos, estado, raiz, reconhecimentos=(), limpeza=None, custo=None, externo=None):
    """Resposta da tarefa que lidera pelo resultado, em português: o que foi feito, onde ficou, como usar, a
    evidência do teste e o que falhou/não foi verificado. O log completo fica em `trabalho` (Detalhes)."""
    criados = []
    for p in passos:
        r = p.get("resultado") or {}
        if p["tipo"] == "escrever" and p["estado"] == "concluido" and isinstance(r.get("arquivos"), list):
            criados += [a for a in r["arquivos"] if a not in criados]
        if isinstance(r.get("ajustados"), list):
            criados += [a for a in r["ajustados"] if a not in criados]
    testes = [p for p in passos if (p.get("resultado") or {}).get("imagem_teste")]
    testado = next((p for p in testes if p["resultado"]["imagem_teste"].get("confere")), None)
    skills = [c for c in criados if os.path.basename(c) == "SKILL.md"]
    if skills:
        fm = frontmatter_de(os.path.join(raiz, skills[0]))
        nome = fm.get("name") or os.path.basename(os.path.dirname(skills[0]))
        titulo = f"Skill {nome.upper() if len(nome) <= 4 else nome} criada"
    elif criados:
        titulo = f"{len(criados)} arquivo(s) criado(s) ou alterado(s)"
    else:
        titulo = "Tarefa concluída" if estado == "concluido" else ""
    if estado == "concluido":
        titulo += " e testada" if (testado and skills) else (" e testado(s)" if testado and criados else "")
        linhas = [f"**{titulo}.**"]
    else:
        parado = next((p for p in passos if p["estado"] == "falhou"), None)
        linhas = [f"**A tarefa parou no passo {parado['n']} ({parado['descricao']}).**" if parado else
                  "**A tarefa parou antes de terminar.**"]
        if titulo:
            linhas.append(f"Até aqui: {titulo.lower()}.")
    for rec in reconhecimentos:
        if rec.get("reconhecido"):
            linhas.append(f"O {rec['ferramenta']} reconheceu a skill `{rec['item']}` (`{rec['comando']}`).")
        elif rec.get("reconhecido") is False:
            linhas.append(f"O {rec['ferramenta']} **não** listou a skill `{rec['item']}` ({rec['motivo']}); confira com "
                          f"`{rec['comando']}`.")
    if testado:
        lido = " ".join((testado["resultado"]["imagem_teste"].get("texto_lido") or "").split())[:120]
        linhas.append(f"Teste: a imagem de teste virou o texto \"{lido}\" — o esperado era "
                      f"\"{testado['resultado']['imagem_teste'].get('texto_esperado')}\".")
    elif testes:
        linhas.append("Teste: **não verificado** — " + (testes[-1]["resultado"].get("motivo") or "a saída não trouxe o "
                      "texto esperado") + ". Para verificar, rode o comando do teste com uma imagem sua.")
    if criados:
        linhas.append("Arquivos:")
        linhas += [f"- `{_abreviar(c, raiz)}`" for c in criados]
    if skills:
        fm = frontmatter_de(os.path.join(raiz, skills[0]))
        dono = next((rec["ferramenta"] for rec in reconhecimentos), None) or "a ferramenta"
        if fm.get("description"):
            linhas.append(f"Para usar, peça ao {dono} o que a skill descreve: {_primeira_frase(fm['description'])}")
    for p in passos:
        r = p.get("resultado") or {}
        if r.get("correcao"):
            c = r["correcao"]
            antes = " ".join(c["de"]) if isinstance(c["de"], list) else str(c["de"])
            depois = " ".join(c["para"])
            erro = (c.get("erro_original") or "").strip().splitlines()[-1:] or ["falhou"]
            linhas.append(f"Recuperação no passo {p['n']}: `{antes}` falhou ({erro[0][:140]}); o Alfred corrigiu para "
                          f"`{depois}`" + (" e o teste passou." if (r.get("imagem_teste") or {}).get("confere") else
                                           ", mas o teste ainda não passou."))
        if p["estado"] == "com_erro":
            linhas.append(f"Atenção, passo {p['n']} ({p['descricao']}): {r.get('explicacao') or 'terminou com erro'}")
        if p["estado"] == "nao_verificado" and not r.get("imagem_teste"):
            linhas.append(f"Não verificado, passo {p['n']} ({p['descricao']}): {r.get('motivo') or 'sem evidência'}.")
        if p["estado"] == "pulado" and r.get("motivo"):
            linhas.append(f"Pulado, passo {p['n']} ({p['descricao']}): {r['motivo']}.")
    if limpeza and limpeza.get("removidos"):
        linhas.append("Limpeza: apaguei o que o teste criou (" + ", ".join(
            _abreviar(x, raiz) for x in limpeza["removidos"][:5]) + ").")
    if limpeza and limpeza.get("ficou"):
        linhas.append("Ficou: " + ", ".join(_abreviar(x, raiz) for x in limpeza["ficou"][:5]) + ".")
    if externo or (custo and custo > 0):
        linhas.append(f"Custo: US$ {custo or 0:.4f}" + (f" · enviado para fora ({externo})" if externo else "") + ".")
    return "\n".join(linhas)


def saidas_possiveis(argv, raiz):
    """Arquivos que um comando de teste pode criar (argumento ou argumento + .txt) e que ainda NÃO existem: os que
    existirem depois são resíduo do teste e saem ao fim da tarefa."""
    out = []
    for a in argv[1:]:
        if not isinstance(a, str) or a.startswith("-") or "\n" in a or a in ("stdout", "-"):
            continue
        base = a if os.path.isabs(a) else os.path.join(raiz, os.path.expanduser(a))
        for cam in (base, base + ".txt"):
            if not os.path.lexists(cam) and cam not in out:
                out.append(cam)
    return out


def texto_lido(saida, limite=300):
    """O trecho da saída que traz o texto reconhecido (a evidência que a conversa mostra)."""
    linhas = [l.strip() for l in (saida or "").splitlines() if l.strip()]
    alvo = [l for l in linhas if texto_confere(l)]
    return (alvo[0] if alvo else " ".join(linhas))[:limite]
