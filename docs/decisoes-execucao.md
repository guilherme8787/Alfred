# Decisões de execução (Alfred definitivo)

Decisões menores tomadas durante a execução autônoma, pelo critério: segurança e privacidade →
preservar dados e compatibilidade → local antes de externo → consistência com o código existente.

| # | Bloco | Decisão | Motivo |
|---|---|---|---|
| 1 | B0 | Ajustes A1–A5 registrados na seção 0 do blueprint, que prevalece sobre o texto antigo | evitar reescrever o documento inteiro e manter o histórico da aprovação |
| 2 | B0 | Novos gaps numerados G25–G28; G16 removido (não há UI servida pelo alfred) | o critério de pronto pede G01–G28 |
| 3 | B4/B5 | Build com Node 22.20 do nvm já instalado; o Node 16 do sistema não é alterado | Vite e electron-builder atuais exigem Node ≥ 18 |
| 4 | B1 | Não havia histórico SQLite em uso (`~/.local/share/alfred/alfred.db` ausente; nenhum `alfred.db` em ~/.local, ~/.config ou no repositório): nada a copiar. Backup/restauração entra no app (B4) | preservar dados quando existirem |
| 5 | B1 | Varredura do histórico inteiro do `main` (103 commits): só canários de teste e placeholders de documentação; nenhum arquivo sensível já versionado | repo público |
| 6 | B1 | Token obrigatório no processo: sem `ALFRED_TOKEN`, o `main()` gera e persiste em `~/.config/alfred/token` (0600). Testes que montam o `Handler` direto continuam sem token | "token obrigatório sempre" sem apagar testes |
| 7 | B1 | `Host` precisa ser localhost/127.0.0.1/::1 ou um host de `--addr`; pedido sem `Host` é recusado | DNS rebinding |
| 8 | B1 | Qualquer `Origin` é recusada, salvo `ALFRED_ORIGENS` (vazio por padrão); o Electron chama pelo processo principal, sem `Origin` | não há UI em navegador |
| 9 | B1 | POST sem `Content-Type: application/json` = 415 (inclusive rotas antigas) | CSRF por formulário |
| 10 | B1 | Bind fora do loopback exige `--permitir-rede`; o teste antigo de vários endereços passou a passar a flag | "bind loopback" preservando o uso em rede Docker de forma explícita |
| 11 | B1 | `log()` do alfred escreve com `os.write(2, …)`; CI da ponte roda `python -u` | CI abortava no encerramento (`_enter_buffered_busy`) com threads daemon escrevendo no stderr bufferizado |
| 12 | B1 | Timeout de socket no Ollama vira "a chamada passou de Ns" | corrida entre o timeout do socket e o vigia de prazo deixava o teste intermitente |
| 13 | B2 | Configuração local em `--config-dir` (padrão `~/.config/alfred`): `app.json`, `harness.json`, `presets.json`, `perfis/`; `--harness-config` explícito continua tendo precedência | a tela grava; o operador de terminal mantém o que já usava |
| 14 | B2 | Modo: flag/`ALFRED_MODO` > `app.json` > `normal` | trocar pela tela sem quebrar quem usa variável |
| 15 | B2 | `choice_ttl_s` forçado para 100 anos | "decisões pendentes nunca expiram" sem mudar o contrato v2 (que exige expiração) |
| 16 | B2 | Preset: `validator_mode` livre; limites (retries, tempo, chamadas, custo) = mínimo entre base e preset; constraints só somam; destinos só encolhem; `frontier` só `false`; permissões e rede fora do schema do preset | "nunca afrouxa restrições" |
| 17 | B2 | Impressão digital de idempotência inclui o preset inteiro e os testes enviados | mesmo `request_id` com outro preset é conflito (T1) |
| 18 | B2 | Fases ao vivo vêm do log estruturado do harness (`phase_change`, `attempt`), não de um canal novo | reaproveita a allowlist de log; nada sensível sai |
| 19 | B2 | `attempt_log` no `HarnessResult` é campo opcional (schema v2 continua compatível) | G03 sem quebrar consumidores |
| 20 | B2 | Orçamento diário em UTC, conta cada `request_id` uma vez (replay não soma) | idempotência também no gasto |
| 21 | B2 | Modo privado/offline também nas rotas antigas: só `ollama:<modelo local>` passa; o resto dá 403 | "rotas antigas com modos aplicados" |
| 22 | B2 | Login dos CLIs via `claude auth status` e `codex login status`, cache de 60 s | G06 sem chamar modelo |
| 23 | B2 | Testes e prova de código persistidos em `<estado>/extras/` (0600) para reabrir e aprovar depois | política manual do sandbox precisa do artefato depois |
| 24 | B3 | Política do sandbox: `manual` não roda nada até `POST /v1/harness/run/<id>/provar` (aprovação humana, auditada); `testes_verdes` roda os testes e só executa o artefato com testes verdes; `automatica` roda testes e execução. Isolamento (rede, privilégio, socket) não é configurável | G26 e "isolamento sempre travado" |
| 25 | B3 | Imagem padrão do sandbox `python:3.12-slim`; ausente = estado degradado com o comando `docker/podman pull` sugerido, nunca baixado | sem instalação automática |
| 26 | B3 | Esteiras só em repositórios listados em `app.esteiras`; usam o `python3` do sistema e `tools/alfred_backlog.py`; concluir exige `confirmacao: "REVISADO"` além dos gates do controlador | G28 com revisão humana |
| 27 | B3 | `GET /v1/harness/orcamento` sem `conversa` passa a listar as conversas (antes 400) | G20 |
| 28 | B3 | Aumento do teto diário só aumenta (reduzir é pelas Configurações) e exige motivo, gravado em `auditoria.jsonl` | G25 com auditoria |
| 29 | B3 | A bridge usa por padrão `ALFRED_HARNESS_ESTADO` ou `~/.local/share/alfred/harness` | G24 |
| 30 | B4 | O renderer é servido por um protocolo próprio `app://alfred` (não `file://`), com CSP por cabeçalho e meta, bloqueio de qualquer requisição que não seja `app://`, permissões negadas e navegação/janelas novas barradas | CSP `'self'` funcional e "nenhum conteúdo remoto" |
| 31 | B4 | Token: 32 bytes aleatórios, cifrado com `safeStorage` em `userData/token.bin`; sem cofre do sistema, vale só na sessão. O renderer nunca recebe o token; "Copiar token" é feito pelo processo principal e a área de transferência é limpa em 60 s | A1 |
| 32 | B4 | Proxy IPC com allowlist por método + regex de rota + nomes de parâmetro de consulta; `/v1/eventos`, `/run` e `/v1/chat/completions` ficam fora; remetente validado (janela principal, frame principal, origem `app://alfred`) | A1 |
| 33 | B4 | Chaves de API (`ALFRED_*_KEY`, `HARNESS_BRIDGE_AUTH_SECRET`) guardadas cifradas e passadas ao sidecar só pelo ambiente; a tela só vê "configurada/ausente" | segredo nunca volta para a tela |
| 34 | B4 | O sidecar recebe o stdin como cano e encerra no EOF (`ALFRED_SAIR_SEM_STDIN=1`): se o app morrer até por SIGKILL, o alfred não fica órfão | "Sair encerra tudo" |
| 35 | B4 | Até 5 quedas por minuto o sidecar é reiniciado com espera crescente; depois disso fica "falhou" com o motivo no Diagnóstico | evita laço de reinício |
| 36 | B4 | Sair, reiniciar (troca de modo, harness, chaves) e restaurar backup perguntam antes quando há job "executando" | A1 e G27 |
| 37 | B4 | Backup pela API de backup online do SQLite (`POST /v1/backup`, 0600, em `userData/backups`); restauração é do app: para o sidecar, guarda `antes-de-restaurar-<data>.db`, troca o banco, remove `-wal`/`-shm` e sobe de novo | dados preservados mesmo em restauração errada |
| 38 | B4 | Autostart por `~/.config/autostart/alfred.desktop` com `--hidden`; desligado por padrão | A1 |
| 39 | B4 | Notificações: decisão nova, ticket pronto, orçamento 80%/100%, sidecar reiniciado após queda; não aparecem com a janela em foco | A4 |
| 40 | B4 | Fallback de polling a cada 15 s além do SSE, para o cabeçalho não depender só da conexão de eventos | robustez |
| 41 | B5 | Sidecar empacotado com PyInstaller (onedir) num venv de build ignorado pelo git; esteiras no binário continuam exigindo `python3` do sistema (estado degradado claro sem ele) | sem Python do sistema para o resto |
| 42 | B5 | Auto-update só no AppImage (electron-updater, provedor GitHub); o `.deb` mostra "atualize baixando o pacote novo". A atualização é aplicada ao Sair, com SHA-512 conferido contra o `latest-linux.yml` | `.deb` exigiria privilégio de root |
| 43 | B5 | T11 roda o mesmo smoke contra o conteúdo do AppImage (`--appimage-extract`) e do `.deb` (`dpkg-deb -x`), com `PATH` apontando para um diretório vazio; não instala o `.deb` no sistema | "sem instalação" e prova sem Python |
| 44 | B5 | Mantenedor do `.deb` com e-mail noreply do GitHub | nenhum e-mail pessoal no pacote |
| 45 | B5 | Smoke real: o modelo local só é usado com memória declarada pelo operador (`estimated_memory_mib`) e sem requisito de contexto desconhecido; o primeiro uso real precisou declarar 4400 MiB para o dolphin-mistral — o app mostra o motivo em Modelos | regra de VRAM: tamanho em disco não basta |
| 46 | B5/B6 | A revisão Codex (B6) roda antes de publicar a release, para publicar uma vez só; o teste de auto-update contra a release do GitHub roda depois da publicação | "republicar se mudou" sem republicar à toa |
| 47 | B6 | Token só depois do anúncio de `bind` do próprio filho; feed de atualização alternativo só em teste e HTTPS fora do loopback; copiar token com confirmação nativa e limpeza em 30 s | achados 1–3 da revisão Codex |
| 48 | B6 | Assinatura independente do manifesto de atualização: recusada por ora (sem suporte no Linux do electron-updater; exige gestão de chave). Confiança: TLS do GitHub + SHA-512 | pendência registrada em `docs/revisao-codex-luna-electron.md` |

