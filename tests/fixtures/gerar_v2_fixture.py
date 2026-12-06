#!/usr/bin/env python3
"""Gera tests/fixtures/alfred-v2.0.0.sql (TS5) com o código da v2.0.0.

Uso: python3 gerar_v2_fixture.py <checkout da tag v2.0.0> <saida.sql>

Monta uma instalação 2.0.0 típica (projeto com permissão configurada, conversa Worktree em modo agente,
memória e um turno) e exporta como SQL em texto — nunca um banco binário versionado. O caminho do
repositório vira o marcador @@REPO@@, trocado pelo teste.
"""
import os
import subprocess
import sys
import tempfile


def main(checkout, saida):
    sys.path[:0] = [os.path.join(checkout, "backend"), os.path.join(checkout, "harness", "src")]
    import alfred
    import alfred_projetos as ap
    assert ap.VERSAO_ESQUEMA == 4, "use o checkout da v2.0.0"
    with tempfile.TemporaryDirectory() as td:
        repo = os.path.join(td, "loja")
        os.makedirs(os.path.join(repo, "src"))
        with open(os.path.join(repo, "src", "util.py"), "w") as f:
            f.write("def soma(a, b):\n    return a + b\n")
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        subprocess.run(git + ["add", "-A"], cwd=repo, check=True)
        subprocess.run(git + ["commit", "-qm", "base"], cwd=repo, check=True)
        repo = os.path.realpath(repo)
        m = alfred.Memoria(os.path.join(td, "alfred.db"))
        e = ap.Estudio(m)
        p = e.criar_projeto({"nome": "Loja", "modo_padrao": "worktree", "permissoes": {"iniciar_esteira": "negar"},
                             "diretorios": [{"caminho": repo, "papel": "trabalho", "indexar": False}]})
        c = e.criar_conversa({"projeto_id": p["id"], "permissao": "agente", "titulo": "Conversa da 2.0"})
        t, _ = e.criar_turno(c["id"], {"command_id": "v2-1", "texto": "/lembrar o cliente usa PIX"})
        mem = e.lembrar(escopo=p["id"], tipo="fato", texto="o cliente usa PIX",
                        fonte={"turno_id": t["id"], "turno": 1, "papel": "usuario"})
        e.concluir_turno(t["id"], estado="concluido", resposta=f"Anotado como fato #{mem['id']}: o cliente usa PIX",
                         custo=0.0, dur_ms=0)
        db = m.db
        linhas = ["-- Instalação Alfred 2.0.0 (esquema v4), gerada por gerar_v2_fixture.py. Sem segredo.",
                  "PRAGMA foreign_keys=OFF;", "BEGIN;"]
        tabelas = db.execute("SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                             " AND name NOT LIKE 'busca_%' ORDER BY name").fetchall()
        for nome, sql in tabelas:
            linhas.append(sql.replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ", 1)
                          .replace("CREATE VIRTUAL TABLE ", "CREATE VIRTUAL TABLE IF NOT EXISTS ", 1) + ";")
            cols = [r[1] for r in db.execute(f"PRAGMA table_info({nome})")]
            for r in db.execute(f"SELECT {', '.join(cols)} FROM {nome}"):
                vals = ", ".join("NULL" if v is None else str(v) if isinstance(v, (int, float))
                                 else "'" + str(v).replace("'", "''") + "'" for v in r)
                linhas.append(f"INSERT INTO {nome} ({', '.join(cols)}) VALUES ({vals});")
        for (sql,) in db.execute("SELECT sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"):
            linhas.append(sql.replace("CREATE INDEX ", "CREATE INDEX IF NOT EXISTS ", 1) + ";")
        linhas.append("COMMIT;")
        texto = "\n".join(linhas).replace(repo, "@@REPO@@") + "\n"
        m.fechar()
    with open(saida, "w") as f:
        f.write(texto)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
