#!/usr/bin/env python3
"""Offline package verifier; Python standard library only."""
from pathlib import Path
import hashlib, json, re, sys
ROOT=Path(__file__).resolve().parents[1]
def verify(root=ROOT):
 errors=[]
 def check(condition,message):
  if not condition: errors.append(message)
 checksum=root/'SHA256SUMS'
 if not checksum.exists(): raise ValueError('SHA256SUMS ausente')
 entries={}
 for line in checksum.read_text().splitlines():
  digest, name=line.split('  ',1)
  p=Path(name)
  check(not p.is_absolute() and '..' not in p.parts,'caminho inseguro: '+name)
  check(name not in entries,'checksum duplicado: '+name)
  entries[name]=digest
  if p.is_absolute() or '..' in p.parts: continue
  f=root/p
  check(f.is_file() and not f.is_symlink(),'arquivo ausente/symlink: '+name)
  if f.is_file(): check(hashlib.sha256(f.read_bytes()).hexdigest()==digest,'hash: '+name)
 actual={p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file() and p.name!='SHA256SUMS' and '__pycache__' not in p.parts}
 check(actual==set(entries),'inventário SHA256 divergente')
 m=json.loads((root/'manifest.yaml').read_text()); tasks=m['tasks']; ids=[t['id'] for t in tasks]; byid={t['id']:t for t in tasks}
 check(len(tasks)==40 and len(set(ids))==40,'exigir 40 IDs únicos')
 check(len(m['epics'])==8 and set(t['epic'] for t in tasks)==set(m['epics']),'exigir 8 épicos')
 check(m['policy']['automatic_fallback_on_policy_refusal'] is False,'fallback por política proibido')
 for t in tasks:
  check(set(t['dependencies'])<=set(ids),'dependência desconhecida: '+t['id'])
  check(len(t['dependencies'])==len(set(t['dependencies'])),'dependência duplicada: '+t['id'])
  check(t['id'] not in t['dependencies'],'auto dependência: '+t['id'])
  check((root/t['task_file']).is_file(),'Markdown ausente: '+t['id'])
  check(bool(t['ownership']) and bool(t['test_cases']) and bool(t['acceptance_criteria']),'tarefa incompleta: '+t['id'])
  for f in t['ownership']: check(not Path(f).is_absolute() and '..' not in Path(f).parts,'ownership inseguro')
 done=[]
 while len(done)<len(ids):
  ready=[i for i in ids if i not in done and set(byid[i]['dependencies'])<=set(done)]
  if not ready: errors.append('DAG contém ciclo ou dependência ausente');break
  done+=ready
 ancestors=set(); stack=['QLT-04']
 while stack:
  i=stack.pop()
  if i in ancestors or i not in byid:continue
  ancestors.add(i);stack+=byid[i]['dependencies']
 check(ancestors==set(ids),'gate final não alcança todas as tarefas')
 checklist=(root/'TASKS.md').read_text()
 found=re.findall(r'^- \[ \] \[([A-Z]+-\d+)\]',checklist,re.M)
 check(set(found)==set(ids) and len(found)==40,'TASKS diverge do manifesto')
 for t in tasks:
  line=next((l for l in checklist.splitlines() if l.startswith('- [ ] ['+t['id']+']')), '')
  match=re.search(r'\(depende: ([^)]+)\)',line)
  deps=[d.strip() for d in match.group(1).split(',')] if match else []
  check(deps==t['dependencies'],'dependências TASKS divergentes: '+t['id'])
  check(t['task_file'] in line,'caminho TASKS divergente: '+t['id'])
 # All local Markdown links must resolve; code/path text isn't a link.
 for f in root.rglob('*.md'):
  for target in re.findall(r'\]\(([^)]+)\)',f.read_text()):
   if '://' in target or target.startswith('#'):continue
   check((f.parent/target.split('#')[0]).exists(),f'link quebrado: {f.name}: {target}')
 if errors: raise ValueError('\n'.join(errors))
 return {'files_checked':len(entries),'epics':8,'tasks':40,'dag':'acyclic','final_gate_ancestors':len(ancestors),'integrity':'passed'}
if __name__=='__main__':
 try: print(json.dumps(verify(),ensure_ascii=False,indent=2))
 except (ValueError,KeyError,OSError) as e: print(str(e),file=sys.stderr);sys.exit(1)