## Fase nova — projeto conversacional no fork (brief em `docs/brief-novo-projeto.md`)

### Parte 0 — inventário da raiz (tag `pre-reestruturacao` = `ec5937a`, antes de mover qualquer arquivo)

Baseline antes de mover: ponte 142 OK (1 falha intermitente em 3 rodadas, ver lacunas), controlador de backlog 1 + 2 OK, harness 371 OK (8 skips).

| Item | Classe | Evidência | Destino |
|---|---|---|---|
| `alfred.py`, `alfred_harness.py`, `alfred_config.py`, `alfred_eventos.py` | preservar | servem o sidecar do app (`app/sidecar/alfred_sidecar.py`, `app/electron/main.ts`) e as rotas do harness; 142 testes | `backend/` |
| `harness/src`, `harness/tests`, `harness/pyproject.toml`, `harness/README.md` | preservar | biblioteca do harness importada por `alfred_harness.py`; 371 testes | `harness/` (separado: pacote com wheel próprio no CI) |
| `harness/docs/INTEGRATION.md`, `LIMITATIONS.md`, `SCHEMA_V2.md`, `harness/examples/` | preservar | descrevem a API e o schema que o backend usa (bridge HMAC, G24) | `harness/` |
| `harness/docs/EVIDENCE.md`, `FINAL_ACCEPTANCE.md` | preservar (corrigido) | removidos por engano na primeira passada; o teste do próprio pacote (`harness/tests/unit/test_qlt_04.py`) exige esses documentos de aceite do harness — o CI da Parte 0 falhou por isso | restaurados da tag `pre-reestruturacao` |
| `tools/alfred_backlog.py`, `tools/backlog_gate.py` | adaptar | usados pelas Esteiras (G28, `alfred_harness.py:828`) | `backend/esteiras/`; padrões genéricos (pacote `backlog/`, cópia só de `AGENTS.md`, `ALFRED.md`, `TASKS.md`, `.agents/`, pacote) |
| `tools/test_backlog_generico.py` | preservar | testa as esteiras num repositório qualquer | `tests/teste_esteiras.py` |
| `tools/test_alfred_backlog.py` | remover | só exercita o pacote `backlog/harness-implementation` do projeto antigo; a cobertura genérica (gates, concluir com revisão, testes vermelhos barram) continua em `teste_esteiras.py` e `teste_app.py` (pausar/retomar/concluir pela API) | removido (fica na tag) |
| `teste_*.py` (6) | preservar | baseline de segurança, idempotência, orçamento, sandbox | `tests/` |
| `app/` | preservar | Electron + sidecar; T10/T11 | `app/` (dev aponta para `backend/alfred.py`; PyInstaller usa `backend/` e `backend/esteiras`) |
| `.github/workflows/ci.yml` | adaptar | — | jobs `harness`, `backend` (`unittest discover -s tests`), `app` |
| `docs/logo.svg`, `docs/decisoes-execucao.md`, `docs/revisao-codex-luna*.md` | preservar | exigidos pelo brief | `docs/` |
| `docs/ux-harness.md`, `docs/ux-blueprint.md`, `docs/ARQUITETURA-HARNESS.md`, `docs/BACKLOG-INTEGRATION.md`, `docs/REFUSAL-USER-CHOICE.md` | remover | especificações do projeto antigo; as regras ainda vigentes (recusa → escolha explícita, política bloqueada sem override, VRAM) foram consolidadas em `docs/arquitetura.md` | removidos (ficam na tag) |
| `backlog/` (pacote de 40 tarefas), `TASKS.md`, `START.md`, `executar-backlog.sh` | remover | execução do backlog antigo; o controlador genérico não depende deles | removidos |
| `.agents/` (papéis do backlog antigo), `.alfred/checkpoints/` | remover | estrutura de coordenação do backlog antigo; o catálogo G41 usa fixtures próprias em `tests/` | removidos; `.alfred/` passa a ser ignorado (estado local das esteiras) |
| `deploy/` (Dockerfile, compose, systemd do servidor) | remover | servidor da ponte; o produto novo é o app local | removido |
| `iniciar.sh`, `alfred.conf.exemplo` | remover | lançador da ponte por terminal; o app sobe o sidecar | removidos; `alfred.py` continua aceitando as mesmas variáveis de ambiente |
| `AGENTS.md` | adaptar | instruções do backlog antigo | reescrito para o projeto novo |
| `README.md` | adaptar | README da ponte | reescrito para o produto conversacional |

