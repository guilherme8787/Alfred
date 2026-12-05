<p align="center">
  <img src="docs/logo.svg" alt="Alfred" width="160">
</p>

<h1 align="center">Alfred</h1>

<p align="center">
  <b>Um ambiente conversacional local para trabalhar com as suas IAs.</b><br>
  Projetos agrupam conversas, contexto, memória, esteiras e artefatos. O Alfred monta o
  contexto de cada conversa, guarda tudo na sua máquina e executa em modo agente usando
  as IAs que você já tem — Claude CLI, Codex e modelos locais.
</p>

---

## O que é

O Alfred é um app de desktop para Ubuntu. Cada pessoa tem a sua instalação e os seus dados
locais: não há servidor compartilhado, contas ou telemetria.

- **Projetos e conversas.** A tela inicial lista os projetos; conversas sem projeto ficam em
  "Avulsas". A conversa é central e limpa: a sua mensagem à direita, a resposta do Alfred em texto
  e o trabalho de cada turno numa linha que se abre em evidências.
- **Diretórios alvo.** Cada conversa diz quais pastas fazem parte do contexto dela — principal
  (trabalho), leitura ou referência — com padrões de inclusão e indexação. Nada fora delas entra no
  contexto, na busca ou no sandbox.
- **Contexto à vista.** Cada turno mostra o "contexto usado": fontes com citação `arquivo:linha`,
  o que ficou de fora e por quê, e o orçamento de tokens. O snapshot é reproduzível.
- **Seguro por padrão.** Leitura, análise e sandbox são automáticos; escrita em repositório só numa
  worktree da conversa e com diff aprovado; aplicar no seu diretório e qualquer efeito externo pedem
  aprovação a cada vez.
- **Você escolhe após uma recusa.** Se uma IA recusa, o Alfred não troca de destino sozinho: a
  decisão aparece na conversa, com o envio externo e o custo à vista.

## Instalar

Baixe da [página de releases](https://github.com/guilherme8787/Alfred/releases/latest) e confira o
checksum:

```bash
sha256sum -c SHA256SUMS --ignore-missing
```

- **AppImage** (atualiza sozinho):
  ```bash
  chmod +x Alfred-*-x86_64.AppImage
  ./Alfred-*-x86_64.AppImage
  ```
  Sem `libfuse2` no sistema, rode com `--appimage-extract-and-run`.
- **.deb** (atualização manual, baixando o pacote novo):
  ```bash
  sudo apt install ./Alfred-*-amd64.deb
  alfred
  ```

O app traz o backend dentro (não precisa de Python no sistema) e não instala nada por conta própria:
CLIs (`claude`, `codex`), Ollama/LM Studio/vLLM, Docker/Podman e imagens de sandbox são seus. O que
faltar aparece como aviso claro, com o comando sugerido para copiar.

## Primeiro uso

1. O onboarding detecta CLIs (versão e login), runtimes locais, GPU e sandbox; pergunta o modo
   (normal, privado, offline), os destinos permitidos para "Consultar outra IA" e o orçamento diário
   e por conversa — pular significa sem teto, com aviso permanente.
2. Em **Projetos → Novo projeto**, aponte uma pasta ou repositório. O Alfred detecta git, instruções
   (`AGENTS.md`, `ALFRED.md`, `CLAUDE.md`), `TASKS.md` e skills, e **pergunta** se pode indexar texto e
   código (respeitando `.gitignore`; arquivos de segredo nunca entram). Nada é instalado ou executado.
3. **Nova conversa** (`Ctrl+N`): escolha o projeto e o modo — **Local** (lê, analisa e roda no
   sandbox; não escreve) ou **Worktree** (escreve numa worktree git da conversa). O modo fica fixo.

## Conversas

- **Composer:** chips dos diretórios alvo ("Definir diretórios"), anexos, preset, modelo (automático,
  local, Claude, Codex — troca por turno sem perder o contexto), permissão (perguntar antes de
  escrever, agente com plano aprovado, só conversar) e o selo **envio externo** sempre que o turno pode
  sair da máquina. `Enter` envia, `Shift+Enter` quebra linha, `/` mostra comandos:
  `/lembrar`, `/decisao`, `/esquecer`, `/memoria`, `/handoff`.
- **Painel direito:** **Contexto** (diretórios editáveis, skills, contexto usado e prévia), **Diff**
  (trechos com preparar/reverter, commit, aplicar no principal e PR — todos sob aprovação),
  **Arquivos** (fontes e artefatos versionados com hash) e **Terminal** (no sandbox, sem rede, com a
  cópia do diretório principal ou da worktree).
- **Memória:** fatos e decisões com fonte (turno, papel, linha) — gravados por linhas como
  `Decisão: …`, pelos comandos e pelas decisões após recusa —, sempre visíveis em **Contexto e
  memória**, editáveis e apagáveis. Apagar tira do contexto na hora. Turnos antigos são compactados
  num resumo rolante; decisões sobrevivem à compactação.
- **Busca:** FTS5 local em conversas, memória, fontes e artefatos, por projeto ou global.

## Agente

Com a permissão "agente com plano aprovado", o turno vira um plano de passos (ler, analisar, sandbox,
escrever, esteira, externo) executado por papéis (planejador, executor, revisor) com pacotes de
contexto compactos. Você aprova o plano "uma vez" ou "nesta conversa"; cada diff de escrita aparece
na conversa antes de virar commit no ramo `alfred/<conversa>`. Aplicar no seu diretório e efeitos
externos (como abrir PR) pedem aprovação toda vez — e o Alfred não executa efeitos externos: aprovado,
mostra os comandos. As permissões por projeto (ler fontes, executar sandbox, iniciar esteira, escrever
na worktree, aplicar diff) ficam na página do projeto.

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
- Modo **privado** ou **offline**: só modelos locais respondem, em todas as rotas.
- Sandbox sempre com rede desligada, sem privilégio e sem socket do Docker; só a aprovação é
  configurável. Sem sandbox, nada roda no seu sistema — aparece o aviso com o comando para preparar.
- Custo desconhecido aparece como desconhecido, nunca como zero.
- Segredos nunca entram em memória, snapshot de contexto, índice de busca ou catálogo de skills.

Detalhes em [`docs/arquitetura.md`](docs/arquitetura.md); decisões em
[`docs/decisoes-execucao.md`](docs/decisoes-execucao.md).

## Compilar

```bash
# backend e harness (só biblioteca padrão)
python3 -m unittest discover -s tests -p 'teste_*.py'
(cd harness && PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_*.py')

# app
cd app
npm ci
npm run typecheck && npm run build
npm run smoke       # T10: smoke do Electron com CLIs e Ollama falsos
npm run icones      # regenera os ícones a partir de docs/logo.svg (sem redesenho)
npm run dist        # renderer + sidecar PyInstaller + AppImage e .deb em app/release/
```

Estrutura: `app/` (Electron), `backend/` (API local, projetos, contexto, agente, skills, RAG,
supervisora, esteiras), `harness/` (roteador, validadores, sandbox, recusa → escolha), `tests/`, `docs/`.
A API local é um detalhe interno do app.

Sem licença definida ainda (decisão pendente do operador).
