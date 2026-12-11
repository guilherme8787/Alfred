# alfred_fontes.py — fontes de contexto: diretórios alvo, arquivos, trechos (G31, G33, G40, G43).
#
# Regras (D4/D6): só texto e código; respeita .gitignore (git ls-files quando é
# repositório; senão um leitor simples do .gitignore da raiz); só o que casa com
# os globs do diretório; nunca lê arquivo de segredo; nada fora dos diretórios
# incluídos. Caminhos são resolvidos (symlink incluso) e conferidos contra a raiz.
import fnmatch
import hashlib
import os
import re
import subprocess

MAX_ARQUIVO = 512 * 1024          # arquivo maior que isso não entra no índice nem no contexto
LINHAS_TRECHO = 40                # trecho = janela de linhas (citação arquivo:linha)
MAX_CHARS_TRECHO = 4000
MAX_ARQUIVOS = 20000
PAPEIS = ("trabalho", "leitura", "referencia")
PODA = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache", "dist",
        "build", ".tox", ".cache", ".idea", ".vscode", "target", ".next"}
# Nome de arquivo que costuma guardar segredo: nunca lido (nem para indexar, nem para contexto).
RE_SEGREDO_NOME = re.compile(
    r"(^|/)(\.env(\..*)?|.*\.pem|.*\.key|.*\.p12|.*\.pfx|.*\.kdbx|id_(rsa|dsa|ecdsa|ed25519)(\.pub)?|"
    r"\.netrc|\.pgpass|\.npmrc|\.pypirc|credentials(\.[a-z]+)?|secrets?\.[a-z]+|.*\.keystore|token\.bin)$", re.I)
TEXTO_EXT = {
    ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".json", ".md", ".txt", ".rst", ".toml", ".yaml", ".yml",
    ".ini", ".cfg", ".conf", ".sh", ".bash", ".zsh", ".go", ".rs", ".java", ".kt", ".c", ".h", ".cpp", ".hpp",
    ".cs", ".rb", ".php", ".sql", ".html", ".css", ".scss", ".vue", ".svelte", ".xml", ".csv", ".tex", ".lua",
    ".swift", ".m", ".r", ".pl", ".ex", ".exs", ".erl", ".hs", ".scala", ".dart", ".gradle", ".proto", ".graphql",
    ".svg", ".dockerfile", ".mk", ".cmake", ".nix", ".tf", ".hcl", ".env.example",
}
TEXTO_NOMES = {"Makefile", "Dockerfile", "README", "LICENSE", "AGENTS.md", "ALFRED.md", "TASKS.md", "CLAUDE.md",
               ".gitignore", "Containerfile", "Justfile", "Procfile"}
# Diretórios que nunca podem ser alvo (sistema inteiro ou pastas de dados do próprio Alfred).
PROIBIDOS = ("/", "/etc", "/proc", "/sys", "/dev", "/boot", "/root", "/var", "/usr", "/bin", "/sbin", "/lib",
             "/lib64", "/run", "/snap")


class ErroFonte(ValueError):
    pass


def resolver_diretorio(caminho, proibidos_extra=()):
    """Caminho absoluto resolvido de um diretório alvo, ou ErroFonte com o motivo."""
    if not isinstance(caminho, str) or not caminho.strip() or "\x00" in caminho or len(caminho) > 4096:
        raise ErroFonte("caminho inválido")
    caminho = os.path.expanduser(caminho.strip())
    if not os.path.isabs(caminho):
        raise ErroFonte("use caminho absoluto")
    real = os.path.realpath(caminho)
    if not os.path.isdir(real):
        raise ErroFonte(f"não é um diretório: {caminho}")
    casa = os.path.realpath(os.path.expanduser("~"))
    if real in PROIBIDOS or real == casa:
        raise ErroFonte(f"diretório amplo demais para ser alvo: {real}")
    for p in proibidos_extra:
        if not p:
            continue
        rp = os.path.realpath(p)
        if real == rp or real.startswith(rp + os.sep) or rp.startswith(real + os.sep):
            raise ErroFonte("os dados do próprio Alfred não podem ser diretório alvo")
    return real


def raiz_valida(caminho, proibidos_extra=()):
    """A raiz cadastrada ainda é ela mesma? Revalida proibidos e exige que o destino real não tenha mudado
    (um diretório trocado por symlink depois do cadastro não entra em índice, contexto ou sandbox)."""
    try:
        return resolver_diretorio(caminho, proibidos_extra) == caminho
    except ErroFonte:
        return False


def dentro(raiz, caminho):
    """True se `caminho` (resolvido) fica dentro de `raiz` (resolvida)."""
    r = os.path.realpath(raiz)
    c = os.path.realpath(caminho)
    return c == r or c.startswith(r + os.sep)


def glob_regex(padrao):
    """Glob com ** (qualquer profundidade), * (sem barra) e ? sobre caminho relativo POSIX."""
    i, out = 0, ""
    while i < len(padrao):
        ch = padrao[i]
        if padrao.startswith("**/", i):
            out += r"(?:.*/)?"
            i += 3
            continue
        if padrao.startswith("**", i):
            out += r".*"
            i += 2
            continue
        if ch == "*":
            out += r"[^/]*"
        elif ch == "?":
            out += r"[^/]"
        else:
            out += re.escape(ch)
        i += 1
    return re.compile(out + r"\Z")


def casa_globs(rel, globs):
    if not globs:
        return True
    incl = [g for g in globs if not g.startswith("!")]
    excl = [g[1:] for g in globs if g.startswith("!")]
    if incl and not any(glob_regex(g).match(rel) for g in incl):
        return False
    return not any(glob_regex(g).match(rel) for g in excl)