| # | Bloco | Decisão | Motivo |
|---|---|---|---|
| 49 | P0 | `harness/` continua separado de `backend/` | é um pacote instalável com wheel/sdist testado no CI; mover quebraria o build sem ganho |
| 50 | P0 | Rotas antigas (`/run`, `/v1/chat/completions`) continuam no backend como API local interna; o README não as apresenta como produto | brief 0.4: "a API local pode ser citada como detalhe interno"; a baseline de testes cobre essas rotas |
| 51 | P0 | Texto "./executar-backlog.sh" e "tools/alfred_backlog.py" saíram da tela de Esteiras | o controlador vem com o app |

### C0 — auditoria de premissas (antes de codar o C1)

- Conversas: `backend/alfred.py:408` já tinha `conversas`/`mensagens` (histórico da API, sem projeto). Decisão 52.
- Orçamento por conversa: existe no harness (`FileBudgetLedger`, por `conversation_id`), exposto em `GET /v1/harness/orcamento?conversa=` (`backend/alfred_harness.py:656`); turnos usam `conversation_id = id da conversa`.
- Idempotência: por `request_id` no harness (`FileIdempotencyStore`), com preset e testes na impressão digital (decisão 17). Turnos derivam `request_id = turno-<id>`.
- Endpoints de leitura: `/v1/conversas`, `/v1/conversas/<id>`, `/v1/historico`, `/v1/exportar`, `/v1/harness/*` (G01–G28).
- Divergências achadas: (a) `Memoria.__init__` gravava `PRAGMA user_version=2` sempre (`backend/alfred.py:509`) — rebaixaria um banco migrado; corrigido para só subir. (b) As dependências do harness ficavam em cache por `(ator, frontier)` (`backend/alfred_harness.py:247`), com o CLI fixo na criação — trocar modelo por turno exigia outra chave. (c) O barramento SSE recusava tipos novos (`backend/alfred_eventos.py:9`).
- Logo (`docs/logo.svg`): viewBox `0 0 512 512`; fundo `rect 16,16 480×480 rx=112` em gradiente vertical `#1B2A4A → #0E1628`; cloche em gradiente prata `#F4F6FA → #C9CFDA (55%) → #8E97A8`, puxador `#B7BECB`, brilho branco 75%; prompt `>_` em `#1B2A4A` (traço 20); bandeja `#E3E7EE → #9AA3B3`; gravata-borboleta dourada `#F2C46B → #C98A2B` com nó `#E2A947` contornado em `#0E1628`. É o único elemento com cor da identidade (D7); a interface é monocromática.

