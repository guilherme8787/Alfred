#!/usr/bin/env python3
"""Integration tests for portable bootstrap; isolated git fixtures, no AI calls."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
def run(argv,cwd,ok=True):
    p=subprocess.run(argv,cwd=cwd,text=True,capture_output=True)
    if (p.returncode==0)!=ok:raise AssertionError(f'{argv}\n{p.stdout}\n{p.stderr}')
    return p.stdout
class Bootstrap(unittest.TestCase):
    def test_bootstrap_resume_and_gates(self):
        with tempfile.TemporaryDirectory(prefix='alfred space ') as td:
            source=Path(td)/'source with spaces';source.mkdir()
            run(['git','init','-q'],source)
            run(['git','config','user.name','Fixture'],source);run(['git','config','user.email','fixture@example.invalid'],source)
            (source/'original.txt').write_text('base\n')
            run(['git','add','.'],source);run(['git','commit','-qm','base'],source)
            original_head=run(['git','rev-parse','HEAD'],source)
            for name in ['AGENTS.md','START.md','TASKS.md','executar-backlog.sh','tools','.agents','backlog','docs/BACKLOG-INTEGRATION.md','docs/ARQUITETURA-HARNESS.md','docs/REFUSAL-USER-CHOICE.md']:
                src=ROOT/name;dest=source/name;dest.parent.mkdir(parents=True,exist_ok=True)
                if src.is_dir():shutil.copytree(src,dest,ignore=shutil.ignore_patterns('__pycache__'))
                else:shutil.copy2(src,dest)
            (source/'private-untracked.txt').write_text('must not copy')
            (source/'original.txt').write_text('user work, preserve\n')
            script=['./executar-backlog.sh']
            self.assertIn('Nenhuma execução',run(script+['status'],source))
            prep=json.loads(run(script+['preparar'],source));clone=Path(prep['clone'])
            self.assertEqual(prep['ready'],['FND-01']);self.assertFalse((clone/'private-untracked.txt').exists())
            self.assertEqual((clone/'original.txt').read_text(),'base\n')
            self.assertEqual(run(['git','rev-parse','HEAD'],source),original_head)
            self.assertEqual((source/'original.txt').read_text(),'user work, preserve\n')
            first=run(script+['iniciar'],source);self.assertIn('Agente Fundação',first)
            resumed=run(script+['iniciar'],clone);self.assertIn('FND-01',resumed)
            self.assertEqual(json.loads(run(script+['status'],clone))['id'],prep['id'])
            run(script+['concluir','FND-01'],clone,False)
            run(script+['concluir','FND-01','--accept-reviewed'],clone,False)
            run(script+['pausar','FND-01','--reason','Retomar fixture e verificar import.'],clone)
            self.assertIn('Retomar fixture',run(script+['prompt'],clone))
            h=clone/'harness';(h/'src/harness').mkdir(parents=True);(h/'tests/unit').mkdir(parents=True)
            for f in ['src/harness/__init__.py','tests/__init__.py','tests/unit/__init__.py']:(h/f).write_text('')
            (h/'.gitignore').write_text('__pycache__/\n*.pyc\n')
            test=h/'tests/unit/test_fnd_01.py';test.write_text('import unittest\n')
            run(['git','add','harness'],clone);run(['git','-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','empty test'],clone)
            run(script+['concluir','FND-01','--accept-reviewed'],clone,False)
            test.write_text('import unittest\nclass Test(unittest.TestCase):\n def test_import(self):\n  import harness\n  self.assertIsNotNone(harness)\n')
            run(['git','add','harness'],clone);run(['git','-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','fixture test'],clone)
            run(script+['concluir','FND-01','--accept-reviewed'],clone)
            self.assertIn('- [x] [FND-01]',(clone/'TASKS.md').read_text())
            self.assertTrue((clone/'.alfred/checkpoints/FND-01.md').is_file())
            self.assertEqual(run(['git','status','--porcelain'],clone),'')
            # Repeat completion after bookkeeping is idempotent.
            head=run(['git','rev-parse','HEAD'],clone)
            run(script+['concluir','FND-01','--accept-reviewed'],clone)
            self.assertEqual(head,run(['git','rev-parse','HEAD'],clone))
            next_prompt=run(script+['iniciar'],source);self.assertIn('FND-05',next_prompt)
            self.assertEqual(json.loads(run(script+['status'],clone))['active'],'FND-05')
            # Refuse branch/history drift without mutating persisted state.
            state_path=Path(prep['state']);before=state_path.read_bytes()
            run(['git','switch','-c','wrong-branch'],clone)
            run(script+['iniciar'],clone,False)
            self.assertEqual(before,state_path.read_bytes())
            run(['git','switch',prep['branch']],clone)
            good_head=run(['git','rev-parse','HEAD'],clone).strip()
            run(['git','reset','--hard',prep['bootstrap_sha']],clone)
            run(script+['iniciar'],clone,False)
            self.assertEqual(before,state_path.read_bytes())
            run(['git','reset','--hard',good_head],clone)
            # Immutable package still verifies after state/checklist progress.
            run(['python3','backlog/harness-implementation/tools/verify_package.py'],clone)
if __name__=='__main__':unittest.main()
