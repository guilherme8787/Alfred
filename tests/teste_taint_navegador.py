import sqlite3
import threading
import unittest
from unittest.mock import patch

from teste_conversas import BaseConversas, repo_exemplo
import alfred
import alfred_projetos as ap
import alfred_navegador as nav
from teste_navegador_controlado import ProcessoFake


class TaintNavegador(BaseConversas):
    def test_marcas_persistem_sao_isoladas_e_removidas_com_conversa(self):
        self.sobe()
        _, c1, _ = self.pedir('POST', '/v1/conversas', {})
        _, c2, _ = self.pedir('POST', '/v1/conversas', {})
        e = self.ponte.estudio
        identidade = e.identidade_navegador(c1['id'])
        self.assertEqual(e.identidade_navegador(c1['id']), identidade)
        self.assertEqual(e.taint_navegador(c1['id'], identidade), {'local': False, 'web': False})
        with self.assertRaises(ap.Erro):
            e.marcar_taint_navegador(c1['id'], 'web')
        threads = [threading.Thread(target=e.marcar_taint_navegador, args=(c1['id'], tipo, identidade))
                   for tipo in ('local', 'web')]
        for t in threads: t.start()
        for t in threads: t.join(2)
        self.assertTrue(all(not t.is_alive() for t in threads))
        self.assertEqual(e.taint_navegador(c1['id']), {'local': True, 'web': True})
        self.assertEqual(e.taint_navegador(c2['id']), {'local': False, 'web': False})
        memoria = alfred.Memoria(self.db)
        try:
            reiniciado = ap.Estudio(memoria)
            self.assertEqual(reiniciado.identidade_navegador(c1['id']), identidade)
            self.assertEqual(reiniciado.taint_navegador(c1['id'], identidade), {'local': True, 'web': True})
        finally:
            memoria.db.close()
        self.assertEqual(self.pedir('DELETE', f"/v1/conversas/{c1['id']}")[0], 200)
        with sqlite3.connect(self.db) as db:
            self.assertIsNone(db.execute('SELECT valor FROM preferencias WHERE chave=?',
                                         ('taint_navegador:' + c1['id'],)).fetchone())
            self.assertIsNone(db.execute('SELECT valor FROM preferencias WHERE chave=?',
                                         ('identidade_navegador:' + c1['id'],)).fetchone())
        self.assertEqual(e.taint_navegador(c2['id']), {'local': False, 'web': False})

    def test_estado_corrompido_nao_relaxa_taint(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        e = self.ponte.estudio
        e.definir_pref('taint_navegador:' + c['id'], {'local': 'falso', 'web': False})
        self.assertEqual(e.taint_navegador(c['id']), {'local': True, 'web': True})
        self.assertTrue(e.marcar_taint_navegador(c['id'], 'local'))
        self.assertEqual(e.taint_navegador(c['id']), {'local': True, 'web': True})

    def test_contexto_so_marca_quando_contem_fonte_local(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        e = self.ponte.estudio
        e.marcar_taint_contexto(c['id'], {'itens': [{'tipo': 'memoria'}]})
        self.assertFalse(e.taint_navegador(c['id'])['local'])
        e.marcar_taint_contexto(c['id'], {'itens': [{'tipo': 'arquivo'}]})
        self.assertTrue(e.taint_navegador(c['id'])['local'])

    def test_contexto_enviado_com_anexo_real_marca_local(self):
        self.sobe()
        repo = repo_exemplo(self.dados)
        _, c, _ = self.pedir('POST', '/v1/conversas', {'pasta': str(repo)})
        self.claude.queue({'kind': 'ok', 'text': 'Resposta de teste.'})
        t = self.turno(c['id'], 'Explique a soma.', 'taint-contexto', anexos=[str(repo / 'src/util.py')])
        self.assertEqual(t['estado'], 'concluido')
        self.assertTrue(self.ponte.estudio.taint_navegador(c['id'])['local'])

    def test_controlador_persiste_web_antes_de_liberar_conteudo(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        e = self.ponte.estudio
        p = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        proc = ProcessoFake()
        identidade = e.identidade_navegador(c['id'])
        controle = nav.NavegadorLeituraExperimental(proc, p, lambda: e.marcar_taint_navegador(c['id'], 'web', identidade),
                                                        lambda: e.taint_navegador(c['id'], identidade), validar_estado=lambda: True, trava_taint=threading.RLock()).iniciar()
        self.addCleanup(controle.fechar)
        controle.navegar('https://exemplo.test/a')
        evento = {'method': 'Fetch.requestPaused', 'sessionId': 'sessao',
                  'params': {'requestId': 'r1', 'resourceType': 'Document',
                             'request': {'url': 'https://exemplo.test/a', 'method': 'GET'}}}
        with patch.object(p, 'obter_publico', return_value={'status': 200, 'cabecalhos': [], 'corpo': b'ok'}):
            proc.canal.eventos.put(evento)
            self.assertTrue(proc.canal.concluido.wait(2))
        self.assertTrue(e.taint_navegador(c['id'])['web'])
        self.assertTrue(any(x[0] == 'Fetch.fulfillRequest' for x in proc.canal.chamadas))

    def test_conversa_excluida_durante_busca_nao_libera_resposta(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        e = self.ponte.estudio
        p = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        proc = ProcessoFake()
        identidade = e.identidade_navegador(c['id'])
        controle = nav.NavegadorLeituraExperimental(proc, p, lambda: e.marcar_taint_navegador(c['id'], 'web', identidade),
                                                        lambda: e.taint_navegador(c['id'], identidade), validar_estado=lambda: True, trava_taint=threading.RLock()).iniciar()
        self.addCleanup(controle.fechar)
        controle.navegar('https://exemplo.test/a')
        evento = {'method': 'Fetch.requestPaused', 'sessionId': 'sessao',
                  'params': {'requestId': 'r1', 'resourceType': 'Document',
                             'request': {'url': 'https://exemplo.test/a', 'method': 'GET'}}}
        def buscar(url, timeout, cancelar):
            self.assertTrue(e.apagar_conversa(c['id']))
            nova = e.criar_conversa({'id': c['id']})
            self.assertNotEqual(e.identidade_navegador(nova['id']), identidade)
            return {'status': 200, 'cabecalhos': [], 'corpo': b'ok'}
        with patch.object(p, 'obter_publico', side_effect=buscar):
            proc.canal.eventos.put(evento)
            self.assertTrue(proc.fechado.wait(2))
        self.assertFalse(any(x[0] == 'Fetch.fulfillRequest' for x in proc.canal.chamadas))

    def test_falha_ao_marcar_snapshot_impede_envio_de_julgamento(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {'destino': 'claude'})
        self.claude.queue({'kind': 'ok', 'text': 'Resposta original.'})
        alvo = self.turno(c['id'], 'Pergunta?', 'taint-julgar-alvo')
        rota = f"/v1/conversas/{c['id']}/turnos/{alvo['id']}/julgar"
        with patch.object(self.ponte.executor, 'despachar'):
            st, filho, _ = self.pedir('POST', rota, {'command_id': 'taint-julgar', 'destino': 'codex'})
        self.assertEqual(st, 202)
        with patch.object(self.ponte.estudio, 'marcar_taint_contexto', side_effect=ap.Erro(409, 'taint indisponível')):
            with self.assertRaises(ap.Erro):
                self.ponte.executor._julgamento(self.ponte.estudio.turno(filho['id']))
        self.assertEqual(self.codex.calls(), [])

    def test_leitura_real_do_agente_marca_conversa(self):
        self.sobe()
        repo = repo_exemplo(self.dados)
        _, c, _ = self.pedir('POST', '/v1/conversas', {'pasta': str(repo)})
        e = self.ponte.estudio
        t, _ = e.criar_turno(c['id'], {'command_id': 'taint-ler', 'texto': 'teste'})
        agente = self.ponte.executor.agente
        resultado = agente._passo_ler(e.conversa(c['id']), t, {'args': {'arquivos': ['src/util.py']}})
        self.assertIn('src/util.py', resultado['lidos'])
        self.assertTrue(e.taint_navegador(c['id'])['local'])

if __name__ == '__main__':
    unittest.main()
