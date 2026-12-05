#!/usr/bin/env python3
"""Gate serial genérico para qualquer pacote de backlog (manifest.yaml em JSON).

Mesmo contrato do gate do pacote harness (ready, claim, prompt, complete,
retry), sem nada fixo no código: a raiz de implementação vem de
``implementation_root`` do manifesto, o total é o número de tarefas e o
arquivo de teste obrigatório vem de ``test_file`` da tarefa (padrão
``tests/unit/test_<id>.py`` dentro da raiz). Não chama modelos.
"""
import argparse, fnmatch, json, os, re, subprocess, sys, tempfile
from pathlib import Path


def run(argv, cwd, env=None):
    r = subprocess.run(argv, cwd=cwd, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       timeout=600)
    if r.returncode:
        raise ValueError(f'Falha ({r.returncode}): {argv}\n{r.stdout[-4000:]}')
    return r.stdout.strip()


def save(p, s):
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.backlog-', dir=p.parent)
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(s, f, ensure_ascii=False, indent=2)
            f.write('\n')
        os.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['ready', 'claim', 'prompt', 'complete', 'retry'])
    p.add_argument('id', nargs='?')
    p.add_argument('--package', type=Path, required=True, help='pasta com manifest.yaml')
    p.add_argument('--repo', type=Path)
    p.add_argument('--state', type=Path, required=True)
    p.add_argument('--reason')
    a = p.parse_args()
    pkg = a.package.resolve()
    M = json.loads((pkg / 'manifest.yaml').read_text())
    tasks = {t['id']: t for t in M['tasks']}
    impl = (M.get('implementation_root') or '.').strip('/') or '.'
    state = a.state.resolve()
    if state.is_relative_to(pkg):
        raise ValueError('Estado deve ficar fora do pacote.')
    s = json.loads(state.read_text()) if state.exists() else {'schema_version': 1, 'tasks': {}, 'active': None}
    done = {i for i, v in s['tasks'].items() if v['status'] == 'done'}
    ready = [i for i, t in tasks.items() if i not in done and set(t.get('dependencies', [])) <= done]
    if a.action == 'ready':
        print(json.dumps({'active': s['active'], 'ready': ready, 'done': len(done), 'total': len(tasks)}, indent=2))
        return
    if a.id not in tasks:
        raise ValueError('ID desconhecido')
    t = tasks[a.id]
    if a.action == 'retry':
        if s['active'] != a.id or not a.reason:
            raise ValueError('Exige tarefa ativa e --reason com mudança material.')
        s['tasks'][a.id]['status'] = 'pending'
        s['tasks'][a.id].setdefault('retry_reasons', []).append(a.reason)
        s['active'] = None
        save(state, s)
        return
    if a.repo is None:
        raise ValueError('--repo obrigatório')
    repo = a.repo.resolve()
    if Path(run(['git', 'rev-parse', '--show-toplevel'], repo)).resolve() != repo:
        raise ValueError('--repo deve apontar para raiz git')
    if state.is_relative_to(repo):
        raise ValueError('Estado deve ficar fora do clone.')
    if s.get('repo') and s['repo'] != str(repo):
        raise ValueError('Estado pertence a outro clone.')
    if a.action == 'claim':
        if s['active']:
            raise ValueError('Já há tarefa ativa; controlador é serial.')
        if a.id not in ready:
            raise ValueError('Dependências incompletas ou tarefa já concluída.')
        if run(['git', 'status', '--porcelain'], repo):
            raise ValueError('Árvore deve estar limpa ao iniciar.')
        prior = s['tasks'].get(a.id, {})
        s['repo'] = str(repo)
        s['active'] = a.id
        s['tasks'][a.id] = {**prior, 'status': 'active',
                            'base': prior.get('base') or run(['git', 'rev-parse', 'HEAD'], repo)}
        save(state, s)
        print('Tarefa ativa: ' + a.id)
        return
    if s['active'] != a.id:
        raise ValueError('Primeiro executar claim desta tarefa.')
    if a.action == 'prompt':
        print(f'Implemente somente {a.id} no clone {repo}, raiz {impl}/. Não implemente outras tarefas. '
              'Teste e crie commit antes de concluir. Estado e controle pertencem ao executor externo.\n')
        for f in M.get('prompt_files', []) + [t['task_file']]:
            if (pkg / f).is_file():
                print('\n--- ' + f + ' ---\n' + (pkg / f).read_text())
        return
    if run(['git', 'status', '--porcelain'], repo):
        raise ValueError('Commitar mudanças e limpar arquivos temporários primeiro.')
    base = s['tasks'][a.id]['base']
    head = run(['git', 'rev-parse', 'HEAD'], repo)
    if base == head:
        raise ValueError('Nenhum commit desde claim.')
    run(['git', 'merge-base', '--is-ancestor', base, head], repo)
    changed = run(['git', 'diff', '--name-only', base, head], repo).splitlines()
    if not changed:
        raise ValueError('Sem alterações de arquivos.')
    prefix = '' if impl == '.' else impl + '/'
    patterns = [prefix + x for x in t['ownership']]
    outside = [f for f in changed if not any(fnmatch.fnmatchcase(f, x) for x in patterns)]
    if outside:
        raise ValueError('Fora do ownership: ' + ', '.join(outside))
    cwd = repo / impl
    testfile = t.get('test_file') or 'tests/unit/test_' + a.id.lower().replace('-', '_') + '.py'
    if not (cwd / testfile).is_file():
        raise ValueError('Teste obrigatório ausente: ' + testfile)
    env = dict(os.environ)
    if (cwd / 'src').is_dir():
        env['PYTHONPATH'] = str(cwd / 'src')
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    ver = M.get('verification', {})
    results = []
    for cmd in [t['test_command'], ver.get('full_suite'), ver.get('compile')]:
        if not cmd:
            continue
        output = run(cmd, cwd, env)
        if 'unittest' in cmd and not re.search(r'Ran [1-9][0-9]* tests?', output):
            raise ValueError('Suite sem testes executados.')
        if 'unittest' in cmd and re.search(r'OK \(skipped=([0-9]+)\)', output):
            total = int(re.search(r'Ran ([0-9]+) tests?', output).group(1))
            if total == int(re.search(r'skipped=([0-9]+)', output).group(1)):
                raise ValueError('Suite composta apenas por skips.')
        count = re.search(r'Ran ([0-9]+) tests?', output)
        results.append({'argv': cmd, 'exit_code': 0, 'tests': int(count.group(1)) if count else None})
    run(['git', 'diff', '--check', base, head], repo)
    if run(['git', 'status', '--porcelain'], repo):
        raise ValueError('Verificação alterou árvore; revisar antes de concluir.')
    s['tasks'][a.id].update(status='done', head=head, verification=results)
    s['active'] = None
    save(state, s)
    print(json.dumps({'completed': a.id, 'head': head, 'gates': results}, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.TimeoutExpired) as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
