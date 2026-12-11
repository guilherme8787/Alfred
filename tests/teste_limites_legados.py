import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from teste_conversas import BaseConversas
import alfred_config
import alfred_harness


class LimitesLegados(BaseConversas):
    def iniciar_harness_local(self):
        self.ponte.cfg.harness_config = ''
        return alfred_harness.HarnessHTTP(self.ponte.cfg, self.ponte, lambda _: None)

    def test_origem_ambigua_e_liberada_com_aviso_unico(self):
        self.sobe()
        pasta = Path(self.tmp.name) / 'config'
        pasta.mkdir(exist_ok=True)
        config = {'schema_version': 2, 'validator_mode': 'none', 'max_calls': 5,
                  'total_budget_s': 300, 'max_cost_usd': None}
        (pasta / 'harness.json').write_text(json.dumps(config))
        h = self.iniciar_harness_local()
        self.assertIsNone(h.config.max_calls)
        self.assertIsNone(h.config.total_budget_s)
        salvo = json.loads((pasta / 'harness.json').read_text())
        self.assertIsNone(salvo['max_calls'])
        self.assertIsNone(salvo['total_budget_s'])
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        rota = f"/v1/conversas/{c['id']}/dicas"
        dicas = self.pedir('GET', rota)[1]['data']
        self.assertIn('orcamento_liberado', [d['id'] for d in dicas])
        self.assertNotIn('orcamento_origem_desconhecida', [d['id'] for d in dicas])
        self.assertEqual(self.pedir('POST', '/v1/dicas/orcamento_liberado', {'acao': 'dispensar'})[0], 200)
        self.assertNotIn('orcamento_liberado', [d['id'] for d in self.pedir('GET', rota)[1]['data']])

    def test_limites_com_origem_explicita_sao_preservados(self):
        self.sobe()
        pasta = Path(self.tmp.name) / 'config'
        pasta.mkdir(exist_ok=True)
        (pasta / 'harness.json').write_text(json.dumps({'schema_version': 2, 'validator_mode': 'none',
                                                        'max_calls': 5, 'total_budget_s': None, 'max_cost_usd': None}))
        (pasta / 'origem-limites-harness.json').write_text(json.dumps({'max_calls': {'origem': 'explicito', 'valor': 5}}))
        h = self.iniciar_harness_local()
        self.assertEqual(h.config.max_calls, 5)
        self.assertEqual(json.loads((pasta / 'harness.json').read_text())['max_calls'], 5)
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        dicas = self.pedir('GET', f"/v1/conversas/{c['id']}/dicas")[1]['data']
        self.assertNotIn('orcamento_origem_desconhecida', [d['id'] for d in dicas])

    def test_dica_unica_nao_reaparece_com_consultas_concorrentes(self):
        self.sobe()
        pasta = Path(self.tmp.name) / 'config'
        (pasta / 'harness.json').write_text(json.dumps({'schema_version': 2, 'validator_mode': 'none',
                                                        'max_calls': 5, 'total_budget_s': None, 'max_cost_usd': None}))
        self.iniciar_harness_local()
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        rota = f"/v1/conversas/{c['id']}/dicas"
        def obter(_):
            return [d['id'] for d in self.pedir('GET', rota)[1]['data']]
        with ThreadPoolExecutor(max_workers=6) as pool:
            respostas = list(pool.map(obter, range(6)))
        self.assertTrue(all('orcamento_liberado' in ids for ids in respostas))
        self.assertEqual(self.pedir('POST', '/v1/dicas/orcamento_liberado', {'acao': 'dispensar'})[0], 200)
        with ThreadPoolExecutor(max_workers=6) as pool:
            respostas = list(pool.map(obter, range(6)))
        self.assertTrue(all('orcamento_liberado' not in ids for ids in respostas))

    def test_configuracao_externa_explicita_nao_e_migrada(self):
        self.sobe()
        caminho = Path(self.ponte.cfg.harness_config)
        antes = caminho.read_bytes()
        self.assertFalse((Path(self.tmp.name) / 'config' / 'migracao-limites-legados.json').exists())
        self.ponte.harness_http()
        self.assertEqual(caminho.read_bytes(), antes)
        self.assertFalse((Path(self.tmp.name) / 'config' / 'migracao-limites-legados.json').exists())

    def test_falha_na_migracao_avisa_sem_alterar_limites(self):
        self.sobe()
        pasta = Path(self.tmp.name) / 'config'
        pasta.mkdir(exist_ok=True)
        config = {'schema_version': 2, 'validator_mode': 'none', 'max_calls': 5,
                  'total_budget_s': 300, 'max_cost_usd': None}
        (pasta / 'harness.json').write_text(json.dumps(config))
        original = alfred_config.gravar_atomico
        def falhar(caminho, doc):
            if caminho.endswith('migracao-limites-legados.json'):
                raise OSError('falha simulada')
            original(caminho, doc)
        with patch.object(alfred_config, 'gravar_atomico', side_effect=falhar):
            h = self.iniciar_harness_local()
        self.assertTrue(h.migracao_limites_erro)
        self.assertEqual(h.config.max_calls, 5)
        self.assertEqual(json.loads((pasta / 'harness.json').read_text()), config)
        self.ponte._harness = h
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        rota = f"/v1/conversas/{c['id']}/dicas"
        self.assertIn('orcamento_migracao_falhou', [d['id'] for d in self.pedir('GET', rota)[1]['data']])
        self.assertEqual(self.pedir('POST', '/v1/dicas/orcamento_migracao_falhou', {'acao': 'dispensar'})[0], 200)
        self.assertNotIn('orcamento_migracao_falhou', [d['id'] for d in self.pedir('GET', rota)[1]['data']])
