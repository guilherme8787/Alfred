import os
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

from teste_conversas import BaseConversas
import alfred
import alfred_navegador as nav
import alfred_projetos as ap


class ProcessoFake:
    def __init__(self, executavel, perfil, reserva_fd=None):
        self.processo = None
        self.perfil = perfil


class ControleFake:
    iniciou = None
    continuar = None
    falhar_ao_fechar = False

    def __init__(self, processo, politica, registrar, consultar, trava=None, *, validar_estado=None):
        self.processo = processo
        self.fechou = False

    def iniciar(self):
        self.processo.processo = object()
        if self.iniciou is not None:
            self.iniciou.set()
            if not self.continuar.wait(5):
                raise RuntimeError('teste expirou')
        return self

    def fechar(self):
        if self.falhar_ao_fechar:
            raise RuntimeError('processo não encerrou')
        self.fechou = True
        self.processo.processo = None


class GestaoPerfis(BaseConversas):
    def setUp(self):
        super().setUp()
        ControleFake.iniciou = ControleFake.continuar = None
        ControleFake.falhar_ao_fechar = False
        self.sobe()
        self.pedir('POST', '/v1/conversas', {})  # inicializa o estudo sob demanda
        self.e = self.ponte.estudio
        self.perfis = nav.PerfisNavegador(str(self.dados))
        self.g = nav.GerenciadorPerfisNavegador(self.e, self.perfis, consultar_modo=lambda: 'normal',
                                                trava_modo=threading.RLock())
        self.patch_processo = patch.object(nav, 'ProcessoNavegadorIsolado', ProcessoFake)
        self.patch_controle = patch.object(nav, 'NavegadorLeituraExperimental', ControleFake)
        self.patch_processo.start(); self.patch_controle.start()
        self.addCleanup(self.patch_processo.stop); self.addCleanup(self.patch_controle.stop)

    def conversa(self):
        return self.pedir('POST', '/v1/conversas', {})[1]['id']

    def test_exclusao_fecha_antes_de_apagar_so_o_proprio_perfil(self):
        c1, c2 = self.conversa(), self.conversa()
        a = self.g._criar_sessao_experimental(c1, 'chrome', None)
        b = self.g._criar_sessao_experimental(c2, 'chrome', None)
        self.assertTrue(self.e.apagar_conversa(c1))
        self.assertTrue(a.fechou)
        self.assertFalse(os.path.exists(a.processo.perfil))
        self.assertFalse(b.fechou)
        self.assertTrue(os.path.isdir(b.processo.perfil))
        self.e.apagar_conversa(c2)

    def test_falha_preserva_conversa_e_perfil_ate_nova_tentativa(self):
        cid = self.conversa()
        c = self.g._criar_sessao_experimental(cid, 'chrome', None)
        c.falhar_ao_fechar = True
        with self.assertRaises(ap.Erro):
            self.e.apagar_conversa(cid)
        self.assertTrue(os.path.isdir(c.processo.perfil))
        self.assertIsNotNone(self.e.identidade_navegador_existente(cid))
        with self.assertRaises(nav.ErroNavegador):
            self.g._criar_sessao_experimental(cid, 'chrome', None)
        c.falhar_ao_fechar = False
        self.assertTrue(self.e.apagar_conversa(cid))
        self.assertFalse(os.path.exists(c.processo.perfil))

    def test_exclusao_concorrente_aguarda_registro_e_fecha_sessao(self):
        cid = self.conversa()
        ControleFake.iniciou, ControleFake.continuar = threading.Event(), threading.Event()
        criados, apagados = [], []
        t1 = threading.Thread(target=lambda: criados.append(self.g._criar_sessao_experimental(cid, 'chrome', None)))
        t1.start()
        self.assertTrue(ControleFake.iniciou.wait(3))
        t2 = threading.Thread(target=lambda: apagados.append(self.e.apagar_conversa(cid)))
        t2.start()
        ControleFake.continuar.set()
        t1.join(5); t2.join(5)
        self.assertFalse(t1.is_alive() or t2.is_alive())
        self.assertEqual(apagados, [True])
        self.assertTrue(criados[0].fechou)
        self.assertFalse(os.path.exists(criados[0].processo.perfil))

    def test_instancia_externa_nao_exclui_perfil_em_uso(self):
        cid = self.conversa()
        controle = self.g._criar_sessao_experimental(cid, 'chrome', None)
        codigo = """import sys, alfred, alfred_projetos, alfred_navegador
m = alfred.Memoria(sys.argv[1])
e = alfred_projetos.Estudio(m)
g = alfred_navegador.GerenciadorPerfisNavegador(e, alfred_navegador.PerfisNavegador(sys.argv[2]))
try:
    e.apagar_conversa(sys.argv[3])
except alfred_projetos.Erro as erro:
    print(erro.codigo)
else:
    raise SystemExit('exclusão incorreta')
finally:
    m.fechar()
"""
        resultado = subprocess.run([sys.executable, '-c', codigo, self.db, str(self.dados), cid],
                                   capture_output=True, text=True, timeout=6,
                                   env={**os.environ, 'PYTHONPATH': os.path.abspath('backend')})
        self.assertEqual(resultado.returncode, 0, resultado.stderr)
        self.assertEqual(resultado.stdout.strip(), '409')
        self.assertFalse(controle.fechou)
        self.assertTrue(os.path.isdir(controle.processo.perfil))
        trava = os.path.join(self.dados, 'navegador', '.travas',
                             self.perfis._nome(cid, self.e.identidade_navegador(cid)) + '.lock')
        self.assertTrue(os.path.isfile(trava))
        self.assertTrue(self.e.apagar_conversa(cid))
        self.assertTrue(controle.fechou)
        self.assertFalse(os.path.exists(trava))

    def test_fechar_preserva_perfil_e_libera_reserva(self):
        cid = self.conversa()
        controle = self.g._criar_sessao_experimental(cid, 'chrome', None)
        identidade = self.e.identidade_navegador(cid)
        self.assertTrue(self.g._fechar_sessao_experimental(cid))
        self.assertTrue(controle.fechou)
        self.assertTrue(os.path.isdir(controle.processo.perfil))
        fd = self.perfis.travar(cid, identidade)
        os.close(fd)
        self.assertTrue(self.e.apagar_conversa(cid))

    def test_falha_no_banco_restaura_o_perfil_antes_de_permitir_tentativa(self):
        cid = self.conversa()
        controle = self.g._criar_sessao_experimental(cid, 'chrome', None)
        arquivo = os.path.join(controle.processo.perfil, 'cookie-teste')
        with open(arquivo, 'w') as f:
            f.write('dados preservados')
        with patch.object(self.e, '_apagar_conversa', side_effect=RuntimeError('falha de banco')):
            with self.assertRaises(RuntimeError):
                self.e.apagar_conversa(cid)
        with open(arquivo) as f:
            self.assertEqual(f.read(), 'dados preservados')
        self.assertIsNotNone(self.e.identidade_navegador_existente(cid))
        self.assertTrue(self.e.apagar_conversa(cid))
        self.assertFalse(os.path.exists(arquivo))

    def test_reabertura_restaura_quarentena_apos_interrupcao(self):
        cid = self.conversa()
        controle = self.g._criar_sessao_experimental(cid, 'chrome', None)
        identidade = self.e.identidade_navegador(cid)
        arquivo = os.path.join(controle.processo.perfil, 'dado-teste')
        with open(arquivo, 'w') as f:
            f.write('dado')
        self.assertTrue(self.g._fechar_sessao_experimental(cid))
        self.assertTrue(self.perfis.preparar_exclusao(cid, identidade))
        self.assertFalse(os.path.exists(arquivo))
        self.g._criar_sessao_experimental(cid, 'chrome', None)
        with open(arquivo) as f:
            self.assertEqual(f.read(), 'dado')
        self.assertTrue(self.e.apagar_conversa(cid))

    def test_reinicio_remove_quarentena_apos_commit_e_falha_de_limpeza(self):
        cid = self.conversa()
        controle = self.g._criar_sessao_experimental(cid, 'chrome', None)
        identidade = self.e.identidade_navegador(cid)
        with open(os.path.join(controle.processo.perfil, 'dado'), 'w') as f:
            f.write('teste')
        with patch.object(self.perfis, 'concluir_exclusao', side_effect=nav.ErroNavegador('falha simulada')):
            self.assertTrue(self.e.apagar_conversa(cid))
        self.assertEqual(self.e.exclusoes_perfil_pendentes(), [{'cid': cid, 'identidade': identidade}])
        etapa = os.path.join(self.dados, 'navegador', '.' + self.perfis._nome(cid, identidade) + '.apagando')
        self.assertTrue(os.path.isdir(etapa))
        memoria = alfred.Memoria(self.db)
        self.addCleanup(memoria.fechar)
        reiniciado = ap.Estudio(memoria)
        nav.GerenciadorPerfisNavegador(reiniciado, nav.PerfisNavegador(str(self.dados)))
        self.assertFalse(os.path.exists(etapa))
        self.assertEqual(reiniciado.exclusoes_perfil_pendentes(), [])

    def test_reinicio_restaura_quarentena_se_conversa_ainda_existe(self):
        cid = self.conversa()
        controle = self.g._criar_sessao_experimental(cid, 'chrome', None)
        identidade = self.e.identidade_navegador(cid)
        arquivo = os.path.join(controle.processo.perfil, 'dado')
        with open(arquivo, 'w') as f:
            f.write('preservado')
        self.g._fechar_sessao_experimental(cid)
        self.e.registrar_exclusao_perfil(cid, identidade)
        self.perfis.preparar_exclusao(cid, identidade)
        memoria = alfred.Memoria(self.db)
        self.addCleanup(memoria.fechar)
        reiniciado = ap.Estudio(memoria)
        nav.GerenciadorPerfisNavegador(reiniciado, nav.PerfisNavegador(str(self.dados)))
        with open(arquivo) as f:
            self.assertEqual(f.read(), 'preservado')
        self.assertEqual(reiniciado.exclusoes_perfil_pendentes(), [])

    def test_preferencia_parecida_nao_e_tratada_como_exclusao_pendente(self):
        self.conversa()
        self.e.definir_pref('perfilXexclusao:teste', {'dado': 'independente'})
        self.assertEqual(self.e.exclusoes_perfil_pendentes(), [])

    def test_reinicio_preserva_quarentena_com_conversa_sem_identidade(self):
        cid = self.conversa()
        controle = self.g._criar_sessao_experimental(cid, 'chrome', None)
        identidade = self.e.identidade_navegador(cid)
        with patch.object(self.perfis, 'concluir_exclusao', side_effect=nav.ErroNavegador('falha')):
            self.assertTrue(self.e.apagar_conversa(cid))
        etapa = os.path.join(self.dados, 'navegador', '.' + self.perfis._nome(cid, identidade) + '.apagando')
        self.e.criar_conversa({'id': cid})
        memoria = alfred.Memoria(self.db)
        self.addCleanup(memoria.fechar)
        reiniciado = ap.Estudio(memoria)
        with self.assertRaises(ap.Erro):
            nav.GerenciadorPerfisNavegador(reiniciado, nav.PerfisNavegador(str(self.dados)))
        self.assertTrue(os.path.isdir(etapa))
        self.assertEqual(len(reiniciado.exclusoes_perfil_pendentes()), 1)
        self.assertNotEqual(reiniciado.identidade_navegador(cid), identidade)
        nav.GerenciadorPerfisNavegador(reiniciado, nav.PerfisNavegador(str(self.dados)))
        self.assertFalse(os.path.exists(etapa))

    def test_registro_pendente_corrompido_nao_remove_arquivos(self):
        cid = self.conversa()
        controle = self.g._criar_sessao_experimental(cid, 'chrome', None)
        self.g._fechar_sessao_experimental(cid)
        identidade = 'f' * 32
        self.e.definir_pref('perfil_exclusao:' + identidade, {'cid': '../outro', 'identidade': identidade})
        memoria = alfred.Memoria(self.db)
        self.addCleanup(memoria.fechar)
        reiniciado = ap.Estudio(memoria)
        with self.assertRaises(ap.Erro):
            nav.GerenciadorPerfisNavegador(reiniciado, nav.PerfisNavegador(str(self.dados)))
        self.assertTrue(os.path.isdir(controle.processo.perfil))

    def test_exclusao_aguarda_fim_do_supervisor_que_herdou_reserva(self):
        cid = self.conversa()
        controle = self.g._criar_sessao_experimental(cid, 'chrome', None)
        identidade = self.e.identidade_navegador(cid)
        herdada = os.dup(self.g._travas[(cid, identidade)])
        try:
            with self.assertRaises(ap.Erro) as erro:
                self.e.apagar_conversa(cid)
            self.assertEqual(erro.exception.codigo, 409)
            self.assertTrue(controle.fechou)
            self.assertTrue(os.path.isdir(controle.processo.perfil))
        finally:
            os.close(herdada)
        self.assertTrue(self.e.apagar_conversa(cid))
        self.assertFalse(os.path.exists(controle.processo.perfil))

    def test_falha_de_inicializacao_preserva_perfil_e_libera_reserva(self):
        cid = self.conversa()
        with patch.object(ControleFake, 'iniciar', side_effect=RuntimeError('falha simulada')):
            with self.assertRaises(RuntimeError):
                self.g._criar_sessao_experimental(cid, 'chrome', None)
        identidade = self.e.identidade_navegador(cid)
        caminho = os.path.join(self.dados, 'navegador', self.perfis._nome(cid, identidade))
        self.assertTrue(os.path.isdir(caminho))
        fd = self.perfis.travar(cid, identidade)
        os.close(fd)
        self.assertTrue(self.e.apagar_conversa(cid))

    def test_exclusao_de_projeto_remove_perfis_das_conversas(self):
        _, projeto, _ = self.pedir('POST', '/v1/projetos', {'nome': 'Projeto'})
        _, conversa, _ = self.pedir('POST', '/v1/conversas', {'projeto_id': projeto['id']})
        controle = self.g._criar_sessao_experimental(conversa['id'], 'chrome', None)
        self.assertTrue(self.e.apagar_projeto(projeto['id']))
        self.assertTrue(controle.fechou)
        self.assertFalse(os.path.exists(controle.processo.perfil))

    def test_identidade_reutilizada_nao_reaproveita_perfil(self):
        cid = self.conversa()
        antigo = self.g._criar_sessao_experimental(cid, 'chrome', None)
        self.e.apagar_conversa(cid)
        self.e.criar_conversa({'id': cid})
        novo = self.g._criar_sessao_experimental(cid, 'chrome', None)
        self.assertNotEqual(antigo.processo.perfil, novo.processo.perfil)
        self.e.apagar_conversa(cid)


if __name__ == '__main__':
    unittest.main()
