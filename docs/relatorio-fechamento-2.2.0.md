# Relatório — fechamento 2.2.0 (licença, lacuna 3, N1, N3 e verificações)

Escopo: [`docs/brief-fechamento-2.2.0.md`](brief-fechamento-2.2.0.md). Decisões: `docs/decisoes-execucao.md`, itens
123–139. Data: 2026-12-06.

## Merges no `main` (push e CI verde, inclusive o job `pacote`)

| Merge | Item | CI |
|---|---|---|
| `586e669` | 1 — licença Apache-2.0 | vermelho: `test_raiz_minima` não conhecia `LICENSE`/`NOTICE` na raiz (corrigido no merge `7f154d6`) |
| `10cc82d` | 3 — desfazer cobre efeitos de comandos (N1) | vermelho pela mesma causa (o teste de estrutura ainda não corrigido) |
| `7f154d6` | 4 — classificador de recusa por padrão (N3) e redetecção (N5); correção do teste de estrutura | **verde**: backend, harness 3.10/3.12, app, pacote |
| `c09a260` | 2 e 5 — escrita vê o arquivo atual (achado da prova real); verificações; bandeja; README | **verde**: os 5 jobs |
| `4ba1de0` | versão 2.2.0 | **verde**: os 5 jobs |
| (este commit) | relatório e decisões finais | roda em todo push no `main` (decisão 134) |

