import os
import select
import subprocess
import sys
import threading
import time
from teste_conversas import BaseConversas
import alfred
import alfred_projetos as ap


class TravaTaintProcessos(BaseConversas):
    def test_outro_processo_aguarda_trava_antes_de_marcar(self):
        self.sobe()
        _, conversa, _ = self.pedir('POST', '/v1/conversas', {})
        e = self.ponte.estudio
        codigo = ('import sys,alfred,alfred_projetos; m=alfred.Memoria(sys.argv[1]); '
                  'e=alfred_projetos.Estudio(m); print("pronto",flush=True); '
                  'e.marcar_taint_navegador(sys.argv[2],"local"); m.fechar()')
        with e.trava_taint_navegador:
            p = subprocess.Popen([sys.executable, '-c', codigo, self.db, conversa['id']],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 env={**os.environ, 'PYTHONPATH': os.path.abspath('backend')})
            self.addCleanup(lambda: p.poll() is None and p.kill())
            self.assertTrue(select.select([p.stdout], [], [], 5)[0], 'processo filho não iniciou')
            self.assertEqual(p.stdout.readline().strip(), 'pronto')
            time.sleep(.2)
            self.assertIsNone(p.poll())
            self.assertFalse(e.taint_navegador(conversa['id'])['local'])
        _, err = p.communicate(timeout=5)
        self.assertEqual(p.returncode, 0, err)
        self.assertTrue(e.taint_navegador(conversa['id'])['local'])

    def test_duas_conexoes_na_mesma_instancia_serializam(self):
        self.sobe()
        _, conversa, _ = self.pedir('POST', '/v1/conversas', {})
        e = self.ponte.estudio
        memoria = alfred.Memoria(self.db)
        self.addCleanup(memoria.fechar)
        outro = ap.Estudio(memoria)
        concluiu = threading.Event()
        def marcar():
            outro.marcar_taint_navegador(conversa['id'], 'local')
            concluiu.set()
        with e.trava_taint_navegador:
            thread = threading.Thread(target=marcar)
            thread.start()
            self.assertFalse(concluiu.wait(.2))
        thread.join(3)
        self.assertTrue(concluiu.is_set())
        self.assertTrue(e.taint_navegador(conversa['id'])['local'])

    def test_troca_da_trava_por_link_fecha_acesso(self):
        self.sobe()
        _, conversa, _ = self.pedir('POST', '/v1/conversas', {})
        e = self.ponte.estudio
        caminho = e.trava_taint_navegador.caminho
        alvo = os.path.join(self.dados, 'alvo')
        with open(alvo, 'w') as f:
            f.write('intacto')
        os.unlink(caminho)
        os.symlink(alvo, caminho)
        with self.assertRaises(OSError):
            e.marcar_taint_navegador(conversa['id'], 'local')
        with open(alvo) as f:
            self.assertEqual(f.read(), 'intacto')

    def test_trava_ocupada_por_outro_processo_tem_prazo(self):
        self.sobe()
        self.pedir('POST', '/v1/conversas', {})
        trava = self.ponte.estudio.trava_taint_navegador
        codigo = """import sys, alfred_trava
t = alfred_trava.trava_do_banco(sys.argv[1])
t.PRAZO_S = .2
try:
    with t:
        pass
except TimeoutError:
    print('tempo esgotado')
"""
        with trava:
            r = subprocess.run([sys.executable, '-c', codigo, self.db], capture_output=True,
                               text=True, timeout=3,
                               env={**os.environ, 'PYTHONPATH': os.path.abspath('backend')})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), 'tempo esgotado')

    def test_trava_e_liberada_se_o_outro_processo_terminar(self):
        self.sobe()
        self.pedir('POST', '/v1/conversas', {})
        trava = self.ponte.estudio.trava_taint_navegador
        codigo = '''import sys, time, alfred_trava
t = alfred_trava.trava_do_banco(sys.argv[1])
with t:
    print('travado', flush=True)
    time.sleep(60)
'''
        p = subprocess.Popen([sys.executable, '-c', codigo, self.db], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True,
                             env={**os.environ, 'PYTHONPATH': os.path.abspath('backend')})
        self.addCleanup(lambda: p.poll() is None and p.kill())
        self.assertTrue(select.select([p.stdout], [], [], 5)[0])
        self.assertEqual(p.stdout.readline().strip(), 'travado')
        p.terminate()
        p.communicate(timeout=3)
        inicio = time.monotonic()
        with trava:
            pass
        self.assertLess(time.monotonic() - inicio, 2)
