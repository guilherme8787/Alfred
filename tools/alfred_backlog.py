#!/usr/bin/env python3
"""Bootstrap portável de papéis Markdown e execução serial em clone local."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
ROOT = Path(__file__).resolve().parents[1]
PACKAGE = 'backlog/harness-implementation'
ROLE = {'FND':'foundation','FRT':'frontier','HWD':'hardware','RTM':'runtimes','EXC':'execution','VAL':'validation','ORC':'orchestration','QLT':'quality'}
COPY = ['AGENTS.md','START.md','TASKS.md','executar-backlog.sh','tools/alfred_backlog.py',
        'tools/test_alfred_backlog.py','.agents',PACKAGE,'docs/BACKLOG-INTEGRATION.md',
        'docs/ARQUITETURA-HARNESS.md','docs/REFUSAL-USER-CHOICE.md']
def command(args, cwd, capture=True):
    r = subprocess.run(args, cwd=cwd, text=True, stdout=subprocess.PIPE if capture else None,
                       stderr=subprocess.PIPE if capture else None, timeout=600)
    if r.returncode:
        raise RuntimeError(f'Comando falhou ({r.returncode}): {args}\n{(r.stderr or r.stdout or "")[-3000:]}')
    return (r.stdout or '').strip()
def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.state-', dir=path.parent)
    try:
        with os.fdopen(fd,'w') as f: json.dump(data,f,ensure_ascii=False,indent=2);f.write('\n')
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
def metadata():
    local=ROOT/'.git/alfred-run.json'
    pointer=local if local.exists() else ROOT/'.alfred/active-run.json'
    return json.loads(pointer.read_text()) if pointer.exists() else None
def backend(meta, action, task=None, capture=True):
    clone=Path(meta['clone'])
    argv=[sys.executable,str(clone/PACKAGE/'tools/backlog.py'),action]
    if task: argv.append(task)
    argv+=['--repo',str(clone),'--state',meta['state']]
    return command(argv,clone,capture)
def load_state(meta):
    p=Path(meta['state'])
    return json.loads(p.read_text()) if p.exists() else {'schema_version':1,'tasks':{},'active':None}
def git_commit(clone, files, message):
    command(['git','add','--',*files],clone)
    if command(['git','diff','--cached','--name-only'],clone):
        command(['git','-c','user.name=Alfred Backlog','-c','user.email=alfred-backlog@localhost',
                 '-c','commit.gpgsign=false','commit','-m',message],clone)
def prepare():
    if metadata():return metadata()
    command([sys.executable,str(ROOT/PACKAGE/'tools/verify_package.py')],ROOT)
    if Path(command(['git','rev-parse','--show-toplevel'],ROOT)).resolve()!=ROOT:
        raise RuntimeError('Executar da instalação na raiz git.')
    rid=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    run=ROOT/'.alfred/runs'/rid
    run.mkdir(parents=True,mode=0o700)
    clone=run/'workspace'
    command(['git','clone','--local','--no-hardlinks',str(ROOT),str(clone)],ROOT)
    command(['git','switch','-c','esteira/'+rid],clone)
    copied=[]
    for name in COPY:
        src=ROOT/name;dest=clone/name
        if not src.exists():continue
        if src.is_symlink():raise RuntimeError('Arquivo de planejamento não pode ser symlink: '+name)
        dest.parent.mkdir(parents=True,exist_ok=True)
        if src.is_dir(): shutil.copytree(src,dest,dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__'))
        else:shutil.copy2(src,dest)
        copied.append(name)
    ignore=clone/'.gitignore'
    content=ignore.read_text() if ignore.exists() else ''
    for entry in ['.alfred/runs/','.alfred/active-run.json','.alfred/prepare.lock','__pycache__/']:
        if entry not in content.splitlines():content+='\n'+entry+'\n'
    ignore.write_text(content)
    git_commit(clone,copied+['.gitignore'],'chore(backlog): snapshot do planejamento e agentes')
    meta={'id':rid,'source':str(ROOT),'clone':str(clone),'state':str(run/'state.json'),'branch':'esteira/'+rid,
          'bootstrap_sha':command(['git','rev-parse','HEAD'],clone)}
    atomic(clone/'.git/alfred-run.json',meta)
    atomic(ROOT/'.alfred/active-run.json',meta)
    atomic(Path(meta['state']),{'schema_version':1,'tasks':{},'active':None})
    return meta
def sync(meta):
    """Bookkeeping after successful gates; safe to retry after process interruption."""
    clone=Path(meta['clone']);s=load_state(meta)
    if s.get('active'):return
    done={i:v for i,v in s['tasks'].items() if v['status']=='done'}
    text=(clone/PACKAGE/'TASKS.md').read_text()
    for i in done:text=text.replace('- [ ] ['+i+']','- [x] ['+i+']')
    pending=[i for i,v in done.items() if not v.get('bookkeeping_sha')]
    if not pending:return
    allowed={'TASKS.md'}|{f'.alfred/checkpoints/{i}.md' for i in pending}
    changed=command(['git','status','--porcelain','--untracked-files=all'],clone).splitlines()
    if any(line[3:] not in allowed for line in changed):
        raise RuntimeError('Árvore alterada fora do bookkeeping. Revisar antes de retomar.')
    (clone/'TASKS.md').write_text(text)
    for i in pending:
        v=done[i];p=clone/f'.alfred/checkpoints/{i}.md';p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(f'# {i} — concluída\n\nBase: {v["base"]}\n\nImplementação: {v["head"]}\n\nCritérios semânticos revisados pelo executor antes do gate.\n\nGates: '+json.dumps(v['verification'],ensure_ascii=False)+'\n\nResultado: integrada na execução serial; sem deploy.\n')
    git_commit(clone,sorted(allowed),'chore(backlog): registrar '+', '.join(pending))
    sha=command(['git','rev-parse','HEAD'],clone)
    for i in pending:s['tasks'][i]['bookkeeping_sha']=sha
    atomic(Path(meta['state']),s)
def reconcile(meta):
    """Reject history/branch drift before trusting persisted completion state."""
    clone=Path(meta['clone'])
    actual=command(['git','branch','--show-current'],clone)
    if actual!=meta['branch']:
        raise RuntimeError('Branch divergente da execução: '+actual+'. Retorne à branch registrada; estado preservado.')
    state=load_state(meta)
    refs=[meta['bootstrap_sha']]
    for task in state['tasks'].values():
        if task.get('base'):refs.append(task['base'])
        if task.get('status')=='done':
            refs.append(task['head'])
            if task.get('bookkeeping_sha'):refs.append(task['bookkeeping_sha'])
    for sha in set(refs):
        command(['git','merge-base','--is-ancestor',sha,'HEAD'],clone)

def status(meta):
    result=json.loads(backend(meta,'ready'))
    print(json.dumps({**meta,**result},ensure_ascii=False,indent=2))
def prompt(meta, task=None):
    s=load_state(meta);i=task or s.get('active')
    if not i or i!=s.get('active'):raise RuntimeError('Nenhuma tarefa ativa correspondente. Use iniciar.')
    clone=Path(meta['clone'])
    print(f'CLONE DE IMPLEMENTAÇÃO: {clone}\nBRANCH: {meta["branch"]}\nESTADO: {meta["state"]}\n')
    print((clone/'AGENTS.md').read_text())
    print((clone/f'.agents/roles/{ROLE[i[:3]]}.md').read_text())
    checkpoints=Path(meta['state']).parent/'checkpoints'/f'{i}.md'
    if checkpoints.exists():print('\nCHECKPOINT DE RETOMADA\n'+checkpoints.read_text())
    print(backend(meta,'prompt',i))
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['preparar','iniciar','status','prompt','concluir','pausar'])
    p.add_argument('id',nargs='?');p.add_argument('--reason');p.add_argument('--accept-reviewed',action='store_true')
    a=p.parse_args()
    # A lock shared by commands from the source and from its execution clone.
    meta=metadata();lockroot=Path(meta['source']) if meta else ROOT
    lockpath=lockroot/'.alfred/prepare.lock';lockpath.parent.mkdir(parents=True,exist_ok=True)
    with lockpath.open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError('Outro comando do coordenador está em execução.')
        meta=metadata()
        if not meta and a.action not in ['preparar','iniciar']:
            print('Nenhuma execução preparada. Use ./executar-backlog.sh iniciar.');return
        meta=meta or prepare()
        if not Path(meta['clone']).is_dir():raise RuntimeError('Clone da execução ausente; recuperar estado, não recriar silenciosamente.')
        reconcile(meta)
        if a.action in ['preparar','iniciar']:sync(meta)
        if a.action in ['preparar','status']:status(meta);return
        if a.action=='iniciar':
            ready=json.loads(backend(meta,'ready'))
            if not ready['active']:
                if not ready['ready']:status(meta);return
                backend(meta,'claim',ready['ready'][0])
            prompt(meta);return
        if a.action=='prompt':prompt(meta,a.id);return
        s=load_state(meta)
        if not a.id:raise RuntimeError('ID obrigatório.')
        if a.action=='pausar':
            if s.get('active')!=a.id or not a.reason:raise RuntimeError('Exige tarefa ativa e --reason com condição de retomada.')
            cp=Path(meta['state']).parent/'checkpoints'/f'{a.id}.md';cp.parent.mkdir(parents=True,exist_ok=True)
            cp.write_text(f'# {a.id} — retomada\n\n{a.reason}\n\nSHA atual: '+command(['git','rev-parse','HEAD'],Path(meta['clone']))+'\n')
            os.chmod(cp,0o600);print('Checkpoint salvo; tarefa continua ativa. Use iniciar para retomar.');return
        if a.action=='concluir':
            if not a.accept_reviewed:raise RuntimeError('Revise os critérios específicos e passe --accept-reviewed para registrar essa revisão.')
            if s['tasks'].get(a.id,{}).get('status')!='done':backend(meta,'complete',a.id,capture=False)
            sync(meta);status(meta)
if __name__=='__main__':
    try:main()
    except (RuntimeError,OSError,ValueError,subprocess.TimeoutExpired) as e:
        print(str(e),file=sys.stderr);sys.exit(1)