Release: [**v2.2.0**](https://github.com/guilherme8787/Alfred/releases/tag/v2.2.0) (tag em `4ba1de0`, a mais recente) —
AppImage `285dbb78…a2616`, .deb `d13511af…a66cd`, `latest-linux.yml`, `SHA256SUMS`; não é rascunho. As notas da 2.1.2
apontam para a 2.2.0.

## Evidências por item

### 1. Licença (lacuna 21)

- `LICENSE`: texto oficial da Apache-2.0 — idêntico byte a byte a `/usr/share/common-licenses/Apache-2.0` (SHA-256
  `cfc7749b…3d30`), salvo o apêndice preenchido com `Copyright 2026 Guilherme`.
- README (seção "Licença"), tela Sobre (`sobre-licenca`) e `app/package.json` (`"license": "Apache-2.0"`).
- `NOTICE` com o copyright e os componentes de terceiros distribuídos; `THIRD_PARTY_LICENSES.txt` gerado no build
  (`app/build/licencas.mjs`: 19 pacotes npm que vão no pacote ou embutidos no renderer + CPython PSF) — os três vão
  dentro do AppImage e do .deb (conferido em `release-2.2.0/linux-unpacked/resources/`).
- Dependências distribuídas: electron-updater e árvore (MIT, ISC, BlueOak-1.0.0, Python-2.0), React/ReactDOM/
  scheduler (MIT), Electron (MIT) + Chromium (BSD e outras, arquivos próprios), CPython 3.12 (PSF-2.0), OpenSSL 3
  (Apache-2.0), SQLite, zlib, bzip2, xz, expat, ncurses, bootloader do PyInstaller (GPL-2.0 com exceção). **Único
  conflito: `libreadline.so.8` (GPL-3.0)**, embutido pelo módulo `readline`, que o Alfred não usa — o build passou a
  excluí-lo e a lib não está mais nos pacotes (0 arquivos `*readline*` no `linux-unpacked`).
- Teste: `teste_estrutura` exige o `LICENSE` Apache-2.0 com o copyright e o `NOTICE`, e continua proibindo qualquer
  outro `LICENSE`/`COPYING`, banco, `.env` e `alfred.conf`.

### 2. Lacuna 3 — agente, skills e supervisora com IA real

Perfil temporário, padrão de fábrica (sem `harness.json`), CLIs reais atrás de um calço que registra cada execução
e o prompt. Repositório de teste `calc` (git) com `src/util.py`, `test_util.py` e a skill `.agents/skills/estilo-python`.

| Prova | Resultado |
|---|---|
| **Agente no Livre com Claude real** | turno `agente` no Livre: plano de 2 passos (escrever `src/util.py` + `python3 -m unittest -q`), **0 aprovações pedidas**, arquivo editado direto na pasta, testes rodados na pasta (exit 1, ver achado), US$ 0,0598 em 2 chamadas. "Desfaz isso": `src/util.py` voltou ao original e os `__pycache__` criados pelos testes saíram; `git status` limpo; a conversa disse o que ficou de fora |
| **Achado** | o executor reescreveu `util.py` só com `multiplica` e apagou `soma` — o pedido de "conteúdo completo" não mostrava o arquivo atual. **Corrigido na causa** (a escrita leva o conteúdo atual dos alvos; `test_escrita_ve_o_conteudo_atual_do_arquivo`). A re-execução real da escrita corrigida não coube no teto |
| **Codex real** | turno de revisão (consulta, destino `codex`) com o diff recolhível do turno anterior (artefato `a2648089…`): "O diff remove `soma`, quebrando imports e chamadas existentes; preserve-a e adicione `multiplica` separadamente. / O relato indica testes com `exit 1`…" — achou o defeito real. Custo desconhecido (o Codex não informa) |
| **Skill real** | `estilo-python` habilitada e fixada na conversa; entrou no turno do trabalhador da supervisora com destino `claude`: uso registrado (`skill_uso`: destino `claude`, motivo `fixada_conversa`, SHA-256 `1eaf8200…`), proveniência `.agents/skills/estilo-python/SKILL.md`; no prompt real, `<skill name="estilo-python" source="… @ 1eaf820040c3" kind="skill" authority="none">` e a linha de precedência do harness; a entrega seguiu o estilo (tipagem e docstring em português) — dado, nunca autorização |
| **Supervisora real** | trabalhador Claude real (US$ 0,0122), juiz **local** (`ministral-3:bench-32k`, outro modelo): rodada 1 julgada e registrada, os 3 critérios com `ok` e motivo (iterativa, `ValueError` para negativo, docstring) → `concluida`. Retrabalho não aconteceu (aprovou na primeira); `max_rodadas=1` por causa do teto |

Uma primeira tentativa da supervisora foi interrompida pelo meu roteiro (pausa e encerramento antes do julgamento) e
refeita — registrado na decisão 139.

### 3. N1 — ponto de retorno cobre efeitos de comandos

- Com git: árvore da pasta num índice temporário (`GIT_INDEX_FILE` + `git add -A` + `write-tree`) antes de cada
  comando do agente, e a árvore depois dele; o desfazer grava de volta o que mudou e apaga o que surgiu. Índice, árvore
  de trabalho, ramos e refs da pessoa intocados (`for-each-ref` e `HEAD` iguais no teste). Preferido a
  `git stash create`, que não cobre arquivos não rastreados.
- Sem git: cópia com limite de **200 MiB / 20.000 arquivos** (pastas de dependências fora); cópia parcial avisada.
- O desfazer diz o que ficou de fora: efeitos fora da pasta, ignorados pelo `.gitignore`, cópia parcial.
- Testes (`N1DesfazerComandos`): com git, um comando apaga `src/util.py` e um gerador reescreve `test_util.py` e cria
  `novo.txt` — "desfaz isso" restaura os dois e apaga o novo, e um arquivo não rastreado da pessoa fica; sem git, o
  mesmo pela cópia; cópia parcial avisa e não finge que restaurou. A interface mostra "Desfazer" também em turno que só
  rodou comandos.

### 4. N3 — classificador de recusa ligado por padrão

- Sem `harness.json` e com modelo local (mesmo critério dos destinos de recusa), `refusal_detector` liga com esse
  modelo no escopo `suspicious_only` (só consulta o modelo quando a heurística suspeita).
- Sem modelo local: como antes (incerta, resposta visível, saídas discretas). Com `harness.json`: vale o configurado.
- Opções: "Classificador de recusa — Ligado com o modelo local X" ou "Desligado: motivo", interruptor
  (`app.classificador_recusa`).
- Testes (`N3ClassificadorPadrao`, 4): soft confirmada sem `harness.json` (fake) cai como `soft` com a saída local;
  resposta normal não chama o classificador; um toque desliga (volta a `incerta`); sem modelo local continua incerta;
  com `harness.json` nada liga sozinho. T10 passo 3 liga/desliga pela tela.
- Prova local real: com `ministral-3:bench-32k` como classificador e um CLI falso devolvendo uma evasiva, o turno caiu
  como `soft` (evidência `semantic_refusal`) em 9 s com as saídas `codex-cli` e `local`; a resposta normal passou direto.

### 5. Verificações menores

- **Ambiente dos comandos**: `teste_ambiente_comandos` — `test_caminho_equilibrado_comando_do_agente`,
  `test_caminho_terminal_do_livre`, `test_caminho_terminal_do_protegido_sandbox` (o `ContainerSandbox` real com um
  motor falso: só `PATH` no ambiente do motor, nenhum `-e/--env`, `--network=none`, `--cap-drop=ALL`) e
  `test_caminho_esteira` (lista fechada `PATH/HOME/LANG/GIT_*`). Nenhum caminho escapava; nada a corrigir.
- **Listagem de pasta**: exclusões documentadas em `docs/arquitetura.md`; `ListagemDaPasta` cobre `.env`,
  `.env.producao`, `*.pem`, `*.key`, `id_rsa`, `id_ed25519.pub`, `.netrc`, `credentials.json`, `secrets.yaml` e uma
  pasta que contém os dados do Alfred (`.config/Alfred`); o turno mostra "N nome(s) enviados, M fora" com os motivos.
- **CI em commit de documentação**: o `712d794` não rodou porque o gatilho tinha filtro de caminho; agora todo push
  no `main` roda (decisão 134).
- **N5**: o modelo local padrão é redetectado ao abrir as Opções e ao gravar a configuração, sem reiniciar
  (`test_sem_modelo_local_continua_incerta` troca os modelos do Ollama falso e vê a mudança).

### Acréscimo do operador

- Bandeja: só a silhueta branca do ícone, derivada de `docs/logo.svg` (fundo removido, `>_` vazado), 16–48 px, com
  manifesto ligado ao SHA-256 do logo e teste de estrutura.
- README: instalação pelo terminal (download, checksum, AppImage ou .deb, extras opcionais) e "Executar localmente".
- App executado localmente ao final (seção Smoke).

## Testes

| Suíte | Testes | Resultado |
|---|---|---|
| backend (`tests/`) | 224 | OK (local e no CI) |
| — `teste_alfred` 100 · `teste_fase_s` 28 · `teste_harness_http` 17 · `teste_conversas` 13 · `teste_app` 12 · `teste_agente` 9 · `teste_estrutura` 8 · `teste_hardening` 6 · `teste_supervisao` 6 · `teste_custo` 5 · `teste_gaps_b` 5 · `teste_rag` 5 · `teste_ambiente_comandos` 4 · `teste_chaves` 2 · `teste_esteiras` 2 · `teste_skills` 2 | 224 | |
| harness (`harness/tests`) | 371 | OK, 8 skips de E2E opt-in |
| **Total unitários/funcionais** | **595** (224 + 371) | baseline de 580 + 15 novos |
| T10 (Electron, fakes) | 10 passos | OK (inclui o interruptor do classificador) |
| T11 (AppImage e .deb 2.2.0 extraídos, `PATH` vazio) | 10 + 10 | OK |
| auto-update local 2.1.2 → 2.2.0 | 2 cenários | OK (adulterado recusado; atualizado e conferido) |
| auto-update real pelo GitHub | 2 | OK: v2.1.2 publicada → 2.2.0 e v2.0.0 publicada → 2.2.0, ambos com o SHA-256 publicado (`285dbb78…a2616`) |

## Smoke real (teto 10 no acumulado)

| # | Destino | Finalidade | Custo |
|---|---|---|---|
| 1–3 | Claude CLI, Codex CLI, Ollama `dolphin-mistral` | smoke do B5 (fases anteriores) | US$ 0,0213 · desconhecido · US$ 0 |
| 4–5 | Claude CLI; Ollama `dolphin-mistral` | fase conversacional | US$ 0,0240 · US$ 0 |
| 6 | Claude CLI 2.1.332 | planejador do turno de agente no Livre | US$ 0,0598 (6+7 juntos) |
| 7 | Claude CLI 2.1.332 | executor (escrita de `src/util.py`) | (acima) |
| 8 | Codex CLI 0.164.0 | revisão do diff recolhível | desconhecido |
| 9 | Claude CLI 2.1.332 | trabalhador da supervisora — interrompida antes do julgamento (decisão 139) | US$ 0,0169 |
| 10 | Claude CLI 2.1.332 | trabalhador da supervisora com a skill fixada | US$ 0,0122 |

Teto: **10 de 10**. As sondagens de capacidade `claude --help` e `codex exec --help` (sem modelo) foram registradas e
não contam. A chamada 5 foi a um runtime local, contada no teto antigo por regra daquela fase.

Runtimes locais (fora do teto): Ollama `ministral-3:bench-32k` como juiz da supervisora (2 julgamentos: 1 interrompido
e 1 aprovado) e como classificador de recusa na prova do N3 (1 classificação, US$ 0).

## Lacunas e pontas soltas

| # | Lacuna | Estado |
|---|---|---|
| 1 | Sandbox real | fechada (Fase S) |
| 2 | RAG com embedding real | fechada (Fase S) |
| 3 | Agente, skills e supervisora sem IA real | **fechada com prova real** (agente Claude no Livre, revisão Codex, skill, supervisora com juiz local). Resíduo: a re-execução real da escrita corrigida (decisão 138) e o retrabalho real da supervisora não couberam no teto — cobertos por testes com fakes; pendência do operador se quiser ampliar o teto em 2–3 chamadas |
| 4 | Teste intermitente | fechada (Fase S) |
| 5 | Busca vetorial | fechada (Fase S) |
| 6 | Manifesto sem assinatura própria | **aceita pelo operador** por ora: confiança = TLS do GitHub + SHA-512 |
| 7 | Pasta de release apagada | fechada (Fase S) |
| 8 | `.deb` não instalado no sistema | pendência do operador: `sudo apt install ./Alfred-2.2.0-amd64.deb` numa máquina limpa |
| 9 | PR não executado | inalterada (decisão 65) |
| 10 | Memória automática por marcadores | inalterada (baixa) |
| 11 | Tokens estimados | inalterada (baixa) |
| 12 | Seleção de skills por termos | inalterada (baixa); a prova real mostrou o efeito ("função" × "Funções" não casou) — fixar a skill na conversa resolve |
| 13 | Reservas e tickets | fechada (Fase S) |
| 14 | Juiz = trabalhador no modo privado | inalterada no modo privado; no normal, o juiz local é outro modelo (provado) |
| 15 | Esteiras exigem `python3` | inalterada (baixa) |
| 16 | CI sem pacote | fechada (Fase S) |
| 17 | Expurgo de comandos | fechada (Fase S) |
| 18 | Ruído de threads | fechada (Fase S) |
| 19 | Estado do Ollama | fechada (Fase S) |
| 20 | Ícone da bandeja | **ícone trocado** pela silhueta branca (pedido do operador); conferência visual numa bandeja real do Ubuntu continua com o operador |
| 21 | LICENSE | **fechada**: Apache-2.0 |
| N1 | Desfazer sem efeitos de comando | **fechada com teste** |
| N2 | Livre roda com as permissões da pessoa | aceita por desenho (D8) |
| N3 | Soft refuse exige classificador | **fechada com teste** (e prova local real) |
| N4 | Ação × consulta por heurística | inalterada (baixa) |
| N5 | Modelo local detectado só na subida | **fechada** (redetecção sem reiniciar) |
| N6 | Picos de consulta sob carga | inalterada (baixa) |
| N7 | Equilibrado e aviso sem passo no T10 | inalterada (cobertos no backend) |
| N8 | `ConnectionResetError` no servidor de teste | inalterada (baixa) |

Lacunas novas desta rodada:

| # | Severidade | Item | O que falta |
|---|---|---|---|
| R1 | baixa | O checkpoint git roda `git add -A` num índice temporário antes de **cada** comando do agente: em repositório muito grande isso custa tempo | checkpoint por turno em vez de por comando, se o uso mostrar lentidão |
| R2 | baixa | Os objetos do checkpoint ficam soltos no `.git` da pessoa até o `gc` (incluindo conteúdo de arquivos não ignorados, como um `.env` sem `.gitignore`) | aceitável (é o próprio repositório local); documentado na decisão 127 |
| R3 | baixa | Tags deixaram de disparar o CI (decisão 134); a release é empacotada e provada localmente, e o `main` roda o `pacote` | disparo manual do workflow numa tag, se quiser |
| R4 | baixa | Redetectar o modelo local recria as dependências do harness (só quando algo mudou); uma reserva de memória em curso nesse instante seria refeita | aceitável (evento raro) |

Nada desta lista está declarado como pronto além do que diz "fechada".
