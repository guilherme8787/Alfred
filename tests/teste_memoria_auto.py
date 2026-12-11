import time
from teste_conversas import BaseConversas


class MemoriaAutomatica(BaseConversas):
    def test_sem_modelo_local_degrada_sem_envio_extra(self):
        self.sobe()
        self.ollama.models = ['remoto:cloud']
        _, conv, _ = self.pedir('POST', '/v1/conversas', {})
        self.claude.queue({'kind': 'ok', 'text': 'Resposta normal'})
        turno = self.turno(conv['id'], 'Qual é a resposta?', 'auto-sem-local')
        self.assertEqual(turno['estado'], 'concluido')
        self.ponte.fundo.aguardar(5)
        self.assertEqual(len(self.claude.calls()), 1)
        self.assertEqual(self.ollama.memory_requests, [])
        self.assertEqual(self.pedir('GET', '/v1/memoria?conversa=' + conv['id'])[1]['data'], [])

    def test_extracao_local_conflito_e_resolucao_sem_alterar_manual(self):
        self.sobe()
        _, projeto, _ = self.pedir('POST', '/v1/projetos', {'nome': 'P'})
        _, conv, _ = self.pedir('POST', '/v1/conversas', {'projeto_id': projeto['id']})
        _, antigo, _ = self.pedir('POST', '/v1/memoria', {'projeto_id': projeto['id'], 'tipo': 'decisao', 'texto': 'Usar banco A'})
        self.ollama.memory_queue.append({'itens': [{'tipo': 'decisao', 'texto': 'Usar banco B', 'conflito_com': antigo['id']}]})
        self.claude.queue({'kind': 'ok', 'text': 'A decisão agora é usar banco B.'})
        turno = self.turno(conv['id'], 'Vamos mudar a decisão para o banco B.', 'auto-1')
        self.assertEqual(turno['estado'], 'concluido')
        limite = time.time() + 5
        while time.time() < limite:
            itens = self.pedir('GET', '/v1/memoria?projeto=' + projeto['id'])[1]['data']
            novo = next((m for m in itens if m['texto'] == 'Usar banco B'), None)
            if novo:
                break
            time.sleep(.05)
        self.assertIsNotNone(novo)
        self.assertEqual((novo['estado'], novo['confianca'], novo['conflito_com']), ('conflito', 'inferido', antigo['id']))
        self.assertEqual(next(m for m in itens if m['id'] == antigo['id'])['estado'], 'ativo')
        self.assertEqual(len(self.claude.calls()), 1)
        self.assertEqual(len(self.ollama.memory_requests), 1)
        corpo = self.pedir('POST', f"/v1/conversas/{conv['id']}/contexto", {'texto': 'oi'})[1]['texto']
        self.assertIn('Usar banco A', corpo)
        self.assertNotIn('Usar banco B', corpo)
        self.assertEqual(self.pedir('POST', f"/v1/memoria/{novo['id']}/resolver", {'acao': 'aceitar_novo'})[0], 200)
        corpo = self.pedir('POST', f"/v1/conversas/{conv['id']}/contexto", {'texto': 'oi'})[1]['texto']
        self.assertNotIn('Usar banco A', corpo)
        self.assertIn('Usar banco B', corpo)
