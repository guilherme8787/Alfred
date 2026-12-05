#!/usr/bin/env python3
"""Controlador de backlog generalizado: outro repositório, outro pacote e outra
projeção de tarefas, num fixture git temporário. Sem IA."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CTL = [sys.executable, str(ROOT / 'backend' / 'esteiras' / 'alfred_backlog.py')]
GIT = ['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', '-c', 'commit.gpgsign=false']


def run(argv, cwd, ok=True):
    p = subprocess.run(argv, cwd=cwd, text=True, capture_output=True)
    if (p.returncode == 0) != ok:
        raise AssertionError(f'{argv}\n{p.stdout}\n{p.stderr}')
    return p.stdout + p.stderr


def manifest():
    teste = lambda i: ['python3', '-m', 'unittest', 'discover', '-s', 'tests', '-p', f'test_{i}.py']
    return {'schema_version': 1, 'implementation_root': 'app',
            'tasks': [
                {'id': 'APP-01', 'title': 'Soma', 'dependencies': [], 'task_file': 'APP-01.md', 'test_file': 'tests/test_app_01.py',
                 'ownership': ['calc.py', 'tests/test_app_01.py'], 'test_command': teste('app_01')},
                {'id': 'APP-02', 'title': 'Subtração', 'dependencies': ['APP-01'], 'task_file': 'APP-02.md', 'test_file': 'tests/test_app_02.py',
                 'ownership': ['sub.py', 'tests/test_app_02.py'], 'test_command': teste('app_02')}],
            'verification': {'full_suite': ['python3', '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*.py'],
                             'compile': ['python3', '-m', 'compileall', '-q', '.']}}


class Generico(unittest.TestCase):
    def test_outro_repositorio_ponta_a_ponta(self):
        with tempfile.TemporaryDirectory(prefix='backlog generico ') as td:
            repo = Path(td) / 'outro repo'
            (repo / 'plano/pacote').mkdir(parents=True)
            (repo / '.agents/roles').mkdir(parents=True)
            (repo / 'backlog.json').write_text(json.dumps(
                {'pacote': 'plano/pacote', 'tasks': 'plano/TAREFAS.md', 'papeis': {'APP': 'dev'}, 'copiar': []}))
            (repo / 'plano/pacote/manifest.yaml').write_text(json.dumps(manifest()))
            for i, t in (('APP-01', 'Implemente soma(a, b) em app/calc.py.'),
                         ('APP-02', 'Implemente sub(a, b) em app/sub.py.')):
                (repo / f'plano/pacote/{i}.md').write_text(f'# {i}\n\n{t}\n')
            (repo / 'plano/TAREFAS.md').write_text('- [ ] [APP-01] Soma\n- [ ] [APP-02] Subtração (depende: APP-01)\n')
            (repo / '.agents/roles/dev.md').write_text('# Papel dev\nImplemente com testes.\n')
            run(['git', 'init', '-q'], repo)
            run(GIT + ['add', '.'], repo)
            run(GIT + ['commit', '-qm', 'base'], repo)

            prompt = run(CTL + ['--repo', str(repo), 'iniciar'], ROOT)
            self.assertIn('Implemente somente APP-01', prompt)
            self.assertIn('Papel dev', prompt)
            self.assertIn('Implemente soma(a, b)', prompt)
            meta = json.loads((repo / '.alfred/active-run.json').read_text())
            clone = Path(meta['clone'])
            self.assertEqual((meta['pacote'], meta['tasks']), ('plano/pacote', 'plano/TAREFAS.md'))
            self.assertTrue((clone / 'plano/TAREFAS.md').is_file())

            app = clone / 'app'
            (app / 'tests').mkdir(parents=True)
            (app / 'calc.py').write_text('def soma(a, b):\n    return a + b\n')
            (app / 'tests/test_app_01.py').write_text(
                'import sys, unittest\nsys.path.insert(0, "..")\nsys.path.insert(0, ".")\nfrom calc import soma\n'
                'class T(unittest.TestCase):\n    def test_soma(self):\n        self.assertEqual(soma(2, 3), 5)\n')
            run(GIT + ['add', 'app'], clone)
            run(GIT + ['commit', '-qm', 'APP-01'], clone)
            run(CTL + ['--repo', str(repo), 'concluir', 'APP-01'], ROOT, ok=False)  # sem --accept-reviewed
            run(CTL + ['--repo', str(repo), 'concluir', 'APP-01', '--accept-reviewed'], ROOT)
            self.assertIn('- [x] [APP-01]', (clone / 'plano/TAREFAS.md').read_text())
            self.assertIn('- [ ] [APP-02]', (clone / 'plano/TAREFAS.md').read_text())
            st = json.loads(run(CTL + ['--repo', str(repo), 'status'], ROOT))
            self.assertEqual((st['done'], st['total'], st['ready']), (1, 2, ['APP-02']))

            # APP-02 fora do ownership é recusada pelo gate genérico
            self.assertIn('APP-02', run(CTL + ['--repo', str(repo), 'iniciar'], ROOT))
            (app / 'sub.py').write_text('def sub(a, b):\n    return a - b\n')
            (app / 'calc.py').write_text('def soma(a, b):\n    return b + a\n')
            (app / 'tests/test_app_02.py').write_text(
                'import sys, unittest\nsys.path.insert(0, ".")\nfrom sub import sub\n'
                'class T(unittest.TestCase):\n    def test_sub(self):\n        self.assertEqual(sub(5, 3), 2)\n')
            run(GIT + ['add', 'app'], clone)
            run(GIT + ['commit', '-qm', 'APP-02 invadindo APP-01'], clone)
            saida = run(CTL + ['--repo', str(repo), 'concluir', 'APP-02', '--accept-reviewed'], ROOT, ok=False)
            self.assertIn('Fora do ownership', saida)
            st = json.loads(run(CTL + ['--repo', str(repo), 'status'], ROOT))
            self.assertEqual((st['done'], st['active']), (1, 'APP-02'))

    def test_caminho_absoluto_recusado(self):
        with tempfile.TemporaryDirectory() as td:
            run(['git', 'init', '-q'], td)
            saida = run(CTL + ['--repo', td, '--tasks', '/etc/passwd', 'status'], ROOT, ok=False)
            self.assertIn('relativo', saida)


if __name__ == '__main__':
    unittest.main()