def validar_globs(globs):
    if globs is None:
        return ["**/*"]
    if not isinstance(globs, list) or len(globs) > 50:
        raise ErroFonte("globs deve ser lista (até 50 padrões)")
    out = []
    for g in globs:
        if not isinstance(g, str) or not g.strip() or len(g) > 200 or "\x00" in g or g.lstrip("!").startswith("/") \
                or ".." in g.split("/"):
            raise ErroFonte(f"glob inválido: {g!r}")
        out.append(g.strip())
    return out or ["**/*"]


def eh_segredo(rel):
    return bool(RE_SEGREDO_NOME.search(rel))


def eh_texto_nome(rel):
    nome = rel.rsplit("/", 1)[-1]
    if nome in TEXTO_NOMES:
        return True
    _, ext = os.path.splitext(nome.lower())
    return ext in TEXTO_EXT or nome.lower().endswith(".env.example")


def _git_lista(raiz):
    try:
        r = subprocess.run(["git", "-C", raiz, "ls-files", "-co", "--exclude-standard", "-z"],
                           capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    return [p for p in r.stdout.decode("utf-8", "replace").split("\x00") if p]


def _gitignore_simples(raiz):
    pad = []
    try:
        with open(os.path.join(raiz, ".gitignore"), encoding="utf-8", errors="replace") as f:
            for l in f:
                l = l.strip()
                if l and not l.startswith("#") and not l.startswith("!"):
                    pad.append(l)
    except OSError:
        pass
    return pad


def _ignorado(rel, padroes):
    partes = rel.split("/")
    for p in padroes:
        ancorado = p.startswith("/")
        p = p.strip("/")
        if ancorado:
            if fnmatch.fnmatch(rel, p) or rel.startswith(p + "/"):
                return True
        elif any(fnmatch.fnmatch(x, p) for x in partes) or fnmatch.fnmatch(rel, p):
            return True
    return False


def eh_repositorio(raiz):
    try:
        r = subprocess.run(["git", "-C", raiz, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                           timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def listar(raiz, globs=None):
    """(arquivos relativos, omitidos) do diretório alvo, respeitando .gitignore, globs, texto e segredo.
    `omitidos` é uma lista de (rel, motivo) — só para a prévia, sem conteúdo."""
    raiz = os.path.realpath(raiz)
    globs = globs or ["**/*"]
    rels = _git_lista(raiz)
    if rels is None:
        rels = []
        ign = _gitignore_simples(raiz)
        for d, dirs, arqs in os.walk(raiz):
            dirs[:] = sorted(x for x in dirs if x not in PODA and not os.path.islink(os.path.join(d, x)))
            for a in sorted(arqs):
                rel = os.path.relpath(os.path.join(d, a), raiz).replace(os.sep, "/")
                if not _ignorado(rel, ign):
                    rels.append(rel)
                if len(rels) > MAX_ARQUIVOS:
                    break
    arquivos, omitidos = [], []
    for rel in sorted(set(rels))[:MAX_ARQUIVOS]:
        if any(p in PODA for p in rel.split("/")[:-1]):
            continue
        if not casa_globs(rel, globs):
            continue
        if eh_segredo(rel):
            omitidos.append((rel, "segredo"))
            continue
        if not eh_texto_nome(rel):
            continue
        cam = os.path.join(raiz, rel)
        if os.path.islink(cam) and not dentro(raiz, cam):
            omitidos.append((rel, "fora do diretório"))
            continue
        try:
            st = os.stat(cam)
        except OSError:
            continue
        if st.st_size > MAX_ARQUIVO:
            omitidos.append((rel, "grande demais"))
            continue
        arquivos.append(rel)
    return arquivos, omitidos


def ler_texto(raiz, rel):
    """Conteúdo de texto de raiz/rel, ou None (binário, fora da raiz, segredo, grande)."""
    if eh_segredo(rel) or rel.startswith("/") or ".." in rel.split("/"):
        return None
    cam = os.path.join(raiz, rel)
    if not dentro(raiz, cam):
        return None
    try:
        fd = os.open(cam, os.O_RDONLY | os.O_NOFOLLOW)  # symlink trocado entre a checagem e a abertura: recusa
        with os.fdopen(fd, "rb") as f:
            dados = f.read(MAX_ARQUIVO + 1)
    except OSError:
        return None
    if len(dados) > MAX_ARQUIVO or b"\x00" in dados[:8192]:
        return None
    return dados.decode("utf-8", "replace")


def hash_texto(texto):
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def trechos(texto, linhas=LINHAS_TRECHO):
    """[(linha_ini, linha_fim, texto)] — janelas de linhas, 1-based, inclusivas."""
    ls = texto.splitlines()
    out = []
    for i in range(0, len(ls), linhas):
        bloco = "\n".join(ls[i:i + linhas])
        if not bloco.strip():
            continue
        out.append((i + 1, min(i + linhas, len(ls)), bloco[:MAX_CHARS_TRECHO]))
    return out


def tokens(texto):
    """Estimativa conservadora para contexto: código/JSON 3,2 e prosa 3,8 caracteres por token, mais 10%."""
    codigo = bool(re.search(r"(?m)^\s*(?:def |class |import |from .+ import |function |const |let |SELECT |\{|\[)|[{};]", texto))
    divisor = 32 if codigo else 38  # décimos de caractere por token
    return max(1, (len(texto) * 11 + divisor - 1) // divisor)
