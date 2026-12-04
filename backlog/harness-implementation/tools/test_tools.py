from pathlib import Path
import tempfile, subprocess, json, shutil, hashlib, os, importlib.util
P=Path(__file__).resolve().parents[1]
def hashes(p):
 (p/'SHA256SUMS').write_text(''.join(hashlib.sha256(f.read_bytes()).hexdigest()+'  '+f.relative_to(p).as_posix()+'\n' for f in sorted(p.rglob('*')) if f.is_file() and f.name!='SHA256SUMS' and '__pycache__' not in f.parts))
def cmd(args,cwd=None,ok=True):
 r=subprocess.run(args,cwd=cwd,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
 assert (r.returncode==0)==ok,(args,r.stdout)
 return r.stdout
results=[]
results.append(('package_consistency',json.loads(cmd(['python3',str(P/'tools/verify_package.py')]))))
with tempfile.TemporaryDirectory() as temp:
 d=Path(temp);copy=d/'package';shutil.copytree(P,copy)
 (copy/'README.md').write_text('tampered\n')
 cmd(['python3',str(copy/'tools/verify_package.py')],ok=False);results.append(('tampered_file_rejected',True))
 m=json.loads((copy/'manifest.yaml').read_text());m['tasks'][0]['dependencies']=['QLT-04'];(copy/'manifest.yaml').write_text(json.dumps(m));hashes(copy)
 cmd(['python3',str(copy/'tools/verify_package.py')],ok=False);results.append(('cycle_rejected_after_rehash',True))
 repo=d/'repo';repo.mkdir();state=d/'state.json'
 cmd(['git','init','-q',str(repo)])
 for k,v in [('user.name','Backlog Test'),('user.email','backlog-test@example.invalid')]:cmd(['git','config',k,v],repo)
 (repo/'initial.txt').write_text('fixture\n');cmd(['git','add','.'],repo);cmd(['git','commit','-qm','fixture'],repo)
 tool=['python3',str(P/'tools/backlog.py')]
 args=['--repo',str(repo),'--state',str(state)]
 ready=json.loads(cmd(tool+['ready','--state',str(state)]));assert ready['ready']==['FND-01'];results.append(('only_foundation_initially_ready',True))
 cmd(tool+['claim','ORC-05']+args,ok=False);results.append(('unmet_dependency_rejected',True))
 cmd(tool+['claim','FND-01']+args)
 prompt=cmd(tool+['prompt','FND-01']+args);assert 'Contratos 1.1' in prompt and 'FND-01' in prompt
 cmd(tool+['complete','FND-01']+args,ok=False);results.append(('no_commit_rejected',True))
 h=repo/'harness';(h/'src/harness').mkdir(parents=True);(h/'tests/unit').mkdir(parents=True)
 (h/'src/harness/__init__.py').write_text('')
 for f in ['tests/__init__.py','tests/unit/__init__.py']:(h/f).write_text('')
 (h/'.gitignore').write_text('__pycache__/\n*.pyc\n')
 (h/'tests/unit/test_fnd_01.py').write_text('import unittest\nclass Smoke(unittest.TestCase):\n def test_ok(self):\n  self.assertEqual(1, 2)\n')
 cmd(['git','add','.'],repo);cmd(['git','commit','-qm','fixture failing test'],repo)
 cmd(tool+['complete','FND-01']+args,ok=False);assert json.loads(state.read_text())['tasks']['FND-01']['status']=='active';results.append(('failed_test_not_completed',True))
 (h/'tests/unit/test_fnd_01.py').write_text('import unittest\nclass Smoke(unittest.TestCase):\n def test_import(self):\n  import harness\n  self.assertIsNotNone(harness)\n')
 cmd(['git','add','.'],repo);cmd(['git','commit','-qm','fixture passing test'],repo)
 cmd(tool+['complete','FND-01']+args);assert json.loads(state.read_text())['tasks']['FND-01']['status']=='done';results.append(('committed_passing_fixture_completed',True))
 ready=json.loads(cmd(tool+['ready','--state',str(state)]));assert ready['ready']==['FND-05'];results.append(('dependency_unlock',True))
print(json.dumps(results,ensure_ascii=False,indent=2))