### C1/C2 — decisões

| # | Bloco | Decisão | Motivo |
|---|---|---|---|
| 52 | C1 | A tabela `conversas` existente ganha colunas (projeto, modo, estado, preset, destino, permissão, worktree); conversas antigas da API viram "Avulsas" | um conceito só de conversa; histórico completo visível |
| 53 | C1 | Migração versionada por `PRAGMA user_version` (v3), com backup `antes-migracao-v3-<data>.db` (0600) antes de alterar banco com dados; restauração testada | "migrações com backup e restore testado" |
| 54 | C1 | Escopo de isolamento: id do projeto, ou `avulsa:<conversa>`; memória, índice e busca de contexto filtram por escopo e pelas raízes incluídas | sem vazamento entre projetos e diretórios |
| 55 | C1 | Diretórios proibidos como alvo: `/`, pastas do sistema, a home inteira e as pastas de dados do Alfred (banco, config, estado) | indexar o próprio banco vazaria histórico para o contexto |
| 56 | C1 | Indexação: `git ls-files -co --exclude-standard` quando é repositório; senão `.gitignore` simples; só extensões de texto; arquivos de segredo (`.env*`, `*.pem`, `id_*`, `credentials*`…) nunca lidos; trechos de 40 linhas para citação `arquivo:linha` | D4 |
| 57 | C1 | Pacote de contexto: memória (decisões antes) → turnos recentes até ~40% do orçamento → resumo rolante dos antigos → anexos → trechos FTS5; tokens estimados em 4 caracteres; tudo passa pelo redator do harness; omitidos com motivo | G31 |
| 58 | C1 | Resumo rolante é extrativo (primeira linha de pedido e resposta por turno), sem chamada de modelo; decisões ficam na memória, então sobrevivem à compactação | TC3 sem gastar chamada |
| 59 | C1 | Memória automática só para linhas marcadas (`Decisão:`, `Fato:`, `Lembre:`…) e comandos `/lembrar`, `/decisao`; decisões após recusa também viram memória | D3 sem inventar fatos |
| 60 | C1 | Turno idempotente por `(conversa, command_id)`; `request_id` e snapshot derivados do turno; na subida, turnos "executando" são retomados com o mesmo `request_id` | TC7 |
| 61 | C1 | Troca de modelo por turno (`destino` auto/local/claude/codex) entra na impressão digital; fora do modo normal, destino externo é recusado (403) antes de qualquer envio; dependências por CLI compartilham reservas, orçamento, idempotência e escolhas | D5/TC6 |
| 62 | C1 | Comandos `/` (`/lembrar`, `/decisao`, `/esquecer`, `/memoria`, `/handoff`) não chamam modelo e não entram no histórico de contexto | memória editável sem custo |
| 63 | C2 | Modo Local nunca escreve; modo Worktree escreve só numa worktree `alfred/<conversa>` em `<dados>/worktrees/` e o diff só vira commit aprovado | D2/D6 |
| 64 | C2 | "Aprovar nesta conversa" vale para plano, leitura, sandbox, diff e esteira; não vale para aplicar no diretório principal nem para efeito externo | "efeitos externos sempre com aprovação inline" |
| 65 | C2 | Nenhum efeito externo é executado pelo Alfred: PR aprovado devolve os comandos (`git push`, `gh pr create`) para o usuário | nada sai da máquina sem o usuário |
| 66 | C2 | Terminal da conversa roda no sandbox (rede desligada, sem privilégio), com cópia só do diretório principal (ou da worktree), sem segredo; sem sandbox → 503 com sugestão, nunca no host | isolamento nunca afrouxa |
| 67 | C2 | Permissões do projeto: `auto`/`perguntar`/`negar`; `escrever_worktree`, `aplicar_diff`, `efeito_externo` e `iniciar_esteira` nunca aceitam `auto` | D2 |
| 68 | C2 | Papéis do agente (planejador, executor, revisor) com instrução, destino e orçamento de tokens próprios (pacote compacto), configuráveis em `app.agente_papeis` sem poder afrouxar | G34 |
| 69 | C2 | Importação nunca instala nem executa: detecta repositório, instruções, TASKS.md e skills; consentimento de indexação é pergunta obrigatória; instruções viram memória com fonte; esteira só sugerida | G38 |

