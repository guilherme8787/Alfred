import os
import select
import subprocess
import sys
import time
import threading
from unittest.mock import patch
from teste_conversas import BaseConversas
from teste_politica_atual_navegador import ProcessoMemoria
import alfred_navegador as nav
from alfred_trava import TravaComposta


class ModoWebSerializado(BaseConversas):
    def test_falha_na_segunda_trava_libera_a_primeira(self):
        primeira = threading.Lock()
        class Indisponivel:
            def __enter__(self):
                raise TimeoutError('trava ocupada')
            def __exit__(self, *args):
                return False
        with self.assertRaises(TimeoutError):
            with TravaComposta(primeira, Indisponivel()):
                self.fail('não deve entrar')
        self.assertTrue(primeira.acquire(blocking=False))
        primeira.release()

    def test_modo_pendente_mais_restritivo_vigora_antes_de_reiniciar(self):
        self.sobe(); self.pedir('POST', '/v1/conversas', {})
        h = self.ponte.harness_http()
        self.assertEqual(h.modo_navegador(), 'normal')
        resposta = h.salvar_config({'app': {'modo': 'privado'}})
        self.assertTrue(resposta['reiniciar'])
        self.assertEqual(h.modo, 'normal')
        self.assertEqual(h.modo_navegador(), 'privado')
        h.modo = 'offline'
        h.salvar_config({'app': {'modo': 'normal'}})
        self.assertEqual(h.modo_navegador(), 'offline')

    def test_alteracao_de_outra_instancia_aguarda_trava_de_modo(self):
        self.sobe(); self.pedir('POST', '/v1/conversas', {})
        h = self.ponte.harness_http()
        codigo = """import sys, alfred_config
c = alfred_config.ConfigLocal(sys.argv[1], sys.argv[2])
print('pronto', flush=True)
c.salvar({'app': {'modo': 'privado'}}, lambda _: None)
"""
        with h.local.trava_modo:
            p = subprocess.Popen([sys.executable, '-c', codigo, h.local.pasta, h.local.estado],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 env={**os.environ, 'PYTHONPATH': os.path.abspath('backend')})
            self.addCleanup(lambda: p.poll() is None and p.kill())
            self.assertTrue(select.select([p.stdout], [], [], 5)[0])
            self.assertEqual(p.stdout.readline().strip(), 'pronto')
            time.sleep(.2)
            self.assertIsNone(p.poll())
            self.assertEqual(h.modo_navegador(), 'normal')
        _, erro = p.communicate(timeout=5)
        self.assertEqual(p.returncode, 0, erro)
        self.assertEqual(h.modo_navegador(), 'privado')

    def test_mudanca_para_privado_aguarda_busca_e_bloqueia_proxima(self):
        self.sobe(); _, c, _ = self.pedir('POST', '/v1/conversas', {})
        e, h = self.ponte.estudio, self.ponte.harness_http()
        e.atualizar_conversa(c['id'], {'permitir_web_externa': True})
        e.definir_dominios_navegador(c['id'], ['exemplo.test'])
        g = nav.GerenciadorPerfisNavegador(e, nav.PerfisNavegador(str(self.dados)),
                                         consultar_modo=h.modo_navegador, trava_modo=h.local.trava_modo)
        politica = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        patch_processo = patch.object(nav, 'ProcessoNavegadorIsolado', ProcessoMemoria)
        patch_processo.start(); self.addCleanup(patch_processo.stop)
        controle = g._criar_sessao_experimental(c['id'], 'chrome', politica)
        self.addCleanup(controle.fechar)
        controle.navegar('https://exemplo.test/a')
        evento = {'method': 'Fetch.requestPaused', 'sessionId': 'sessao',
                  'params': {'requestId': 'r1', 'resourceType': 'Document',
                             'request': {'url': 'https://exemplo.test/a', 'method': 'GET'}}}
        buscando, soltar, alterou = threading.Event(), threading.Event(), threading.Event()
        def buscar(*args, **kwargs):
            buscando.set()
            if not soltar.wait(3):
                raise RuntimeError('teste expirou')
            return {'status': 200, 'cabecalhos': [], 'corpo': b'ok'}
        def mudar():
            h.salvar_config({'app': {'modo': 'privado'}})
            alterou.set()
        with patch.object(politica, 'obter_publico', side_effect=buscar) as obter:
            controle.processo.canal.eventos.put(evento)
            self.assertTrue(buscando.wait(2))
            thread = threading.Thread(target=mudar)
            thread.start()
            self.assertFalse(alterou.wait(.1))
            soltar.set()
            thread.join(4)
            self.assertTrue(alterou.is_set())
            self.assertEqual(h.modo_navegador(), 'privado')
            with self.assertRaises(nav.ErroNavegador):
                controle.navegar('https://exemplo.test/novamente')
            self.assertEqual(obter.call_count, 1)
