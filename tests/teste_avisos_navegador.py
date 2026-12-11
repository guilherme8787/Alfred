import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from alfred_avisos import aviso


class AvisosNavegador(unittest.TestCase):
    def test_causas_estruturadas_tem_texto_e_tipo_em_portugues(self):
        for causa in ("sem_navegador", "navegador_bloqueado_modo", "dominio_bloqueado",
                      "login_necessario", "captcha_detectado", "navegador_ocupado"):
            with self.subTest(causa=causa):
                a = aviso("detalhe sem relação", {"trabalho": {"causa_erro": causa}})
                self.assertEqual(a["tipo"], causa)
                self.assertNotIn(causa, a["texto"])
                self.assertTrue(a["texto"])

    def test_handoff_nao_oferece_reenviar_credenciais(self):
        for causa in ("login_necessario", "captcha_detectado"):
            a = aviso("", {"trabalho": {"causa_erro": causa}})
            self.assertEqual(a["saidas"], [])
            self.assertIn("pessoalmente", a["texto"])

if __name__ == "__main__":
    unittest.main()
