from teste_conversas import BaseConversas


class ExclusaoAjustes(BaseConversas):
    def test_apaga_somente_ajustes_da_conversa_excluida(self):
        self.sobe()
        _, a, _ = self.pedir('POST', '/v1/conversas', {})
        _, b, _ = self.pedir('POST', '/v1/conversas', {})
        e = self.ponte.estudio
        e.atualizar_conversa(a['id'], {'destino': 'local'})
        e.atualizar_conversa(b['id'], {'destino': 'local'})
        self.assertTrue(e.ajustes(a['id']))
        self.assertTrue(e.ajustes(b['id']))
        self.assertTrue(e.apagar_conversa(a['id']))
        self.assertEqual(e.ajustes(a['id']), [])
        self.assertTrue(e.ajustes(b['id']))
