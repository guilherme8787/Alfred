#!/usr/bin/env python3
# teste_custo.py — custo desconhecido nunca vira zero: nem na resposta, nem no
# /healthz, nem no SQLite, nem no log.
import os
import sqlite3
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
import teste_alfred  # noqa: E402  (configura o ambiente dos testes da ponte)
import alfred  # noqa: E402


class Custo(teste_alfred.Base):
    def oi(self, **extra):
        return self.post("/v1/chat/completions", {"messages": [{"role": "user", "content": "oi"}], **extra})

    def test_codex_sem_custo_fica_desconhecido(self):
        self.sobe()
        codigo, doc = self.oi(model="GPT-6.2-SOL")
        self.assertEqual(codigo, 200, doc)
        self.assertIsNone(doc["alfred"]["custo_usd"])
        _, saude = self.get("/healthz")
        self.assertIsNone(saude["custo_usd"])
        self.assertEqual((saude["chamadas_sem_custo"], saude["custo_usd_conhecido"]), (1, 0.0))
        self.assertIsNone(saude["historico"]["custo_usd"])
        linha = sqlite3.connect(self.db).execute("SELECT custo_usd FROM chamadas").fetchone()
        self.assertIsNone(linha[0])

    def test_claude_com_custo_continua_numero(self):
        self.sobe()
        codigo, doc = self.oi()
        self.assertEqual(codigo, 200, doc)
        self.assertIsInstance(doc["alfred"]["custo_usd"], float)
        _, saude = self.get("/healthz")
        self.assertEqual(saude["chamadas_sem_custo"], 0)
        self.assertEqual(saude["custo_usd"], saude["custo_usd_conhecido"])

    def test_formato_do_log(self):
        self.assertEqual(alfred.fmt_custo(None), "desconhecido")
        self.assertEqual(alfred.fmt_custo(0.0), "0.0000")

    def test_ollama_local_zero_e_cloud_desconhecido(self):
        self.assertFalse(alfred.modelo_remoto_ollama("qwen2.5:7b"))
        self.assertTrue(alfred.modelo_remoto_ollama("deepseek-v4.1-flash:cloud"))
        self.assertTrue(alfred.modelo_remoto_ollama("gpt-oss:120b-cloud"))
        cfg = alfred.flags(["--ollama", "http://127.0.0.1:9", "--sem-historico"])
        ponte = alfred.Ponte(cfg)
        self.addCleanup(ponte.fechar)
        for modelo, esperado in (("qwen2.5:7b", 0.0), ("x:cloud", None)):
            r = alfred.Resultado()
            ponte.chamar_ollama(r, modelo, "", "oi", None, 2, lambda: True)
            self.assertEqual(r.custo, esperado, modelo)  # falhou na conexão, mas o custo é o do tipo de modelo


class Migracao(unittest.TestCase):
    def test_zero_fabricado_vira_null(self):
        d = tempfile.mkdtemp(prefix="teste-custo-")
        caminho = os.path.join(d, "a.db")
        db = sqlite3.connect(caminho)
        db.executescript(alfred.ESQUEMA)
        for i, (prov, custo) in enumerate((("codex", 0.0), ("anthropic", 0.0), ("openai", 0.0),
                                           ("claude", 0.0), ("ollama", 0.0), ("openrouter", 0.02))):
            db.execute("INSERT INTO chamadas (id, criada, provedor, ok, custo_usd) VALUES (?,?,?,?,?)",
                       (f"c{i}", time.time(), prov, 1, custo))
        db.execute("PRAGMA user_version=1")
        db.commit()
        db.close()
        m = alfred.Memoria(caminho)
        self.addCleanup(m.fechar)
        linhas = dict(m.db.execute("SELECT provedor, custo_usd FROM chamadas").fetchall())
        self.assertEqual(linhas, {"codex": None, "anthropic": None, "openai": None, "claude": 0.0,
                                  "ollama": 0.0, "openrouter": 0.02})
        resumo = m.resumo()
        self.assertEqual((resumo["custo_usd"], resumo["chamadas_sem_custo"]), (None, 3))
        self.assertAlmostEqual(resumo["custo_usd_conhecido"], 0.02)


if __name__ == "__main__":
    unittest.main(verbosity=2)
