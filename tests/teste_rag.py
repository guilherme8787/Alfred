#!/usr/bin/env python3
# R2 (G43) — TD3 RAG recupera o trecho certo com citação arquivo:linha; sem embedding degrada para FTS5
# com aviso. TD4 reindexação incremental atualiza só os trechos do arquivo alterado.
import json
import os
import re
import sqlite3
import sys
import threading
import time
import unittest
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
from teste_conversas import BaseConversas  # noqa: E402

# Sinônimos que o FTS5 não liga (palavras diferentes) e o "modelo" de embedding liga (mesma dimensão).
GRUPOS = [("autenticar", "login", "entrar", "logon"), ("senha", "password", "credencial"),
          ("juros", "rendimento"), ("relatorio", "report")]


def vetor(texto):
    # zlib.crc32, não hash(): hash() de str muda por processo (PYTHONHASHSEED) e em ~0,5% das sementes as
    # colisões aleatórias punham outro arquivo acima de src/auth.py (TD3 intermitente — lacuna 4).
    v = [0.0] * 64
    for t in re.findall(r"[a-zà-ÿ]+", texto.lower()):
        dim = next((i for i, g in enumerate(GRUPOS) if t in g), None)
        v[dim if dim is not None else 8 + zlib.crc32(t.encode()) % 56] += 1.0
    return v


class EmbedFalso:
    """Ollama falso só com /api/tags (um modelo de embedding) e /api/embed."""

    def __init__(self, com_modelo=True):
        outer = self
        self.chamadas = 0

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _r(self, obj):
                b = json.dumps(obj).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                self._r({"models": [{"name": "nomic-embed-text:latest"}] if com_modelo else [{"name": "qwen2.5:7b"}]})

            def do_POST(self):
                doc = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.chamadas += len(doc["input"])
                self._r({"embeddings": [vetor(t) for t in doc["input"]]})
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def fechar(self):
        self.srv.shutdown()
        self.srv.server_close()


class BaseRag(BaseConversas):
    def preparar(self, com_modelo=True, embeddings=True):
        self.emb = EmbedFalso(com_modelo)
        self.addCleanup(self.emb.fechar)
        self.sobe()
        h = self.ponte.harness_http()
        import dataclasses
        from harness.contracts.config import RuntimeEndpoint
        h.config = dataclasses.replace(h.config, runtime_endpoints=tuple(h.config.runtime_endpoints) + (
            RuntimeEndpoint("ollama-embed", "ollama", self.emb.url),))
        self.repo = self.dados / "svc"
        (self.repo / "src").mkdir(parents=True)
        (self.repo / "src" / "auth.py").write_text(
            "# fluxo de login do usuário\n\ndef login(usuario, password):\n    return verificar(usuario, password)\n")
        (self.repo / "src" / "taxa.py").write_text("def rendimento(capital):\n    return capital * 1.01\n")
        (self.repo / "README.md").write_text("Serviço de exemplo.\n")
        st, self.proj, _ = self.pedir("POST", "/v1/projetos", {"nome": "Svc", "indexacao": True, "embeddings": embeddings,
                                                               "diretorios": [{"caminho": str(self.repo), "papel": "trabalho"}]})
        self.assertEqual(st, 201, self.proj)
        self.indexar()
        st, self.conv, _ = self.pedir("POST", "/v1/conversas", {"projeto_id": self.proj["id"]})

    def indexar(self):
        fim = time.time() + 20
        while getattr(self.ponte, "estudio", None) is not None and self.ponte.estudio._indexando and time.time() < fim:
            time.sleep(0.05)  # não começar com outra indexação ainda em curso
        antes = self.ultimo_indice()
        self.assertEqual(self.pedir("POST", f"/v1/projetos/{self.proj['id']}/indexar", {})[0], 202)
        fim = time.time() + 20
        while time.time() < fim:
            agora = self.ultimo_indice()
            if agora and agora != antes and not self.ponte.estudio._indexando:
                return
            time.sleep(0.05)
        self.fail("indexação não terminou")

    def ultimo_indice(self):
        return sqlite3.connect(self.db).execute("SELECT MAX(indexado), COUNT(*) FROM fontes").fetchone()


class TD3Hibrida(BaseRag):
    def test_recupera_trecho_certo_com_citacao(self):
        self.preparar()
        ind = self.pedir("GET", f"/v1/projetos/{self.proj['id']}/indice")[1]
        self.assertTrue(ind["rag"]["embeddings"], ind)
        self.assertEqual(ind["rag"]["modelo"], "ollama:nomic-embed-text:latest")
        self.assertGreater(ind["raizes"][0]["com_vetor"], 0)
        # FTS5 sozinho não acha (palavras diferentes); a similaridade acha
        self.assertEqual(self.pedir("GET", f"/v1/busca?q=autenticar%20senha&projeto={self.proj['id']}&tipos=trecho")[1]["data"], [])
        st, pac, _ = self.pedir("POST", f"/v1/conversas/{self.conv['id']}/contexto", {"texto": "como autenticar com senha?"})
        self.assertTrue(pac["busca"].startswith("híbrida"), pac["busca"])
        trechos = [i for i in pac["itens"] if i["tipo"] == "trecho"]
        self.assertEqual(trechos[0]["titulo"], "src/auth.py:1-4")            # citação arquivo:linha
        self.assertEqual((trechos[0]["fonte"]["linha_ini"], trechos[0]["fonte"]["linha_fim"]), (1, 4))
        self.assertIn("src/auth.py:1-4", pac["texto"])


