import os
import stat
import tempfile
import unittest
from pathlib import Path

from teste_conversas import BaseConversas  # prepara imports do backend
import alfred_navegador as nav


class PerfisNavegador(unittest.TestCase):
    def test_perfis_sao_privados_e_separados_por_existencia(self):
        with tempfile.TemporaryDirectory() as tmp:
            perfis = nav.PerfisNavegador(tmp)
            a, b = 'a' * 32, 'b' * 32
            p1 = Path(perfis.criar('mesmo-id', a))
            p2 = Path(perfis.criar('mesmo-id', b))
            self.assertNotEqual(p1, p2)
            self.assertEqual(stat.S_IMODE(p1.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(p1.parent.stat().st_mode), 0o700)
            (p1 / 'cookie-falso').write_text('teste')
            (p2 / 'preservar').write_text('teste')
            self.assertTrue(perfis.excluir('mesmo-id', a))
            self.assertFalse(p1.exists())
            self.assertTrue((p2 / 'preservar').exists())
            self.assertFalse(perfis.excluir('mesmo-id', a))

    def test_exclusao_de_link_nao_segue_alvo_externo(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as fora:
            perfis = nav.PerfisNavegador(tmp)
            identidade = 'c' * 32
            p = Path(perfis.criar('c1', identidade))
            p.rmdir()
            alvo = Path(fora) / 'preservar'; alvo.write_text('teste')
            p.symlink_to(fora, target_is_directory=True)
            self.assertTrue(perfis.excluir('c1', identidade))
            self.assertFalse(p.is_symlink())
            self.assertEqual(alvo.read_text(), 'teste')

    def test_link_dentro_do_perfil_nao_apaga_alvo(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as fora:
            perfis = nav.PerfisNavegador(tmp)
            identidade = 'c' * 32
            p = Path(perfis.criar('c2', identidade))
            alvo = Path(fora) / 'preservar'; alvo.write_text('teste')
            (p / 'link').symlink_to(fora, target_is_directory=True)
            self.assertTrue(perfis.excluir('c2', identidade))
            self.assertEqual(alvo.read_text(), 'teste')

    def test_perfil_linkado_nao_e_aberto_para_criacao(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as fora:
            perfis = nav.PerfisNavegador(tmp)
            identidade = 'c' * 32
            p = Path(perfis.criar('c3', identidade)); p.rmdir()
            alvo = Path(fora) / 'preservar'; alvo.write_text('teste')
            p.symlink_to(fora, target_is_directory=True)
            with self.assertRaises(nav.ErroNavegador):
                perfis.criar('c3', identidade)
            self.assertEqual(alvo.read_text(), 'teste')

    def test_base_que_desaparece_nao_cria_perfil_no_diretorio_atual(self):
        perfis = nav.PerfisNavegador('/tmp')
        from unittest.mock import patch
        with patch.object(perfis, '_abrir_base', return_value=None), \
             patch('alfred_navegador.os.mkdir') as mkdir, self.assertRaises(nav.ErroNavegador):
            perfis.criar('c1', 'a' * 32)
        mkdir.assert_not_called()

    def test_raiz_de_perfis_linkada_e_recusada(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as fora:
            alvo = Path(fora) / 'preservar'; alvo.write_text('teste')
            (Path(tmp) / 'navegador').symlink_to(fora, target_is_directory=True)
            perfis = nav.PerfisNavegador(tmp)
            with self.assertRaises(nav.ErroNavegador):
                perfis.criar('c1', 'd' * 32)
            with self.assertRaises(nav.ErroNavegador):
                perfis.excluir('c1', 'd' * 32)
            self.assertEqual(alvo.read_text(), 'teste')

    def test_configuracao_insegura_ou_escopo_invalido_e_recusado(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.chmod(tmp, 0o777)
            perfis = nav.PerfisNavegador(tmp)
            with self.assertRaises(nav.ErroNavegador):
                perfis.criar('c1', 'e' * 32)
            os.chmod(tmp, 0o700)
            for cid, identidade in (('../fora', 'e' * 32), ('c1', 'e' * 31), ('c1', 'x' * 32)):
                with self.subTest(cid=cid, identidade=identidade), self.assertRaises(nav.ErroNavegador):
                    perfis.criar(cid, identidade)
            self.assertFalse((Path(tmp) / 'navegador').exists())

    def test_navegador_ausente_nao_cria_pasta_ao_excluir(self):
        with tempfile.TemporaryDirectory() as tmp:
            perfis = nav.PerfisNavegador(tmp)
            self.assertFalse(perfis.excluir('c1', 'f' * 32))
            self.assertFalse((Path(tmp) / 'navegador').exists())

if __name__ == '__main__':
    unittest.main()
