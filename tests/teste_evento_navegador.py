import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from alfred_eventos import Barramento


class EventoNavegador(unittest.TestCase):
    def test_evento_so_tem_ids_e_estado_e_copia_os_dados(self):
        barramento = Barramento()
        fila = barramento.assinar()
        dados = {'conversa_id': 'c123', 'projeto_id': 'p-123456789abc', 'estado': 'aguardando_handoff'}
        barramento.publicar('navegador', dados)
        dados['url'] = 'https://privado.test/segredo'
        evento = fila.get_nowait()
        self.assertEqual(evento['dados'], {'conversa_id': 'c123', 'projeto_id': 'p-123456789abc',
                                           'estado': 'aguardando_handoff'})
        self.assertNotIn(b'https://', barramento.sse(evento))

    def test_campos_extras_urls_estados_e_ids_invalidos_sao_recusados(self):
        barramento = Barramento()
        fila = barramento.assinar()
        for dados in (
            {'conversa_id': 'c123', 'estado': 'oculto', 'url': 'https://exemplo.test/'},
            {'conversa_id': 'c123', 'estado': 'oculto', 'conteudo': 'segredo'},
            {'conversa_id': 'https://exemplo.test/', 'estado': 'oculto'},
            {'conversa_id': 'c123', 'estado': 'https://exemplo.test/'},
            {'conversa_id': 'c123', 'estado': 'oculto', 'projeto_id': '../segredo'},
            {'conversa_id': 'c123'}, {'estado': 'oculto'}, [],
        ):
            with self.subTest(dados=dados), self.assertRaises(ValueError):
                barramento.publicar('navegador', dados)
        self.assertEqual(barramento.seq, 0)
        self.assertTrue(fila.empty())