### C3 — Electron no layout v3

| # | Bloco | Decisão | Motivo |
|---|---|---|---|
| 70 | C3 | Tema monocromático claro/escuro por variáveis CSS (`data-tema`), padrão do sistema, escolha guardada no `localStorage` do renderer; cor só em estados (ok/aviso/erro) e no logo | D7 |
| 71 | C3 | Telas do harness (B4) viram o grupo "Ferramentas" da sidebar; a entrada é a home de Projetos (D1) e `Ctrl+N` abre Nova conversa | conversa no centro, ferramentas à mão |
| 72 | C3 | Sem UI otimista: a mensagem do usuário só aparece depois do 202 do turno; o estado vem do backend (SSE + polling enquanto há turno executando) | G34 |
| 73 | C3 | Selo "envio externo" no composer quando o modo é normal, o destino não é local e o preset não desliga o frontier; destinos Claude/Codex ficam desabilitados fora do modo normal | D5 e "selo antes de qualquer envio" |
| 74 | C3 | Seletor nativo de arquivo/diretório pelo processo principal (`app:escolher`) devolve só caminhos; o backend valida diretórios proibidos, globs e segredos | o renderer não lê disco |
| 75 | C3 | Ícones (G39) rasterizados do `docs/logo.svg` pelo Chromium do Electron (`npm run icones`), 16–1024 px + bandeja 22/44; `app/public/logo.svg` é cópia byte a byte; manifesto com SHA-256 da origem conferido em teste | logo preservado sem redesenho |
| 76 | C3 | `GET /v1/turnos` (filtro por projeto/estado) alimenta Jobs e a Caixa de decisões global, com link de volta à conversa | "Jobs com filtro por projeto e volta à conversa" |
| 77 | C3 | Sair conta turnos executando como trabalho ativo e avisa; turnos retomam do mesmo ponto na próxima abertura | TC7 |

