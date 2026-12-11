import time
from unittest.mock import patch
from teste_conversas import BaseConversas
import alfred_projetos


class Julgamento(BaseConversas):
    def _esperar_filho(self, cid, pai):
        fim = time.time() + 10
        while time.time() < fim:
            conv = self.pedir('GET', '/v1/conversas/' + cid)[1]
            filhos = [t for t in conv['turnos'] if t.get('pai') == pai and t['tipo'] == 'julgamento']
            if filhos and filhos[0]['estado'] != 'executando':
                return filhos[0]
            time.sleep(.05)
        self.fail('julgamento não terminou')

    def test_rota_cria_filho_idempotente_e_preserva_original(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {'destino': 'claude'})
        self.claude.queue({'kind': 'ok', 'text': 'Resposta original.'})
        alvo = self.turno(c['id'], 'Pergunta original?', 'j-alvo')
        self.codex.queue({'kind': 'ok', 'text': 'Veredito: resposta adequada.'})
        rota = f"/v1/conversas/{c['id']}/turnos/{alvo['id']}/julgar"
        st, filho, _ = self.pedir('POST', rota, {'command_id': 'j-1', 'destino': 'codex', 'criterio': 'clareza'})
        self.assertEqual(st, 202)
        final = self._esperar_filho(c['id'], alvo['id'])
        self.assertEqual(final['id'], filho['id'])
        self.assertEqual(final['resposta'], 'Veredito: resposta adequada.')
        self.assertIn('Pergunta original?', self.codex.calls()[0]['stdin'])
        enviado = self.codex.calls()[0]['stdin']
        self.assertIn('Resposta original.', enviado)
        self.assertLess(enviado.index('<<<DADOS'), enviado.index('Resposta original.'))
        self.assertEqual(self.pedir('GET', f"/v1/conversas/{c['id']}/turnos/{alvo['id']}")[1]['resposta'], 'Resposta original.')
        st, repetido, _ = self.pedir('POST', rota, {'command_id': 'j-1', 'destino': 'codex', 'criterio': 'clareza'})
        self.assertEqual((st, repetido['id']), (200, filho['id']))
        self.assertEqual(len(self.codex.calls()), 1)

    def test_privacidade_e_autoavaliacao_local(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {'destino': 'local'})
        self.ollama.enqueue({'text': 'Resposta local.'})
        alvo = self.turno(c['id'], 'Pergunta?', 'j-local')
        rota = f"/v1/conversas/{c['id']}/turnos/{alvo['id']}/julgar"
        self.assertEqual(self.pedir('POST', rota, {'command_id': 'j-bloqueado', 'destino': 'claude'})[0], 403)
        self.assertEqual(self.claude.calls(), [])
        self.ollama.enqueue({'text': 'Veredito local.'})
        st, filho, _ = self.pedir('POST', rota, {'command_id': 'j-local-2', 'destino': 'local', 'modelo': 'qwen2.5:7b'})
        self.assertEqual(st, 202)
        final = self._esperar_filho(c['id'], alvo['id'])
        fim = time.time() + 2
        while not final['trabalho'].get('julgamento', {}).get('autoavaliacao') and time.time() < fim:
            time.sleep(.02)
            final = self.pedir('GET', f"/v1/conversas/{c['id']}/turnos/{filho['id']}")[1]
        self.assertTrue(final['trabalho']['julgamento']['autoavaliacao'])
        self.assertEqual(final['modelo'], 'qwen2.5:7b')
        self.assertEqual(self.claude.calls(), [])

    def test_confirmacao_em_equilibrado_e_privado(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {'destino': 'claude', 'regime': 'equilibrado'})
        self.claude.queue({'kind': 'ok', 'text': 'Resposta.'})
        alvo = self.turno(c['id'], 'Qual resposta?', 'j-equilibrado')
        rota = f"/v1/conversas/{c['id']}/turnos/{alvo['id']}/julgar"
        doc = {'command_id': 'j-confirma', 'destino': 'codex'}
        st, erro, _ = self.pedir('POST', rota, doc)
        self.assertEqual((st, erro['error']['type']), (403, 'confirmation_required'))
        self.assertEqual(self.codex.calls(), [])
        self.codex.queue({'kind': 'ok', 'text': 'Auditoria confirmada.'})
        st, _, _ = self.pedir('POST', rota, {**doc, 'confirmar_envio_externo': True})
        self.assertEqual(st, 202)
        self.assertEqual(self._esperar_filho(c['id'], alvo['id'])['resposta'], 'Auditoria confirmada.')
        self.ponte.harness_http().modo = 'privado'
        st, erro, _ = self.pedir('POST', rota, {'command_id': 'j-privado', 'destino': 'claude'})
        self.assertEqual((st, erro['error']['type']), (403, 'privacy_mode'))

    def test_privacidade_revalidada_antes_da_chamada(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {'destino': 'claude'})
        self.claude.queue({'kind': 'ok', 'text': 'Resposta.'})
        alvo = self.turno(c['id'], 'Pergunta?', 'j-race-origem')
        rota = f"/v1/conversas/{c['id']}/turnos/{alvo['id']}/julgar"
        with patch.object(self.ponte.executor, 'despachar'):
            st, filho, _ = self.pedir('POST', rota, {'command_id': 'j-race', 'destino': 'codex'})
        self.assertEqual(st, 202)
        self.pedir('PUT', f"/v1/conversas/{c['id']}", {'destino': 'local'})
        with self.assertRaises(alfred_projetos.Erro) as erro:
            self.ponte.executor._julgamento(self.ponte.estudio.turno(filho['id']))
        self.assertEqual((erro.exception.codigo, erro.exception.tipo), (403, 'privacy_mode'))
        self.assertEqual(self.codex.calls(), [])

    def test_automatico_local_prefere_outro_modelo(self):
        self.sobe()
        self.ollama.models = ['qwen2.5:7b', 'llama3.2:3b']
        _, c, _ = self.pedir('POST', '/v1/conversas', {'destino': 'local'})
        self.ollama.enqueue({'text': 'Resposta local.'})
        alvo = self.turno(c['id'], 'Pergunta?', 'j-dois-alvo')
        self.ollama.enqueue({'text': 'Análise de outro modelo.'})
        st, _, _ = self.pedir('POST', f"/v1/conversas/{c['id']}/turnos/{alvo['id']}/julgar", {'command_id': 'j-dois'})
        self.assertEqual(st, 202)
        final = self._esperar_filho(c['id'], alvo['id'])
        self.assertEqual(final['resposta'], 'Análise de outro modelo.')
        self.assertEqual([r['body']['model'] for r in self.ollama.chat_calls()], ['qwen2.5:7b', 'llama3.2:3b'])

    def test_tambem_julga_resposta_de_comando(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        alvo = self.turno(c['id'], '/fato O céu é azul', 'j-comando-alvo')
        self.codex.queue({'kind': 'ok', 'text': 'Auditoria do comando.'})
        cmd = self.turno(c['id'], '/julgar codex', 'j-comando-audita')
        self.assertEqual(cmd['estado'], 'concluido')
        self.assertEqual(self._esperar_filho(c['id'], alvo['id'])['resposta'], 'Auditoria do comando.')

    def test_comando_com_claude(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {'destino': 'codex'})
        self.codex.queue({'kind': 'ok', 'text': 'Resposta inicial.'})
        alvo = self.turno(c['id'], 'Qual resposta?', 'j-codex-origem')
        self.claude.queue({'kind': 'ok', 'text': 'Julgamento Claude.'})
        cmd = self.turno(c['id'], '/julgar claude', 'j-claude')
        self.assertEqual(cmd['estado'], 'concluido')
        self.assertEqual(self._esperar_filho(c['id'], alvo['id'])['resposta'], 'Julgamento Claude.')

    def test_comando_com_modelo_local(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {'destino': 'local'})
        self.ollama.enqueue({'text': 'Primeira resposta.'})
        alvo = self.turno(c['id'], 'Pergunta?', 'j-cmd-origem')
        self.ollama.enqueue({'text': 'Julgamento do modelo escolhido.'})
        cmd = self.turno(c['id'], '/julgar local qwen2.5:7b conferir doses', 'j-cmd')
        self.assertEqual(cmd['estado'], 'concluido')
        filho = self._esperar_filho(c['id'], alvo['id'])
        self.assertEqual(filho['resposta'], 'Julgamento do modelo escolhido.')
        self.assertEqual(filho['trabalho']['julgamento']['criterio'], 'conferir doses')
        self.assertEqual(filho['modelo'], 'qwen2.5:7b')

    def test_comando_e_linguagem_natural(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {'destino': 'claude'})
        self.claude.queue({'kind': 'ok', 'text': 'Primeira resposta.'})
        alvo = self.turno(c['id'], 'Por que?', 'j-pergunta')
        self.codex.queue({'kind': 'ok', 'text': 'Auditoria.'})
        cmd = self.turno(c['id'], 'julgue a última resposta com codex', 'j-natural')
        self.assertEqual(cmd['tipo'], 'comando')
        self.assertEqual(self._esperar_filho(c['id'], alvo['id'])['resposta'], 'Auditoria.')
