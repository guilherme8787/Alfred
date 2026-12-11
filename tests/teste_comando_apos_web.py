from unittest.mock import patch
from teste_conversas import BaseConversas
import alfred_projetos as ap


class ComandoAposWeb(BaseConversas):
    def test_web_bloqueia_execucao_host_e_sandbox_antes_de_iniciar(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        e, agente = self.ponte.estudio, self.ponte.executor.agente
        identidade = e.identidade_navegador(c['id'])
        e.marcar_taint_navegador(c['id'], 'web', identidade)
        with patch('alfred_agente.subprocess.run') as processo, patch.object(self.ponte, 'harness_http') as harness:
            for executar in (agente.rodar_host, agente.rodar_sandbox):
                with self.assertRaises(ap.Erro) as erro:
                    executar(c, ['echo', 'teste'])
                self.assertEqual(erro.exception.codigo, 403)
            processo.assert_not_called()
            harness.assert_not_called()

    def test_passo_bloqueia_antes_de_checkpoint_ou_preparacao(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        e, agente = self.ponte.estudio, self.ponte.executor.agente
        identidade = e.identidade_navegador(c['id'])
        e.marcar_taint_navegador(c['id'], 'web', identidade)
        with patch.object(agente, 'checkpoint_pasta') as ponto:
            with self.assertRaises(ap.Erro) as erro:
                agente._passo_comando(c, {}, {'args': {'comando': ['echo', 'teste']}})
            self.assertEqual(erro.exception.codigo, 403)
            ponto.assert_not_called()

    def test_web_bloqueia_passos_com_efeitos_antes_de_ferramentas(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        e, agente = self.ponte.estudio, self.ponte.executor.agente
        identidade = e.identidade_navegador(c['id'])
        e.marcar_taint_navegador(c['id'], 'web', identidade)
        with patch.object(agente, '_recuperar_passo', return_value=None), \
             patch.object(agente, '_interromper', return_value='interrompido'), \
             patch.object(agente, '_passo_escrever_direto') as escrever, \
             patch.object(agente, '_passo_esteira') as esteira, \
             patch.object(agente, '_passo_externo') as externo:
            for tipo in ('escrever', 'esteira', 'externo'):
                encerrou, resultado = agente._rodar_passo_com_teto(c, {}, {'tipo': tipo}, 'livre', 'dono', 'plano')
                self.assertTrue(encerrou)
                self.assertEqual(resultado, 'interrompido')
            escrever.assert_not_called()
            esteira.assert_not_called()
            externo.assert_not_called()
