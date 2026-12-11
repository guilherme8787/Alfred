<p align="center">
  <img src="docs/logo.svg" alt="Alfred" width="160">
</p>

<h1 align="center">Alfred</h1>

<p align="center">
  <b>Abra, converse, peça.</b><br>
  O Alfred trabalha na sua pasta com as IAs que você já tem — Claude CLI, Codex e modelos locais —:
  lê, edita, roda comandos e testes, e guarda um ponto de retorno antes de mexer em qualquer arquivo.
</p>

---

## O que é

O Alfred é um app de desktop para Ubuntu, no espírito do Codex, do Claude Code e do OpenCode: você abre
o app e já está numa conversa, com o cursor na caixa "O que vamos fazer?". Não há cadastro, servidor
compartilhado, conta nem telemetria; tudo fica na sua máquina.

- **Conversa primeiro.** Nada de onboarding, projeto ou pasta antes da primeira mensagem. A conversa
  nasce na última pasta usada (na primeira vez, na sua pasta pessoal) e a pasta troca a qualquer
  momento — pelo botão da pasta no topo ou dizendo "troca a pasta para ~/meu-projeto".
- **Faz de verdade.** No modo **Livre** (o padrão), o Alfred executa direto na pasta: lê, cria e edita
  arquivos, roda comandos e testes, usa Claude, Codex ou o modelo local no automático — sem pedir
  aprovação. O diff e a saída dos comandos ficam recolhidos em cada turno; **Desfazer** (ou "desfaz
  isso") volta os arquivos ao ponto de retorno.
- **Proteção contra acidente, não contra você.** Um comando destrutivo óbvio fora da pasta (apagar
  árvore, formatar disco, `rm -rf` fora dela) pede uma confirmação, mesmo no Livre.
- **Recusa resolvida ali mesmo.** Se uma IA recusa — de forma direta ou com uma resposta evasiva —, o
  Alfred explica em uma frase e oferece: responder com o modelo local, trocar de modelo, reformular ou
  manter assim. A escolha responde no mesmo fio, com o mesmo contexto.
- **O resto é descoberta.** Tudo o que existia continua lá, atrás de **Opções** e **Detalhes**, e o
  Alfred sugere um recurso quando ele ajuda — uma vez, sem insistir.

## Modos

| Modo | O que faz |
|---|---|
| **Livre** (padrão) | Executa direto na pasta, sem aprovações, sem sandbox obrigatório; ponto de retorno antes de editar. |
| **Equilibrado** | Pergunta antes de escrever arquivos e antes de efeitos externos; leitura e comandos de consulta (`ls`, `git status`, `grep`…) são automáticos. |
| **Protegido** | Sandbox isolado (rede desligada, sem privilégio), escrita só numa worktree git com diff aprovado e aprovações inline. |

Troque pelo menu **Opções → Modo**, com `/modo protegido` ou dizendo "muda para o modo equilibrado".
Vale na hora e fica registrado na conversa. Conversas criadas na versão 2.0 continuam no modo
Protegido, com as permissões que você tinha configurado.

## Instalar

Ubuntu 22.04 ou mais novo, x86_64. Baixe a versão mais recente da
[página de releases](https://github.com/guilherme8787/Alfred/releases/latest) — ou pelo terminal — e confira o checksum:

```bash
mkdir -p ~/Aplicativos/alfred && cd ~/Aplicativos/alfred
V=$(curl -s https://api.github.com/repos/guilherme8787/Alfred/releases/latest | sed -n 's/.*"tag_name": *"v\([^"]*\)".*/\1/p')
for f in Alfred-$V-x86_64.AppImage Alfred-$V-amd64.deb SHA256SUMS; do
  curl -LO "https://github.com/guilherme8787/Alfred/releases/download/v$V/$f"
done
sha256sum -c SHA256SUMS --ignore-missing      # tem de dizer SUCESSO/OK para cada arquivo
```

Escolha um dos dois pacotes:

- **AppImage** (recomendado; atualiza sozinho ao sair, conferindo o SHA-512):
  ```bash
  chmod +x Alfred-*-x86_64.AppImage
  ./Alfred-*-x86_64.AppImage
  ```
  Sem `libfuse2` no sistema, rode com `./Alfred-*-x86_64.AppImage --appimage-extract-and-run` (ou instale com
  `sudo apt install libfuse2`).
- **.deb** (atualização manual, baixando o pacote novo):
  ```bash
  sudo apt install ./Alfred-*-amd64.deb
  alfred
  ```

O app traz o backend dentro (não precisa de Python no sistema) e não instala nada por conta própria:
CLIs (`claude`, `codex`), Ollama/LM Studio/vLLM, Docker/Podman e imagens de sandbox são seus. O que
faltar aparece como aviso claro, com o comando sugerido para copiar. Os dados ficam em `~/.config/Alfred`.

Opcional, para aproveitar tudo:

```bash
# Claude CLI e/ou Codex CLI já instalados e com login (o Alfred usa os seus)
ollama pull qwen2.5:7b            # um modelo local: fallback, "Só local" e classificador de recusa
ollama pull nomic-embed-text      # embeddings para o RAG (busca por significado)
docker pull python:3.12-slim      # imagem do sandbox (modo Protegido ou sandbox ligado)
```

## Primeiro uso

Abra o Alfred e escreva. As sugestões tocáveis da tela inicial são um bom começo ("Explique o que tem
nesta pasta", "Rode os testes e me diga o que falhou"). Escolha outra pasta pelo botão no topo da
conversa. Para guardar memória, índice e conversas juntos, diga "transforma isso num projeto" — os
**Projetos** ficam na barra lateral, com as conversas de cada um, e a página do projeto mostra
diretórios, permissões, índice e esteiras.

O assistente de configuração antigo continua disponível em **Opções → Assistente de configuração**,
mas não é obrigatório: Claude e Codex funcionam se os CLIs estiverem instalados e com login; o modelo
local funciona se houver um Ollama com algum modelo.

## Opções

O botão **Opções** (`Ctrl+,`) reúne tudo, já nos padrões liberados, com controles de verdade:

- **Modelo:** Automático, Claude, Codex ou Só local (o estado do modelo local aparece ali).
- **Modo:** Livre, Equilibrado ou Protegido. **Sandbox:** desligado por padrão; ligar é um toque.
- **Custo:** o gasto do dia sempre à vista; teto diário ou por conversa só se você quiser.
- **Skills e agentes**, **RAG** (por projeto) e **IA supervisora** (ligar e escolher o juiz).
- **Pastas e projetos:** diretórios alvo, memória, artefatos, esteiras, decisões, histórico,
  diagnóstico — as telas completas de antes.

Os mesmos ajustes funcionam como atalhos no chat, com o mesmo registro: `/pasta`, `/modelo`, `/modo`,
`/sandbox`, `/skills`, `/rag`, `/supervisora`, `/projeto`, `/custo`, `/desfazer` — ou em português
corrido: "usa o modelo local", "liga o sandbox", "desfaz isso".

## Detalhes da conversa

O botão **Detalhes** abre o painel com **Contexto** (diretórios alvo, skills, o contexto usado em cada
turno com citação `arquivo:linha` e a prévia), **Diff** (no modo Protegido: trechos, commit, aplicar no
principal e PR, sob aprovação), **Arquivos** (fontes e artefatos com hash) e **Terminal** (na pasta, ou
no sandbox se ligado). A **memória** guarda fatos e decisões com fonte — `/lembrar`, `/fato`, `/decisao`, linhas
como `Decisão: …` — e um resumo rolante; a **busca** é FTS5 local, por projeto ou global.
Use `/esquecer <id>` para apagar uma memória.

## Agente

Quando o pedido é para agir ("crie…", "corrija…", "rode os testes…"), o turno vira um plano curto de
passos (ler, analisar, comando, escrever, esteira, externo) executado por papéis (planejador,
executor, revisor). No Livre o plano roda direto; no Equilibrado o Alfred pergunta antes de escrever;
no Protegido o plano é aprovado, a escrita vai para a worktree `alfred/<conversa>` com diff aprovado e
os comandos rodam no sandbox. "Negar" configurado num projeto vale em qualquer modo.

## Skills e agentes locais

O Alfred cataloga `AGENTS.md`, `ALFRED.md`, `.agents/` e pastas com `SKILL.md` dos diretórios alvo,
com proveniência (caminho e SHA-256). Instruções do repositório entram habilitadas; skills nascem
desabilitadas e, se o arquivo mudar depois de habilitado, voltam para revisão. A cada turno entram as
instruções do projeto, as skills fixadas e até duas relevantes, no formato de cada IA (bloco
`<skill>` para o Claude, seção para o Codex, versão compacta para o modelo local). Precedência:
segurança do harness > projeto > conversa > skill. Skill é dado, nunca autorização: não troca modelo,
modo, preset ou orçamento, e scripts dela só rodam dentro do sandbox.

## RAG local

Com o consentimento de indexação, a busca de trechos é FTS5. Ligando **embeddings** no projeto
(desligados por padrão), o Alfred usa um modelo de embedding que já esteja no seu Ollama, LM Studio ou
vLLM local — nunca baixa nada —, guarda os vetores no SQLite e faz busca híbrida (FTS5 + similaridade)
com citação `arquivo:linha`. A reindexação é incremental por hash. Sem modelo de embedding, a busca
continua por FTS5 e o motivo aparece no projeto, no diagnóstico e no contexto usado.

## IA supervisora

**Supervisionar** (na conversa) delega um objetivo a uma IA trabalhadora com critérios de aceite. Um
juiz — de modelo diferente quando houver — avalia cada entrega contra os critérios; o julgamento fica
registrado por rodada. Reprovou: retrabalho com o feedback específico (e troca de trabalhador depois de
duas reprovações). Rodadas, chamadas e custo têm limites e o orçamento é o da conversa; esgotou, a
decisão volta para você. Dá para pausar, intervir com orientação e retomar com mais rodadas.

## Segurança e privacidade

- Tudo fica em `~/.config/Alfred`: configuração, banco SQLite (0600), estado do harness, worktrees e
  backups (com backup automático antes de cada migração de esquema).
- O backend escuta só em `127.0.0.1`, numa porta efêmera, com token gerado por instalação e guardado
  cifrado pelo cofre do sistema. A interface nunca vê o token; ela só alcança uma lista fixa de rotas.
- Modo **privado** ou **offline** (Opções → Configurações → Modo): só modelos locais respondem, em todas
  as rotas. Na conversa, "Só local" é um destino — escolha por conversa, não um cadeado.
- Quando ligado (ou no modo Protegido), o sandbox tem sempre rede desligada, nenhum privilégio e nenhum
  socket do Docker; nada disso é configurável.
- Custo desconhecido aparece como desconhecido, nunca como zero.
- Segredos nunca entram em memória, snapshot de contexto, índice de busca ou catálogo de skills.

Detalhes em [`docs/arquitetura.md`](docs/arquitetura.md); decisões em
[`docs/decisoes-execucao.md`](docs/decisoes-execucao.md).

## Executar localmente (a partir do código)

Pré-requisitos: `git`, Python 3.10+ (3.12 recomendado; o backend só usa a biblioteca padrão) e Node.js 22 com `npm`.

```bash
git clone https://github.com/guilherme8787/Alfred.git
cd Alfred/app
npm ci                 # dependências do app (lockfile)
npm start              # compila main, preload e interface e abre o Alfred (o backend roda com o seu python3)
```

Em desenvolvimento o app usa o `python3` do sistema para o serviço local (`backend/alfred.py`); o perfil fica em
`~/.config/Alfred`, como no app instalado. Para gerar os pacotes iguais aos da release:

```bash
cd app
npm run dist           # interface + sidecar PyInstaller + AppImage e .deb em app/release/
./test/t11.sh          # o smoke T11 nos pacotes extraídos, com PATH vazio (sem Python do sistema)
```

## Testes

```bash
# backend e harness (só biblioteca padrão)
python3 -m unittest discover -s tests -p 'teste_*.py'
(cd harness && PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_*.py')

# app
cd app
npm ci
npm run typecheck && npm run build
npm run smoke       # T10: smoke do Electron com CLIs e Ollama falsos
npm run icones      # regenera os ícones (e a silhueta da bandeja) a partir de docs/logo.svg
```

Estrutura: `app/` (Electron), `backend/` (API local, projetos, contexto, agente, skills, RAG,
supervisora, esteiras), `harness/` (roteador, validadores, sandbox, recusa → escolha), `tests/`, `docs/`.
A API local é um detalhe interno do app.

## Licença

Apache License 2.0 — veja [`LICENSE`](LICENSE). Copyright 2026 Guilherme. Componentes de terceiros e as licenças
deles: [`NOTICE`](NOTICE) (e `THIRD_PARTY_LICENSES.txt` dentro dos pacotes).
