# alfred_projetos.py — projetos, conversas, turnos, diretórios alvo, contexto, memória e busca.
#
# G29 projetos/conversas/turnos · G31 pacote de contexto com snapshot · G32 memória ·
# G33 busca FTS5 · G40 diretórios alvo e modo. Mesmo SQLite do histórico (0600), mesma
# conexão e mesmo lock do `Memoria`; migração versionada por PRAGMA user_version com
# backup antes de mexer num banco que já tem dados.
#
# Isolamento: tudo que alimenta contexto tem um `escopo` — o id do projeto, ou
# "avulsa:<conversa>" para conversa sem projeto. Um pacote de contexto só lê memória e
# trechos do escopo da conversa e só dos diretórios incluídos nela. Segredos passam pelo
# mesmo redator do harness antes de entrar em memória, snapshot ou índice.
import hashlib
import json
import math
import os
import re
import sys
import threading
import time
import uuid

import alfred_fontes as fontes
from alfred_trava import trava_do_banco

_AQUI = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.join(os.path.dirname(_AQUI), "harness", "src")


def redact(texto):
    """O redator do harness (importado no uso: o backend sobe mesmo sem o harness carregado)."""
    if os.path.isdir(_SRC) and _SRC not in sys.path:
        sys.path.insert(0, _SRC)
    from harness.execution.minimize import redact as _r
    return _r(texto)

VERSAO_ESQUEMA = 7
MODOS_CONVERSA = ("local", "worktree")
PERMISSOES_CONVERSA = ("auto", "perguntar", "agente", "conversar")
DESTINOS = ("auto", "local", "claude", "codex")
TIPOS_MEMORIA = ("fato", "decisao", "resumo")
ESTADOS_TURNO = ("executando", "aguardando_decisao", "aguardando_aprovacao", "concluido", "falhou", "cancelado")
RE_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
RE_COMANDO = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
# Permissões do agente por projeto (G37). Valores: auto | perguntar | negar. Padrão D2.
PERMISSOES_PADRAO = {"ler_fontes": "auto", "executar_sandbox": "auto", "iniciar_esteira": "perguntar",
                     "escrever_worktree": "perguntar", "aplicar_diff": "perguntar", "efeito_externo": "perguntar"}
# O que nunca pode virar automático (D2): escrita só com diff aprovado; efeito externo sempre aprovado.
NUNCA_AUTO = ("escrever_worktree", "aplicar_diff", "efeito_externo", "iniciar_esteira")
ORCAMENTO_TOKENS = 6000
RE_DECISAO = re.compile(r"^\s*(?:[-*]\s*)?(?:decis[aã]o|decidimos|decidido|ficou decidido)\s*[:\-–]\s*(.+)$", re.I)
RE_FATO = re.compile(r"^\s*(?:[-*]\s*)?(?:fato|lembre(?:-se)?|lembrar|nota|importante)\s*[:\-–]\s*(.+)$", re.I)
PARADAS = set("""a o e é de da do das dos em no na nos nas um uma uns umas para por com sem que se ao à às os as
como mais mas ou ser são foi era isso este esta esse essa aquele aquela the and or of to in on for with is are be
it this that what how qual quais onde quando porque por que me te lhe nos vos eles elas ele ela eu tu você vocês""".split())

ESQUEMA_V3 = """
CREATE TABLE IF NOT EXISTS projetos (
    id TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    descricao TEXT NOT NULL DEFAULT '',
    criado REAL NOT NULL,
    atualizado REAL NOT NULL,
    modo_padrao TEXT NOT NULL DEFAULT 'local',
    indexacao INTEGER NOT NULL DEFAULT 0,
    embeddings INTEGER NOT NULL DEFAULT 0,
    permissoes TEXT NOT NULL DEFAULT '{}',
    detectado TEXT NOT NULL DEFAULT '{}',
    arquivado INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS projeto_diretorios (
    projeto_id TEXT NOT NULL,
    caminho TEXT NOT NULL,
    papel TEXT NOT NULL,
    globs TEXT NOT NULL,
    indexar INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (projeto_id, caminho)
);
CREATE TABLE IF NOT EXISTS conversa_diretorios (
    conversa_id TEXT NOT NULL,
    caminho TEXT NOT NULL,
    papel TEXT NOT NULL,
    globs TEXT NOT NULL,
    indexar INTEGER NOT NULL DEFAULT 1,
    origem TEXT NOT NULL,
    incluido INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (conversa_id, caminho)
);
CREATE TABLE IF NOT EXISTS turnos (
    id TEXT PRIMARY KEY,
    conversa_id TEXT NOT NULL,
    n INTEGER NOT NULL,
    command_id TEXT NOT NULL,
    criado REAL NOT NULL,
    atualizado REAL NOT NULL,
    tipo TEXT NOT NULL DEFAULT 'consulta',
    pedido TEXT NOT NULL,
    preset TEXT,
    destino TEXT NOT NULL DEFAULT 'auto',
    permissao TEXT NOT NULL DEFAULT 'perguntar',
    request_id TEXT,
    estado TEXT NOT NULL,
    resposta TEXT,
    erro TEXT,
    choice_id TEXT,
    resultado TEXT,
    snapshot_id TEXT,
    custo_usd REAL,
    custo_conhecido INTEGER NOT NULL DEFAULT 1,
    dur_ms INTEGER,
    trabalho TEXT NOT NULL DEFAULT '{}',
    UNIQUE (conversa_id, command_id)
);
CREATE INDEX IF NOT EXISTS turnos_conversa ON turnos(conversa_id, n);
CREATE TABLE IF NOT EXISTS contexto_snapshots (
    id TEXT PRIMARY KEY,
    conversa_id TEXT NOT NULL,
    turno_id TEXT,
    criado REAL NOT NULL,
    digest TEXT NOT NULL,
    pacote TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS memoria (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    escopo TEXT NOT NULL,
    conversa_id TEXT,
    tipo TEXT NOT NULL,
    texto TEXT NOT NULL,
    fonte TEXT NOT NULL DEFAULT '{}',
    criado REAL NOT NULL,
    atualizado REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS memoria_escopo ON memoria(escopo);
CREATE TABLE IF NOT EXISTS fontes (
    escopo TEXT NOT NULL,
    raiz TEXT NOT NULL,
    arquivo TEXT NOT NULL,
    hash TEXT NOT NULL,
    tamanho INTEGER NOT NULL,
    indexado REAL NOT NULL,
    PRIMARY KEY (escopo, raiz, arquivo)
);
CREATE TABLE IF NOT EXISTS trechos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    escopo TEXT NOT NULL,
    raiz TEXT NOT NULL,
    arquivo TEXT NOT NULL,
    linha_ini INTEGER NOT NULL,
    linha_fim INTEGER NOT NULL,
    hash TEXT NOT NULL,
    texto TEXT NOT NULL,
    vetor BLOB,
    vetor_modelo TEXT
);
CREATE INDEX IF NOT EXISTS trechos_arquivo ON trechos(escopo, raiz, arquivo);
CREATE TABLE IF NOT EXISTS artefatos (
    id TEXT PRIMARY KEY,
    conversa_id TEXT NOT NULL,
    turno_id TEXT,
    request_id TEXT,
    tipo TEXT NOT NULL,
    nome TEXT NOT NULL,
    versao INTEGER NOT NULL,
    hash TEXT NOT NULL,
    tamanho INTEGER NOT NULL,
    conteudo TEXT NOT NULL,
    meta TEXT NOT NULL DEFAULT '{}',
    criado REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS artefatos_conversa ON artefatos(conversa_id, criado);
CREATE TABLE IF NOT EXISTS planos (
    id TEXT PRIMARY KEY,
    conversa_id TEXT NOT NULL,
    turno_id TEXT NOT NULL,
    estado TEXT NOT NULL,
    objetivo TEXT NOT NULL,
    criado REAL NOT NULL,
    atualizado REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS passos (
    id TEXT PRIMARY KEY,
    plano_id TEXT NOT NULL,
    n INTEGER NOT NULL,
    tipo TEXT NOT NULL,
    descricao TEXT NOT NULL,
    papel TEXT NOT NULL DEFAULT 'executor',
    args TEXT NOT NULL DEFAULT '{}',
    estado TEXT NOT NULL,
    resultado TEXT,
    atualizado REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS aprovacoes (
    id TEXT PRIMARY KEY,
    conversa_id TEXT NOT NULL,
    turno_id TEXT,
    passo_id TEXT,
    acao TEXT NOT NULL,
    resumo TEXT NOT NULL,
    detalhe TEXT NOT NULL DEFAULT '{}',
    estado TEXT NOT NULL,
    escopo TEXT,
    criado REAL NOT NULL,
    decidido REAL
);
CREATE TABLE IF NOT EXISTS permissoes_conversa (
    conversa_id TEXT NOT NULL,
    acao TEXT NOT NULL,
    criado REAL NOT NULL,
    PRIMARY KEY (conversa_id, acao)
);
CREATE TABLE IF NOT EXISTS comandos (
    id TEXT PRIMARY KEY,
    tipo TEXT NOT NULL,
    alvo TEXT NOT NULL,
    criado REAL NOT NULL,
    resposta TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS busca USING fts5(
    tipo UNINDEXED, ref UNINDEXED, escopo UNINDEXED, conversa_id UNINDEXED, titulo, texto,
    tokenize='unicode61 remove_diacritics 2'
);
"""
# v4 (roadmap): catálogo de skills/agentes (G41/G42) e supervisão (G44).
ESQUEMA_V4 = """
CREATE TABLE IF NOT EXISTS catalogo (
    id TEXT PRIMARY KEY,
    escopo TEXT NOT NULL,
    raiz TEXT NOT NULL,
    caminho TEXT NOT NULL,
    tipo TEXT NOT NULL,
    nome TEXT NOT NULL,
    descricao TEXT NOT NULL DEFAULT '',
    hash TEXT NOT NULL,
    hash_habilitado TEXT,
    corpo TEXT NOT NULL,
    recursos TEXT NOT NULL DEFAULT '[]',
    scripts TEXT NOT NULL DEFAULT '[]',
    meta TEXT NOT NULL DEFAULT '{}',
    estado TEXT NOT NULL,
    fixado_projeto INTEGER NOT NULL DEFAULT 0,
    presente INTEGER NOT NULL DEFAULT 1,
    descoberto REAL NOT NULL,
    atualizado REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS catalogo_escopo ON catalogo(escopo);
CREATE TABLE IF NOT EXISTS catalogo_fixos (
    conversa_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    criado REAL NOT NULL,
    PRIMARY KEY (conversa_id, item_id)
);
CREATE TABLE IF NOT EXISTS skill_uso (
    turno_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    conversa_id TEXT NOT NULL,
    hash TEXT NOT NULL,
    destino TEXT NOT NULL,
    motivo TEXT NOT NULL,
    criado REAL NOT NULL,
    PRIMARY KEY (turno_id, item_id)
);
CREATE TABLE IF NOT EXISTS supervisoes (
    id TEXT PRIMARY KEY,
    conversa_id TEXT NOT NULL,
    turno_id TEXT NOT NULL,
    estado TEXT NOT NULL,
    objetivo TEXT NOT NULL,
    criterios TEXT NOT NULL,
    trabalhador TEXT NOT NULL,
    juiz TEXT NOT NULL,
    max_rodadas INTEGER NOT NULL,
    rodada INTEGER NOT NULL DEFAULT 0,
    teto_chamadas INTEGER,
    teto_usd REAL,
    gasto TEXT NOT NULL DEFAULT '{}',
    motivo TEXT,
    criado REAL NOT NULL,
    atualizado REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS supervisao_rodadas (
    id TEXT PRIMARY KEY,
    supervisao_id TEXT NOT NULL,
    n INTEGER NOT NULL,
    trabalhador TEXT NOT NULL,
    request_id TEXT NOT NULL,
    entrega TEXT,
    juiz TEXT,
    julgamento TEXT,
    veredito TEXT,
    feedback TEXT,
    criado REAL NOT NULL,
    UNIQUE (supervisao_id, n)
);
"""
# v5 (Fase S): regime da conversa (Livre/Equilibrado/Protegido), pasta de trabalho, ajustes registrados,
# pontos de retorno ("desfaz isso"), preferências/dicas, reservas persistidas e turno filho (pai).
ESQUEMA_V5 = """
CREATE TABLE IF NOT EXISTS ajustes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversa_id TEXT,
    campo TEXT NOT NULL,
    de TEXT,
    para TEXT,
    origem TEXT NOT NULL,
    turno_id TEXT,
    criado REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ajustes_conversa ON ajustes(conversa_id, id);
CREATE TABLE IF NOT EXISTS pontos_retorno (
    id TEXT PRIMARY KEY,
    conversa_id TEXT NOT NULL,
    turno_id TEXT,
    raiz TEXT NOT NULL,
    arquivos TEXT NOT NULL,
    criado REAL NOT NULL,
    desfeito REAL
);
CREATE INDEX IF NOT EXISTS pontos_conversa ON pontos_retorno(conversa_id, criado);
CREATE TABLE IF NOT EXISTS preferencias (
    chave TEXT PRIMARY KEY,
    valor TEXT NOT NULL,
    atualizado REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS reservas (
    tipo TEXT NOT NULL,
    alvo TEXT NOT NULL,
    dono TEXT NOT NULL,
    desde REAL NOT NULL,
    expira REAL NOT NULL,
    PRIMARY KEY (tipo, alvo)
);
CREATE INDEX IF NOT EXISTS comandos_criado ON comandos(criado);
"""
COLUNAS_V5_CONVERSA = (("regime", "TEXT"), ("pasta", "TEXT"), ("sandbox", "INTEGER NOT NULL DEFAULT 0"),
                       ("teto_usd", "REAL"), ("skills_ligadas", "INTEGER NOT NULL DEFAULT 1"),
                       ("supervisora", "TEXT NOT NULL DEFAULT '{}'"))
REGIMES = ("livre", "equilibrado", "protegido")
REGIME_PADRAO = "livre"
ORIGENS_AJUSTE = ("opcoes", "comando", "linguagem", "migracao", "sistema")
COMANDOS_TTL_S = 30 * 86400   # idempotência: respostas de comandos ficam 30 dias (lacuna 17)

COLUNAS_CONVERSA = (
    ("projeto_id", "TEXT"), ("modo", "TEXT NOT NULL DEFAULT 'local'"), ("estado", "TEXT NOT NULL DEFAULT 'ociosa'"),
    ("preset", "TEXT"), ("destino", "TEXT NOT NULL DEFAULT 'auto'"),
    ("permissao", "TEXT NOT NULL DEFAULT 'perguntar'"), ("resumo", "TEXT NOT NULL DEFAULT ''"),
    ("resumo_ate", "INTEGER NOT NULL DEFAULT 0"), ("worktree", "TEXT"), ("arquivada", "INTEGER NOT NULL DEFAULT 0"),
)


class Erro(Exception):
    def __init__(self, codigo, msg, tipo="invalid_request_error"):
        super().__init__(msg)
        self.codigo, self.msg, self.tipo = codigo, msg, tipo


def _j(v):
    return json.dumps(v, ensure_ascii=False, sort_keys=True)


def _l(v, padrao=None):
    try:
        return json.loads(v) if v else padrao
    except ValueError:
        return padrao


def limpar(texto):
    """Texto sem segredo (mesmo redator do harness) → (texto, nº de redações)."""
    return redact(texto or "")


