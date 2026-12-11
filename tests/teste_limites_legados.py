import json
from pathlib import Path
from teste_conversas import BaseConversas


class LimitesLegados(BaseConversas):
    def test_origem_ambigua_e_avisada_sem_alterar_valores(self):
        self.sobe()
        pasta = Path(self.tmp.name) / 'config'
        pasta.mkdir(exist_ok=True)
        config = {'schema_version': 2, 'validator_mode': 'none', 'max_calls': 5,
                  'total_budget_s': 300, 'max_cost_usd': None}
        (pasta / 'harness.json').write_text(json.dumps(config))
        self.ponte.cfg.harness_config = ''
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        rota = f"/v1/conversas/{c['id']}/dicas"
        dicas = self.pedir('GET', rota)[1]['data']
        self.assertIn('orcamento_origem_desconhecida', [d['id'] for d in dicas])
        self.assertEqual(json.loads((pasta / 'harness.json').read_text()), config)
        self.assertEqual(self.pedir('POST', '/v1/dicas/orcamento_origem_desconhecida',
                                    {'acao': 'dispensar'})[0], 200)
        self.assertNotIn('orcamento_origem_desconhecida',
                         [d['id'] for d in self.pedir('GET', rota)[1]['data']])

    def test_limites_com_origem_explicita_nao_geram_aviso(self):
        self.sobe()
        pasta = Path(self.tmp.name) / 'config'
        pasta.mkdir(exist_ok=True)
        (pasta / 'harness.json').write_text(json.dumps({'schema_version': 2, 'validator_mode': 'none',
                                                        'max_calls': 5, 'total_budget_s': None, 'max_cost_usd': None}))
        (pasta / 'origem-limites-harness.json').write_text(json.dumps({'max_calls': {'origem': 'explicito', 'valor': 5}}))
        self.ponte.cfg.harness_config = ''
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        dicas = self.pedir('GET', f"/v1/conversas/{c['id']}/dicas")[1]['data']
        self.assertNotIn('orcamento_origem_desconhecida', [d['id'] for d in dicas])