class TD3Degradacao(BaseRag):
    def test_sem_embedding_degrada_para_fts5_com_aviso(self):
        self.preparar(com_modelo=False)
        ind = self.pedir("GET", f"/v1/projetos/{self.proj['id']}/indice")[1]
        self.assertFalse(ind["rag"]["embeddings"])
        self.assertTrue(ind["rag"]["degradado"])
        self.assertIn("nenhum modelo de embedding", ind["rag"]["motivo"])
        self.assertIn("não instala nada", ind["rag"]["sugestao"])
        self.assertEqual(ind["raizes"][0]["com_vetor"], 0)
        st, pac, _ = self.pedir("POST", f"/v1/conversas/{self.conv['id']}/contexto", {"texto": "login password"})
        self.assertTrue(pac["busca"].startswith("fts5 (embeddings indisponíveis"), pac["busca"])
        self.assertEqual([i["titulo"] for i in pac["itens"] if i["tipo"] == "trecho"][0], "src/auth.py:1-4")

    def test_opt_in_por_projeto(self):
        self.preparar(embeddings=False)
        self.assertEqual(self.emb.chamadas, 0)          # desligado: nenhum embedding calculado
        st, pac, _ = self.pedir("POST", f"/v1/conversas/{self.conv['id']}/contexto", {"texto": "login"})
        self.assertEqual(pac["busca"], "fts5")
        # ligar depois vetoriza o que já estava indexado, sem repartir os arquivos
        ids = [r[0] for r in sqlite3.connect(self.db).execute("SELECT id FROM trechos ORDER BY id")]
        self.pedir("PUT", f"/v1/projetos/{self.proj['id']}", {"embeddings": True})
        self.indexar_forcado()
        self.assertEqual([r[0] for r in sqlite3.connect(self.db).execute("SELECT id FROM trechos ORDER BY id")], ids)
        self.assertEqual(sqlite3.connect(self.db).execute("SELECT COUNT(*) FROM trechos WHERE vetor IS NULL").fetchone()[0], 0)

    def indexar_forcado(self):
        self.assertEqual(self.pedir("POST", f"/v1/projetos/{self.proj['id']}/indexar", {})[0], 202)
        fim = time.time() + 20
        while time.time() < fim:
            if sqlite3.connect(self.db).execute("SELECT COUNT(*) FROM trechos WHERE vetor IS NULL").fetchone()[0] == 0:
                return
            time.sleep(0.05)
        self.fail("vetorização não terminou")


class TD4Incremental(BaseRag):
    def test_reindexa_so_o_arquivo_alterado(self):
        self.preparar()
        db = sqlite3.connect(self.db)
        antes = {r[0]: r[1] for r in db.execute("SELECT id, arquivo FROM trechos")}
        emb_antes = self.emb.chamadas
        (self.repo / "src" / "taxa.py").write_text("def rendimento(capital, meses):\n    return capital * 1.01 ** meses\n")
        self.indexar()
        depois = {r[0]: r[1] for r in sqlite3.connect(self.db).execute("SELECT id, arquivo FROM trechos")}
        intactos = {i for i, a in antes.items() if a != "src/taxa.py"}
        self.assertTrue(intactos <= set(depois))                           # outros trechos: mesmos ids
        self.assertFalse({i for i, a in antes.items() if a == "src/taxa.py"} & set(depois))  # o alterado: novos ids
        self.assertEqual(self.emb.chamadas - emb_antes, 1)                  # só o trecho novo foi vetorizado
        self.assertIn("meses", sqlite3.connect(self.db).execute(
            "SELECT texto FROM trechos WHERE arquivo='src/taxa.py'").fetchone()[0])
        # arquivo removido sai do índice e da busca
        (self.repo / "README.md").unlink()
        self.indexar()
        self.assertEqual(sqlite3.connect(self.db).execute("SELECT COUNT(*) FROM fontes WHERE arquivo='README.md'").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()


class Lacuna5Desempenho(unittest.TestCase):
    """Busca vetorial no limite do índice (MAX_TRECHOS_VETOR vetores de 768 dimensões, como o nomic-embed-text):
    abaixo de 1 s por consulta e com o mesmo resultado da ordenação completa. Medição real em
    docs/relatorio-fase-s-fechamento.md (repositório de 1948 arquivos / 9582 trechos)."""

    def test_ranquear_no_limite_do_indice(self):
        import random
        import alfred_rag as r
        rnd = random.Random(5)
        dim, n = 768, r.MAX_TRECHOS_VETOR
        linhas = [{"id": i, "vetor": r.empacotar([rnd.uniform(-1, 1) for _ in range(dim)])} for i in range(n)]
        q = r.desempacotar(linhas[4321]["vetor"])
        inicio = time.perf_counter()
        top = r.ranquear(q, linhas, 24)
        dur = time.perf_counter() - inicio
        self.assertEqual(top[0][1]["id"], 4321)                       # o próprio vetor é o mais parecido
        completo = sorted(((r.cosseno(q, r.desempacotar(l["vetor"])), l["id"]) for l in linhas), reverse=True)[:24]
        self.assertEqual([d["id"] for _, d in top], [i for _, i in completo])
        self.assertLess(dur, 1.0, f"{n} vetores em {dur:.3f} s")