### C4 — distribuição (parcial até o fechamento)

- `npm run dist` a partir da estrutura nova gerou AppImage e .deb; T11 (smoke com `PATH` vazio contra o conteúdo extraído de cada pacote) 8/8 nos dois, ícones 16–1024 instalados em `hicolor`.

| # | Bloco | Decisão | Motivo |
|---|---|---|---|
| 78 | C4 | Release única (v2.0.0) publicada depois da revisão F1, com auto-update provado a partir da v1.0.0 publicada | evita publicar e republicar a mesma fase (mesma lógica da decisão 46) |

### R1–R3 — roadmap

| # | Bloco | Decisão | Motivo |
|---|---|---|---|
| 79 | R1 | Esquema v4 (catálogo, uso de skill, supervisões) numa migração só, com backup | uma migração por fase |
| 80 | R1 | Instruções do repositório (AGENTS.md, ALFRED.md, CLAUDE.md) entram habilitadas como "instruções do projeto"; skills e agentes nascem desabilitados; conteúdo alterado depois de habilitado volta para "revisar" | skill é vetor de instrução: uso só com decisão do usuário sobre aquele conteúdo (hash) |
| 81 | R1 | Campos de frontmatter que pedem poder (`allowed-tools`, `model`, `permissions`, `network`, `preset`…) são registrados e ignorados | "skill nunca afrouxa preset, modo, orçamento ou diretórios" |
| 82 | R1 | Seleção por turno: instruções do projeto + fixadas (projeto/conversa) + até 2 skills relevantes (termos do pedido × nome/descrição); só de diretórios incluídos | G42 sem chamada extra de modelo |
| 83 | R1 | Adaptação por destino: Claude recebe `<skill … authority="none">`, Codex uma seção markdown, local uma versão compacta (20 linhas); cabeçalho de precedência sempre junto | G42 |
| 84 | R1 | Scripts de skill nunca rodam no host: só existem como arquivos copiados para o sandbox (sem rede) quando um passo de sandbox os chama | "scripts de skill só no sandbox" |
| 85 | R2 | Embeddings só de endpoints locais (loopback) já configurados no harness; modelo detectado pelo nome (`embed`, `bge`, `nomic`…); nada é baixado; sem modelo → FTS5 com motivo e sugestão | D4/G43 |
| 86 | R2 | Busca híbrida por fusão de posições recíprocas (RRF, k=60) entre bm25 e cosseno; vetores float32 no SQLite; ligar embeddings depois vetoriza trechos existentes sem repartir arquivos | G43 |
| 87 | R3 | Juiz automático = outro destino disponível; sem alternativa (modo privado) o juiz é o mesmo modelo e isso fica sinalizado | "juiz de modelo diferente quando disponível" |
| 88 | R3 | Aprovação exige `aprovado=true` e todos os critérios listados `ok`; julgamento inválido conta como reprovação | julgamento auditável e conservador |
| 89 | R3 | Duas reprovações seguidas do mesmo trabalhador trocam o trabalhador quando há terceira opção | "troca de trabalhador" |
| 90 | R3 | Limites: máx. 10 rodadas, teto opcional de chamadas e de US$ da supervisão, orçamento da conversa no harness; custo desconhecido impede provar que outra rodada cabe no teto em US$ → escala | sem laço nem estouro silencioso |
| 91 | R3 | Escalação vira aprovação "a cada vez" (aceitar a última entrega ou encerrar) ou retomada com rodadas extras; pausa vale entre rodadas | decisão do usuário |

### F1–F2 — fechamento

| # | Bloco | Decisão | Motivo |
|---|---|---|---|
| 92 | F1 | Os 4 achados e a observação da revisão Codex foram corrigidos com teste; nenhum recusado (`docs/revisao-codex-luna-conversacional.md`) | — |
| 93 | C4 | Release v2.0.0 publicada depois do F1; auto-update provado localmente (pacote adulterado recusado) e pelo GitHub a partir da v1.0.0 publicada | decisão 78 |
| 94 | F2 | Relatório final em `docs/relatorio-fase-conversacional.md`, com a seção de lacunas | brief F2 |
