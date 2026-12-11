import sqlite3
from teste_conversas import BaseConversas
import alfred_projetos as ap


class DominiosNavegador(BaseConversas):
    def test_projeto_e_conversa_isolam_listas_e_normalizam(self):
        self.sobe()
        _, p1, _ = self.pedir('POST', '/v1/projetos', {'nome': 'Um'})
        _, p2, _ = self.pedir('POST', '/v1/projetos', {'nome': 'Dois'})
        _, a, _ = self.pedir('POST', '/v1/conversas', {'projeto_id': p1['id']})
        _, b, _ = self.pedir('POST', '/v1/conversas', {'projeto_id': p2['id']})
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        e = self.ponte.estudio
        self.assertEqual(e.definir_dominios_navegador_projeto(p1['id'], ['EXEMPLO.test.', 'exemplo.test']),
                         ['exemplo.test'])
        e.definir_dominios_navegador(a['id'], ['outro.test'])
        self.assertEqual(e.dominios_navegador_autorizados(a['id']), ['exemplo.test', 'outro.test'])
        self.assertEqual(e.dominios_navegador_autorizados(b['id']), [])
        self.assertEqual(e.dominios_navegador_autorizados(c['id']), [])
        self.assertTrue(e.apagar_conversa(a['id']))
        with sqlite3.connect(self.db) as db:
            self.assertIsNone(db.execute('SELECT valor FROM preferencias WHERE chave=?',
                                         ('dominios_navegador:' + a['id'],)).fetchone())
        self.assertEqual(e.projeto(p1['id'])['id'], p1['id'])

    def test_lista_invalida_nao_substitui_lista_ja_autorizada(self):
        self.sobe(); _, c, _ = self.pedir('POST', '/v1/conversas', {})
        e = self.ponte.estudio
        e.definir_dominios_navegador(c['id'], ['exemplo.test'])
        for invalido in (['*'], ['localhost'], ['127.0.0.1'], ['exemplo.test/caminho'], [True], 'exemplo.test'):
            with self.subTest(invalido=invalido):
                with self.assertRaises(ap.Erro):
                    e.definir_dominios_navegador(c['id'], invalido)
                self.assertEqual(e.dominios_navegador_autorizados(c['id']), ['exemplo.test'])

    def test_dados_corrompidos_fecham_lista(self):
        self.sobe(); _, c, _ = self.pedir('POST', '/v1/conversas', {})
        e = self.ponte.estudio
        e.definir_pref('dominios_navegador:' + c['id'], ['exemplo.test', '127.0.0.1'])
        with self.assertRaises(ap.Erro) as erro:
            e.dominios_navegador_autorizados(c['id'])
        self.assertEqual(erro.exception.codigo, 409)

    def test_politica_do_projeto_corrompida_nao_autoriza_web(self):
        self.sobe(); _, p, _ = self.pedir('POST', '/v1/projetos', {'nome': 'Projeto'})
        _, c, _ = self.pedir('POST', '/v1/conversas', {'projeto_id': p['id']})
        e = self.ponte.estudio
        with e.lock:
            e.db.execute('UPDATE projetos SET navegador_politica=? WHERE id=?', ('{quebrado', p['id']))
        with self.assertRaises(ap.Erro) as erro:
            e.dominios_navegador_autorizados(c['id'])
        self.assertEqual(erro.exception.codigo, 409)

    def test_rotas_de_dominios_validam_e_isolam_conversa_e_projeto(self):
        self.sobe()
        _, p, _ = self.pedir('POST', '/v1/projetos', {'nome': 'Um'})
        _, c, _ = self.pedir('POST', '/v1/conversas', {'projeto_id': p['id']})
        _, outra, _ = self.pedir('POST', '/v1/conversas', {})
        projeto = f"/v1/projetos/{p['id']}/navegador"
        conversa = f"/v1/conversas/{c['id']}/navegador/dominio"
        status, corpo, _ = self.pedir('PUT', projeto, {'dominios': ['EXEMPLO.test.']})
        self.assertEqual((status, corpo['dominios']), (200, ['exemplo.test']))
        status, corpo, _ = self.pedir('POST', conversa, {'dominios': ['outro.test']})
        self.assertEqual((status, corpo['dominios']), (200, ['outro.test']))
        self.assertEqual(self.ponte.estudio.dominios_navegador_autorizados(c['id']), ['exemplo.test', 'outro.test'])
        self.assertEqual(self.ponte.estudio.dominios_navegador_autorizados(outra['id']), [])
        for metodo, rota in [('PUT', projeto), ('POST', conversa)]:
            for invalido in ({}, {'dominios': ['127.0.0.1']}, {'dominios': [], 'outra': True}):
                status, _, _ = self.pedir(metodo, rota, invalido)
                self.assertEqual(status, 400)
        status, _, _ = self.pedir('POST', '/v1/conversas/inexistente/navegador/dominio', {'dominios': []})
        self.assertEqual(status, 404)
        self.assertEqual(self.ponte.estudio.dominios_navegador_autorizados(c['id']), ['exemplo.test', 'outro.test'])

    def test_estado_indisponivel_informa_dominios_sem_abrir_navegador(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        e = self.ponte.estudio
        e.definir_dominios_navegador(c['id'], ['exemplo.test'])
        status, corpo, _ = self.pedir('GET', f"/v1/conversas/{c['id']}/navegador")
        self.assertEqual(status, 200)
        self.assertEqual(corpo, {'conversa_id': c['id'], 'estado': 'indisponivel',
                                 'dominios': {'conversa': ['exemplo.test'], 'projeto': []},
                                 'dominios_autorizados': ['exemplo.test']})
        self.assertIsNone(e.ao_apagar_conversa)
        status, _, _ = self.pedir('GET', '/v1/conversas/inexistente/navegador')
        self.assertEqual(status, 404)

    def test_estado_separa_dominios_herdados_para_revogacao(self):
        self.sobe()
        _, p, _ = self.pedir('POST', '/v1/projetos', {'nome': 'Projeto'})
        _, c, _ = self.pedir('POST', '/v1/conversas', {'projeto_id': p['id']})
        e = self.ponte.estudio
        e.definir_dominios_navegador_projeto(p['id'], ['projeto.test'])
        e.definir_dominios_navegador(c['id'], ['conversa.test'])
        status, corpo, _ = self.pedir('GET', f"/v1/conversas/{c['id']}/navegador")
        self.assertEqual(status, 200)
        self.assertEqual(corpo['dominios'], {'conversa': ['conversa.test'], 'projeto': ['projeto.test']})
        self.assertEqual(corpo['dominios_autorizados'], ['conversa.test', 'projeto.test'])
        e.definir_dominios_navegador(c['id'], corpo['dominios']['conversa'])
        e.definir_dominios_navegador_projeto(p['id'], [])
        self.assertEqual(e.dominios_navegador_autorizados(c['id']), ['conversa.test'])

    def test_consulta_de_dominios_do_projeto_valida_estado(self):
        self.sobe()
        _, p, _ = self.pedir('POST', '/v1/projetos', {'nome': 'Projeto'})
        rota = f"/v1/projetos/{p['id']}/navegador"
        status, corpo, _ = self.pedir('GET', rota)
        self.assertEqual((status, corpo['dominios']), (200, []))
        self.pedir('PUT', rota, {'dominios': ['exemplo.test']})
        status, corpo, _ = self.pedir('GET', rota)
        self.assertEqual((status, corpo['dominios']), (200, ['exemplo.test']))
        with self.ponte.estudio.lock:
            self.ponte.estudio.db.execute('UPDATE projetos SET navegador_politica=? WHERE id=?', ('{quebrado', p['id']))
        status, _, _ = self.pedir('GET', rota)
        self.assertEqual(status, 409)
