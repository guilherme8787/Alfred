import threading
import unittest
from unittest.mock import patch
from teste_conversas import BaseConversas
from teste_navegador_controlado import ProcessoFake
import alfred_navegador as nav
import alfred_projetos as ap


class ProcessoMemoria(ProcessoFake):
    ultimo = None
    def __init__(self, executavel, perfil, reserva_fd=None):
        super().__init__()
        self.processo = None
        self.iniciou = False
        ProcessoMemoria.ultimo = self
    def iniciar(self, timeout=10):
        self.iniciou = True
        return super().iniciar(timeout=timeout)
    def fechar(self):
        super().fechar()
        self.processo = None


class PoliticaAtual(BaseConversas):
    def preparar(self, modo=lambda: 'normal'):
        self.sobe()
        _, conversa, _ = self.pedir('POST', '/v1/conversas', {})
        e = self.ponte.estudio
        e.atualizar_conversa(conversa['id'], {'permitir_web_externa': True})
        e.definir_dominios_navegador(conversa['id'], ['exemplo.test'])
        perfis = nav.PerfisNavegador(str(self.dados))
        gerente = nav.GerenciadorPerfisNavegador(e, perfis, consultar_modo=modo, trava_modo=threading.RLock())
        politica = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        patch_processo = patch.object(nav, 'ProcessoNavegadorIsolado', ProcessoMemoria)
        patch_processo.start(); self.addCleanup(patch_processo.stop)
        controle = gerente._criar_sessao_experimental(conversa['id'], 'chrome', politica)
        self.addCleanup(controle.fechar)
        controle.navegar('https://exemplo.test/a')
        evento = {'method': 'Fetch.requestPaused', 'sessionId': 'sessao',
                  'params': {'requestId': 'r1', 'resourceType': 'Document',
                             'request': {'url': 'https://exemplo.test/a', 'method': 'GET'}}}
        return conversa['id'], e, politica, controle, evento

    def test_retirar_consentimento_antes_da_requisicao_fecha_sem_rede(self):
        cid, e, politica, controle, evento = self.preparar()
        e.atualizar_conversa(cid, {'permitir_web_externa': False})
        with patch.object(politica, 'obter_publico') as buscar:
            controle.processo.canal.eventos.put(evento)
            self.assertTrue(controle.processo.fechado.wait(2))
            buscar.assert_not_called()

    def test_revogar_dominio_fecha_sem_iniciar_busca(self):
        cid, e, politica, controle, evento = self.preparar()
        e.definir_dominios_navegador(cid, [])
        with patch.object(politica, 'obter_publico') as buscar:
            controle.processo.canal.eventos.put(evento)
            self.assertTrue(controle.processo.fechado.wait(2))
            buscar.assert_not_called()

    def test_dominio_nao_autorizado_nao_inicia_navegador(self):
        self.sobe(); _, c, _ = self.pedir('POST', '/v1/conversas', {})
        e = self.ponte.estudio
        e.atualizar_conversa(c['id'], {'permitir_web_externa': True})
        g = nav.GerenciadorPerfisNavegador(e, nav.PerfisNavegador(str(self.dados)), consultar_modo=lambda: 'normal',
                                            trava_modo=threading.RLock())
        politica = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['nao-autorizado.test'])
        with patch.object(nav, 'ProcessoNavegadorIsolado', ProcessoMemoria):
            with self.assertRaises(nav.ErroNavegador):
                g._criar_sessao_experimental(c['id'], 'chrome', politica)
        self.assertFalse(ProcessoMemoria.ultimo.iniciou)

    def test_destino_local_antes_da_requisicao_fecha_sem_rede(self):
        cid, e, politica, controle, evento = self.preparar()
        e.atualizar_conversa(cid, {'destino': 'local'})
        with patch.object(politica, 'obter_publico') as buscar:
            controle.processo.canal.eventos.put(evento)
            self.assertTrue(controle.processo.fechado.wait(2))
            buscar.assert_not_called()

    def test_modo_privado_antes_da_requisicao_fecha_sem_rede(self):
        estado = {'modo': 'normal'}
        cid, e, politica, controle, evento = self.preparar(lambda: estado['modo'])
        estado['modo'] = 'privado'
        with patch.object(politica, 'obter_publico') as buscar:
            controle.processo.canal.eventos.put(evento)
            self.assertTrue(controle.processo.fechado.wait(2))
            buscar.assert_not_called()

    def test_mudanca_de_destino_aguarda_busca_e_bloqueia_proxima(self):
        cid, e, politica, controle, evento = self.preparar()
        buscando, soltar, alterou = threading.Event(), threading.Event(), threading.Event()
        def buscar(*args, **kwargs):
            buscando.set()
            if not soltar.wait(3):
                raise RuntimeError('teste expirou')
            return {'status': 200, 'cabecalhos': [], 'corpo': b'ok'}
        def mudar():
            e.atualizar_conversa(cid, {'destino': 'local'})
            alterou.set()
        with patch.object(politica, 'obter_publico', side_effect=buscar) as obter:
            controle.processo.canal.eventos.put(evento)
            self.assertTrue(buscando.wait(2))
            thread = threading.Thread(target=mudar)
            thread.start()
            self.assertFalse(alterou.wait(.1))
            soltar.set()
            thread.join(3)
            self.assertTrue(alterou.is_set())
            with self.assertRaises(nav.ErroNavegador):
                controle.navegar('https://exemplo.test/novamente')
            self.assertEqual(obter.call_count, 1)

    def test_controlador_exige_trava_e_validador_de_privacidade(self):
        politica = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        processo = ProcessoFake()
        with self.assertRaises(nav.ErroNavegador):
            nav.NavegadorLeituraExperimental(processo, politica, lambda: True,
                                             lambda: {'local': False, 'web': False}, None,
                                             validar_estado=lambda: True)
        with self.assertRaises(nav.ErroNavegador):
            nav.NavegadorLeituraExperimental(processo, politica, lambda: True,
                                             lambda: {'local': False, 'web': False}, threading.RLock(),
                                             validar_estado=None)
        self.assertFalse(processo.fechado.is_set())

    def test_privado_offline_local_e_sem_consentimento_nao_iniciam(self):
        self.sobe(); self.pedir('POST', '/v1/conversas', {})
        e = self.ponte.estudio
        estado = {'modo': 'normal'}
        g = nav.GerenciadorPerfisNavegador(e, nav.PerfisNavegador(str(self.dados)),
                                         consultar_modo=lambda: estado['modo'], trava_modo=threading.RLock())
        for modo, destino, consentimento in (('privado', 'auto', True), ('offline', 'auto', True),
                                             ('normal', 'local', True), ('normal', 'auto', False)):
            with self.subTest(modo=modo, destino=destino, consentimento=consentimento):
                _, c, _ = self.pedir('POST', '/v1/conversas', {})
                e.atualizar_conversa(c['id'], {'destino': destino, 'permitir_web_externa': consentimento})
                estado['modo'] = modo
                politica = nav.PoliticaNavegador(modo=modo, destino=destino,
                                                permitir_web_externa=True, dominios=['exemplo.test'])
                with patch.object(nav, 'ProcessoNavegadorIsolado', ProcessoMemoria):
                    with self.assertRaises(nav.ErroNavegador):
                        g._criar_sessao_experimental(c['id'], 'chrome', politica)
                self.assertFalse(ProcessoMemoria.ultimo.iniciou)

    def test_modo_indisponivel_ou_consentimento_invalido_nao_ativa(self):
        self.sobe(); _, c, _ = self.pedir('POST', '/v1/conversas', {})
        e = self.ponte.estudio
        with self.assertRaises(ap.Erro):
            e.atualizar_conversa(c['id'], {'permitir_web_externa': 'sim'})
        e.atualizar_conversa(c['id'], {'permitir_web_externa': True})
        g = nav.GerenciadorPerfisNavegador(e, nav.PerfisNavegador(str(self.dados)))
        politica = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        ProcessoMemoria.ultimo = None
        with patch.object(nav, 'ProcessoNavegadorIsolado', ProcessoMemoria):
            with self.assertRaises(nav.ErroNavegador):
                g._criar_sessao_experimental(c['id'], 'chrome', politica)
        self.assertIsNone(ProcessoMemoria.ultimo)
