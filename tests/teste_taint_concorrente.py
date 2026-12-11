import threading
from unittest.mock import patch
from teste_conversas import BaseConversas
from teste_navegador_controlado import ProcessoFake
import alfred_navegador as nav


class TaintConcorrente(BaseConversas):
    def preparar(self):
        self.sobe()
        _, conversa, _ = self.pedir('POST', '/v1/conversas', {})
        cid = conversa['id']; e = self.ponte.estudio
        identidade = e.identidade_navegador(cid)
        politica = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        processo = ProcessoFake()
        controle = nav.NavegadorLeituraExperimental(
            processo, politica, lambda: e.marcar_taint_navegador(cid, 'web', identidade),
            lambda: e.taint_navegador(cid, identidade), e.trava_taint_navegador, validar_estado=lambda: True).iniciar()
        self.addCleanup(controle.fechar)
        controle.navegar('https://exemplo.test/a')
        evento = {'method': 'Fetch.requestPaused', 'sessionId': 'sessao',
                  'params': {'requestId': 'r1', 'resourceType': 'Document',
                             'request': {'url': 'https://exemplo.test/a', 'method': 'GET'}}}
        return cid, e, politica, processo, evento, controle

    def test_marca_local_antes_da_busca_impede_conexao(self):
        cid, e, politica, processo, evento, controle = self.preparar()
        with patch.object(politica, 'obter_publico') as buscar:
            with e.trava_taint_navegador:
                processo.canal.eventos.put(evento)
                e.marcar_taint_navegador(cid, 'local')
            self.assertTrue(processo.canal.concluido.wait(2))
            buscar.assert_not_called()
        self.assertTrue(any(x[0] == 'Fetch.failRequest' for x in processo.canal.chamadas))

    def test_marca_local_aguarda_busca_em_curso(self):
        cid, e, politica, processo, evento, controle = self.preparar()
        buscando, soltar, marcado = threading.Event(), threading.Event(), threading.Event()
        def buscar(*args, **kwargs):
            buscando.set()
            if not soltar.wait(3):
                raise RuntimeError('teste expirou')
            return {'status': 200, 'cabecalhos': [], 'corpo': b'ok'}
        def marcar():
            e.marcar_taint_navegador(cid, 'local')
            marcado.set()
        with patch.object(politica, 'obter_publico', side_effect=buscar):
            processo.canal.eventos.put(evento)
            self.assertTrue(buscando.wait(2))
            thread = threading.Thread(target=marcar)
            thread.start()
            self.assertFalse(marcado.wait(.1))
            soltar.set()
            thread.join(3)
            self.assertTrue(marcado.is_set())
        self.assertEqual(e.taint_navegador(cid), {'local': True, 'web': True})

    def test_controle_encerrado_esperando_trava_nao_inicia_rede(self):
        cid, e, politica, processo, evento, controle = self.preparar()
        aguardando = threading.Event()
        atender = controle._atender
        def sinalizar(evento):
            aguardando.set()
            return atender(evento)
        with patch.object(politica, 'obter_publico') as buscar, patch.object(controle, '_atender', side_effect=sinalizar):
            with e.trava_taint_navegador:
                processo.canal.eventos.put(evento)
                self.assertTrue(aguardando.wait(2))
                controle.fechar()
            controle._thread.join(2)
            self.assertFalse(controle._thread.is_alive())
            buscar.assert_not_called()
