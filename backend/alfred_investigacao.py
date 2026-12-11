"""Coleta limitada de evidências locais para consultas analíticas, sem escrita na pasta."""
import os
import re
import shlex
import time

import alfred_atalhos as atalhos
import alfred_fontes as fontes
from alfred_projetos import Erro, limpar

MAX_PASSOS = 4
RE_ARQUIVO = re.compile(r'(?<![\w/])([\w.-]+(?:/[\w.-]+)*\.[A-Za-z0-9]{1,10})(?![\w/])')
RE_COMANDO = re.compile(r'`([^`\n]{1,300})`')
COMANDOS = {'ls', 'cat', 'head', 'wc'}
OPCOES = {'-a', '-l', '-1', '-n', '-c', '--'}


def validar_comando(texto, arquivos):
    try:
        argv = shlex.split(texto)
    except ValueError:
        raise Erro(400, 'comando de consulta inválido') from None
    if not argv or len(argv) > 32 or argv[0] not in COMANDOS or not atalhos.comando_de_consulta(argv):
        raise Erro(403, 'somente comandos de consulta seguros são permitidos', 'permission_error')
    for a in argv[1:]:
        if a.startswith('-'):
            if a not in OPCOES:
                raise Erro(403, 'opção de comando não permitida', 'permission_error')
        elif not (a.isdigit() or (a == '.' and argv[0] == 'ls') or a in arquivos):
            raise Erro(403, 'comando só acessa evidências copiadas para o sandbox', 'permission_error')
    return argv


def coletar(estudio, conv, pedido, harness, recuperar=None):
    """Devolve passos, fontes e dados, sempre limitados a diretórios autorizados."""
    dirs = [d for d in conv['diretorios'] if d.get('incluido', True)
            and fontes.raiz_valida(d['caminho'], estudio.proibidos)]
    passos, evidencias, arquivos, avisos = [], [], {}, []
    candidatos = list(dict.fromkeys(RE_ARQUIVO.findall(pedido)))[:MAX_PASSOS]
    comando = next((m.group(1) for m in RE_COMANDO.finditer(pedido) if ' ' in m.group(1)), None)
    # Uma busca e um comando também contam como passos, quando solicitados.
    reserva = int(bool(dirs)) + int(bool(comando))
    for rel in candidatos[:max(0, MAX_PASSOS - reserva)]:
        if rel.startswith('/') or '..' in rel.split('/') or fontes.eh_segredo(rel):
            raise Erro(403, 'arquivo fora da pasta ou sensível', 'permission_error')
        for d in dirs:
            if not fontes.casa_globs(rel, d.get('globs')):
                continue
            texto = fontes.ler_texto(d['caminho'], rel)
            if texto is None:
                continue
            texto = limpar(texto)[0]
            linhas = texto.splitlines()[:120]
            corpo = '\n'.join(f'{i}: {linha}' for i, linha in enumerate(linhas, 1))[:12000]
            arquivos[rel] = texto.encode('utf-8')
            passos.append({'tipo': 'ler', 'arquivo': rel})
            evidencias.append({'referencia': f'{rel}:1', 'texto': corpo})
            break
    if dirs and len(passos) < MAX_PASSOS:
        raizes = [d['caminho'] for d in dirs]
        if recuperar is not None:
            trechos, _ = recuperar(conv['escopo'], raizes, pedido, limite=3)
        else:
            trechos = estudio.trechos_relevantes(conv['escopo'], raizes, pedido, limite=3)
        passos.append({'tipo': 'busca', 'resultados': len(trechos)})
        for t in trechos:
            d = next((d for d in dirs if d['caminho'] == t['raiz']), None)
            if d is None or fontes.eh_segredo(t['arquivo']) or not fontes.casa_globs(t['arquivo'], d.get('globs')):
                continue
            atual = fontes.ler_texto(t['raiz'], t['arquivo'])
            if atual is None:
                continue
            linhas = atual.splitlines()
            inicio, fim = int(t['linha_ini']), int(t['linha_fim'])
            if inicio < 1 or inicio > len(linhas) or fim < inicio:
                continue
            corpo = '\n'.join(f'{i}: {linha}' for i, linha in enumerate(linhas[inicio - 1:fim], inicio))[:12000]
            evidencias.append({'referencia': f"{t['arquivo']}:{inicio}", 'texto': limpar(corpo)[0]})
    if comando and len(passos) < MAX_PASSOS:
        argv = validar_comando(comando, arquivos)
        sandbox, problema = harness._sandbox()
        if problema is not None:
            passos.append({'tipo': 'comando', 'estado': 'indisponivel'})
            avisos.append('O comando não foi executado: sandbox indisponível.')
        else:
            from harness.contracts.protocols import CancelToken
            resultado = sandbox.run(argv, arquivos, deadline=time.monotonic() + 30, cancel=CancelToken())
            saida = limpar((resultado.stdout or '') + '\n' + (resultado.stderr or ''))[0][:6000]
            comando_real = shlex.join(argv)
            passos.append({'tipo': 'comando', 'comando': comando_real, 'exit': resultado.exit_code})
            evidencias.append({'referencia': f'saída de {comando_real} (exit {resultado.exit_code})', 'texto': saida})
    return {'passos': passos, 'evidencias': evidencias, 'avisos': avisos}


RE_CITACAO = re.compile(r"(?<![\w/.-])([\w.-]+(?:/[\w.-]+)*\.[A-Za-z0-9]{1,10}):(\d+)(?:-(\d+))?(?![\d-])")


def conferir_citacoes(resposta, itens):
    """Só aceita referências de linhas efetivamente incluídas no snapshot; não julga o conteúdo semântico."""
    permitidas = {}
    comandos = []
    for item in itens:
        fonte = item.get('fonte', {})
        if not fonte.get('investigacao'):
            continue
        ref = fonte.get('referencia', '')
        m = RE_CITACAO.fullmatch(ref)
        if m:
            linhas = {int(n) for n in re.findall(r'(?m)^(\d+):', item.get('texto', ''))}
            permitidas.setdefault(m.group(1), set()).update(linhas)
        elif ref.startswith('saída de '):
            comandos.append(ref)
    citacoes = RE_CITACAO.findall(resposta or '')
    for arq, inicio, fim in citacoes:
        try:
            primeiro, ultimo = int(inicio), int(fim or inicio)
        except ValueError:
            return False
        linhas = permitidas.get(arq, set())
        if primeiro > ultimo or ultimo - primeiro + 1 > len(linhas) or not all(
                n in linhas for n in range(primeiro, ultimo + 1)):
            return False
    return bool(citacoes or any(ref in (resposta or '') for ref in comandos))
