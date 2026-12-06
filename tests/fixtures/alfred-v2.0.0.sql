-- Instalação Alfred 2.0.0 (esquema v4), gerada por gerar_v2_fixture.py. Sem segredo.
PRAGMA foreign_keys=OFF;
BEGIN;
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
CREATE VIRTUAL TABLE IF NOT EXISTS busca USING fts5(
    tipo UNINDEXED, ref UNINDEXED, escopo UNINDEXED, conversa_id UNINDEXED, titulo, texto,
    tokenize='unicode61 remove_diacritics 2'
);
INSERT INTO busca (tipo, ref, escopo, conversa_id, titulo, texto) VALUES ('projeto', 'p-a5c73dbbc417', 'p-a5c73dbbc417', '', 'Loja', '');
INSERT INTO busca (tipo, ref, escopo, conversa_id, titulo, texto) VALUES ('conversa', '6811342b386b498c', 'p-a5c73dbbc417', '6811342b386b498c', 'Conversa da 2.0', '');
INSERT INTO busca (tipo, ref, escopo, conversa_id, titulo, texto) VALUES ('memoria', '1', 'p-a5c73dbbc417', '', 'fato', 'o cliente usa PIX');
INSERT INTO busca (tipo, ref, escopo, conversa_id, titulo, texto) VALUES ('turno', 'tf3e9b32714a647e', 'p-a5c73dbbc417', '6811342b386b498c', 'Conversa da 2.0', '/lembrar o cliente usa PIX
Anotado como fato #1: o cliente usa PIX');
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
CREATE TABLE IF NOT EXISTS catalogo_fixos (
    conversa_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    criado REAL NOT NULL,
    PRIMARY KEY (conversa_id, item_id)
);
CREATE TABLE IF NOT EXISTS chamadas (
    id TEXT PRIMARY KEY,
    criada REAL NOT NULL,
    rota TEXT,
    cliente TEXT,
    conversa_id TEXT,
    provedor TEXT,
    modelo TEXT,
    esforco TEXT,
    sistema TEXT,
    entrada TEXT,
    midia TEXT,
    ok INTEGER,
    resposta TEXT,
    erro TEXT,
    custo_usd REAL,
    tokens_in INTEGER,
    tokens_out INTEGER,
    dur_ms INTEGER,
    ticket INTEGER
);
CREATE TABLE IF NOT EXISTS comandos (
    id TEXT PRIMARY KEY,
    tipo TEXT NOT NULL,
    alvo TEXT NOT NULL,
    criado REAL NOT NULL,
    resposta TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS contexto_snapshots (
    id TEXT PRIMARY KEY,
    conversa_id TEXT NOT NULL,
    turno_id TEXT,
    criado REAL NOT NULL,
    digest TEXT NOT NULL,
    pacote TEXT NOT NULL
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
INSERT INTO conversa_diretorios (conversa_id, caminho, papel, globs, indexar, origem, incluido) VALUES ('6811342b386b498c', '@@REPO@@', 'trabalho', '["**/*"]', 0, 'projeto', 1);
CREATE TABLE IF NOT EXISTS conversas (
    id TEXT PRIMARY KEY,
    titulo TEXT NOT NULL DEFAULT '',
    criada REAL NOT NULL,
    atualizada REAL NOT NULL
, projeto_id TEXT, modo TEXT NOT NULL DEFAULT 'local', estado TEXT NOT NULL DEFAULT 'ociosa', preset TEXT, destino TEXT NOT NULL DEFAULT 'auto', permissao TEXT NOT NULL DEFAULT 'perguntar', resumo TEXT NOT NULL DEFAULT '', resumo_ate INTEGER NOT NULL DEFAULT 0, worktree TEXT, arquivada INTEGER NOT NULL DEFAULT 0);
INSERT INTO conversas (id, titulo, criada, atualizada, projeto_id, modo, estado, preset, destino, permissao, resumo, resumo_ate, worktree, arquivada) VALUES ('6811342b386b498c', 'Conversa da 2.0', 1796527490.6505744, 1796527490.6841078, 'p-a5c73dbbc417', 'worktree', 'concluida', NULL, 'auto', 'agente', '', 0, NULL, 0);
CREATE TABLE IF NOT EXISTS fontes (
    escopo TEXT NOT NULL,
    raiz TEXT NOT NULL,
    arquivo TEXT NOT NULL,
    hash TEXT NOT NULL,
    tamanho INTEGER NOT NULL,
    indexado REAL NOT NULL,
    PRIMARY KEY (escopo, raiz, arquivo)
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
INSERT INTO memoria (id, escopo, conversa_id, tipo, texto, fonte, criado, atualizado) VALUES (1, 'p-a5c73dbbc417', NULL, 'fato', 'o cliente usa PIX', '{"papel": "usuario", "turno": 1, "turno_id": "tf3e9b32714a647e"}', 1796527490.681528, 1796527490.681528);
CREATE TABLE IF NOT EXISTS mensagens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversa_id TEXT NOT NULL,
    chamada_id TEXT,
    papel TEXT NOT NULL,
    conteudo TEXT NOT NULL,
    criada REAL NOT NULL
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
CREATE TABLE IF NOT EXISTS permissoes_conversa (
    conversa_id TEXT NOT NULL,
    acao TEXT NOT NULL,
    criado REAL NOT NULL,
    PRIMARY KEY (conversa_id, acao)
);
CREATE TABLE IF NOT EXISTS planos (
    id TEXT PRIMARY KEY,
    conversa_id TEXT NOT NULL,
    turno_id TEXT NOT NULL,
    estado TEXT NOT NULL,
    objetivo TEXT NOT NULL,
    criado REAL NOT NULL,
    atualizado REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS projeto_diretorios (
    projeto_id TEXT NOT NULL,
    caminho TEXT NOT NULL,
    papel TEXT NOT NULL,
    globs TEXT NOT NULL,
    indexar INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (projeto_id, caminho)
);
INSERT INTO projeto_diretorios (projeto_id, caminho, papel, globs, indexar) VALUES ('p-a5c73dbbc417', '@@REPO@@', 'trabalho', '["**/*"]', 0);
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
INSERT INTO projetos (id, nome, descricao, criado, atualizado, modo_padrao, indexacao, embeddings, permissoes, detectado, arquivado) VALUES ('p-a5c73dbbc417', 'Loja', '', 1796527490.6491978, 1796527490.6491978, 'worktree', 0, 0, '{"iniciar_esteira": "negar"}', '{}', 0);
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
INSERT INTO turnos (id, conversa_id, n, command_id, criado, atualizado, tipo, pedido, preset, destino, permissao, request_id, estado, resposta, erro, choice_id, resultado, snapshot_id, custo_usd, custo_conhecido, dur_ms, trabalho) VALUES ('tf3e9b32714a647e', '6811342b386b498c', 1, 'v2-1', 1796527490.6529734, 1796527490.684004, 'comando', '/lembrar o cliente usa PIX', NULL, 'auto', 'agente', 'turno-tf3e9b32714a647e', 'concluido', 'Anotado como fato #1: o cliente usa PIX', NULL, NULL, NULL, NULL, 0.0, 1, 0, '{}');
CREATE INDEX IF NOT EXISTS mensagens_conversa ON mensagens(conversa_id, id);
CREATE INDEX IF NOT EXISTS chamadas_criada ON chamadas(criada);
CREATE INDEX IF NOT EXISTS chamadas_conversa ON chamadas(conversa_id);
CREATE INDEX IF NOT EXISTS turnos_conversa ON turnos(conversa_id, n);
CREATE INDEX IF NOT EXISTS memoria_escopo ON memoria(escopo);
CREATE INDEX IF NOT EXISTS trechos_arquivo ON trechos(escopo, raiz, arquivo);
CREATE INDEX IF NOT EXISTS artefatos_conversa ON artefatos(conversa_id, criado);
CREATE INDEX IF NOT EXISTS catalogo_escopo ON catalogo(escopo);
COMMIT;
