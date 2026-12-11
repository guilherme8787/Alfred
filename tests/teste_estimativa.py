import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
import alfred_fontes


class EstimativaTokens(unittest.TestCase):
    def test_prosa_e_codigo_incluem_margem(self):
        prosa = "a" * 100
        codigo = "{" + "a" * 99
        self.assertEqual(alfred_fontes.tokens(prosa), 29)
        self.assertEqual(alfred_fontes.tokens(codigo), 35)

    def test_sem_texto_nao_estoura_e_tipo_inteiro(self):
        self.assertEqual(alfred_fontes.tokens(""), 1)
        self.assertIsInstance(alfred_fontes.tokens("Olá, mundo!"), int)