def digest(obj):
    return hashlib.sha256(_j(obj).encode("utf-8")).hexdigest()


def termos(texto, maximo=12):
    vistos, out = set(), []
    for t in re.findall(r"[\wÀ-ÿ]{3,}", (texto or "").lower()):
        if t in PARADAS or t in vistos or t.isdigit():
            continue
        vistos.add(t)
        out.append(t)
        if len(out) >= maximo:
            break
    return out


def consulta_fts(texto, maximo=12):
    """Consulta FTS5 segura: termos entre aspas unidos por OR (sem sintaxe vinda do usuário)."""
    ts = termos(texto, maximo)
    return " OR ".join('"' + t.replace('"', "") + '"' for t in ts)


class Estudio:
    """Projetos, conversas e tudo o que alimenta o contexto delas."""

    def __init__(self, memoria, dados_proibidos=()):
        self.m = memoria
        self.db = memoria.db
        self.lock = memoria.lock
        self.proibidos = tuple(p for p in dados_proibidos if p)
        self.backup_migracao = None
        self.perfil_global = None
        self.ao_concluir_turno = None
        self.ao_apagar_conversa = None
        self.ao_finalizar_apagar_conversa = None
        self._exclusao_lock = threading.RLock()
        self.trava_taint_navegador = trava_do_banco(memoria.caminho)
        self.ao_ajuste = None  # ligado ao barramento pelo montador (evento "ajuste" só com ids)
        self._indexando = {}
        self._idx_lock = threading.Lock()
        self.migrar()
        self.expurgar_comandos()

    # ------------------------------------------------------------ migração
    def migrar(self):
        with self.lock:
            versao = self.db.execute("PRAGMA user_version").fetchone()[0]
            tem_dados = self.db.execute("SELECT (SELECT COUNT(*) FROM chamadas) + (SELECT COUNT(*) FROM conversas)"
                                        ).fetchone()[0]
        if versao >= VERSAO_ESQUEMA:
            return
        if versao > 0 or tem_dados:
            # Preserva também bancos com projetos ou preferências, mesmo sem conversas.
            self.backup_migracao = self.m.backup(prefixo=f"antes-migracao-v{VERSAO_ESQUEMA}")
        if versao < 3:
            self._migrar_v3()
        if versao < 4:
            with self.lock:
                self.db.execute("BEGIN")
                try:
                    for stmt in [s for s in ESQUEMA_V4.split(";") if s.strip()]:
                        self.db.execute(stmt)
                    self.db.execute("PRAGMA user_version=4")
                    self.db.execute("COMMIT")
                except Exception:
                    self.db.execute("ROLLBACK")
                    raise
        if versao < 5:
            self._migrar_v5(tem_dados)
        self._migrar_v6()
        self._migrar_v7()

    def _migrar_v7(self):
        with self.lock:
            if self.db.execute("PRAGMA user_version").fetchone()[0] >= 7:
                return
            self.db.execute("BEGIN")
            try:
                for tabela, colunas in {
                    "conversas": (("usar_global", "INTEGER NOT NULL DEFAULT 1"),
                                  ("permitir_web_externa", "INTEGER NOT NULL DEFAULT 0")),
                    "projetos": (("navegador_politica", "TEXT NOT NULL DEFAULT '{}'"),),
                    "memoria": (("estado", "TEXT NOT NULL DEFAULT 'ativo'"),
                                ("conflito_com", "INTEGER"),
                                ("confianca", "TEXT NOT NULL DEFAULT 'manual'")),
                }.items():
                    existentes = {r[1] for r in self.db.execute(f"PRAGMA table_info({tabela})")}
                    for nome, definicao in colunas:
                        if nome not in existentes:
                            self.db.execute(f"ALTER TABLE {tabela} ADD COLUMN {nome} {definicao}")
                # A coluna tem o padrão do esquema; conversas existentes ainda não consentiram.
                self.db.execute("UPDATE conversas SET usar_global=0")
                self.db.execute("PRAGMA user_version=7")
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise

    def _migrar_v6(self):
        """2.3.0: modelo escolhido por provedor na conversa e o modelo registrado em cada turno."""
        with self.lock:
            if self.db.execute("PRAGMA user_version").fetchone()[0] >= 6:
                return
            self.db.execute("BEGIN")
            try:
                if "modelos" not in {r[1] for r in self.db.execute("PRAGMA table_info(conversas)")}:
                    self.db.execute("ALTER TABLE conversas ADD COLUMN modelos TEXT NOT NULL DEFAULT '{}'")
                if "modelo" not in {r[1] for r in self.db.execute("PRAGMA table_info(turnos)")}:
                    self.db.execute("ALTER TABLE turnos ADD COLUMN modelo TEXT")
                self.db.execute("PRAGMA user_version=6")
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise

    def _migrar_v5(self, tem_dados):
        """Fase S: o padrão novo é Livre, mas conversas que já existiam mantêm o comportamento que tinham
        (Protegido: worktree, diff aprovado, sandbox) — nada configurado na v2.0.0 se perde (A5)."""
        with self.lock:
            self.db.execute("BEGIN")
            try:
                cols = {r[1] for r in self.db.execute("PRAGMA table_info(conversas)")}
                for nome, tipo in COLUNAS_V5_CONVERSA:
                    if nome not in cols:
                        self.db.execute(f"ALTER TABLE conversas ADD COLUMN {nome} {tipo}")
                if "pai" not in {r[1] for r in self.db.execute("PRAGMA table_info(turnos)")}:
                    self.db.execute("ALTER TABLE turnos ADD COLUMN pai TEXT")
                for stmt in [s for s in ESQUEMA_V5.split(";") if s.strip()]:
                    self.db.execute(stmt)
                agora = time.time()
                antigas = [r[0] for r in self.db.execute("SELECT id FROM conversas WHERE regime IS NULL")]
                for cid in antigas:
                    self.db.execute("UPDATE conversas SET regime='protegido', sandbox=1 WHERE id=?", (cid,))
                    self.db.execute("INSERT INTO ajustes (conversa_id, campo, de, para, origem, criado)"
                                    " VALUES (?,?,?,?,?,?)", (cid, "regime", None, "protegido", "migracao", agora))
                if tem_dados:
                    # Aviso único e dispensável na primeira abertura depois de atualizar.
                    self.db.execute("INSERT OR IGNORE INTO preferencias VALUES (?,?,?)",
                                    ("dica:aviso_regime", _j("pendente"), agora))
                self.db.execute("PRAGMA user_version=5")  # v6 em seguida (_migrar_v6)
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise

    def _migrar_v3(self):
        with self.lock:
            self.db.execute("BEGIN")
            try:
                cols = {r[1] for r in self.db.execute("PRAGMA table_info(conversas)")}
                for nome, tipo in COLUNAS_CONVERSA:
                    if nome not in cols:
                        self.db.execute(f"ALTER TABLE conversas ADD COLUMN {nome} {tipo}")
                for stmt in [s for s in ESQUEMA_V3.split(";") if s.strip()]:
                    self.db.execute(stmt)
                # Conversas antigas (API) entram na busca como avulsas.
                for c in self.db.execute("SELECT id, titulo FROM conversas").fetchall():
                    texto = "\n".join(r[0] for r in self.db.execute(
                        "SELECT conteudo FROM mensagens WHERE conversa_id=? ORDER BY id", (c["id"],)))
                    self._fts_add("conversa", c["id"], "avulsa:" + c["id"], c["id"], c["titulo"], limpar(texto)[0])
                self.db.execute("PRAGMA user_version=3")
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise

    # -------------------------------------------------------------- busca
    def _fts_add(self, tipo, ref, escopo, conversa_id, titulo, texto):
        self.db.execute("INSERT INTO busca (tipo, ref, escopo, conversa_id, titulo, texto) VALUES (?,?,?,?,?,?)",
                        (tipo, str(ref), escopo, conversa_id or "", titulo or "", texto or ""))

    def _fts_del(self, tipo, ref):
        self.db.execute("DELETE FROM busca WHERE tipo=? AND ref=?", (tipo, str(ref)))

    def buscar(self, q, *, escopo=None, conversa_id=None, tipos=None, limite=30):
        """G33: busca local. Sem escopo = global (tela do dono); com escopo, só daquele projeto/avulsa."""
        expr = consulta_fts(q)
        if not expr:
            return []
        onde, args = ["busca MATCH ?"], [expr]
        if escopo:
            onde.append("escopo=?")
            args.append(escopo)
        if conversa_id:
            onde.append("conversa_id=?")
            args.append(conversa_id)
        if tipos:
            onde.append("tipo IN (%s)" % ",".join("?" * len(tipos)))
            args += list(tipos)
        args.append(max(1, min(int(limite), 200)))
        with self.lock:
            linhas = self.db.execute(
                "SELECT tipo, ref, escopo, conversa_id, titulo, snippet(busca, 5, '[', ']', ' … ', 16) AS trecho,"
                " bm25(busca) AS rank FROM busca WHERE " + " AND ".join(onde) + " ORDER BY rank LIMIT ?",
                args).fetchall()
        return [dict(l) for l in linhas]

    # ------------------------------------------------------------ projetos
    def _projeto(self, pid):
        l = self.db.execute("SELECT * FROM projetos WHERE id=?", (pid,)).fetchone()
        if l is None:
            raise Erro(404, f"projeto {pid} não existe", "not_found")
        return l

    def _proj_dict(self, l, com_dirs=True):
        d = dict(l)
        d["indexacao"] = bool(d["indexacao"])
        d["embeddings"] = bool(d["embeddings"])
        d["arquivado"] = bool(d["arquivado"])
        d["permissoes"] = {**PERMISSOES_PADRAO, **_l(d["permissoes"], {})}
        d["detectado"] = _l(d["detectado"], {})
        if com_dirs:
            d["diretorios"] = [self._dir_dict(x) for x in self.db.execute(
                "SELECT * FROM projeto_diretorios WHERE projeto_id=? ORDER BY caminho", (d["id"],))]
        return d

    @staticmethod
    def _dir_dict(l):
        d = dict(l)
        d["globs"] = _l(d["globs"], ["**/*"])
        d["indexar"] = bool(d["indexar"])
        if "incluido" in d:
            d["incluido"] = bool(d["incluido"])
        return d

    def validar_diretorios(self, itens, origem=None):
        if not isinstance(itens, list) or len(itens) > 20:
            raise Erro(400, "diretorios deve ser lista (até 20)")
        out, vistos, principais = [], set(), 0
        for it in itens:
            if not isinstance(it, dict):
                raise Erro(400, "cada diretório é um objeto {caminho, papel, globs, indexar}")
            try:
                cam = fontes.resolver_diretorio(it.get("caminho"), self.proibidos)
                globs = fontes.validar_globs(it.get("globs"))
            except fontes.ErroFonte as e:
                raise Erro(400, str(e))
            papel = it.get("papel") or "leitura"
            if papel not in fontes.PAPEIS:
                raise Erro(400, f"papel deve ser um de {fontes.PAPEIS}")
            if cam in vistos:
                raise Erro(400, f"diretório repetido: {cam}")
            vistos.add(cam)
            principais += papel == "trabalho"
            d = {"caminho": cam, "papel": papel, "globs": globs, "indexar": bool(it.get("indexar", True))}
            if origem is not None:
                d["origem"] = it.get("origem") if it.get("origem") in ("projeto", "conversa") else origem
                d["incluido"] = bool(it.get("incluido", True))
            out.append(d)
        if principais > 1:
            raise Erro(400, "só um diretório pode ser o principal (papel trabalho)")
        return out

    def criar_projeto(self, doc, comando=None):
        if not isinstance(doc, dict):
            raise Erro(400, "corpo deve ser objeto JSON")
        nome = " ".join(str(doc.get("nome") or "").split())[:120]
        if not nome:
            raise Erro(400, "nome do projeto obrigatório")
        modo = doc.get("modo_padrao") or "local"
        if modo not in MODOS_CONVERSA:
            raise Erro(400, f"modo_padrao deve ser um de {MODOS_CONVERSA}")
        dirs = self.validar_diretorios(doc.get("diretorios") or [])
        perms = self.validar_permissoes(doc.get("permissoes") or {})
        consent = bool(doc.get("indexacao"))
        if bool(doc.get("embeddings")) and not consent:
            raise Erro(400, "embeddings exigem consentimento de indexação")
        pid = "p-" + uuid.uuid4().hex[:12]
        agora = time.time()
        with self.lock:
            if comando:
                feito = self._comando_feito(comando, "criar_projeto")
                if feito:
                    return feito
            self.db.execute("BEGIN")
            try:
                self.db.execute(
                    "INSERT INTO projetos (id, nome, descricao, criado, atualizado, modo_padrao, indexacao,"
                    " embeddings, permissoes, detectado) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (pid, nome, str(doc.get("descricao") or "")[:2000], agora, agora, modo, int(consent),
                     int(bool(doc.get("embeddings"))), _j(perms), _j(doc.get("detectado") or {})))
                for d in dirs:
                    self.db.execute("INSERT INTO projeto_diretorios VALUES (?,?,?,?,?)",
                                    (pid, d["caminho"], d["papel"], _j(d["globs"]), int(d["indexar"])))
                self._fts_add("projeto", pid, pid, "", nome, str(doc.get("descricao") or ""))
                res = self._proj_dict(self._projeto(pid))
                if comando:
                    self._comando_gravar(comando, "criar_projeto", pid, res)
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise
        return res

    def validar_permissoes(self, perms):
        if not isinstance(perms, dict):
            raise Erro(400, "permissoes deve ser objeto")
        out = {}
        for k, v in perms.items():
            if k not in PERMISSOES_PADRAO:
                raise Erro(400, f"permissão desconhecida: {k}")
            if v not in ("auto", "perguntar", "negar"):
                raise Erro(400, f"{k}: valor deve ser auto, perguntar ou negar")
            if v == "auto" and k in NUNCA_AUTO:
                raise Erro(400, f"{k} nunca é automático: escrita e efeitos externos exigem aprovação (D2)")
            out[k] = v
        return out

    def projetos(self, incluir_arquivados=False):
        with self.lock:
            ls = self.db.execute("SELECT * FROM projetos" + ("" if incluir_arquivados else " WHERE arquivado=0") +
                                 " ORDER BY atualizado DESC").fetchall()
            out = []
            for l in ls:
                d = self._proj_dict(l)
                cs = self.db.execute("SELECT estado, COUNT(*) FROM conversas WHERE projeto_id=? AND arquivada=0"
                                     " GROUP BY estado", (l["id"],)).fetchall()
                d["conversas"] = {r[0]: r[1] for r in cs}
                c = self.db.execute(
                    "SELECT COALESCE(SUM(custo_usd),0), SUM(CASE WHEN custo_conhecido=0 THEN 1 ELSE 0 END),"
                    " COUNT(*) FROM turnos t JOIN conversas c ON c.id=t.conversa_id WHERE c.projeto_id=?",
                    (l["id"],)).fetchone()
                d["custo"] = {"turnos": c[2], "custo_usd": None if (c[1] or 0) else round(c[0], 6),
                              "custo_usd_conhecido": round(c[0], 6), "sem_custo": int(c[1] or 0)}
                out.append(d)
        return out

    def projeto(self, pid):
        with self.lock:
            return self._proj_dict(self._projeto(pid))

    def atualizar_projeto(self, pid, doc):
        if not isinstance(doc, dict):
            raise Erro(400, "corpo deve ser objeto JSON")
        with self.lock:
            atual = self._proj_dict(self._projeto(pid))
        mudar = {}
        if "nome" in doc:
            nome = " ".join(str(doc["nome"] or "").split())[:120]
            if not nome:
                raise Erro(400, "nome vazio")
            mudar["nome"] = nome
        if "descricao" in doc:
            mudar["descricao"] = str(doc["descricao"] or "")[:2000]
        if "modo_padrao" in doc:
            if doc["modo_padrao"] not in MODOS_CONVERSA:
                raise Erro(400, f"modo_padrao deve ser um de {MODOS_CONVERSA}")
            mudar["modo_padrao"] = doc["modo_padrao"]
        if "indexacao" in doc:
            mudar["indexacao"] = int(bool(doc["indexacao"]))
        if "embeddings" in doc:
            if doc["embeddings"] and not (mudar.get("indexacao", int(atual["indexacao"]))):
                raise Erro(400, "embeddings exigem consentimento de indexação")
            mudar["embeddings"] = int(bool(doc["embeddings"]))
        if "permissoes" in doc:
            mudar["permissoes"] = _j({**PERMISSOES_PADRAO, **self.validar_permissoes(doc["permissoes"])})
        if "arquivado" in doc:
            mudar["arquivado"] = int(bool(doc["arquivado"]))
        dirs = self.validar_diretorios(doc["diretorios"]) if "diretorios" in doc else None
        with self.lock:
            self.db.execute("BEGIN")
            try:
                if mudar:
                    mudar["atualizado"] = time.time()
                    self.db.execute("UPDATE projetos SET " + ", ".join(f"{k}=?" for k in mudar) + " WHERE id=?",
                                    (*mudar.values(), pid))
                if dirs is not None:
                    self.db.execute("DELETE FROM projeto_diretorios WHERE projeto_id=?", (pid,))
                    for d in dirs:
                        self.db.execute("INSERT INTO projeto_diretorios VALUES (?,?,?,?,?)",
                                        (pid, d["caminho"], d["papel"], _j(d["globs"]), int(d["indexar"])))
                    # Conversas que herdam do projeto passam a ver os diretórios novos.
                    for c in self.db.execute("SELECT DISTINCT conversa_id FROM conversa_diretorios"
                                             " WHERE origem='projeto' AND conversa_id IN"
                                             " (SELECT id FROM conversas WHERE projeto_id=?)", (pid,)).fetchall():
                        self._herdar_dirs(c[0], pid)
                if mudar.get("indexacao") == 0 or mudar.get("embeddings") == 0:
                    if mudar.get("indexacao") == 0:
                        self._limpar_indice(pid)
                    else:
                        self.db.execute("UPDATE trechos SET vetor=NULL, vetor_modelo=NULL WHERE escopo=?", (pid,))
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise
            return self._proj_dict(self._projeto(pid))

    def _limpar_indice(self, escopo, raiz=None):
        cond, args = ("escopo=?", [escopo]) if raiz is None else ("escopo=? AND raiz=?", [escopo, raiz])
        ids = [r[0] for r in self.db.execute(f"SELECT id FROM trechos WHERE {cond}", args)]
        for i in ids:
            self._fts_del("trecho", i)
        self.db.execute(f"DELETE FROM trechos WHERE {cond}", args)
        self.db.execute(f"DELETE FROM fontes WHERE {cond}", args)

    def apagar_projeto(self, pid):
        """Apaga o projeto e tudo dele (conversas, turnos, memória, índice, artefatos)."""
        with self.lock:
            self._projeto(pid)
            conversas = [r[0] for r in self.db.execute("SELECT id FROM conversas WHERE projeto_id=?", (pid,))]
        for c in conversas:
            self.apagar_conversa(c)
        with self.lock:
            self.db.execute("BEGIN")
            try:
                self._limpar_indice(pid)
                for r in self.db.execute("SELECT id FROM memoria WHERE escopo=?", (pid,)).fetchall():
                    self._fts_del("memoria", r[0])
                self.db.execute("DELETE FROM memoria WHERE escopo=?", (pid,))
                self.db.execute("DELETE FROM projeto_diretorios WHERE projeto_id=?", (pid,))
                self.db.execute("DELETE FROM catalogo WHERE escopo=?", (pid,))
                self._fts_del("projeto", pid)
                self.db.execute("DELETE FROM projetos WHERE id=?", (pid,))
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise
        return True

    # ----------------------------------------------------------- comandos
    def _comando_feito(self, cid, tipo=None, alvo=None):
        """Resposta já gravada para este command_id; o mesmo id usado em outra ação ou alvo é conflito."""
        if not RE_COMANDO.match(cid or ""):
            raise Erro(400, "command_id inválido (até 128 caracteres: letras, números, . _ : -)")
        l = self.db.execute("SELECT tipo, alvo, resposta FROM comandos WHERE id=?", (cid,)).fetchone()
        if l is None:
            return None
        if (tipo is not None and l["tipo"] != tipo) or (alvo is not None and l["alvo"] != alvo):
            raise Erro(409, "command_id já usado em outra ação; gere um novo", "conflict")
        return _l(l["resposta"])

    def _comando_gravar(self, cid, tipo, alvo, resposta):
        self.db.execute("INSERT OR IGNORE INTO comandos VALUES (?,?,?,?,?)", (cid, tipo, alvo, time.time(),
                                                                             _j(resposta)))

    # ----------------------------------------------------------- conversas
    def escopo_de(self, conversa):
        return conversa["projeto_id"] or ("avulsa:" + conversa["id"])

    def _conversa(self, cid):
        l = self.db.execute("SELECT * FROM conversas WHERE id=?", (cid,)).fetchone()
        if l is None:
            raise Erro(404, f"conversa {cid} não existe", "not_found")
        return l

    def _conv_dict(self, l):
        d = dict(l)
        d["arquivada"] = bool(d.get("arquivada"))
        d["diretorios"] = [self._dir_dict(x) for x in self.db.execute(
            "SELECT * FROM conversa_diretorios WHERE conversa_id=? ORDER BY papel='trabalho' DESC, caminho",
            (d["id"],))]
        d["escopo"] = self.escopo_de(l)
        d["pendentes"] = self.db.execute("SELECT COUNT(*) FROM aprovacoes WHERE conversa_id=? AND estado='pendente'",
                                         (d["id"],)).fetchone()[0]
        d["regime"] = d.get("regime") or REGIME_PADRAO
        d["sandbox"] = bool(d.get("sandbox")) or d["regime"] == "protegido"
        d["sandbox_escolhido"] = bool(d.get("sandbox"))
        d["usar_global"] = bool(d.get("usar_global", 1))
        d["permitir_web_externa"] = bool(d.get("permitir_web_externa", 0))
        d["skills_ligadas"] = bool(d.get("skills_ligadas", 1))
        d["supervisora"] = {"ligada": False, "juiz": "auto", **_l(d.get("supervisora"), {})}
        d["modelos"] = {k: v for k, v in _l(d.get("modelos"), {}).items() if v}
        princ = self._principal(d)
        d["pasta_efetiva"] = princ["caminho"] if princ else d.get("pasta")
        return d

    def _herdar_dirs(self, cid, pid):
        """Diretórios de origem 'projeto' acompanham o projeto; sobrescritas da conversa ficam."""
        proprios = {r[0] for r in self.db.execute(
            "SELECT caminho FROM conversa_diretorios WHERE conversa_id=? AND origem='conversa'", (cid,))}
        excluidos = {r[0] for r in self.db.execute(
            "SELECT caminho FROM conversa_diretorios WHERE conversa_id=? AND origem='projeto' AND incluido=0", (cid,))}
        self.db.execute("DELETE FROM conversa_diretorios WHERE conversa_id=? AND origem='projeto'", (cid,))
        for l in self.db.execute("SELECT * FROM projeto_diretorios WHERE projeto_id=?", (pid,)).fetchall():
            if l["caminho"] in proprios:
                continue
            self.db.execute("INSERT INTO conversa_diretorios VALUES (?,?,?,?,?,?,?)",
                            (cid, l["caminho"], l["papel"], l["globs"], l["indexar"], "projeto",
                             0 if l["caminho"] in excluidos else 1))

    def criar_conversa(self, doc, comando=None):
        if not isinstance(doc, dict):
            raise Erro(400, "corpo deve ser objeto JSON")
        pid = doc.get("projeto_id") or None
        modo = doc.get("modo")
        permissao = doc.get("permissao") or "auto"
        destino = doc.get("destino") or "auto"
        regime = doc.get("regime") or self.pref("regime_padrao", REGIME_PADRAO)
        if regime not in REGIMES:
            raise Erro(400, f"regime deve ser um de {REGIMES}")
        pasta = None
        if doc.get("pasta"):
            pasta = self.resolver_pasta(doc["pasta"])
        elif not pid and not doc.get("diretorios"):
            pasta = self.pasta_inicial()
        if pasta and not doc.get("diretorios"):
            alvo = self._alvo_da_pasta(pasta)
            if alvo:
                doc = {**doc, "diretorios": [{"caminho": alvo, "papel": "trabalho", "indexar": False}]}
        if permissao not in PERMISSOES_CONVERSA:
            raise Erro(400, f"permissao deve ser uma de {PERMISSOES_CONVERSA}")
        if destino not in DESTINOS:
            raise Erro(400, f"destino deve ser um de {DESTINOS}")
        dirs = self.validar_diretorios(doc.get("diretorios") or [], origem="conversa")
        cid = doc.get("id") or uuid.uuid4().hex[:16]
        if not RE_ID.match(cid):
            raise Erro(400, "id de conversa inválido")
        agora = time.time()
        with self.lock:
            if comando:
                feito = self._comando_feito(comando, "criar_conversa")
                if feito:
                    return feito
            if pid:
                proj = self._projeto(pid)
                modo = modo or proj["modo_padrao"]
            modo = modo or "local"
            if modo not in MODOS_CONVERSA:
                raise Erro(400, f"modo deve ser um de {MODOS_CONVERSA}")
            if self.db.execute("SELECT 1 FROM conversas WHERE id=?", (cid,)).fetchone():
                raise Erro(409, f"conversa {cid} já existe", "conflict")
            self.db.execute("BEGIN")
            try:
                titulo = " ".join(str(doc.get("titulo") or "Nova conversa").split())[:120]
                self.db.execute(
                    "INSERT INTO conversas (id, titulo, criada, atualizada, projeto_id, modo, estado, preset, destino,"
                    " permissao, regime, pasta, sandbox, teto_usd, modelos, usar_global) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (cid, titulo, agora, agora, pid, modo, "ociosa", doc.get("preset") or None, destino, permissao,
                     regime, pasta, int(bool(doc.get("sandbox"))), self._teto(doc.get("teto_usd")),
                     _j(self._modelos(doc["modelos"]) if "modelos" in doc else self._modelos_padrao()), 0))
                if pid:
                    self._herdar_dirs(cid, pid)
                for d in dirs:
                    self.db.execute("INSERT OR REPLACE INTO conversa_diretorios VALUES (?,?,?,?,?,?,?)",
                                    (cid, d["caminho"], d["papel"], _j(d["globs"]), int(d["indexar"]), "conversa",
                                     int(d["incluido"])))
                self._fts_add("conversa", cid, pid or "avulsa:" + cid, cid, titulo, "")
                res = self._conv_dict(self._conversa(cid))
                if modo == "worktree" and not self._principal(res):
                    raise Erro(400, "modo Worktree exige um diretório principal (papel trabalho) num repositório git")
                if comando:
                    self._comando_gravar(comando, "criar_conversa", cid, res)
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise
        if modo == "worktree":
            p = self._principal(res)
            if not fontes.eh_repositorio(p["caminho"]):
                self.apagar_conversa(cid)
                raise Erro(400, "modo Worktree exige que o diretório principal seja um repositório git")
        return res

    @staticmethod
    def _principal(conv):
        return next((d for d in conv["diretorios"] if d["papel"] == "trabalho" and d.get("incluido", True)), None)

    def conversa(self, cid):
        with self.lock:
            d = self._conv_dict(self._conversa(cid))
            d["turnos"] = [self._turno_dict(t) for t in self.db.execute(
                "SELECT * FROM turnos WHERE conversa_id=? ORDER BY n", (cid,))]
            d["mensagens"] = [dict(m) for m in self.db.execute(
                "SELECT papel, conteudo, criada, chamada_id FROM mensagens WHERE conversa_id=? ORDER BY id", (cid,))]
            d["ajustes"] = [dict(a) for a in self.db.execute(
                "SELECT * FROM ajustes WHERE conversa_id=? ORDER BY id DESC LIMIT 100", (cid,))][::-1]
            gasto = self.db.execute("SELECT COALESCE(SUM(custo_usd),0),"
                                    " SUM(CASE WHEN custo_conhecido=0 THEN 1 ELSE 0 END)"
                                    " FROM turnos WHERE conversa_id=?", (cid,)).fetchone()
            d["gasto_usd"] = None if gasto[1] else gasto[0]
            d["gasto_usd_conhecido"] = gasto[0]
            d["turnos_sem_custo"] = int(gasto[1] or 0)
        return d

    def conversas(self, projeto_id=None, avulsas=False, limite=200):
        onde, args = ["arquivada=0"], []
        if avulsas:
            onde.append("projeto_id IS NULL")
        elif projeto_id:
            onde.append("projeto_id=?")
            args.append(projeto_id)
        args.append(max(1, min(int(limite), 1000)))
        with self.lock:
            ls = self.db.execute(
                "SELECT c.*, (SELECT COUNT(*) FROM turnos t WHERE t.conversa_id=c.id) AS n_turnos,"
                " (SELECT COUNT(*) FROM mensagens m WHERE m.conversa_id=c.id) AS mensagens,"
                " (SELECT COUNT(*) FROM aprovacoes a WHERE a.conversa_id=c.id AND a.estado='pendente') AS pendentes"
                " FROM conversas c WHERE " + " AND ".join(onde) + " ORDER BY c.atualizada DESC LIMIT ?",
                args).fetchall()
        return [{**dict(l), "arquivada": bool(l["arquivada"])} for l in ls]

    def atualizar_conversa(self, cid, doc, origem="opcoes", turno_id=None):
        with self.trava_taint_navegador:
            return self._atualizar_conversa(cid, doc, origem=origem, turno_id=turno_id)

    def _atualizar_conversa(self, cid, doc, origem="opcoes", turno_id=None):
        if not isinstance(doc, dict):
            raise Erro(400, "corpo deve ser objeto JSON")
        if "modo" in doc:
            raise Erro(400, "o modo (Local/Worktree) é escolhido na criação e fica fixo na conversa")
        if origem not in ORIGENS_AJUSTE:
            origem = "opcoes"
        if "pasta" in doc:
            self.definir_pasta(cid, doc["pasta"], origem=origem, turno_id=turno_id)
        mudar = {}
        if "regime" in doc:
            if doc["regime"] not in REGIMES:
                raise Erro(400, f"regime deve ser um de {REGIMES}")
            mudar["regime"] = doc["regime"]
        if "sandbox" in doc:
            mudar["sandbox"] = int(bool(doc["sandbox"]))
        if "teto_usd" in doc:
            mudar["teto_usd"] = self._teto(doc["teto_usd"])
        if "permitir_web_externa" in doc:
            if not isinstance(doc["permitir_web_externa"], bool):
                raise Erro(400, "permitir_web_externa deve ser booleano")
            mudar["permitir_web_externa"] = int(doc["permitir_web_externa"])
        if "usar_global" in doc:
            if not isinstance(doc["usar_global"], bool):
                raise Erro(400, "usar_global deve ser booleano")
            mudar["usar_global"] = int(doc["usar_global"])
        if "skills_ligadas" in doc:
            mudar["skills_ligadas"] = int(bool(doc["skills_ligadas"]))
        if "modelos" in doc:
            with self.lock:
                atuais = _l(self._conversa(cid)["modelos"], {})
            mudar["modelos"] = _j({k: v for k, v in {**atuais, **self._modelos(doc["modelos"], parcial=True)}.items() if v})
        if "supervisora" in doc:
            sv = doc["supervisora"]
            if not isinstance(sv, dict) or (sv.get("juiz") not in (None, *DESTINOS)):
                raise Erro(400, "supervisora deve ser {ligada: bool, juiz: auto|local|claude|codex}")
            with self.lock:
                anterior = _l(self._conversa(cid)["supervisora"], {})
            perfil = sv.get("perfil", anterior.get("perfil", "padrao"))
            if perfil not in ("padrao", "revisor_tecnico", "auditor_financeiro", "critico_premissas"):
                raise Erro(400, "perfil de juiz desconhecido")
            modelo = sv.get("modelo_juiz_local", anterior.get("modelo_juiz_local"))
            if modelo not in (None, ""):
                modelo = self._modelos({"local": modelo})["local"]
            nova_sv = {"ligada": bool(sv.get("ligada")), "juiz": sv.get("juiz") or "auto"}
            if "perfil" in sv or "perfil" in anterior:
                nova_sv["perfil"] = perfil
            if "modelo_juiz_local" in sv or "modelo_juiz_local" in anterior:
                nova_sv["modelo_juiz_local"] = modelo or None
            mudar["supervisora"] = _j(nova_sv)
        if "titulo" in doc:
            t = " ".join(str(doc["titulo"] or "").split())[:120]
            if not t:
                raise Erro(400, "título vazio")
            mudar["titulo"] = t
        for campo, validos in (("permissao", PERMISSOES_CONVERSA), ("destino", DESTINOS)):
            if campo in doc:
                if doc[campo] not in validos:
                    raise Erro(400, f"{campo} deve ser um de {validos}")
                mudar[campo] = doc[campo]
        if "preset" in doc:
            mudar["preset"] = doc["preset"] or None
        if "arquivada" in doc:
            mudar["arquivada"] = int(bool(doc["arquivada"]))
        with self.lock:
            c = self._conversa(cid)
            if "projeto_id" in doc:
                pid = doc["projeto_id"] or None
                if pid:
                    self._projeto(pid)
                if pid != c["projeto_id"]:
                    if c["projeto_id"] is not None or self.db.execute(
                            "SELECT COUNT(*) FROM turnos WHERE conversa_id=?", (cid,)).fetchone()[0]:
                        # Mudar de projeto depois de ter turnos misturaria memória e índice de escopos diferentes.
                        raise Erro(409, "só uma conversa avulsa ainda sem turnos pode entrar num projeto", "conflict")
                    mudar["projeto_id"] = pid
            correcao = None
            sv_ef = _l(mudar.get("supervisora") or c["supervisora"], {})
            if mudar.get("destino", c["destino"]) == "local" and sv_ef.get("juiz") in ("claude", "codex"):
                # 2.3.1: "Só local" com juiz externo é corrigido na origem (juiz local), com ajuste "sistema".
                correcao = _j({**sv_ef, "ligada": bool(sv_ef.get("ligada")), "juiz": "local"})
            self.db.execute("BEGIN")
            try:
                if correcao is not None:
                    self._ajuste(cid, "supervisora", mudar.get("supervisora", c["supervisora"]), correcao, "sistema",
                                 turno_id)
                    mudar.pop("supervisora", None)
                    self.db.execute("UPDATE conversas SET supervisora=? WHERE id=?", (correcao, cid))
                for k, v in mudar.items():
                    antes = c[k] if k in c.keys() else None
                    if k in ("titulo", "arquivada", "projeto_id") or str(antes) == str(v):
                        continue
                    self._ajuste(cid, k, antes, v, origem, turno_id)
                if mudar:
                    mudar["atualizada"] = time.time()
                    self.db.execute("UPDATE conversas SET " + ", ".join(f"{k}=?" for k in mudar) + " WHERE id=?",
                                    (*mudar.values(), cid))
                if mudar.get("regime") == "protegido":
                    self._preparar_protegido(cid)
                if "modelos" in mudar:  # a escolha vira também o padrão das conversas novas
                    pad = {**self._modelos_padrao_sem_lock(), **_l(mudar["modelos"], {})}
                    self.db.execute("INSERT OR REPLACE INTO preferencias VALUES (?,?,?)",
                                    ("modelos_padrao", _j(pad), time.time()))
                if mudar.get("projeto_id"):
                    self._herdar_dirs(cid, mudar["projeto_id"])
                if "titulo" in mudar:
                    self._fts_del("conversa", cid)
                    self._fts_add("conversa", cid, self.escopo_de(self._conversa(cid)), cid, mudar["titulo"], "")
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise
            return self._conv_dict(self._conversa(cid))

    # ---------------------------------------------- Fase S: regime, pasta, ajustes
    @staticmethod
    def _modelos(m, parcial=False):
        """{claude|codex|local: nome} — nome curto validado; None/"" = padrão do CLI / automático."""
        import re as _re
        if not isinstance(m, dict) or set(m) - {"claude", "codex", "local"}:
            raise Erro(400, "modelos deve ser {claude, codex, local: nome}")
        out = {}
        for k, v in m.items():
            if v in (None, ""):
                out[k] = None if parcial else None
                continue
            if not isinstance(v, str) or not _re.match(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,79}$", v.strip()):
                raise Erro(400, f"nome de modelo inválido para {k}: use letras, números e . _ : / @ + -")
            out[k] = v.strip()
        return out if parcial else {k: v for k, v in out.items() if v}

    def _modelos_padrao_sem_lock(self):
        l = self.db.execute("SELECT valor FROM preferencias WHERE chave='modelos_padrao'").fetchone()
        return _l(l[0], {}) if l else {}

    def _modelos_padrao(self):
        return {k: v for k, v in self._modelos_padrao_sem_lock().items() if v}

    @staticmethod
    def _teto(v):
        if isinstance(v, bool):
            raise Erro(400, "teto_usd deve ser número >= 0 (0 ou vazio = sem teto)")
        if v in (None, "", 0):
            return None
        if not isinstance(v, (int, float)) or (isinstance(v, float) and not math.isfinite(v)) or v < 0 or v > 100000:
            raise Erro(400, "teto_usd deve ser número >= 0 (0 ou vazio = sem teto)")
        return float(v)

    def _ajuste(self, cid, campo, de, para, origem, turno_id=None):
        """Registro do que mudou na conversa (menu de Opções, comando / ou linguagem natural)."""
        if self.ao_ajuste is not None:
            try:
                self.ao_ajuste({"conversa_id": cid, "campo": campo, "origem": origem})
            except Exception:  # noqa: BLE001 — evento é aviso, nunca falha o ajuste
                pass
        self.db.execute("INSERT INTO ajustes (conversa_id, campo, de, para, origem, turno_id, criado)"
                        " VALUES (?,?,?,?,?,?,?)", (cid, campo, None if de is None else str(de),
                                                    None if para is None else str(para), origem, turno_id, time.time()))

    def registrar_ajuste(self, cid, campo, de, para, origem, turno_id=None):
        with self.lock:
            self._ajuste(cid, campo, de, para, origem, turno_id)

    def ajustes(self, cid, limite=200):
        with self.lock:
            return [dict(a) for a in self.db.execute("SELECT * FROM ajustes WHERE conversa_id=? ORDER BY id DESC LIMIT ?",
                                                     (cid, limite))][::-1]

    def pref(self, chave, padrao=None):
        with self.lock:
            l = self.db.execute("SELECT valor FROM preferencias WHERE chave=?", (chave,)).fetchone()
        return padrao if l is None else _l(l[0], padrao)

    def definir_pref(self, chave, valor):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO preferencias VALUES (?,?,?)", (chave, _j(valor), time.time()))

    @staticmethod
    def _taint_lido(linha):
        if linha is None:
            return {'local': False, 'web': False}
        dados = _l(linha[0], None)
        if (not isinstance(dados, dict) or set(dados) != {'local', 'web'}
                or any(type(dados[k]) is not bool for k in ('local', 'web'))):
            return {'local': True, 'web': True}  # estado danificado nunca reduz proteção
        return dados

    @staticmethod
    def _dominios_navegador_validos(dominios):
        import ipaddress
        from alfred_navegador import ErroNavegador, PoliticaNavegador
        if not isinstance(dominios, list) or len(dominios) > 100:
            raise Erro(400, 'domínios devem ser lista com até 100 itens')
        saida = set()
        for item in dominios:
            try:
                nome = PoliticaNavegador._dominio(item)
                if nome == 'localhost' or nome.endswith('.localhost'):
                    raise ErroNavegador('domínio local recusado')
                try:
                    ip = ipaddress.ip_address(nome)
                except ValueError:
                    ip = None
                if ip is not None and (not ip.is_global or ip.is_multicast):
                    raise ErroNavegador('endereço interno recusado')
                saida.add(nome)
            except ErroNavegador:
                raise Erro(400, 'domínio de navegador inválido ou local') from None
        return sorted(saida)

    def definir_dominios_navegador(self, cid, dominios):
        """Substituição explícita da lista desta conversa, sem abrir rede."""
        validados = self._dominios_navegador_validos(dominios)
        with self.trava_taint_navegador, self.lock:
            self._conversa(cid)
            self.db.execute('INSERT OR REPLACE INTO preferencias VALUES (?,?,?)',
                            ('dominios_navegador:' + cid, _j(validados), time.time()))
        return validados

    def definir_dominios_navegador_projeto(self, pid, dominios):
        """Substituição explícita da lista compartilhada pelo projeto."""
        validados = self._dominios_navegador_validos(dominios)
        with self.trava_taint_navegador, self.lock:
            self._projeto(pid)
            self.db.execute('UPDATE projetos SET navegador_politica=?, atualizado=? WHERE id=?',
                            (_j({'dominios': validados}), time.time(), pid))
        return validados

    def dominios_navegador_projeto(self, pid):
        with self.trava_taint_navegador, self.lock:
            politica = _l(self._projeto(pid)['navegador_politica'], None)
            if not isinstance(politica, dict) or set(politica) - {'dominios'}:
                raise Erro(409, 'lista de domínios de navegador inválida', 'conflict')
            try:
                return self._dominios_navegador_validos(politica.get('dominios', []))
            except Erro:
                raise Erro(409, 'lista de domínios de navegador inválida', 'conflict') from None

    def dominios_navegador_por_escopo(self, cid):
        """Listas distintas para editar cada concessão sem copiar a herdada."""
        with self.trava_taint_navegador, self.lock:
            conversa = self._conversa(cid)
            linha = self.db.execute('SELECT valor FROM preferencias WHERE chave=?',
                                    ('dominios_navegador:' + cid,)).fetchone()
            locais = _l(linha[0], None) if linha is not None else []
            projeto = {}
            if conversa['projeto_id']:
                projeto = _l(self._projeto(conversa['projeto_id'])['navegador_politica'], None)
            if (not isinstance(projeto, dict) or set(projeto) - {'dominios'}
                    or not isinstance(locais, list)):
                raise Erro(409, 'lista de domínios de navegador inválida', 'conflict')
            try:
                return {'conversa': self._dominios_navegador_validos(locais),
                        'projeto': self._dominios_navegador_validos(projeto.get('dominios', []))}
            except Erro:
                raise Erro(409, 'lista de domínios de navegador inválida', 'conflict') from None

    def dominios_navegador_autorizados(self, cid):
        listas = self.dominios_navegador_por_escopo(cid)
        return sorted(set(listas['conversa']) | set(listas['projeto']))

    def identidade_navegador(self, cid):
        """Identifica esta existência da conversa, mesmo se o id for reutilizado."""
        with self.trava_taint_navegador, self.lock:
            self._conversa(cid)
            chave = 'identidade_navegador:' + cid
            linha = self.db.execute('SELECT valor FROM preferencias WHERE chave=?', (chave,)).fetchone()
            if linha is None:
                identidade = uuid.uuid4().hex
                self.db.execute('INSERT INTO preferencias VALUES (?,?,?)', (chave, _j(identidade), time.time()))
                return identidade
            identidade = _l(linha[0], None)
            if not isinstance(identidade, str) or not re.fullmatch(r'[0-9a-f]{32}', identidade):
                raise Erro(409, 'identidade de navegador inválida', 'conflict')
            return identidade

    def identidade_navegador_existente(self, cid):
        """Consulta a identidade sem criar perfil ou preferência na exclusão."""
        with self.lock:
            self._conversa(cid)
            linha = self.db.execute('SELECT valor FROM preferencias WHERE chave=?',
                                    ('identidade_navegador:' + cid,)).fetchone()
            if linha is None:
                return None
            identidade = _l(linha[0], None)
            if not isinstance(identidade, str) or not re.fullmatch(r'[0-9a-f]{32}', identidade):
                raise Erro(409, 'identidade de navegador inválida', 'conflict')
            return identidade

    def registrar_exclusao_perfil(self, cid, identidade):
        """Registra somente escopo e identidade, antes da quarentena no disco."""
        with self.lock:
            self._conversa(cid)
            self._verificar_identidade_navegador(cid, identidade)
            self.db.execute('INSERT OR REPLACE INTO preferencias VALUES (?,?,?)',
                            ('perfil_exclusao:' + identidade, _j({'cid': cid, 'identidade': identidade}), time.time()))

    def exclusoes_perfil_pendentes(self):
        with self.lock:
            linhas = self.db.execute("SELECT chave, valor FROM preferencias WHERE chave GLOB 'perfil_exclusao:*'").fetchall()
            saida = []
            for linha in linhas:
                valor = _l(linha['valor'], None)
                if (not isinstance(valor, dict) or set(valor) != {'cid', 'identidade'}
                        or not isinstance(valor['cid'], str) or not RE_ID.fullmatch(valor['cid'])
                        or not isinstance(valor['identidade'], str)
                        or not re.fullmatch(r'[0-9a-f]{32}', valor['identidade'])
                        or linha['chave'] != 'perfil_exclusao:' + valor['identidade']):
                    raise Erro(409, 'registro de exclusão de perfil inválido', 'conflict')
                saida.append(valor)
            return saida

    def perfil_pertence_a_conversa(self, cid, identidade):
        with self.lock:
            if self.db.execute('SELECT 1 FROM conversas WHERE id=?', (cid,)).fetchone() is None:
                return False
            linha = self.db.execute('SELECT valor FROM preferencias WHERE chave=?',
                                    ('identidade_navegador:' + cid,)).fetchone()
            if linha is None:
                # A conversa pode ter sido recriada ou ter perdido a identidade.
                # Sem proveniência, não é seguro apagar a quarentena.
                raise Erro(409, 'conversa existente sem identidade de navegador', 'conflict')
            atual = _l(linha[0], None)
            if not isinstance(atual, str) or not re.fullmatch(r'[0-9a-f]{32}', atual):
                raise Erro(409, 'identidade de navegador inválida', 'conflict')
            return atual == identidade

    def remover_exclusao_perfil(self, identidade):
        if not isinstance(identidade, str) or not re.fullmatch(r'[0-9a-f]{32}', identidade):
            raise Erro(400, 'identidade de perfil inválida')
        with self.lock:
            self.db.execute('DELETE FROM preferencias WHERE chave=?', ('perfil_exclusao:' + identidade,))

    def _verificar_identidade_navegador(self, cid, identidade):
        # Chamado sob self.lock. Uma identidade ausente só é permitida para
        # marcações locais sem uma sessão de navegador associada.
        if identidade is None:
            return
        linha = self.db.execute('SELECT valor FROM preferencias WHERE chave=?',
                                ('identidade_navegador:' + cid,)).fetchone()
        atual = _l(linha[0], None) if linha is not None else None
        if not isinstance(identidade, str) or not re.fullmatch(r'[0-9a-f]{32}', identidade) or atual != identidade:
            raise Erro(409, 'sessão de navegador pertence a outra existência da conversa', 'conflict')

    def taint_navegador(self, cid, identidade=None):
        """Marcas monotônicas da conversa; não guarda conteúdo ou caminhos."""
        with self.lock:
            self._conversa(cid)
            self._verificar_identidade_navegador(cid, identidade)
            linha = self.db.execute('SELECT valor FROM preferencias WHERE chave=?',
                                    ('taint_navegador:' + cid,)).fetchone()
            return self._taint_lido(linha)

    def marcar_taint_navegador(self, cid, tipo, identidade=None):
        if tipo not in ('local', 'web'):
            raise Erro(400, 'tipo de taint inválido')
        if tipo == 'web' and identidade is None:
            raise Erro(400, 'identidade da sessão de navegador é obrigatória')
        with self.trava_taint_navegador, self.lock:
            self._conversa(cid)
            self._verificar_identidade_navegador(cid, identidade)
            chave = 'taint_navegador:' + cid
            linha = self.db.execute('SELECT valor FROM preferencias WHERE chave=?', (chave,)).fetchone()
            dados = self._taint_lido(linha)
            if not dados[tipo]:
                dados[tipo] = True
                self.db.execute('INSERT OR REPLACE INTO preferencias VALUES (?,?,?)',
                                (chave, _j(dados), time.time()))
        return True

    def marcar_taint_contexto(self, cid, pacote):
        """Marca quando um pacote enviado ao modelo contém fonte local real."""
        locais = {'perfil', 'instrucoes', 'skill', 'pasta', 'arquivo', 'trecho'}
        if any(i.get('tipo') in locais for i in pacote.get('itens', ()) if isinstance(i, dict)):
            self.marcar_taint_navegador(cid, 'local')

    def resolver_pasta(self, caminho):
        """Pasta de trabalho da conversa: qualquer diretório da pessoa, inclusive a pasta pessoal; nunca a
        raiz do sistema nem os dados do próprio Alfred (que continuam protegidos dentro dela)."""
        if not isinstance(caminho, str) or not caminho.strip() or "\x00" in caminho or len(caminho) > 4096:
            raise Erro(400, "pasta inválida")
        cam = os.path.expanduser(caminho.strip())
        if not os.path.isabs(cam):
            raise Erro(400, "use caminho absoluto (ou ~/...)")
        real = os.path.realpath(cam)
        if not os.path.isdir(real):
            raise Erro(400, f"não é uma pasta: {caminho}")
        if real in fontes.PROIBIDOS:
            raise Erro(400, f"pasta do sistema não pode ser pasta de trabalho: {real}")
        for p in self.proibidos:
            rp = os.path.realpath(p)
            if real == rp or real.startswith(rp + os.sep):
                raise Erro(400, "os dados do próprio Alfred não podem ser pasta de trabalho")
        return real

    def _alvo_da_pasta(self, pasta):
        """A pasta também vira diretório alvo principal (sem indexação) quando pode ser alvo (não é a pasta
        pessoal inteira): assim contexto, worktree e sandbox enxergam a mesma pasta."""
        try:
            return fontes.resolver_diretorio(pasta, self.proibidos)
        except fontes.ErroFonte:
            return None

    def pasta_inicial(self):
        ult = self.pref("ultima_pasta")
        if ult:
            try:
                return self.resolver_pasta(ult)
            except Erro:
                pass
        return os.path.realpath(os.path.expanduser("~"))

    def definir_pasta(self, cid, caminho, origem="opcoes", turno_id=None):
        pasta = self.resolver_pasta(caminho)
        alvo = self._alvo_da_pasta(pasta)
        with self.lock:
            c = self._conv_dict(self._conversa(cid))
            princ = self._principal(c)
            if c.get("worktree") and (princ is None or princ["caminho"] != alvo):
                raise Erro(409, "a conversa já tem worktree (Protegido): a pasta principal não pode mudar", "conflict")
            dirs = []
            for d in c["diretorios"]:
                if d["papel"] == "trabalho" and d["caminho"] != alvo:
                    if d["origem"] == "conversa":
                        continue
                    d = {**d, "incluido": False}
                if d["caminho"] == alvo:
                    d = {**d, "papel": "trabalho", "incluido": True}
                dirs.append(d)
            if alvo and not any(d["caminho"] == alvo for d in dirs):
                dirs.insert(0, {"caminho": alvo, "papel": "trabalho", "globs": ["**/*"], "indexar": False,
                                "origem": "conversa", "incluido": True})
            self.db.execute("BEGIN")
            try:
                self.db.execute("DELETE FROM conversa_diretorios WHERE conversa_id=?", (cid,))
                for d in dirs:
                    self.db.execute("INSERT INTO conversa_diretorios VALUES (?,?,?,?,?,?,?)",
                                    (cid, d["caminho"], d["papel"], _j(d["globs"]), int(d["indexar"]), d["origem"],
                                     int(d.get("incluido", True))))
                self.db.execute("UPDATE conversas SET pasta=?, atualizada=? WHERE id=?", (pasta, time.time(), cid))
                if c.get("pasta_efetiva") != pasta:
                    self._ajuste(cid, "pasta", c.get("pasta_efetiva"), pasta, origem, turno_id)
                self.db.execute("INSERT OR REPLACE INTO preferencias VALUES (?,?,?)",
                                ("ultima_pasta", _j(pasta), time.time()))
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise
            return self._conv_dict(self._conversa(cid))

    def _preparar_protegido(self, cid):
        """Protegido: a pasta vira diretório principal e, num repositório git, a escrita passa a ser só na
        worktree (modo Worktree). Chamado dentro da transação de atualizar_conversa."""
        c = self._conv_dict(self._conversa(cid))
        princ = self._principal(c)
        if princ is None and c.get("pasta"):
            alvo = self._alvo_da_pasta(c["pasta"])
            if alvo:
                self.db.execute("INSERT OR REPLACE INTO conversa_diretorios VALUES (?,?,?,?,?,?,?)",
                                (cid, alvo, "trabalho", _j(["**/*"]), 0, "conversa", 1))
                princ = {"caminho": alvo}
        if princ and c["modo"] != "worktree" and fontes.eh_repositorio(princ["caminho"]):
            self.db.execute("UPDATE conversas SET modo='worktree' WHERE id=?", (cid,))
            self._ajuste(cid, "modo", c["modo"], "worktree", "sistema")

    def conversa_inicial(self):
        """A1: a primeira tela é uma conversa pronta. Reaproveita a avulsa vazia mais recente; senão cria uma
        na última pasta usada (ou na pasta pessoal)."""
        with self.lock:
            l = self.db.execute(
                "SELECT c.id FROM conversas c WHERE c.projeto_id IS NULL AND c.arquivada=0"
                " AND NOT EXISTS (SELECT 1 FROM turnos t WHERE t.conversa_id=c.id)"
                " AND NOT EXISTS (SELECT 1 FROM mensagens m WHERE m.conversa_id=c.id)"
                " ORDER BY c.criada DESC LIMIT 1").fetchone()
        if l is not None:
            return self.conversa(l[0]), False
        return self.conversa(self.criar_conversa({})["id"]), True

    def promover_a_projeto(self, cid, nome=None, origem="comando", turno_id=None):
        """'Transforma isso num projeto': a conversa avulsa vira a primeira conversa de um projeto novo; memória,
        busca, índice e catálogo do escopo avulso passam para o projeto (nada se perde)."""
        c = self.conversa(cid)
        if c["projeto_id"]:
            raise Erro(409, "a conversa já está num projeto", "conflict")
        princ = self._principal(c)
        nome = " ".join(str(nome or c["titulo"] or "Projeto").split())[:120] or "Projeto"
        proj = self.criar_projeto({"nome": nome, "indexacao": False, "diretorios": [] if princ is None else [
            {"caminho": princ["caminho"], "papel": "trabalho", "indexar": True, "globs": princ["globs"]}]})
        antigo, pid = "avulsa:" + cid, proj["id"]
        with self.lock:
            self.db.execute("BEGIN")
            try:
                self.db.execute("UPDATE memoria SET escopo=?, conversa_id=NULL WHERE escopo=?", (pid, antigo))
                self.db.execute("UPDATE busca SET escopo=? WHERE escopo=?", (pid, antigo))
                for t in ("fontes", "trechos", "catalogo"):
                    cols = {r[1] for r in self.db.execute(f"PRAGMA table_info({t})")}
                    if "escopo" in cols:
                        self.db.execute(f"UPDATE {t} SET escopo=? WHERE escopo=?", (pid, antigo))
                self.db.execute("UPDATE conversas SET projeto_id=?, atualizada=? WHERE id=?", (pid, time.time(), cid))
                if princ is not None:
                    self.db.execute("UPDATE conversa_diretorios SET origem='projeto' WHERE conversa_id=? AND caminho=?",
                                    (cid, princ["caminho"]))
                self._ajuste(cid, "projeto", None, pid, origem, turno_id)
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise
        return self.projeto(pid)

    def gasto_conversa(self, cid):
        with self.lock:
            return self.db.execute("SELECT COALESCE(SUM(custo_usd),0) FROM turnos WHERE conversa_id=?",
                                   (cid,)).fetchone()[0]

    def expurgar_comandos(self, idade_s=COMANDOS_TTL_S, agora=None):
        """Lacuna 17: respostas de idempotência mais velhas que `idade_s` saem (repetir um command_id tão antigo
        conta como comando novo — nenhum cliente reenvia depois de 30 dias)."""
        limite = (agora or time.time()) - idade_s
        with self.lock:
            return self.db.execute("DELETE FROM comandos WHERE criado < ?", (limite,)).rowcount

    def definir_diretorios(self, cid, itens):
        """G40: lista por conversa (papel, globs, indexação, origem, incluído). Sobrescreve a lista inteira."""
        dirs = self.validar_diretorios(itens, origem="conversa")
        with self.lock:
            c = self._conversa(cid)
            proj = {r["caminho"] for r in self.db.execute("SELECT caminho FROM projeto_diretorios WHERE projeto_id=?",
                                                         (c["projeto_id"] or "",))}
            if c["modo"] == "worktree":
                novo = next((d for d in dirs if d["papel"] == "trabalho" and d["incluido"]), None)
                antigo = next((d for d in self._conv_dict(c)["diretorios"]
                               if d["papel"] == "trabalho" and d["incluido"]), None)
                if c["worktree"] and (novo is None or antigo is None or novo["caminho"] != antigo["caminho"]):
                    raise Erro(409, "a conversa já tem worktree: o diretório principal não pode mudar", "conflict")
                if novo is None:
                    raise Erro(400, "conversa Worktree precisa de um diretório principal")
            self.db.execute("BEGIN")
            try:
                self.db.execute("DELETE FROM conversa_diretorios WHERE conversa_id=?", (cid,))
                for d in dirs:
                    origem = "projeto" if (d["origem"] == "projeto" and d["caminho"] in proj) else "conversa"
                    self.db.execute("INSERT INTO conversa_diretorios VALUES (?,?,?,?,?,?,?)",
                                    (cid, d["caminho"], d["papel"], _j(d["globs"]), int(d["indexar"]), origem,
                                     int(d["incluido"])))
                self.db.execute("UPDATE conversas SET atualizada=? WHERE id=?", (time.time(), cid))
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise
            return self._conv_dict(self._conversa(cid))["diretorios"]

    def diretorios_incluidos(self, cid):
        with self.lock:
            return [self._dir_dict(x) for x in self.db.execute(
                "SELECT * FROM conversa_diretorios WHERE conversa_id=? AND incluido=1 ORDER BY papel='trabalho' DESC",
                (cid,))]

    def apagar_conversa(self, cid):
        """Encerra recursos externos antes de apagar os dados da conversa."""
        with self._exclusao_lock, self.trava_taint_navegador:
            with self.lock:
                existe = self.db.execute("SELECT 1 FROM conversas WHERE id=?", (cid,)).fetchone()
            if existe is None:
                return False
            apagada = False
            try:
                if self.ao_apagar_conversa is not None:
                    try:
                        self.ao_apagar_conversa(cid)
                    except Exception:
                        raise Erro(409, "não foi possível encerrar o navegador e apagar o perfil", "conflict") from None
                apagada = self._apagar_conversa(cid)
                return apagada
            finally:
                if self.ao_finalizar_apagar_conversa is not None:
                    self.ao_finalizar_apagar_conversa(cid, apagada)

    def _apagar_conversa(self, cid):
        """Apaga turnos, snapshots, memória, artefatos e busca em transação."""
        with self.lock:
            c = self.db.execute("SELECT * FROM conversas WHERE id=?", (cid,)).fetchone()
            if c is None:
                return False
            escopo = self.escopo_de(c)
            planos_handoff = [r[0] for r in self.db.execute("SELECT id FROM planos WHERE conversa_id=?", (cid,))]
            pasta_handoff = os.path.join(os.path.dirname(os.path.abspath(self.m.caminho)), "handoffs")
            if os.path.realpath(pasta_handoff) == os.path.abspath(pasta_handoff):
                for pid in planos_handoff:
                    if re.fullmatch(r"[A-Za-z0-9_-]+", pid):
                        try:
                            os.unlink(os.path.join(pasta_handoff, f"handoff-{pid}.md"))
                        except FileNotFoundError:
                            pass
            self.db.execute("BEGIN")
            try:
                for t in ("turnos", "contexto_snapshots", "artefatos", "conversa_diretorios", "aprovacoes",
                          "permissoes_conversa", "planos", "catalogo_fixos", "skill_uso", "supervisoes", "ajustes"):
                    if t == "supervisoes":
                        self.db.execute("DELETE FROM supervisao_rodadas WHERE supervisao_id IN (SELECT id FROM"
                                        " supervisoes WHERE conversa_id=?)", (cid,))
                    if t == "planos":
                        self.db.execute("DELETE FROM passos WHERE plano_id IN (SELECT id FROM planos"
                                        " WHERE conversa_id=?)", (cid,))
                    self.db.execute(f"DELETE FROM {t} WHERE conversa_id=?", (cid,))
                for r in self.db.execute("SELECT id FROM memoria WHERE conversa_id=?", (cid,)).fetchall():
                    self._fts_del("memoria", r[0])
                self.db.execute("DELETE FROM memoria WHERE conversa_id=?", (cid,))
                self.db.execute("DELETE FROM busca WHERE conversa_id=?", (cid,))
                if escopo.startswith("avulsa:"):
                    self._limpar_indice(escopo)
                    self.db.execute("DELETE FROM catalogo WHERE escopo=?", (escopo,))
                self.db.execute("DELETE FROM conversas WHERE id=?", (cid,))
                self.db.execute("DELETE FROM mensagens WHERE conversa_id=?", (cid,))
                self.db.execute("DELETE FROM chamadas WHERE conversa_id=?", (cid,))
                self.db.execute("DELETE FROM preferencias WHERE chave IN (?,?,?,?)",
                                ("limites_liberados:" + cid, "taint_navegador:" + cid,
                                 "identidade_navegador:" + cid, "dominios_navegador:" + cid))
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise
        return True

    def definir_estado_conversa(self, cid, estado):
        with self.lock:
            self.db.execute("UPDATE conversas SET estado=?, atualizada=? WHERE id=?", (estado, time.time(), cid))

    # -------------------------------------------------------------- turnos
    @staticmethod
    def _turno_dict(l):
        d = dict(l)
        d["resultado"] = _l(d.get("resultado"), None)
        d["trabalho"] = _l(d.get("trabalho"), {})
        d["custo_conhecido"] = bool(d.get("custo_conhecido", 1))
        import alfred_avisos  # 2.3.1: a conversa mostra o aviso em português; `erro` técnico fica para Detalhes
        return alfred_avisos.no_turno(d)

    def criar_turno(self, cid, doc, pai=None, *, tipo_interno=None, ativo_permitido=None, trabalho_interno=None, modelo_interno=None):
        """Idempotente por (conversa, command_id): repetir devolve o mesmo turno (fechar e reabrir não duplica)."""
        if not isinstance(doc, dict):
            raise Erro(400, "corpo deve ser objeto JSON")
        comando = doc.get("command_id")
        if not isinstance(comando, str) or not RE_COMANDO.match(comando):
            raise Erro(400, "command_id obrigatório (até 128 caracteres): é a chave de idempotência do turno")
        texto = doc.get("texto")
        if not isinstance(texto, str) or not texto.strip() or len(texto) > 64000:
            raise Erro(400, "texto obrigatório (até 64000 caracteres)")
        with self.lock:
            c = self._conversa(cid)
            l = self.db.execute("SELECT * FROM turnos WHERE conversa_id=? AND command_id=?", (cid, comando)).fetchone()
            if l is not None:
                return self._turno_dict(l), False
            ativo = self.db.execute("SELECT id FROM turnos WHERE conversa_id=? AND estado IN ('executando')",
                                    (cid,)).fetchone()
            destino = doc.get("destino") or c["destino"] or "auto"
            if destino not in DESTINOS:
                raise Erro(400, f"destino deve ser um de {DESTINOS}")
            permissao = doc.get("permissao") or c["permissao"] or "perguntar"
            if permissao not in PERMISSOES_CONVERSA:
                raise Erro(400, f"permissao deve ser uma de {PERMISSOES_CONVERSA}")
            import alfred_atalhos
            atalho = None if texto.lstrip().startswith("/") else alfred_atalhos.interpretar(texto)
            tem_pasta = bool(c["pasta"]) or self.db.execute(
                "SELECT 1 FROM conversa_diretorios WHERE conversa_id=? AND papel='trabalho' AND incluido=1",
                (cid,)).fetchone() is not None
            if texto.lstrip().startswith("/") or atalho:
                tipo = "comando"
            elif alfred_atalhos.e_investigativa(texto):
                tipo = "consulta_investigativa"
            elif alfred_atalhos.e_pergunta(texto):
                tipo = "consulta"  # 2.3.1: pergunta/conversa comum é respondida direto, em qualquer permissão
            elif permissao == "agente" or (permissao == "auto" and tem_pasta and alfred_atalhos.parece_acao(texto)):
                tipo = "agente"
            else:
                tipo = "consulta"
            if doc.get("tipo") in ("supervisao", "consulta"):
                tipo = doc["tipo"]
            if tipo_interno == "julgamento":
                tipo = tipo_interno  # supervisão (Supervisora) ou consulta forçada (saída de recusa)
            if ativo is not None and tipo != "comando" and ativo[0] != ativo_permitido:
                raise Erro(409, "já há um turno executando nesta conversa; aguarde ou cancele", "conflict")
            n = self.db.execute("SELECT COALESCE(MAX(n),0)+1 FROM turnos WHERE conversa_id=?", (cid,)).fetchone()[0]
            tid = "t" + uuid.uuid4().hex[:15]
            agora = time.time()
            pedido = texto.strip()
            trabalho = {"atalho": atalho, "origem_atalho": "linguagem"} if atalho else {}
            if tipo_interno == "julgamento" and isinstance(trabalho_interno, dict):
                trabalho.update(trabalho_interno)
            self.db.execute(
                "INSERT INTO turnos (id, conversa_id, n, command_id, criado, atualizado, tipo, pedido, preset, destino,"
                " permissao, request_id, estado, trabalho, pai, modelo) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (tid, cid, n, comando, agora, agora, tipo, pedido, doc.get("preset") or c["preset"], destino,
                 permissao, "turno-" + tid, "executando", _j(trabalho), pai,
                 modelo_interno if tipo_interno == "julgamento" else
                 _l(c["modelos"], {}).get(destino) if tipo != "comando" else None))
            if c["titulo"] in ("", "Nova conversa") and tipo != "comando":
                titulo = " ".join(pedido.split())[:80]
                self.db.execute("UPDATE conversas SET titulo=? WHERE id=?", (titulo, cid))
                self._fts_del("conversa", cid)
                self._fts_add("conversa", cid, self.escopo_de(c), cid, titulo, "")
            self.db.execute("UPDATE conversas SET estado='rodando', atualizada=? WHERE id=?", (agora, cid))
            return self._turno_dict(self.db.execute("SELECT * FROM turnos WHERE id=?", (tid,)).fetchone()), True

    def turno(self, tid):
        with self.lock:
            l = self.db.execute("SELECT * FROM turnos WHERE id=?", (tid,)).fetchone()
            if l is None:
                raise Erro(404, f"turno {tid} não existe", "not_found")
            return self._turno_dict(l)

    def continuar_limite(self, cid, tid, comando):
        """Libera e cria continuação não enviada na mesma transação, inclusive após reinício."""
        if not isinstance(comando, str) or not RE_COMANDO.match(comando):
            raise Erro(400, "command_id obrigatório e válido")
        with self.lock:
            c = self._conversa(cid)
            original = self.db.execute("SELECT * FROM turnos WHERE id=? AND conversa_id=?", (tid, cid)).fetchone()
            if original is None:
                raise Erro(404, "turno não pertence à conversa", "not_found")
            trab = _l(original["trabalho"], {})
            if trab.get("continuacao_limite"):
                filho = self.db.execute("SELECT * FROM turnos WHERE id=?", (trab["continuacao_limite"],)).fetchone()
                if filho is None:
                    raise Erro(409, "continuação não encontrada", "conflict")
                return self._turno_dict(filho), False, []
            erro = (original["erro"] or "").lower()
            bloqueado = (trab.get("causa_erro") == "budget_exhausted" or
                         "budget_exhausted" in erro or "teto desta conversa" in erro)
            if original["estado"] != "falhou" or original["tipo"] != "consulta" or original["preset"] or trab.get("tentou_executar") is not False or not bloqueado:
                raise Erro(409, "este turno não pode ser continuado por esta ação", "conflict")
            if self.db.execute("SELECT 1 FROM turnos WHERE conversa_id=? AND command_id=?", (cid, comando)).fetchone():
                raise Erro(409, "command_id já usado; gere outro", "conflict")
            if self.db.execute("SELECT 1 FROM turnos WHERE conversa_id=? AND estado='executando'", (cid,)).fetchone():
                raise Erro(409, "já há um turno executando nesta conversa", "conflict")
            agora, novo_id = time.time(), "t" + uuid.uuid4().hex[:15]
            numero = self.db.execute("SELECT COALESCE(MAX(n),0)+1 FROM turnos WHERE conversa_id=?", (cid,)).fetchone()[0]
            anexos = trab.get("anexos") or []
            filho_trab = {"origem_limite": True, **({"anexos": anexos} if anexos else {})}
            trab["continuacao_limite"] = novo_id
            self.db.execute("BEGIN")
            try:
                self.db.execute("INSERT INTO turnos (id, conversa_id, n, command_id, criado, atualizado, tipo, pedido, preset, destino, permissao, request_id, estado, trabalho, pai, modelo) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                (novo_id, cid, numero, comando, agora, agora, "consulta", original["pedido"], None,
                                 original["destino"], original["permissao"], "turno-" + novo_id, "executando",
                                 _j(filho_trab), tid, original["modelo"]))
                self.db.execute("INSERT OR REPLACE INTO preferencias VALUES (?,?,?)", ("limites_liberados:" + cid, _j(True), agora))
                if c["teto_usd"] is not None:
                    self._ajuste(cid, "teto_usd", c["teto_usd"], None, "opcoes", tid)
                self.db.execute("UPDATE conversas SET teto_usd=NULL, estado='rodando', atualizada=? WHERE id=?", (agora, cid))
                self.db.execute("UPDATE turnos SET trabalho=?, atualizado=? WHERE id=?", (_j(trab), agora, tid))
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise
            filho = self.db.execute("SELECT * FROM turnos WHERE id=?", (novo_id,)).fetchone()
            return self._turno_dict(filho), True, anexos

    def turnos_lista(self, estado=None, projeto_id=None, limite=200):
        """Turnos com a conversa e o projeto (Jobs com filtro por projeto e volta à conversa)."""
        onde, args = [], []
        if estado:
            onde.append("t.estado=?")
            args.append(estado)
        if projeto_id == "avulsas":
            onde.append("c.projeto_id IS NULL")
        elif projeto_id:
            onde.append("c.projeto_id=?")
            args.append(projeto_id)
        args.append(max(1, min(int(limite), 1000)))
        with self.lock:
            ls = self.db.execute(
                "SELECT t.id, t.conversa_id, t.n, t.tipo, t.estado, t.destino, t.criado, t.atualizado, t.custo_usd, t.choice_id,"
                " t.custo_conhecido, t.dur_ms, substr(t.pedido, 1, 160) AS pedido, c.titulo AS conversa_titulo,"
                " c.projeto_id, p.nome AS projeto_nome FROM turnos t JOIN conversas c ON c.id=t.conversa_id"
                " LEFT JOIN projetos p ON p.id=c.projeto_id" + (" WHERE " + " AND ".join(onde) if onde else "") +
                " ORDER BY t.atualizado DESC LIMIT ?", args).fetchall()
        return [{**dict(l), "custo_conhecido": bool(l["custo_conhecido"])} for l in ls]

    def turnos_pendentes(self):
        with self.lock:
            return [self._turno_dict(l) for l in self.db.execute(
                "SELECT * FROM turnos WHERE estado='executando' ORDER BY criado")]

    def concluir_turno(self, tid, *, estado, resposta=None, erro=None, choice_id=None, resultado=None,
                       custo=None, custo_conhecido=True, dur_ms=None, trabalho=None):
        if estado not in ESTADOS_TURNO:
            raise ValueError(estado)
        with self.lock:
            t = self.db.execute("SELECT * FROM turnos WHERE id=?", (tid,)).fetchone()
            if t is None:
                return None
            c = self._conversa(t["conversa_id"])
            escopo = self.escopo_de(c)
            self.db.execute("BEGIN")
            try:
                self.db.execute(
                    "UPDATE turnos SET estado=?, resposta=?, erro=?, choice_id=?, resultado=?, custo_usd=?,"
                    " custo_conhecido=?, dur_ms=?, trabalho=?, atualizado=? WHERE id=?",
                    (estado, resposta, erro, choice_id, _j(resultado) if resultado is not None else None, custo,
                     int(bool(custo_conhecido)), dur_ms, _j(trabalho or _l(t["trabalho"], {})), time.time(), tid))
                if estado in ("concluido", "falhou", "cancelado", "aguardando_decisao", "aguardando_aprovacao"):
                    self._fts_del("turno", tid)
                    self._fts_add("turno", tid, escopo, c["id"], c["titulo"],
                                  limpar(t["pedido"] + "\n" + (resposta or ""))[0])
                ativo = self.db.execute("SELECT COUNT(*) FROM turnos WHERE conversa_id=? AND estado='executando'"
                                        " AND id<>?", (c["id"], tid)).fetchone()[0]
                espera = self.db.execute(
                    "SELECT COUNT(*) FROM turnos WHERE conversa_id=? AND estado IN"
                    " ('aguardando_decisao','aguardando_aprovacao')", (c["id"],)).fetchone()[0] + \
                    self.db.execute("SELECT COUNT(*) FROM aprovacoes WHERE conversa_id=? AND estado='pendente'",
                                    (c["id"],)).fetchone()[0]
                novo = "rodando" if ativo else ("aguardando" if espera else "concluida")
                self.db.execute("UPDATE conversas SET estado=?, atualizada=? WHERE id=?", (novo, time.time(), c["id"]))
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise
        if estado == "concluido":
            self.extrair_memoria(tid)
            if self.ao_concluir_turno is not None:
                self.ao_concluir_turno(tid)
        return self.turno(tid)

    def atualizar_trabalho(self, tid, **campos):
        """Evidências do turno (fases, tentativas, arquivos lidos…) — a linha recolhível da conversa."""
        with self.lock:
            t = self.db.execute("SELECT trabalho FROM turnos WHERE id=?", (tid,)).fetchone()
            if t is None:
                return None
            trab = _l(t[0], {})
            for k, v in campos.items():
                if isinstance(v, list) and isinstance(trab.get(k), list):
                    trab[k] = (trab[k] + v)[-200:]
                else:
                    trab[k] = v
            self.db.execute("UPDATE turnos SET trabalho=?, atualizado=? WHERE id=?", (_j(trab), time.time(), tid))
            return trab

    # ------------------------------------------------------------- memória
    def _mem_dict(self, l):
        d = dict(l)
        d["fonte"] = _l(d["fonte"], {})
        return d

    def memorias(self, *, escopo=None, conversa_id=None, tipos=None):
        onde, args = [], []
        if escopo:
            onde.append("escopo=?")
            args.append(escopo)
        if conversa_id:
            onde.append("(conversa_id=? OR conversa_id IS NULL)")
            args.append(conversa_id)
        if tipos:
            onde.append("tipo IN (%s)" % ",".join("?" * len(tipos)))
            args += list(tipos)
        with self.lock:
            return [self._mem_dict(l) for l in self.db.execute(
                "SELECT * FROM memoria" + (" WHERE " + " AND ".join(onde) if onde else "") +
                " ORDER BY tipo='decisao' DESC, atualizado DESC LIMIT 500", args)]

    def lembrar(self, *, escopo, tipo, texto, fonte, conversa_id=None):
        """Grava um fato/decisão com fonte. Segredo nunca entra: o texto passa pelo redator."""
        if tipo not in TIPOS_MEMORIA:
            raise Erro(400, f"tipo deve ser um de {TIPOS_MEMORIA}")
        if not isinstance(texto, str) or not texto.strip():
            raise Erro(400, "texto da memória vazio")
        texto, red = limpar(" ".join(texto.split())[:2000])
        if not texto.replace("[REDACTED]", "").strip(" .,:;-"):
            raise Erro(400, "a memória só continha segredo; nada foi gravado")
        agora = time.time()
        with self.lock:
            dup = self.db.execute("SELECT id FROM memoria WHERE escopo=? AND tipo=? AND texto=?",
                                  (escopo, tipo, texto)).fetchone()
            if dup:
                return self._mem_dict(self.db.execute("SELECT * FROM memoria WHERE id=?", (dup[0],)).fetchone())
            fonte = dict(fonte or {})
            if red:
                fonte["redacoes"] = red
            cur = self.db.execute("INSERT INTO memoria (escopo, conversa_id, tipo, texto, fonte, criado, atualizado)"
                                  " VALUES (?,?,?,?,?,?,?)", (escopo, conversa_id, tipo, texto, _j(fonte), agora, agora))
            mid = cur.lastrowid
            self._fts_add("memoria", mid, escopo, conversa_id or "", tipo, texto)
            return self._mem_dict(self.db.execute("SELECT * FROM memoria WHERE id=?", (mid,)).fetchone())

    def gravar_memorias_inferidas(self, tid, itens):
        """Insere propostas locais sem alterar memórias existentes, em especial decisões manuais."""
        out = []
        with self.lock:
            t = self.db.execute("SELECT * FROM turnos WHERE id=? AND estado='concluido'", (tid,)).fetchone()
            if t is None:
                return out
            c = self.db.execute("SELECT * FROM conversas WHERE id=?", (t["conversa_id"],)).fetchone()
            if c is None:
                return out
            escopo = self.escopo_de(c)
            for item in itens:
                if not isinstance(item, dict) or item.get("tipo") not in ("fato", "decisao"):
                    continue
                texto = item.get("texto")
                if not isinstance(texto, str) or not texto.strip():
                    continue
                texto, red = limpar(" ".join(texto.split())[:2000])
                if not texto.replace("[REDACTED]", "").strip(" .,:;-"):
                    continue
                if self.db.execute("SELECT 1 FROM memoria WHERE escopo=? AND tipo=? AND texto=?",
                                   (escopo, item["tipo"], texto)).fetchone():
                    continue
                outro = item.get("conflito_com")
                if outro is not None and (isinstance(outro, bool) or not isinstance(outro, int)):
                    continue
                if outro is not None:
                    referencia = self.db.execute("SELECT id FROM memoria WHERE id=? AND escopo=? AND estado='ativo'"
                                                 " AND (conversa_id IS NULL OR conversa_id=?)",
                                                 (outro, escopo, c["id"])).fetchone()
                    if referencia is None:
                        continue  # não reinterpreta uma referência inválida como fato sem conflito
                fonte = {"turno_id": tid, "turno": t["n"], "conversa_id": c["id"], "extracao_local": True}
                if red:
                    fonte["redacoes"] = red
                agora = time.time()
                conv = None if c["projeto_id"] else c["id"]
                cur = self.db.execute("INSERT INTO memoria (escopo, conversa_id, tipo, texto, fonte, criado, atualizado,"
                                      " estado, conflito_com, confianca) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                      (escopo, conv, item["tipo"], texto, _j(fonte), agora, agora,
                                       "conflito" if outro else "ativo", outro, "inferido"))
                self._fts_add("memoria", cur.lastrowid, escopo, conv or "", item["tipo"], texto)
                out.append(self._mem_dict(self.db.execute("SELECT * FROM memoria WHERE id=?", (cur.lastrowid,)).fetchone()))
        return out

    def resolver_memoria(self, mid, acao):
        if acao not in ("manter_existente", "aceitar_novo"):
            raise Erro(400, "ação deve ser manter_existente ou aceitar_novo")
        with self.lock:
            atual = self.db.execute("SELECT * FROM memoria WHERE id=?", (mid,)).fetchone()
            if atual is None:
                raise Erro(404, "memória não existe", "not_found")
            if atual["estado"] != "conflito" or atual["conflito_com"] is None:
                raise Erro(409, "memória não tem conflito pendente", "conflict")
            antigo = self.db.execute("SELECT * FROM memoria WHERE id=? AND escopo=?",
                                     (atual["conflito_com"], atual["escopo"])).fetchone()
            if antigo is None:
                raise Erro(409, "memória anterior não está disponível", "conflict")
            self.db.execute("BEGIN")
            try:
                if acao == "aceitar_novo":
                    self.db.execute("UPDATE memoria SET estado='substituido', atualizado=? WHERE id=?", (time.time(), antigo["id"]))
                    self.db.execute("UPDATE memoria SET estado='ativo', confianca='confirmado', atualizado=? WHERE id=?", (time.time(), mid))
                else:
                    self.db.execute("UPDATE memoria SET estado='substituido', atualizado=? WHERE id=?", (time.time(), mid))
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise
            return self._mem_dict(self.db.execute("SELECT * FROM memoria WHERE id=?", (mid,)).fetchone())

    def editar_memoria(self, mid, doc):
        if not isinstance(doc, dict):
            raise Erro(400, "corpo deve ser objeto JSON")
        with self.lock:
            l = self.db.execute("SELECT * FROM memoria WHERE id=?", (mid,)).fetchone()
            if l is None:
                raise Erro(404, f"memória {mid} não existe", "not_found")
            texto = l["texto"]
            fonte = _l(l["fonte"], {})
            if "texto" in doc:
                texto, red = limpar(" ".join(str(doc["texto"] or "").split())[:2000])
                if not texto.replace("[REDACTED]", "").strip():
                    raise Erro(400, "texto vazio (ou só segredo)")
                fonte = {**fonte, "editado": True, **({"redacoes": red} if red else {})}
            tipo = doc.get("tipo", l["tipo"])
            if tipo not in TIPOS_MEMORIA:
                raise Erro(400, f"tipo deve ser um de {TIPOS_MEMORIA}")
            if "texto" in doc or "tipo" in doc:
                fonte = {**fonte, "manual": True}
            self.db.execute("UPDATE memoria SET texto=?, tipo=?, fonte=?, atualizado=?, confianca=? WHERE id=?",
                            (texto, tipo, _j(fonte), time.time(),
                             "manual" if "texto" in doc or "tipo" in doc else l["confianca"], mid))
            self._fts_del("memoria", mid)
            self._fts_add("memoria", mid, l["escopo"], l["conversa_id"] or "", tipo, texto)
            return self._mem_dict(self.db.execute("SELECT * FROM memoria WHERE id=?", (mid,)).fetchone())

    def apagar_memoria(self, mid):
        with self.lock:
            n = self.db.execute("DELETE FROM memoria WHERE id=?", (mid,)).rowcount
            self._fts_del("memoria", mid)
        if not n:
            raise Erro(404, f"memória {mid} não existe", "not_found")
        return True

    def extrair_memoria(self, tid):
        """D3: decisões e fatos marcados no pedido ou na resposta viram memória com fonte (turno, papel, linha)."""
        t = self.turno(tid)
        with self.lock:
            c = self._conversa(t["conversa_id"])
        escopo = self.escopo_de(c)
        gravadas = []
        for papel, texto in (("usuario", t["pedido"]), ("alfred", t.get("resposta") or "")):
            for i, linha in enumerate(texto.splitlines(), 1):
                for tipo, rx in (("decisao", RE_DECISAO), ("fato", RE_FATO)):
                    m = rx.match(linha)
                    if m and len(m.group(1).strip()) >= 3:
                        try:
                            gravadas.append(self.lembrar(escopo=escopo, tipo=tipo, texto=m.group(1),
                                                         conversa_id=None if c["projeto_id"] else c["id"],
                                                         fonte={"turno_id": tid, "turno": t["n"], "papel": papel,
                                                                "linha": i, "conversa_id": c["id"]}))
                        except Erro:
                            pass
                        break
        return gravadas

    # ---------------------------------------------------------- artefatos
    def gravar_artefato(self, *, conversa_id, turno_id, request_id, tipo, nome, conteudo, meta=None):
        """G36: versionado por (conversa, nome), com hash SHA-256. Segredo é redigido antes de gravar."""
        conteudo, red = limpar(conteudo or "")
        h = fontes.hash_texto(conteudo)
        with self.lock:
            ultimo = self.db.execute("SELECT versao, hash, id FROM artefatos WHERE conversa_id=? AND nome=?"
                                     " ORDER BY versao DESC LIMIT 1", (conversa_id, nome)).fetchone()
            if ultimo and ultimo["hash"] == h:
                return self.artefato(ultimo["id"], _sem_lock=True)
            versao = (ultimo["versao"] + 1) if ultimo else 1
            aid = "a" + uuid.uuid4().hex[:15]
            meta = dict(meta or {})
            if red:
                meta["redacoes"] = red
            self.db.execute("INSERT INTO artefatos VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                            (aid, conversa_id, turno_id, request_id, tipo, nome, versao, h,
                             len(conteudo.encode("utf-8")), conteudo, _j(meta), time.time()))
            c = self._conversa(conversa_id)
            if len(conteudo) <= 65536:
                self._fts_add("artefato", aid, self.escopo_de(c), conversa_id, nome, conteudo)
            return self.artefato(aid, _sem_lock=True)

    def artefato(self, aid, _sem_lock=False):
        def ler():
            l = self.db.execute("SELECT * FROM artefatos WHERE id=?", (aid,)).fetchone()
            if l is None:
                raise Erro(404, f"artefato {aid} não existe", "not_found")
            d = dict(l)
            d["meta"] = _l(d["meta"], {})
            return d
        if _sem_lock:
            return ler()
        with self.lock:
            return ler()

    def artefatos(self, conversa_id, sem_conteudo=True):
        with self.lock:
            ls = self.db.execute("SELECT * FROM artefatos WHERE conversa_id=? ORDER BY criado", (conversa_id,)
                                 ).fetchall()
        out = []
        for l in ls:
            d = dict(l)
            d["meta"] = _l(d["meta"], {})
            if sem_conteudo:
                d.pop("conteudo", None)
            out.append(d)
        return out

    # ---------------------------------------------------------- indexação
    def escopos_de_indice(self, cid):
        """(escopo, [diretórios incluídos com indexação ligada e consentida])."""
        with self.lock:
            c = self._conversa(cid)
            escopo = self.escopo_de(c)
            consent = True
            if c["projeto_id"]:
                consent = bool(self._projeto(c["projeto_id"])["indexacao"])
        dirs = [d for d in self.diretorios_incluidos(cid) if d["indexar"]] if consent else []
        return escopo, dirs

    def indexar(self, escopo, raiz, globs, vetorizar=None):
        """FTS5 primeiro (D4); reindexação incremental por hash: só arquivos alterados mudam de trechos.
        `vetorizar(textos) -> [vetores]|None` liga embeddings (G43). Devolve contagens."""
        chave = (escopo, raiz)
        with self._idx_lock:
            if self._indexando.get(chave):
                return {"ocupado": True}
            self._indexando[chave] = True
        try:
            if not fontes.raiz_valida(raiz, self.proibidos):
                return {"erro": "raiz inválida ou trocada por symlink desde o cadastro; nada indexado",
                        "arquivos": 0}
            arquivos, omitidos = fontes.listar(raiz, globs)
            with self.lock:
                atuais = {r["arquivo"]: r["hash"] for r in self.db.execute(
                    "SELECT arquivo, hash FROM fontes WHERE escopo=? AND raiz=?", (escopo, raiz))}
            novos = alterados = removidos = trechos_n = vetorizados = 0
            vistos = set()
            for rel in arquivos:
                texto = fontes.ler_texto(raiz, rel)
                if texto is None:
                    continue
                vistos.add(rel)
                h = fontes.hash_texto(texto)
                if atuais.get(rel) == h:
                    rotulo = getattr(vetorizar, "rotulo", None)
                    if rotulo:  # embeddings ligados depois: vetoriza trechos sem vetor deste modelo, sem repartir
                        with self.lock:
                            faltam = self.db.execute(
                                "SELECT id, texto FROM trechos WHERE escopo=? AND raiz=? AND arquivo=? AND"
                                " (vetor IS NULL OR vetor_modelo IS NOT ?)", (escopo, raiz, rel, rotulo)).fetchall()
                        if faltam:
                            vs = vetorizar([f["texto"] for f in faltam])
                            if vs:
                                with self.lock:
                                    for f, v in zip(faltam, vs):
                                        self.db.execute("UPDATE trechos SET vetor=?, vetor_modelo=? WHERE id=?",
                                                        (v[0], v[1], f["id"]))
                                vetorizados += len(faltam)
                    continue
                pedacos = fontes.trechos(texto)
                limpos = [(a, b, limpar(t)[0]) for a, b, t in pedacos]
                vetores = vetorizar([t for _, _, t in limpos]) if (vetorizar and limpos) else None
                with self.lock:
                    self.db.execute("BEGIN")
                    try:
                        for r in self.db.execute("SELECT id FROM trechos WHERE escopo=? AND raiz=? AND arquivo=?",
                                                 (escopo, raiz, rel)).fetchall():
                            self._fts_del("trecho", r[0])
                        self.db.execute("DELETE FROM trechos WHERE escopo=? AND raiz=? AND arquivo=?",
                                        (escopo, raiz, rel))
                        for i, (a, b, t) in enumerate(limpos):
                            vet = vetores[i] if vetores else None
                            cur = self.db.execute(
                                "INSERT INTO trechos (escopo, raiz, arquivo, linha_ini, linha_fim, hash, texto, vetor,"
                                " vetor_modelo) VALUES (?,?,?,?,?,?,?,?,?)",
                                (escopo, raiz, rel, a, b, fontes.hash_texto(t), t,
                                 vet[0] if vet else None, vet[1] if vet else None))
                            self._fts_add("trecho", cur.lastrowid, escopo, "", f"{rel}:{a}-{b}", t)
                        self.db.execute("INSERT OR REPLACE INTO fontes VALUES (?,?,?,?,?,?)",
                                        (escopo, raiz, rel, h, len(texto), time.time()))
                        self.db.execute("COMMIT")
                    except Exception:
                        self.db.execute("ROLLBACK")
                        raise
                trechos_n += len(limpos)
                if rel in atuais:
                    alterados += 1
                else:
                    novos += 1
            with self.lock:
                for rel in set(atuais) - vistos:
                    for r in self.db.execute("SELECT id FROM trechos WHERE escopo=? AND raiz=? AND arquivo=?",
                                             (escopo, raiz, rel)).fetchall():
                        self._fts_del("trecho", r[0])
                    self.db.execute("DELETE FROM trechos WHERE escopo=? AND raiz=? AND arquivo=?", (escopo, raiz, rel))
                    self.db.execute("DELETE FROM fontes WHERE escopo=? AND raiz=? AND arquivo=?", (escopo, raiz, rel))
                    removidos += 1
            return {"arquivos": len(vistos), "novos": novos, "alterados": alterados, "removidos": removidos,
                    "trechos_gravados": trechos_n, "vetorizados": vetorizados, "omitidos": len(omitidos),
                    "omitidos_segredo": sum(1 for _, m in omitidos if m == "segredo")}
        finally:
            with self._idx_lock:
                self._indexando.pop(chave, None)

    def estado_indice(self, escopo):
        with self.lock:
            ls = self.db.execute(
                "SELECT raiz, COUNT(*) AS arquivos, MAX(indexado) AS em FROM fontes WHERE escopo=? GROUP BY raiz",
                (escopo,)).fetchall()
            tr = {r[0]: (r[1], r[2]) for r in self.db.execute(
                "SELECT raiz, COUNT(*), SUM(CASE WHEN vetor IS NOT NULL THEN 1 ELSE 0 END) FROM trechos"
                " WHERE escopo=? GROUP BY raiz", (escopo,))}
        return [{"raiz": l["raiz"], "arquivos": l["arquivos"], "indexado_em": l["em"],
                 "trechos": tr.get(l["raiz"], (0, 0))[0], "com_vetor": tr.get(l["raiz"], (0, 0))[1] or 0}
                for l in ls]

    def trechos_relevantes(self, escopo, raizes, texto, limite=8):
        """Trechos do índice do escopo, só das raízes incluídas, por relevância FTS5 (bm25)."""
        expr = consulta_fts(texto)
        if not expr or not raizes:
            return []
        with self.lock:
            ls = self.db.execute(
                "SELECT t.id, t.raiz, t.arquivo, t.linha_ini, t.linha_fim, t.texto, bm25(busca) AS rank"
                " FROM busca JOIN trechos t ON busca.tipo='trecho' AND CAST(busca.ref AS INTEGER)=t.id"
                " WHERE busca MATCH ? AND busca.escopo=? AND t.raiz IN (%s) ORDER BY rank LIMIT ?"
                % ",".join("?" * len(raizes)), (expr, escopo, *raizes, limite)).fetchall()
        return [dict(l) for l in ls]

    # ------------------------------------------------- pacote de contexto
    def montar_contexto(self, cid, texto, *, turno_id=None, anexos=(), orcamento_tokens=ORCAMENTO_TOKENS,
                        recuperar=None, extras=()):
        """G31: seleciona fontes no orçamento, redige segredos, registra omitidos. Não grava nada:
        `fixar_snapshot` grava. `recuperar(escopo, raizes, texto, limite)` troca a busca de trechos (RAG, G43)."""
        with self.lock:
            c = self._conv_dict(self._conversa(cid))
            anteriores = [self._turno_dict(t) for t in self.db.execute(
                "SELECT * FROM turnos WHERE conversa_id=? AND estado IN ('concluido','aguardando_decisao')"
                " AND tipo<>'comando' AND (? IS NULL OR id<>?) ORDER BY n DESC", (cid, turno_id, turno_id))]
            legado = [dict(m) for m in self.db.execute(
                "SELECT papel, conteudo FROM mensagens WHERE conversa_id=? ORDER BY id DESC LIMIT 20", (cid,))]
        escopo = c["escopo"]
        incluidos = [d for d in c["diretorios"] if d.get("incluido", True)]
        trocados = [d for d in incluidos if not fontes.raiz_valida(d["caminho"], self.proibidos)]
        incluidos = [d for d in incluidos if d not in trocados]
        raizes = [d["caminho"] for d in incluidos]
        itens = []
        omitidos = [{"tipo": "diretorio", "ref": d["caminho"], "titulo": d["caminho"],
                     "motivo": "diretório inválido ou trocado por symlink desde o cadastro"} for d in trocados]
        restante = int(orcamento_tokens)
        redacoes = 0

        def por(tipo, ref, titulo, corpo, fonte, prioridade):
            nonlocal restante, redacoes
            corpo, r = limpar(corpo)
            redacoes += r
            tk = fontes.tokens(corpo)
            if tk > restante:
                omitidos.append({"tipo": tipo, "ref": ref, "titulo": titulo, "motivo": "orçamento de tokens",
                                 "tokens": tk})
                return False
            restante -= tk
            itens.append({"tipo": tipo, "ref": ref, "titulo": titulo, "texto": corpo, "tokens": tk, "fonte": fonte,
                          "prioridade": prioridade})
            return True

        # Perfil e instruções precedem a memória; o limite é aplicado antes do orçamento geral.
        if c["usar_global"] and self.perfil_global:
            perfil = self.perfil_global()
            texto_perfil = perfil["texto"]
            while texto_perfil and fontes.tokens(texto_perfil) > 1200:
                texto_perfil = texto_perfil[:max(0, len(texto_perfil) - 128)]
            if texto_perfil:
                por("perfil", "PERFIL.md", "Perfil global", texto_perfil,
                    {"sha256": perfil["sha256"]}, 1)
        for it in extras or ():
            if it["tipo"] == "instrucoes":
                por(it["tipo"], it["ref"], it["titulo"], it["texto"], it["fonte"], 1)
        # 1. Memória do escopo (decisões antes de fatos): sempre primeiro, com fonte.
        for m in self.memorias(escopo=escopo, conversa_id=cid, tipos=("decisao", "fato")):
            if m["estado"] != "ativo":
                continue
            rot = "decisão" if m["tipo"] == "decisao" else "fato"
            onde = m["fonte"].get("turno")
            por("memoria", m["id"], f"{rot} #{m['id']}",
                f"[{rot}] {m['texto']}" + (f" (fonte: turno {onde})" if onde else " (fonte: registrada pelo usuário)"),
                m["fonte"], 1)
        # Memória global é explícita e limitada; nunca lê memórias de outros projetos.
        if c["usar_global"]:
            cota_global = 600
            for m in self.memorias(escopo="global", tipos=("decisao", "fato")):
                if m["estado"] != "ativo":
                    continue
                corpo = f"[{m['tipo']} global] {m['texto']}"
                custo = fontes.tokens(limpar(corpo)[0])
                if custo > cota_global:
                    continue
                if por("memoria_global", m["id"], f"memória global #{m['id']}", corpo, m["fonte"], 1):
                    cota_global -= custo
        # 1b. Instruções do projeto e skills selecionadas (G42), já adaptadas ao destino, com proveniência.
        for it in extras or ():
            if it["tipo"] != "instrucoes":
                por(it["tipo"], it["ref"], it["titulo"], it["texto"], it["fonte"], 1)
        # 2. Resumo rolante + turnos recentes (até ~40% do orçamento para conversa).
        cota = restante - int(orcamento_tokens * 0.6)
        compactados = []
        for t in anteriores:
            corpo = f"Usuário: {t['pedido']}\nAlfred: {t.get('resposta') or '(sem resposta: ' + t['estado'] + ')'}"
            tk = fontes.tokens(corpo)
            if tk <= cota:
                cota -= tk
                por("turno", t["id"], f"turno {t['n']}", corpo, {"turno_id": t["id"], "turno": t["n"]}, 2)
            else:
                compactados.append(t)
        if compactados:
            linhas = [f"- turno {t['n']}: {(t['pedido'].splitlines() or [''])[0][:120]} → "
                      f"{((t.get('resposta') or '').splitlines() or [''])[0][:160]}" for t in sorted(compactados,
                                                                                                 key=lambda x: x['n'])]
            resumo = "Resumo dos turnos anteriores (compactados):\n" + "\n".join(linhas[-30:])
            if not por("resumo", "conversa", "resumo rolante", resumo,
                       {"turnos": [t["n"] for t in compactados]}, 2):
                pass
            for t in compactados:
                omitidos.append({"tipo": "turno", "ref": t["id"], "titulo": f"turno {t['n']}",
                                 "motivo": "compactado no resumo"})
        elif not anteriores and legado:
            for m in reversed(legado[:10]):
                por("mensagem", "legado", m["papel"], f"{m['papel']}: {m['conteudo']}", {"legado": True}, 2)
        # 3. Anexos explícitos (só dentro dos diretórios incluídos).
        for a in anexos or ():
            raiz = next((r for r in raizes if fontes.dentro(r, a)), None)
            if raiz is None:
                omitidos.append({"tipo": "arquivo", "ref": a, "titulo": a, "motivo": "fora dos diretórios incluídos"})
                continue
            rel = os.path.relpath(os.path.realpath(a), raiz).replace(os.sep, "/")
            d = next(x for x in incluidos if x["caminho"] == raiz)
            if fontes.eh_segredo(rel) or not fontes.casa_globs(rel, d["globs"]):
                omitidos.append({"tipo": "arquivo", "ref": a, "titulo": rel,
                                 "motivo": "segredo" if fontes.eh_segredo(rel) else "fora dos globs"})
                continue
            conteudo = fontes.ler_texto(raiz, rel)
            if conteudo is None:
                omitidos.append({"tipo": "arquivo", "ref": a, "titulo": rel, "motivo": "não é texto legível"})
                continue
            por("arquivo", f"{raiz}/{rel}", rel, f"{rel}:\n{conteudo}", {"raiz": raiz, "arquivo": rel}, 3)
        # 4. Trechos do índice (só escopo da conversa, só raízes incluídas com indexação).
        _, idx_dirs = self.escopos_de_indice(cid)
        idx_raizes = [d["caminho"] for d in idx_dirs if d["caminho"] in raizes]
        busca = recuperar or self.trechos_relevantes
        modo_busca = "fts5"
        achados = busca(escopo, idx_raizes, texto, 8)
        if isinstance(achados, tuple):
            achados, modo_busca = achados
        for tr in achados:
            if tr["raiz"] not in idx_raizes:
                continue  # defesa em profundidade: nada fora dos diretórios incluídos
            cit = f"{tr['arquivo']}:{tr['linha_ini']}-{tr['linha_fim']}"
            por("trecho", tr["id"], cit, f"{cit}\n{tr['texto']}",
                {"raiz": tr["raiz"], "arquivo": tr["arquivo"], "linha_ini": tr["linha_ini"],
                 "linha_fim": tr["linha_fim"]}, 4)
        for d in incluidos:
            if not d["indexar"] or d["caminho"] not in idx_raizes:
                omitidos.append({"tipo": "diretorio", "ref": d["caminho"], "titulo": d["caminho"],
                                 "motivo": "indexação desligada ou sem consentimento"})
        return {
            "object": "alfred.contexto", "conversa_id": cid, "escopo": escopo, "turno_id": turno_id,
            "orcamento_tokens": int(orcamento_tokens), "usados_tokens": int(orcamento_tokens) - restante,
            "diretorios": [{"caminho": d["caminho"], "papel": d["papel"], "indexar": d["indexar"]} for d in incluidos],
            "itens": itens, "omitidos": omitidos, "redacoes": redacoes, "busca": modo_busca,
        }

    @staticmethod
    def texto_do_contexto(pacote):
        """O clean_context enviado ao harness: função pura do pacote (reprodutível)."""
        blocos = {"memoria": [], "resumo": [], "turno": [], "mensagem": [], "arquivo": [], "trecho": [],
                  "instrucoes": [], "skill": []}
        for it in pacote["itens"]:
            blocos.setdefault(it["tipo"], []).append(it)
        partes = []
        if blocos.get("perfil"):
            partes.append("## Perfil global\n" + "\n\n".join(i["texto"] for i in blocos["perfil"]))
        if blocos["instrucoes"]:
            import alfred_skills
            partes.append("## Instruções do projeto e skills\n" + alfred_skills.CABECALHO + "\n\n" +
                          "\n\n".join(i["texto"] for i in blocos["instrucoes"]))
        if blocos["memoria"]:
            partes.append("## Memória do projeto (fatos e decisões, com fonte)\n" +
                          "\n".join("- " + i["texto"] for i in blocos["memoria"]))
        if blocos.get("memoria_global"):
            partes.append("## Memória global (compartilhada por escolha)\n" +
                          "\n".join("- " + i["texto"] for i in blocos["memoria_global"]))
        if blocos["skill"]:
            import alfred_skills
            partes.append("## Skills\n" + alfred_skills.CABECALHO + "\n\n" +
                          "\n\n".join(i["texto"] for i in blocos["skill"]))
        if blocos.get("pasta"):
            partes.append("## Pasta de trabalho\n" + "\n\n".join(i["texto"] for i in blocos["pasta"]))
        if blocos["resumo"]:
            partes.append("## " + blocos["resumo"][0]["texto"])
        conv = sorted(blocos["turno"], key=lambda i: i["fonte"].get("turno", 0)) + blocos["mensagem"]
        if conv:
            partes.append("## Conversa até aqui\n" + "\n\n".join(i["texto"] for i in conv))
        arqs = blocos["arquivo"] + blocos["trecho"]
        if arqs:
            partes.append("## Fontes (diretórios alvo)\n" + "\n\n".join(
                f"### {i['titulo']}\n```\n{i['texto'].split(chr(10), 1)[-1]}\n```" for i in arqs))
        return "\n\n".join(partes)

    def fixar_snapshot(self, pacote, request_id, turno_id=None):
        """Snapshot por request_id: o pacote exato que foi usado, com digest (reprodutível)."""
        texto = self.texto_do_contexto(pacote)
        dg = digest({"pacote": pacote, "texto": texto})
        with self.lock:
            l = self.db.execute("SELECT digest, pacote FROM contexto_snapshots WHERE id=?", (request_id,)).fetchone()
            if l is not None:
                antigo = _l(l["pacote"], {})
                return {"id": request_id, "digest": l["digest"], "pacote": antigo,
                        "texto": self.texto_do_contexto(antigo), "reusado": True}
            self.db.execute("INSERT INTO contexto_snapshots VALUES (?,?,?,?,?,?)",
                            (request_id, pacote["conversa_id"], turno_id, time.time(), dg, _j(pacote)))
        return {"id": request_id, "digest": dg, "pacote": pacote, "texto": texto, "reusado": False}

    def snapshot(self, sid):
        with self.lock:
            l = self.db.execute("SELECT * FROM contexto_snapshots WHERE id=?", (sid,)).fetchone()
        if l is None:
            raise Erro(404, f"snapshot {sid} não existe", "not_found")
        pacote = _l(l["pacote"], {})
        texto = self.texto_do_contexto(pacote)
        return {"object": "alfred.contexto.snapshot", "id": l["id"], "conversa_id": l["conversa_id"],
                "turno_id": l["turno_id"], "criado": l["criado"], "digest": l["digest"], "pacote": pacote,
                "texto": texto, "reproduzivel": digest({"pacote": pacote, "texto": texto}) == l["digest"]}

    # ------------------------------------------------------------ handoff
    def handoff(self, cid):
        """G32: checkpoint/handoff como projeção do estado (nada novo é gravado)."""
        c = self.conversa(cid)
        mem = [m for m in self.memorias(escopo=c["escopo"], conversa_id=cid) if m["estado"] == "ativo"]
        pend = [t for t in c["turnos"] if t["estado"] in ("executando", "aguardando_decisao", "aguardando_aprovacao")]
        linhas = [f"# Handoff — {c['titulo']}", "", f"Modo: {c['modo']} · Permissão: {c['permissao']} · "
                  f"Destino: {c['destino']}", "", "## Diretórios alvo"]
        linhas += [f"- {d['caminho']} ({d['papel']}{'' if d.get('incluido', True) else ', excluído'})"
                   for d in c["diretorios"]] or ["- (nenhum)"]
        linhas += ["", "## Decisões e fatos"]
        linhas += [f"- [{m['tipo']}] {m['texto']}" for m in mem] or ["- (nenhum)"]
        linhas += ["", "## Turnos"]
        linhas += [f"- {t['n']}. {t['pedido'][:100]} → {t['estado']}" for t in c["turnos"]] or ["- (nenhum)"]
        linhas += ["", "## Pendências"]
        linhas += [f"- turno {t['n']}: {t['estado']}" for t in pend] or ["- (nenhuma)"]
        return {"object": "alfred.handoff", "conversa_id": cid, "markdown": "\n".join(linhas),
                "memoria": len(mem), "turnos": len(c["turnos"]), "pendencias": len(pend)}
