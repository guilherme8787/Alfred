import json
import os
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'harness' / 'src'))
import alfred_config as ac
from harness.contracts.config import HarnessConfig
from harness.contracts.errors import HarnessError


class MigracaoLimitesAmbiguos(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.pasta = Path(self.tmp.name) / 'config'
        self.local = ac.ConfigLocal(str(self.pasta), str(Path(self.tmp.name) / 'estado'))
        self.config = {'schema_version': 2, 'validator_mode': 'none', 'max_calls': 5,
                       'total_budget_s': 300, 'max_cost_usd': 1.5}
        ac.gravar_atomico(self.local.arq_harness, self.config)

    def ler(self):
        return json.loads(Path(self.local.arq_harness).read_text())

    def migrar(self):
        return self.local.migrar_limites_legados(HarnessConfig.from_dict)

    def test_libera_ambiguos_uma_vez_e_preserva_configuracoes_posteriores(self):
        marcador = self.migrar()
        self.assertEqual(marcador['alterados'], ['max_calls', 'max_cost_usd', 'total_budget_s'])
        self.assertTrue(all(self.ler()[k] is None for k in marcador['alterados']))
        self.assertEqual(self.ler()['validator_mode'], 'none')
        self.assertEqual(os.stat(self.pasta / 'migracao-limites-legados.json').st_mode & 0o777, 0o600)
        ac.gravar_atomico(self.local.arq_harness, {**self.ler(), 'max_calls': 7})
        self.migrar()
        self.assertEqual(self.ler()['max_calls'], 7)

    def test_preserva_origem_explicita_e_libera_origem_divergente(self):
        ac.gravar_atomico(str(self.pasta / 'origem-limites-harness.json'), {
            'max_calls': {'origem': 'explicito', 'valor': 5},
            'total_budget_s': {'origem': 'explicito', 'valor': 99}})
        self.assertEqual(self.migrar()['alterados'], ['max_cost_usd', 'total_budget_s'])
        self.assertEqual(self.ler()['max_calls'], 5)
        self.assertIsNone(self.ler()['total_budget_s'])
        self.assertIsNone(self.ler()['max_cost_usd'])

    def test_instalacao_nova_nao_cria_limite_nem_remigra_escolha_posterior(self):
        Path(self.local.arq_harness).unlink()
        self.assertEqual(self.migrar()['alterados'], [])
        self.assertFalse(Path(self.local.arq_harness).exists())
        ac.gravar_atomico(self.local.arq_harness, self.config)
        self.migrar()
        self.assertEqual(self.ler(), self.config)

    def test_todos_os_limites_explicitos_sao_preservados(self):
        ac.gravar_atomico(str(self.pasta / 'origem-limites-harness.json'), {
            k: {'origem': 'explicito', 'valor': self.config[k]}
            for k in ('max_calls', 'total_budget_s', 'max_cost_usd')})
        self.assertEqual(self.migrar()['alterados'], [])
        self.assertEqual(self.ler(), self.config)

    def test_instancias_concorrentes_concluem_uma_migracao(self):
        raiz = Path(__file__).resolve().parents[1]
        codigo = ('import sys; from alfred_config import ConfigLocal; '
                  'from harness.contracts.config import HarnessConfig; '
                  'ConfigLocal(sys.argv[1],sys.argv[2]).migrar_limites_legados(HarnessConfig.from_dict)')
        ambiente = {**os.environ, 'PYTHONPATH': os.pathsep.join((str(raiz / 'backend'), str(raiz / 'harness' / 'src')))}
        processos = [subprocess.Popen([sys.executable, '-c', codigo, str(self.pasta), self.local.estado],
                                      env=ambiente, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
        for processo in processos:
            _, erro = processo.communicate(timeout=15)
            self.assertEqual(processo.returncode, 0, erro.decode(errors='replace'))
        self.assertTrue(all(self.ler()[k] is None for k in ('max_calls', 'total_budget_s', 'max_cost_usd')))
        self.assertEqual(self.migrar()['estado'], 'concluida')

    def test_retomada_de_intencao_preserva_escolha_explicita_posterior(self):
        original = ac.gravar_atomico
        def falhar(caminho, doc):
            if caminho == self.local.arq_harness:
                raise OSError('falha simulada')
            original(caminho, doc)
        with patch.object(ac, 'gravar_atomico', side_effect=falhar):
            with self.assertRaises(OSError):
                self.migrar()
        self.assertEqual(self.ler(), self.config)
        ac.gravar_atomico(str(self.pasta / 'origem-limites-harness.json'), {
            'max_calls': {'origem': 'explicito', 'valor': 5}})
        self.assertEqual(self.migrar()['alterados'], ['max_cost_usd', 'total_budget_s'])
        self.assertEqual(self.ler()['max_calls'], 5)

    def test_retomada_apos_gravar_configuracao_conclui_marcador(self):
        original = ac.gravar_atomico
        def falhar(caminho, doc):
            if caminho.endswith('migracao-limites-legados.json') and doc.get('estado') == 'concluida':
                raise OSError('falha simulada')
            original(caminho, doc)
        with patch.object(ac, 'gravar_atomico', side_effect=falhar):
            with self.assertRaises(OSError):
                self.migrar()
        self.assertIsNone(self.ler()['max_calls'])
        marcador = self.migrar()
        self.assertEqual(marcador['estado'], 'concluida')
        self.assertEqual(marcador['alterados'], ['max_calls', 'max_cost_usd', 'total_budget_s'])

    def test_marcador_concluido_incompleto_nao_e_aceito(self):
        marcador = self.pasta / 'migracao-limites-legados.json'
        ac.gravar_atomico(str(marcador), {'versao': 1, 'estado': 'concluida', 'valores': {'max_calls': 5}})
        with self.assertRaises(ac.ErroConfig):
            self.migrar()
        self.assertEqual(self.ler(), self.config)

    def test_link_simbolico_na_configuracao_nao_e_substituido(self):
        alvo = Path(self.tmp.name) / 'externo.json'
        alvo.write_text(json.dumps(self.config))
        Path(self.local.arq_harness).unlink()
        Path(self.local.arq_harness).symlink_to(alvo)
        with self.assertRaises(ac.ErroConfig):
            self.migrar()
        self.assertTrue(Path(self.local.arq_harness).is_symlink())
        self.assertEqual(json.loads(alvo.read_text()), self.config)
        self.assertFalse((self.pasta / 'migracao-limites-legados.json').exists())

    def test_json_nulo_nao_e_tratado_como_arquivo_ausente(self):
        marcador = self.pasta / 'migracao-limites-legados.json'
        marcador.write_text('null')
        with self.assertRaises(ac.ErroConfig):
            self.migrar()
        self.assertEqual(self.ler(), self.config)
        self.assertEqual(marcador.read_text(), 'null')
        marcador.unlink()
        Path(self.local.arq_harness).write_text('null')
        with self.assertRaises(ac.ErroConfig):
            self.migrar()
        self.assertEqual(Path(self.local.arq_harness).read_text(), 'null')
        self.assertFalse(marcador.exists())

    def test_marcador_invalido_ou_configuracao_invalida_nao_sao_modificados(self):
        ac.gravar_atomico(str(self.pasta / 'migracao-limites-legados.json'), {'estado': 'quebrado'})
        with self.assertRaises(ac.ErroConfig):
            self.migrar()
        self.assertEqual(self.ler(), self.config)
        (self.pasta / 'migracao-limites-legados.json').unlink()
        invalido = {**self.config, 'validator_mode': 'schema'}
        ac.gravar_atomico(self.local.arq_harness, invalido)
        with self.assertRaises(HarnessError):
            self.migrar()
        self.assertEqual(self.ler(), invalido)
        self.assertFalse((self.pasta / 'migracao-limites-legados.json').exists())
