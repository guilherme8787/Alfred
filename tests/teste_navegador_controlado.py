import base64
import queue
import threading
import unittest
from unittest.mock import patch

from teste_conversas import BaseConversas  # prepara os imports do backend
import alfred_navegador as nav


class CanalFake:
    def __init__(self):
        self.eventos = queue.Queue()
        self.chamadas = []
        self.concluido = threading.Event()
    def chamar(self, metodo, params=None, *, sessao=None):
        self.chamadas.append((metodo, params, sessao))
        if metodo == 'Target.getTargets':
            return {'targetInfos': [{'type': 'page', 'targetId': 'pagina'}]}
        if metodo == 'Target.attachToTarget':
            return {'sessionId': 'sessao'}
        if metodo in ('Fetch.fulfillRequest', 'Fetch.failRequest'):
            self.concluido.set()
        return {}
    def proximo_evento(self, timeout=None):
        try:
            return self.eventos.get(timeout=timeout)
        except queue.Empty:
            return None


class ProcessoFake(nav.ProcessoNavegadorIsolado):
    def __init__(self):
        self.canal = CanalFake()
        self.fechado = threading.Event()
    def iniciar(self, timeout=10):
        return self.canal
    def fechar(self):
        self.fechado.set()


class NavegadorControlado(unittest.TestCase):
    def preparar(self, *, taint=lambda: True):
        p = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        processo = ProcessoFake()
        estado = {'local': False, 'web': False}
        def registrar():
            resultado = taint()
            if resultado is True:
                estado['web'] = True
            return resultado
        controle = nav.NavegadorLeituraExperimental(processo, p, registrar, lambda: dict(estado), validar_estado=lambda: True, trava_taint=threading.RLock()).iniciar()
        controle.navegar('https://exemplo.test/a')
        self.addCleanup(controle.fechar)
        return p, processo, controle

    @staticmethod
    def evento(url='https://exemplo.test/a', metodo='GET'):
        return {'method': 'Fetch.requestPaused', 'sessionId': 'sessao',
                'params': {'requestId': 'r1', 'resourceType': 'Document', 'request': {'url': url, 'method': metodo}}}

    def test_fechar_durante_preparacao_nao_deixa_controlador_aberto(self):
        iniciou, liberar = threading.Event(), threading.Event()
        processo = ProcessoFake()
        original = processo.iniciar
        def iniciar(timeout=10):
            iniciou.set()
            if not liberar.wait(4):
                raise RuntimeError('teste não liberou inicialização')
            return original(timeout)
        processo.iniciar = iniciar
        politica = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        controle = nav.NavegadorLeituraExperimental(processo, politica, lambda: True,
                    lambda: {'local': False, 'web': False}, threading.RLock(), validar_estado=lambda: True)
        erros = []
        def abrir():
            try:
                controle.iniciar()
            except nav.ErroNavegador as e:
                erros.append(e)
        abertura = threading.Thread(target=abrir)
        abertura.start()
        self.assertTrue(iniciou.wait(2))
        fechamento = threading.Thread(target=controle.fechar)
        fechamento.start()
        try:
            self.assertTrue(processo.fechado.wait(2))
        finally:
            liberar.set()
            abertura.join(5); fechamento.join(5)
        self.assertFalse(abertura.is_alive())
        self.assertFalse(fechamento.is_alive())
        self.assertTrue(erros)
        self.assertIsNone(controle.canal)
        self.assertTrue(processo.fechado.is_set())

    def test_mudanca_de_modo_aguarda_preparacao_do_navegador(self):
        trava = threading.RLock()
        iniciou, liberar, alterou = threading.Event(), threading.Event(), threading.Event()
        modo = {'valor': 'normal'}
        processo = ProcessoFake()
        original = processo.iniciar
        def iniciar(timeout=10):
            iniciou.set()
            if not liberar.wait(4):
                raise RuntimeError('teste não liberou inicialização')
            return original(timeout)
        processo.iniciar = iniciar
        politica = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        controle = nav.NavegadorLeituraExperimental(processo, politica, lambda: True,
                    lambda: {'local': False, 'web': False}, trava,
                    validar_estado=lambda: modo['valor'] == 'normal')
        falhas = []
        def abrir():
            try:
                controle.iniciar()
            except Exception as e:
                falhas.append(e)
        def mudar():
            with trava:
                modo['valor'] = 'privado'
                alterou.set()
        abertura = threading.Thread(target=abrir)
        abertura.start()
        self.assertTrue(iniciou.wait(2))
        mudanca = threading.Thread(target=mudar)
        mudanca.start()
        try:
            self.assertFalse(alterou.wait(.1))
        finally:
            liberar.set()
            abertura.join(5); mudanca.join(5)
            self.addCleanup(controle.fechar)
        self.assertFalse(falhas)
        self.assertTrue(alterou.is_set())
        with self.assertRaises(nav.ErroNavegador):
            controle.navegar('https://exemplo.test/')

    def test_url_analisa_sem_resolver_dns_e_bloqueia_local(self):
        p = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test', '127.0.0.1'])
        with patch('alfred_navegador.socket.getaddrinfo', side_effect=AssertionError('não deve resolver')):
            self.assertEqual(p.validar_url('https://exemplo.test/a')['dominio'], 'exemplo.test')
            with self.assertRaises(nav.ErroNavegador):
                p.validar_url('http://127.0.0.1/')
            with self.assertRaises(nav.ErroNavegador):
                p.validar_url('https://exemplo.test/?api_key=sk-canaryAAAA1111BBBB2222CCCC')

    def test_dns_nat64_com_ipv4_interno_e_bloqueado_antes_da_conexao(self):
        import socket
        politica = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        def resolver(*args, **kwargs):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443)),
                    (socket.AF_INET6, socket.SOCK_STREAM, 6, '', ('64:ff9b::192.168.1.1', 443, 0, 0))]
        with patch('alfred_navegador.socket.socket') as criar_socket:
            with self.assertRaises(nav.ErroNavegador):
                politica.conectar_publico('https://exemplo.test/', resolver=resolver, fabrica=criar_socket)
            criar_socket.assert_not_called()

    def test_prefixo_nat64_de_uso_local_e_bloqueado(self):
        import socket
        politica = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        def resolver(*args, **kwargs):
            return [(socket.AF_INET6, socket.SOCK_STREAM, 6, '', ('64:ff9b:1::8.8.8.8', 443, 0, 0))]
        with self.assertRaises(nav.ErroNavegador):
            politica.destino_publico('https://exemplo.test/', resolver=resolver)

    def test_dns_nat64_com_ipv4_global_continua_disponivel(self):
        import socket
        politica = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        def resolver(*args, **kwargs):
            return [(socket.AF_INET6, socket.SOCK_STREAM, 6, '', ('64:ff9b::8.8.8.8', 443, 0, 0))]
        destino = politica.destino_publico('https://exemplo.test/', resolver=resolver)
        self.assertEqual(len(destino['ips']), 1)

    def test_ipv6_global_com_prefixo_nat64_desconhecido_nao_e_conectado(self):
        import socket
        politica = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        def resolver(*args, **kwargs):
            return [(socket.AF_INET6, socket.SOCK_STREAM, 6, '', ('2001:4860:1234::c0a8:101', 443, 0, 0))]
        with patch('alfred_navegador.socket.socket') as criar_socket:
            with self.assertRaises(nav.ErroNavegador):
                politica.conectar_publico('https://exemplo.test/', resolver=resolver, fabrica=criar_socket)
            criar_socket.assert_not_called()

    def test_ipv4_publico_e_usado_quando_dns_tambem_retorna_ipv6(self):
        import socket
        politica = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        def resolver(*args, **kwargs):
            return [(socket.AF_INET6, socket.SOCK_STREAM, 6, '', ('2001:4860:1234::c0a8:101', 443, 0, 0)),
                    (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443))]
        with patch('alfred_navegador.socket.socket') as criar_socket:
            s = criar_socket.return_value
            s.getpeername.return_value = ('8.8.8.8', 443)
            conexao = politica.conectar_publico('https://exemplo.test/', resolver=resolver, fabrica=criar_socket)
            criar_socket.assert_called_once_with(socket.AF_INET, socket.SOCK_STREAM)
            s.connect.assert_called_once_with(('8.8.8.8', 443))
            self.assertIs(conexao[0], s)

    def test_nenhuma_busca_antes_de_acao_de_navegar(self):
        p = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        proc = ProcessoFake()
        controle = nav.NavegadorLeituraExperimental(proc, p, lambda: True, lambda: {'local': False, 'web': False}, validar_estado=lambda: True, trava_taint=threading.RLock()).iniciar()
        self.addCleanup(controle.fechar)
        with patch.object(p, 'obter_publico') as obter:
            proc.canal.eventos.put(self.evento())
            self.assertTrue(proc.canal.concluido.wait(2))
        obter.assert_not_called()
        with self.assertRaises(nav.ErroNavegador):
            controle.observar()

    def test_navegacao_falha_nao_expõe_pagina_anterior(self):
        p, proc, controle = self.preparar()
        p.leu_conteudo_web_externo = True
        controle._pagina_confiavel = True
        chamar = proc.canal.chamar
        def falhar(metodo, params=None, *, sessao=None):
            if metodo == 'Page.navigate':
                return {'errorText': 'falha'}
            return chamar(metodo, params, sessao=sessao)
        with patch.object(proc.canal, 'chamar', side_effect=falhar):
            self.assertIn('errorText', controle.navegar('https://exemplo.test/a'))
        with self.assertRaises(nav.ErroNavegador):
            controle.observar()

    def test_taint_local_atualizado_apos_inicio_bloqueia_navegacao(self):
        estado = {'local': False, 'web': False}
        p = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        proc = ProcessoFake()
        controle = nav.NavegadorLeituraExperimental(proc, p, lambda: True, lambda: dict(estado), validar_estado=lambda: True, trava_taint=threading.RLock()).iniciar()
        self.addCleanup(controle.fechar)
        estado['local'] = True
        with self.assertRaises(nav.ErroNavegador):
            controle.navegar('https://exemplo.test/a')
        self.assertFalse(any(x[0] == 'Page.navigate' for x in proc.canal.chamadas))

    def test_taint_local_persistido_durante_busca_impede_entrega(self):
        estado = {'local': False, 'web': False}
        p = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        proc = ProcessoFake()
        controle = nav.NavegadorLeituraExperimental(proc, p, lambda: True, lambda: dict(estado), validar_estado=lambda: True, trava_taint=threading.RLock()).iniciar()
        self.addCleanup(controle.fechar)
        controle.navegar('https://exemplo.test/a')
        def buscar(url, timeout, cancelar):
            estado['local'] = True
            return {'status': 200, 'cabecalhos': [], 'corpo': b'nao entregar'}
        with patch.object(p, 'obter_publico', side_effect=buscar):
            proc.canal.eventos.put(self.evento())
            self.assertTrue(proc.canal.concluido.wait(2))
        self.assertTrue(p.leu_arquivo_sensivel_ou_local)
        self.assertTrue(any(x[0] == 'Fetch.failRequest' for x in proc.canal.chamadas))
        self.assertFalse(any(x[0] == 'Fetch.fulfillRequest' for x in proc.canal.chamadas))

    def test_taint_inacessivel_durante_acao_fecha_processo(self):
        estado = {'local': False, 'web': False}
        p = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        proc = ProcessoFake()
        def consultar():
            if estado is None:
                raise RuntimeError('falha simulada')
            return dict(estado)
        controle = nav.NavegadorLeituraExperimental(proc, p, lambda: True, consultar, validar_estado=lambda: True, trava_taint=threading.RLock()).iniciar()
        self.addCleanup(controle.fechar)
        controle.navegar('https://exemplo.test/a')
        estado = None
        with patch.object(p, 'obter_publico') as obter:
            proc.canal.eventos.put(self.evento())
            self.assertTrue(proc.fechado.wait(2))
        obter.assert_not_called()

    def test_registro_sem_confirmacao_persistida_nao_libera_resposta(self):
        p = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        proc = ProcessoFake()
        controle = nav.NavegadorLeituraExperimental(proc, p, lambda: True,
                                                     lambda: {'local': False, 'web': False}, validar_estado=lambda: True, trava_taint=threading.RLock()).iniciar()
        self.addCleanup(controle.fechar)
        controle.navegar('https://exemplo.test/a')
        p.leu_conteudo_web_externo = True  # marca anterior em memória não comprova persistência atual
        with patch.object(p, 'obter_publico', return_value={'status': 200, 'cabecalhos': [], 'corpo': b'ok'}):
            proc.canal.eventos.put(self.evento())
            self.assertTrue(proc.fechado.wait(2))
        self.assertFalse(any(x[0] == 'Fetch.fulfillRequest' for x in proc.canal.chamadas))

    def test_taint_invalido_impede_iniciar_processo(self):
        p = nav.PoliticaNavegador(permitir_web_externa=True, dominios=['exemplo.test'])
        proc = ProcessoFake()
        controle = nav.NavegadorLeituraExperimental(proc, p, lambda: True,
                                                     lambda: {'local': 'falso', 'web': False}, validar_estado=lambda: True, trava_taint=threading.RLock())
        with patch.object(proc, 'iniciar') as iniciar, self.assertRaises(nav.ErroNavegador):
            controle.iniciar()
        iniciar.assert_not_called()
        self.assertTrue(proc.fechado.is_set())

    def test_get_so_libera_texto_inerte_apos_persistir_taint(self):
        chamadas = []
        p, proc, controle = self.preparar(taint=lambda: chamadas.append('taint') or True)
        resposta = {'status': 200, 'cabecalhos': [('Content-Type', 'text/html')],
                    'corpo': b'<script>inseguro()</script>'}
        with patch.object(p, 'obter_publico', return_value=resposta) as obter:
            proc.canal.eventos.put(self.evento())
            self.assertTrue(proc.canal.concluido.wait(2))
        obter.assert_called_once()
        self.assertEqual(chamadas, ['taint'])
        self.assertTrue(p.leu_conteudo_web_externo)
        metodo, params, sessao = next(x for x in proc.canal.chamadas if x[0] == 'Fetch.fulfillRequest')
        self.assertEqual(sessao, 'sessao')
        self.assertIn({'name': 'Content-Type', 'value': 'text/plain; charset=utf-8'}, params['responseHeaders'])
        self.assertEqual(base64.b64decode(params['body']), resposta['corpo'])

    def test_post_local_e_dominio_nao_autorizado_nao_acionam_busca(self):
        for evento in (self.evento(metodo='POST'), self.evento('file:///etc/passwd'),
                       self.evento('https://outro.test/')):
            with self.subTest(evento=evento):
                p, proc, controle = self.preparar()
                with patch.object(p, 'obter_publico') as obter:
                    proc.canal.eventos.put(evento)
                    self.assertTrue(proc.canal.concluido.wait(2))
                obter.assert_not_called()
                self.assertTrue(any(x[0] == 'Fetch.failRequest' for x in proc.canal.chamadas))
                controle.fechar()

    def test_taint_local_ou_falha_de_persistencia_nao_liberam_resposta(self):
        p, proc, controle = self.preparar()
        p.leu_arquivo_sensivel_ou_local = True
        with patch.object(p, 'obter_publico') as obter:
            proc.canal.eventos.put(self.evento())
            self.assertTrue(proc.canal.concluido.wait(2))
        obter.assert_not_called()
        controle.fechar()
        p, proc, controle = self.preparar(taint=lambda: False)
        with patch.object(p, 'obter_publico', return_value={'status': 200, 'cabecalhos': [], 'corpo': b'ok'}):
            proc.canal.eventos.put(self.evento())
            self.assertTrue(proc.fechado.wait(2))
        self.assertFalse(p.leu_conteudo_web_externo)
        self.assertFalse(any(x[0] == 'Fetch.fulfillRequest' for x in proc.canal.chamadas))

    def test_privacidade_mudada_durante_busca_impede_entrega(self):
        p, proc, controle = self.preparar()
        def buscar(url, timeout, cancelar):
            p.modo = 'privado'
            return {'status': 200, 'cabecalhos': [], 'corpo': b'nao entregar'}
        with patch.object(p, 'obter_publico', side_effect=buscar):
            proc.canal.eventos.put(self.evento())
            self.assertTrue(proc.canal.concluido.wait(2))
        self.assertTrue(any(x[0] == 'Fetch.failRequest' for x in proc.canal.chamadas))
        self.assertFalse(any(x[0] == 'Fetch.fulfillRequest' for x in proc.canal.chamadas))
        self.assertFalse(p.leu_conteudo_web_externo)

    def test_redirect_para_local_e_negado_antes_de_liberar_resposta(self):
        p, proc, controle = self.preparar()
        resposta = {'status': 302, 'cabecalhos': [('Location', 'http://127.0.0.1/privado')], 'corpo': b''}
        with patch.object(p, 'obter_publico', return_value=resposta):
            proc.canal.eventos.put(self.evento())
            self.assertTrue(proc.canal.concluido.wait(2))
        self.assertTrue(any(x[0] == 'Fetch.failRequest' for x in proc.canal.chamadas))
        self.assertFalse(any(x[0] == 'Fetch.fulfillRequest' for x in proc.canal.chamadas))
        self.assertFalse(p.leu_conteudo_web_externo)

    def test_redirect_relativo_autorizado_e_liberado_com_taint(self):
        p, proc, controle = self.preparar()
        resposta = {'status': 302, 'cabecalhos': [('Location', '/seguinte')], 'corpo': b''}
        with patch.object(p, 'obter_publico', return_value=resposta):
            proc.canal.eventos.put(self.evento())
            self.assertTrue(proc.canal.concluido.wait(2))
        params = next(x[1] for x in proc.canal.chamadas if x[0] == 'Fetch.fulfillRequest')
        self.assertIn({'name': 'Location', 'value': '/seguinte'}, params['responseHeaders'])
        self.assertTrue(p.leu_conteudo_web_externo)

    def test_fechar_cancela_busca_em_curso_sem_liberar_resultado(self):
        p, proc, controle = self.preparar()
        entrou, saiu = threading.Event(), threading.Event()
        def buscar(url, timeout, cancelar):
            entrou.set()
            if not cancelar.wait(2):
                raise AssertionError('cancelamento não recebido')
            saiu.set()
            raise nav.ErroNavegador('cancelada')
        with patch.object(p, 'obter_publico', side_effect=buscar):
            proc.canal.eventos.put(self.evento())
            self.assertTrue(entrou.wait(1))
            controle.fechar()
            self.assertTrue(saiu.wait(1))
        self.assertTrue(proc.fechado.is_set())
        self.assertFalse(any(x[0] == 'Fetch.fulfillRequest' for x in proc.canal.chamadas))

    def test_observacao_redige_e_delimita_conteudo_externo(self):
        p, proc, controle = self.preparar()
        p.leu_conteudo_web_externo = True
        controle._pagina_confiavel = True
        controle._pagina_url = 'https://exemplo.test/a'
        chamar = proc.canal.chamar
        def arvore(metodo, params=None, *, sessao=None):
            if metodo == 'Accessibility.getFullAXTree':
                return {'nodes': [{'role': {'value': 'StaticText'}, 'name': {'value': 'API_KEY=sk-canaryAAAA1111BBBB2222CCCC'}}]}
            return chamar(metodo, params, sessao=sessao)
        with patch.object(proc.canal, 'chamar', side_effect=arvore):
            texto = controle.observar()
        self.assertIn('[CONTEUDO_WEB_NAO_CONFIAVEL]', texto)
        self.assertNotIn('sk-canaryAAAA1111BBBB2222CCCC', texto)

    def test_privacidade_apos_navegacao_impede_observacao(self):
        p, proc, controle = self.preparar()
        p.leu_conteudo_web_externo = True
        controle._pagina_confiavel = True
        controle._pagina_url = 'https://exemplo.test/a'
        p.modo = 'privado'
        with self.assertRaises(nav.ErroNavegador):
            controle.observar()
        self.assertFalse(any(x[0] == 'Accessibility.getFullAXTree' for x in proc.canal.chamadas))

    def test_pagina_trocada_durante_observacao_nao_e_entregue(self):
        p, proc, controle = self.preparar()
        p.leu_conteudo_web_externo = True
        controle._pagina_confiavel = True
        controle._pagina_url = 'https://exemplo.test/a'
        entrou, liberar, resultados = threading.Event(), threading.Event(), []
        chamar = proc.canal.chamar
        def lenta(metodo, params=None, *, sessao=None):
            if metodo == 'Accessibility.getFullAXTree':
                entrou.set(); liberar.wait(2)
                return {'nodes': []}
            return chamar(metodo, params, sessao=sessao)
        def observar():
            try:
                controle.observar(); resultados.append('aceitou')
            except nav.ErroNavegador:
                resultados.append('bloqueou')
        try:
            with patch.object(proc.canal, 'chamar', side_effect=lenta):
                th = threading.Thread(target=observar, daemon=True); th.start()
                self.assertTrue(entrou.wait(1))
                controle.navegar('https://exemplo.test/a')
                liberar.set(); th.join(2)
                self.assertEqual(resultados, ['bloqueou'])
        finally:
            liberar.set()

    def test_navegacao_concorrente_e_observacao_sao_bloqueadas(self):
        p, proc, controle = self.preparar()
        entrou, liberar = threading.Event(), threading.Event()
        chamar = proc.canal.chamar
        def lenta(metodo, params=None, *, sessao=None):
            if metodo == 'Page.navigate':
                entrou.set(); liberar.wait(2)
                return {}
            return chamar(metodo, params, sessao=sessao)
        try:
            with patch.object(proc.canal, 'chamar', side_effect=lenta):
                th = threading.Thread(target=lambda: controle.navegar('https://exemplo.test/a'), daemon=True)
                th.start(); self.assertTrue(entrou.wait(1))
                with self.assertRaises(nav.ErroNavegador):
                    controle.navegar('https://exemplo.test/a')
                with self.assertRaises(nav.ErroNavegador):
                    controle.observar()
                liberar.set(); th.join(2)
                self.assertFalse(th.is_alive())
        finally:
            liberar.set()

    def test_alvo_adicional_fecha_processo_sem_retomar_worker(self):
        p, proc, controle = self.preparar()
        proc.canal.eventos.put({'method': 'Target.attachedToTarget', 'params': {'sessionId': 'worker'}})
        self.assertTrue(proc.fechado.wait(2))
        self.assertTrue(controle._parar.is_set())
        self.assertFalse(any(x[0] == 'Runtime.runIfWaitingForDebugger' for x in proc.canal.chamadas))

if __name__ == '__main__':
    unittest.main()
