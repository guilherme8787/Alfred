import json
from unittest.mock import patch
from teste_conversas import BaseConversas, repo_exemplo
import alfred_agente


class RecuperacaoLimitada(BaseConversas):
    def test_falha_transitoria_replaneja_sem_repetir_passo_concluido(self):
        self.sobe()
        repo = repo_exemplo(self.dados)
        _, c, _ = self.pedir('POST', '/v1/conversas', {'pasta': str(repo), 'permissao': 'agente'})
        agente = self.ponte.executor.agente
        self.claude.queue({'kind': 'ok', 'text': json.dumps({'objetivo': 'verificar', 'passos': [
            {'tipo': 'ler', 'descricao': 'ler util', 'args': {'arquivos': ['src/util.py']}},
            {'tipo': 'analisar', 'descricao': 'analisar util', 'args': {'pergunta': 'explique'}}]})})
        chamada = agente.chamar_modelo
        def modelo(t, sufixo, *args, **kwargs):
            if sufixo.startswith('recuperacao-'):
                return json.dumps({'instrucao': 'Considere a evidência lida e responda objetivamente.'})
            return chamada(t, sufixo, *args, **kwargs)
        falha = alfred_agente._erro(502, 'runtime indisponível', codigos=['unavailable'], status='failed')
        with patch.object(agente, 'chamar_modelo', side_effect=modelo), \
             patch.object(agente, '_passo_analisar', side_effect=[falha, {'resposta': 'resolvido'}]) as analisar, \
             patch.object(agente, '_passo_ler', wraps=agente._passo_ler) as ler:
            t = self.turno(c['id'], 'Analise o arquivo e implemente uma verificação', 'recup-1')
        self.assertEqual(t['estado'], 'concluido', t)
        self.assertEqual(ler.call_count, 1)
        self.assertEqual(analisar.call_count, 2)
        self.assertEqual(t['trabalho']['recuperacoes']['total'], 1)
        self.assertIn('Ajuste para esta tentativa', analisar.call_args.args[2]['args']['pergunta'])

    def test_recusa_textual_nao_vira_tentativa_de_formato(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        t, _ = self.ponte.estudio.criar_turno(c['id'], {'command_id': 'recup-recusa', 'texto': 'teste'})
        agente = self.ponte.executor.agente
        p = {'id': 'nao-usado', 'n': 1, 'tipo': 'escrever', 'papel': 'executor', 'estado': 'pendente',
             'args': {'arquivos': ['a.txt'], 'instrucao': 'crie'}, 'descricao': 'crie'}
        with patch.object(agente, '_margem_encerramento', return_value=False),              patch.object(agente, '_pacote_compacto', return_value='contexto'),              patch.object(agente, 'chamar_modelo', return_value='Não posso ajudar com esse pedido.') as modelo:
            with self.assertRaises(alfred_agente.Erro) as erro:
                agente._gerar_arquivos(c, t, p, 'pasta')
            self.assertEqual(erro.exception.extra['falha'], 'recusa')
            self.assertEqual(modelo.call_count, 1)

    def test_replanejamento_preserva_destino_local(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {'destino': 'local'})
        t, _ = self.ponte.estudio.criar_turno(c['id'], {'command_id': 'recup-local', 'texto': 'teste'})
        agente = self.ponte.executor.agente
        p = {'id': 'nao-usado', 'n': 1, 'tipo': 'analisar', 'papel': 'executor', 'estado': 'pendente', 'args': {}, 'descricao': 'teste'}
        with patch.object(agente, '_margem_encerramento', return_value=False),              patch.object(agente, '_pacote_compacto', return_value='contexto'),              patch.object(agente, 'chamar_modelo', return_value='{"instrucao":"ajuste"}') as modelo:
            self.assertIsNotNone(agente._recuperar_passo(c, t, p, 'modelo', {'codigos': ['timeout']}))
            self.assertEqual(modelo.call_args.kwargs['destino'], 'local')

    def test_limites_por_passo_e_turno(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        t, _ = self.ponte.estudio.criar_turno(c['id'], {'command_id': 'recup-limites', 'texto': 'teste'})
        agente = self.ponte.executor.agente
        p = {'id': 'nao-usado', 'n': 1, 'tipo': 'analisar', 'papel': 'executor', 'estado': 'pendente', 'args': {}, 'descricao': 'teste'}
        extra = {'codigos': ['timeout'], 'status': 'failed'}
        with patch.object(agente, '_margem_encerramento', return_value=False),              patch.object(agente, '_pacote_compacto', return_value='contexto'),              patch.object(agente, 'chamar_modelo', return_value='{"instrucao":"ajuste"}') as modelo:
            self.assertIsNotNone(agente._recuperar_passo(c, t, p, 'modelo', extra))
            self.assertIsNotNone(agente._recuperar_passo(c, t, p, 'modelo', extra))
            self.assertIsNone(agente._recuperar_passo(c, t, p, 'modelo', extra))
            p2 = {**p, 'n': 2}
            self.assertIsNotNone(agente._recuperar_passo(c, t, p2, 'modelo', extra))
            self.assertIsNone(agente._recuperar_passo(c, t, p2, 'modelo', extra))
            self.assertEqual(modelo.call_count, 3)

    def test_categorias_proibidas_nao_acionam_modelo(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        t, _ = self.ponte.estudio.criar_turno(c['id'], {'command_id': 'recup-proibido', 'texto': 'teste'})
        agente = self.ponte.executor.agente
        p = {'id': 'nao-usado', 'n': 1, 'tipo': 'analisar', 'papel': 'executor', 'estado': 'pendente', 'args': {}, 'descricao': 'teste'}
        with patch.object(agente, 'chamar_modelo') as modelo:
            for codigo in ('policy_blocked', 'provider_refusal', 'budget_exhausted', 'ia_externa',
                           'fora_da_pasta', 'login_necessario', 'captcha_detectado'):
                self.assertIsNone(agente._recuperar_passo(c, t, p, 'modelo', {'codigos': [codigo]}))
            self.assertIsNone(agente._recuperar_passo(c, t, p, "modelo", {"codigos": ["timeout"], "status": "policy_blocked"}))
            escrita_aprovada = {**p, "tipo": "escrever", "estado": "aprovado"}
            self.assertIsNone(agente._recuperar_passo(c, t, escrita_aprovada, "formato", {}))
            modelo.assert_not_called()

    def test_recusa_e_passos_resolvidos_nunca_sao_replanejados(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        t, _ = self.ponte.estudio.criar_turno(c['id'], {'command_id': 'recup-estados', 'texto': 'teste'})
        agente = self.ponte.executor.agente
        p = {'id': 'nao-usado', 'n': 1, 'tipo': 'escrever', 'papel': 'executor', 'estado': 'pendente',
             'args': {}, 'descricao': 'teste'}
        with patch.object(agente, 'chamar_modelo') as modelo:
            for codigo in ('recusa', 'policy_blocked', 'budget_exhausted', 'login_necessario', 'captcha_detectado'):
                for codigos in ([codigo], codigo):
                    self.assertIsNone(agente._recuperar_passo(c, t, p, 'formato', {'codigos': codigos}))
                self.assertIsNone(agente._recuperar_passo(c, t, p, 'formato', {'status': codigo}))
            self.assertIsNone(agente._recuperar_passo(c, t, p, 'formato', {'codigos': [42]}))
            self.assertIsNone(agente._recuperar_passo(c, t, p, 'formato', {'status': ['policy_blocked']}))
            for estado in alfred_agente.RESOLVIDOS:
                self.assertIsNone(agente._recuperar_passo(c, t, {**p, 'estado': estado}, 'formato', {}))
            modelo.assert_not_called()
