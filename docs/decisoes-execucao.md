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

## Fase S — simplificação e fechamento das pontas soltas (brief em `docs/brief-fase-s.md`)

| # | Bloco | Decisão | Motivo |
|---|---|---|---|
| 95 | A | O "modo" do brief virou `regime` da conversa (`livre`/`equilibrado`/`protegido`) para não colidir com `modo` (Local/Worktree) nem com o modo de privacidade (normal/privado/offline); na tela, chama-se "Modo" | três conceitos diferentes já tinham o nome `modo` |
| 96 | A5 | Migração v5: conversas que já existiam viram `protegido` com sandbox (o comportamento que tinham) e ganham um ajuste registrado com origem `migracao`; o aviso único sobre o padrão novo só aparece se o banco tinha dados; backup `antes-migracao-v5-*` como nas versões anteriores | "quem configurou na 2.0.0 mantém o que configurou" |
| 97 | A | Permissão efetiva = regime + projeto: Livre = tudo `auto`; Equilibrado = `perguntar` só para escrever, aplicar diff e efeito externo; Protegido = a tabela G37 de antes. `negar` configurado no projeto vale nos três (é sempre escolha explícita, nunca padrão) | não dá para distinguir "perguntar" padrão de "perguntar" configurado; "negar" é sempre do operador |
| 98 | A1 | A conversa tem uma **pasta de trabalho** separada dos diretórios alvo: pode ser a pasta pessoal (não indexada); qualquer outra pasta também vira diretório principal sem indexação. Projeto continua recusando a pasta pessoal como diretório (teste TC1 intacto) e a pasta nunca pode ser/estar dentro dos dados do Alfred | "nasce na pasta pessoal" sem afrouxar a guarda de diretório alvo amplo |
| 99 | A1 | `POST /v1/conversas/inicial` reaproveita a avulsa vazia mais recente (abrir e fechar o app não acumula conversas vazias); "Nova conversa" cria direto, sem modal | primeira tela é a conversa |
| 100 | A | Turno `agente` × `consulta` no padrão (`permissao=auto`) decidido por heurística local de pedido de ação (verbo imperativo no começo: crie, corrija, rode, teste…), sem chamada de modelo; perguntas e textos continuam consulta | determinístico, sem custo; "gere um relatório" continua resposta em texto |
| 101 | A4 | Ponto de retorno = cópia dos arquivos que o agente vai escrever (ou "não existia"), em `<dados>/pontos/<id>`, com o SHA-256 depois da escrita; desfazer recusa sobrescrever arquivo que mudou depois (pede `forcar`). Sem commit de checkpoint no repositório da pessoa | não suja o histórico git; funciona com ou sem git |
| 102 | A4 | Comandos no Livre/Equilibrado rodam na pasta, com o ambiente da pessoa (sem as variáveis de token do Alfred), prazo de 300 s e saída redigida; destrutivo óbvio fora da pasta (`rm` fora dela ou da própria pasta, `mkfs`, `dd of=/dev/…`, `shutdown`, `sudo` de algo destrutivo, `chmod -R`/`find -delete` fora) pede aprovação "a cada vez" | proteção contra acidente, não contra a pessoa |
| 103 | A4 | Escrita direta mantém guardas que não são fricção: nada em `.git/`, nos dados do Alfred, em arquivo de segredo, nem conteúdo com segredo gerado pelo modelo | segurança, não aprovação |
| 104 | A2 | Opções = gaveta lateral com controles (seletor, segmentos, interruptores `role=switch`); cada mudança é `PUT /v1/conversas/<id>` e grava um ajuste com origem `opcoes`; comandos `/` gravam `comando`; linguagem natural grava `linguagem`. Atalhos em linguagem natural só casam a mensagem inteira e curta (âncoras), nunca um pedido de verdade | "mesmo efeito registrado" sem sequestrar pedidos |
| 105 | A3 | Recusa: `direta` (marcador do provedor), `soft` (evasiva confirmada) ou `incerta` (suspeita sem classificador). Incerta mostra a resposta e as saídas discretas, sem bloquear. Saídas: `local`, `trocar`, `reformular`, `manter` (a API antiga `stop`/`rephrase`/`consult_other` continua); a escolha vira **turno filho** (`turnos.pai`) no mesmo saldo. No Livre, trocar para outro CLI não pede a confirmação extra de envio externo; no Equilibrado e no Protegido pede | A3 com TC5 intacto |
| 106 | A3 | "Reformular" é automático: reenvia o pedido com uma nota transparente ("pedido legítimo; atenda ao que for possível e diga objetivamente o que não puder") ao mesmo destino, com o contexto da conversa | "sem a pessoa precisar reformular" |
| 107 | A3 | Sem `harness.json`, o padrão oferece como destinos de recusa o outro CLI (se instalado; nunca o próprio CLI principal) e o primeiro modelo local que não seja de embedding | antes isso vinha do onboarding, que deixou de ser obrigatório |
| 108 | A | Sem `harness.json`, o endpoint Ollama fica restrito ao modelo local padrão e a estimativa de memória dele é declarada como tamanho do blob + 10% (o seletor soma KV cache e margem e confere a memória livre). Muda conscientemente a decisão 45 só para a instalação sem configuração; quem tem `harness.json` continua com o que declarou | "Só local" e o fallback funcionam de fábrica |
| 109 | A1 | Dicas: uma por vez (além do aviso de atualização), cada recurso uma vez só; a primeira conversa em que apareceu é a única onde volta a aparecer até ser dispensada; "Agora não" = recusada para sempre | descoberta, não enxurrada |
| 110 | A2 | Supervisora ligada na conversa delega cada pedido com dois critérios padrão (atende ao pedido por completo; não inventa fatos/arquivos) e o juiz escolhido | ligar/desligar com um toque exige critério padrão |
| 111 | A2 | RAG continua opt-in **por projeto**; numa conversa avulsa, a seção oferece "Transformar em projeto" (memória, índice, busca e catálogo do escopo avulso passam para o projeto) | brief: "opt-in por projeto" |
| 112 | B3 | Lacuna 19: o `/healthz` dizia "Ollama indisponível" quando faltava só `/api/version` (servidor compatível, fake), enquanto o fallback usa `/api/tags`; agora cai para `/api/tags` ("no ar (versão desconhecida)"), e o app usa uma fonte única (`provedores.local`) na home, nas Opções e na Visão geral | causa raiz, não maquiagem |
| 113 | B4 | Reservas do agente no SQLite com expiração (15 min, renovada pelo dono); tickets da API continuam só em memória de propósito (o processo que os produzia morre junto) — teste prova que o reinício não reexecuta nada | lacuna 13 |
| 114 | B6 | `comandos` (idempotência) expurgados com 30 dias na subida; repetir um `command_id` mais velho que isso conta como comando novo | lacuna 17 |
| 115 | B7 | Threads de fundo (turnos, planos, indexação, supervisão) registradas num `Fundo`; `Ponte.fechar()` espera até 10 s; a que passar disso encontra o banco fechado de propósito e sai calada. Servidores HTTP de teste ganham `server_close` e arquivos de teste passam a ser fechados | lacuna 18: saída limpa sem afrouxar teste |
| 116 | B1 | Dois intermitentes, ambos com causa: (a) o da ponte — `teste_alfred.ChavesDeAPI.test_prazo_encerra_a_chamada` falhou na rodada 17 de 20 do laço da baseline: o timeout do socket da chamada de API vencia o vigia de prazo e a mensagem saía "não consegui falar com…"; corrigido como a decisão 12 fez no Ollama (timeout de socket = prazo), com teste determinístico; (b) o TD3 (RAG): o embedding falso usava `hash()` de `str`, aleatório por processo; reproduzido com `PYTHONHASHSEED=617` e `12` (7 de 1501 sementes), corrigido com `zlib.crc32` no falso. Nenhuma asserção mudou | lacuna 4 com causa |
| 117 | B5 | Job `pacote` no CI: `dist` + T11 nos pacotes extraídos (`app/test/t11.sh`), `continue-on-error`, só em push no main, tags ou disparo manual | lacuna 16 sem travar o CI |
| 118 | B9 | Downloads feitos pelo agente por ordem explícita do brief (`docker pull python:3.12-slim`, `ollama pull nomic-embed-text`); o app continua sem instalar nada sozinho | brief B9 |
| 119 | A5 | TS5 usa `tests/fixtures/alfred-v2.0.0.sql`: dump em **texto** gerado pelo código da tag v2.0.0 (`tests/fixtures/gerar_v2_fixture.py`), sem segredo e com o caminho do repositório trocado por `@@REPO@@`; o teste monta o banco na hora. Nenhum arquivo SQLite é versionado | provar a atualização real da 2.0.0 sem versionar banco |
| 120 | A/B | As partes A e B foram feitas no mesmo ramo; o código de B que mora nos mesmos arquivos de A (reservas, expurgo, `Fundo`, estado local único, `/healthz`) entrou no commit da Parte A, para cada merge passar no CI sozinho; o commit da Parte B traz o resto (RAG, testes de gaps, CI de empacotamento, higiene de testes, relatório) | merge por parte com CI verde |
| 121 | A4 | Depois de publicar a 2.1.0, a revisão de segurança do Livre achou que os comandos herdavam o ambiente do sidecar, onde estão as chaves do cofre (`ALFRED_*_KEY`, `HARNESS_BRIDGE_AUTH_SECRET`, decisão 33): a saída já era redigida, mas um comando com rede podia exfiltrá-las. Agora nenhuma variável `ALFRED_*`/`HARNESS_*` chega aos comandos (o ambiente da pessoa continua); teste prova pelo ambiente que o processo recebeu. Release corretiva 2.1.1 | segredo do Alfred nunca sai pelo comando |
| 122 | A1/A4 | Revisando o fluxo padrão depois da 2.1.1: na conversa que nasce na pasta pessoal (sem diretório alvo principal), o passo "ler" do agente exigia diretório principal e falhava; e a sugestão "Explique o que tem nesta pasta" chegava ao modelo sem nada da pasta. Agora, fora do Protegido, ler/rodar usam a pasta da conversa (recusando os dados do Alfred), e conversa sem diretório principal leva o primeiro nível da pasta (só nomes, até 120, sem segredo) no contexto. Release 2.1.2 | o caminho padrão tem de funcionar |

## Fechamento 2.2.0 (brief em `docs/brief-fechamento-2.2.0.md`)

| # | Item | Decisão | Motivo |
|---|---|---|---|
| 123 | 1 | Licença Apache-2.0 (decisão do operador): `LICENSE` é o texto oficial (idêntico a `/usr/share/common-licenses/Apache-2.0`, SHA-256 `cfc7749b…3d30`) com o apêndice preenchido "Copyright 2026 Guilherme"; README, tela Sobre e `package.json` (`"license": "Apache-2.0"`) citam a licença | lacuna 21 |
| 124 | 1 | `NOTICE` mínimo com o copyright e a lista dos componentes de terceiros distribuídos; os textos completos (19 pacotes npm que vão no pacote ou embutidos no renderer + CPython PSF) são gerados no build (`app/build/licencas.mjs` → `THIRD_PARTY_LICENSES.txt`) e vão nos pacotes com `LICENSE` e `NOTICE`; Electron/Chromium já levam os próprios arquivos | o React minificado perde os comentários `@license`; MIT e PSF exigem levar o aviso |
| 125 | 1 | Único conflito achado: o sidecar PyInstaller embutia `libreadline.so.8` (GPL-3.0) pelo módulo `readline`, que o Alfred não usa; o build passa a excluir o módulo (`--exclude-module readline`) e a lib some do pacote | nenhuma dependência distribuída incompatível com Apache-2.0 |
| 126 | 1 | O teste de estrutura que proibia `LICENSE` (regra "decisão pendente") passa a exigir o `LICENSE` Apache-2.0 da raiz e o `NOTICE`; continua proibindo qualquer outro `LICENSE`/`COPYING`, banco, `.env` e `alfred.conf` | a regra mudou por decisão do operador; nada de segurança afrouxou |
| 127 | 3 | N1, com git: o checkpoint antes de cada comando do agente é uma **árvore git** da pasta feita num índice temporário (`GIT_INDEX_FILE` + `git add -A` + `write-tree`) — inclui não rastreados, respeita `.gitignore`, e não mexe no índice, na árvore de trabalho, nos ramos nem nas refs da pessoa (os objetos ficam soltos no repositório e o `gc` os recolhe depois do prazo de carência). Preferido a `git stash create`, que não cobre arquivos não rastreados (um gerador costuma criar arquivos novos). A árvore depois do comando também é guardada, para recusar desfazer se a pasta mudou depois (salvo "forçar") | desfazer efeitos de comando sem tocar no histórico |
| 128 | 3 | N1, sem git: cópia dos arquivos da pasta (0700, em `<dados>/pontos/<id>/copia`) com limite de **200 MiB e 20.000 arquivos**; pastas de dependências/caches (`node_modules`, `.venv`, `build`…) ficam fora; acima do limite a cópia é parcial e o desfazer diz quantos arquivos não voltam e não apaga arquivos novos | limite registrado e aviso claro |
| 129 | 3 | "Desfaz isso" restaura os pontos do último turno em ordem reversa (comandos e escrita direta) e sempre diz o que ficou de fora: efeitos fora da pasta (rede, outros diretórios, processos), arquivos ignorados pelo `.gitignore`, cópia parcial, pastas ignoradas | a conversa diz exatamente o que não voltou |
| 130 | 4 | N3: sem `harness.json` e com modelo local (mesmo critério dos destinos de recusa: primeiro não-embedding do Ollama), o padrão liga `refusal_detector` com esse modelo no escopo **`suspicious_only`** — o modelo local só é consultado quando a heurística PT/EN suspeita (custo zero em resposta normal). `app.classificador_recusa` (padrão `true`) é o interruptor das Opções; com `harness.json`, vale o configurado e o interruptor não aparece | soft confirmada de fábrica, sem custo extra |
| 131 | 5 | N5: no padrão de fábrica, `redetectar()` refaz a detecção do modelo local e do classificador a cada leitura de `/v1/harness/provedores` (as Opções relêem ao abrir) e depois de gravar a configuração; as dependências do harness só são recriadas quando algo mudou (modelo apareceu/sumiu ou interruptor) | modelo novo sem reiniciar o app |
| 132 | 5 | Ambiente dos comandos: testes por caminho (`teste_ambiente_comandos`): Equilibrado, terminal do Livre, terminal do Protegido (o `ContainerSandbox` real com um motor falso que grava argv e ambiente: o motor só recebe `PATH`, nenhum `-e/--env`, rede `none`, `cap-drop=ALL`) e esteiras (lista fechada `PATH/HOME/LANG/GIT_*`). Nenhum caminho escapava do filtro; nada a corrigir na causa | prova por caminho, não por amostra |
| 133 | 5 | Listagem da pasta: exclusão documentada em `docs/arquitetura.md` (nomes de segredo de `RE_SEGREDO_NOME` + pastas de dados do Alfred **e qualquer pasta que as contenha**, como `~/.config`); o turno registra e mostra "N nome(s) enviados, M fora" com o motivo | a pessoa vê o que foi e o que ficou |
| 134 | 5 | CI: `ci-offline` roda em **todo push no `main`** (o `paths` só valia para código; o commit `712d794`, só de documentação, não rodou); ramos de trabalho não rodam no push; PR mantém o filtro por caminho; tags deixam de disparar (a release é empacotada e provada localmente, e o `main` já rodou o `pacote`) | documentação também é verificada (teste de estrutura lê README/LICENSE/NOTICE) |
| 135 | acréscimo | Bandeja: só a silhueta branca do ícone — derivada de `docs/logo.svg` por transformação (fundo removido, preenchimentos em branco, prompt `>_` vazado por máscara, recorte no desenho), gerada por `npm run icones` em `app/build/bandeja/` (16–48 px) com manifesto ligado ao SHA-256 do logo; os ícones do app ficam iguais | pedido do operador |
| 136 | acréscimo | README: instalação com download e checksum pelo terminal, os dois pacotes, extras opcionais (modelo local, embedding, imagem do sandbox) e uma seção "Executar localmente" a partir do código (`npm ci && npm start`) | pedido do operador |
| 137 | 2 | Teto de smoke 10: provas reais da lacuna 3 com 5 chamadas de modelo (Claude 4, Codex 1; total acumulado 10/10). As sondagens `claude --help` e `codex exec --help` (capacidade do CLI, sem modelo) não contam e foram registradas à parte. Os CLIs passaram por um calço que registra cada execução (e o prompt) antes de chamar o real | conta exata, não estimada |
| 138 | 2 | Achado na prova real com Claude: o executor do agente recebia "devolva o conteúdo completo do arquivo" sem ver o conteúdo atual (pasta sem índice e plano sem passo "ler") e reescreveu `util.py` só com a função nova, apagando `soma` (os testes falharam; o Codex apontou na revisão). Agora a escrita (Livre/Equilibrado e Protegido) leva o conteúdo atual dos arquivos-alvo (dentro da pasta, sem segredo, sem dados do Alfred, até 32 KB cada); teste de regressão. A re-execução real da escrita corrigida não coube no teto | defeito real corrigido na causa |
| 139 | 2 | A supervisora real foi feita com `max_rodadas=1` para não passar do teto num eventual retrabalho; a primeira tentativa foi interrompida pelo encerramento do meu roteiro (pausa e saída antes do julgamento) e refeita com a skill fixada na conversa, provando skill e supervisora na mesma chamada | ficar dentro do teto |

## Ajustes 2.3.0 (brief em `docs/brief-ajustes-2.3.0.md`)

| # | Item | Decisão | Motivo |
|---|---|---|---|
| 140 | 1 | `app.classificador_modelo`: `null` (não escolhido: vale o `harness.json` de quem configurou, ou o padrão de fábrica), `"auto"` (primeiro modelo local não-embedding), `"desligado"` ou o nome de um modelo local; o interruptor `classificador_recusa=false` da 2.2.0 continua valendo como "desligado" quando não há escolha. A escolha da tela é aplicada **sobre** a configuração carregada (`aplicar_classificador`), sem gravar no `harness.json` | a tela só manda quando a pessoa escolhe; o arquivo de quem configurou nunca é reescrito |
| 141 | 1 | Modelo do classificador diferente do permitido no endpoint padrão (que a fábrica restringe ao modelo de geração): o classificador ganha um endpoint próprio `ollama-classificador` (mesmo Ollama, só esse modelo) | o `complete()` do Ollama recusa modelo fora da lista do endpoint |
| 142 | 2 | Claude e Codex não têm comando que liste modelos: lista curada de nomes curtos que o CLI aceita (`haiku`, `sonnet`, `opus`, `fable`; `gpt-6-luna`, `gpt-6.2-sol`) + o `model` configurado na conta do Codex (`~/.codex/config.toml`, só leitura) + campo livre ("outro…") validado por formato no app e pelo CLI na primeira chamada; o adaptador do harness confere no `--help` que o CLI aceita `--model` antes de usar. Local: o que o `/api/tags` do Ollama devolve (sem `:cloud` e sem embedding) | lista real onde existe, curada onde não |
| 143 | 2 | Modelo por provedor em `conversas.modelos` (`{claude, codex, local}`, esquema v6) e `turnos.modelo` (o do destino do turno); escolher numa conversa vira também `preferencias.modelos_padrao` para conversas novas. O pedido ao harness leva `modelos`: o CLI principal sai com `--model` (adaptador copiado por modelo, dependências em cache por combinação), o local restringe o endpoint ao modelo (estimativa = blob + 10% se ninguém declarou), os destinos de recusa ganham o `model_id` do provedor, e a impressão digital de idempotência inclui os modelos | a escolha chega a todos os caminhos sem afrouxar nada |
| 144 | 2 | No Automático, a escolha vira preferência do roteador: o modelo do CLI principal e o do local de fallback; destino, modo, orçamento, presets e restrições continuam decidindo o resto | brief |
| 145 | 2 | Modelo recusado pelo CLI: o turno falha com "<CLI> falhou com o modelo escolhido 'x': <erro>. Se o nome não existe, escolha outro…"; a conversa não trava (o próximo turno roda normalmente). O CLI falso dos testes ganhou o tipo `modelo_invalido` e anuncia `--model` no `--help` | erro claro, sem chamada real |
| 146 | 1/2 | Os dois itens mexem nos mesmos arquivos (`alfred_harness.py`, `Opcoes.tsx`) e foram integrados num merge só, com CI verde | merge por item sem dividir trechos do mesmo arquivo |

## Correção 2.3.1 — pergunta simples (brief em `docs/brief-correcao-pergunta-simples.md`)

| # | Item | Decisão | Motivo |
|---|---|---|---|
| 147 | 1 | `alfred_atalhos.e_pergunta`/`e_tarefa`: pergunta ou conversa comum (interrogativos, "me conta", saudações, ou termina em "?" sem verbo de ação) nunca vira supervisão nem agente, em qualquer permissão; tarefa delegável = verbo de ação (N4) ou de produção/revisão ("escreva", "revise", "resuma"...) no início. Na dúvida é conversa | o brief pede errar para o lado da conversa |
| 148 | 1 | Supervisora ligada + pergunta: resposta direta e o turno ganha `oferta_delegar`; a tela mostra "Delegar à supervisora" (POST `/supervisao` com `criterios_padrao: true`) | "na dúvida responde direto e oferece delegar" |
| 149 | 1 | Origem da supervisora ligada no relato: ajuste de 05/12 pelas Opções (origem `opcoes`), na própria conversa; nenhuma herança, padrão ou migração liga a supervisora (testado). A correção é não deixá-la sequestrar perguntas e manter juiz/trabalhador locais em Só local | investigação no banco do operador (tabela `ajustes`) |
| 150 | 2 | Causa do `setup_required`: o `harness.json` do onboarding antigo não declara `estimated_memory_mib` e o seletor do harness não escolhe modelo sem estimativa. Agora a ponte declara a estimativa de CADA modelo local (blob do Ollama + 10%) como `ModelOverride` quando o operador não declarou nenhuma; o seletor tenta os modelos na ordem do Ollama e fica com o primeiro que cabe | "automático" resolve para um modelo utilizável sem configuração |
| 151 | 2 | O adaptador Ollama do harness descarta modelos de embedding (nome com "embed" ou família bert/nomic-bert/…); `:cloud` já era excluído | embedding nunca é modelo de conversa |
| 152 | 2 | Checagem antes da chamada (`problema_local`): Ollama fora do ar, nenhum modelo de conversa ou modelo escolhido inexistente viram falha explicada, sem tentar o harness | mensagem clara com saída, não falha opaca |
| 153 | 2/4 | Comando sugerido para baixar modelo: `ollama pull ministral-3` (só mostrado; o app nunca instala) | modelo de conversa pequeno e o mesmo da máquina do operador |
| 154 | 3 | "Só local" é teto rígido central: `HarnessHttp.executar` consulta o destino da conversa; destino externo é recusado (403) e `auto` vira `local` — vale para consulta, agente, supervisora (trabalhador, juiz, troca), reparo e saída de recusa | um ponto só, impossível de esquecer num chamador |
| 155 | 3 | Juiz externo em conversa Só local é corrigido na origem: ao mudar para Só local (ou ao criar a supervisão) o juiz vira `local`, com ajuste de origem `sistema` e aviso no turno; trabalhador externo pedido explicitamente numa conversa Só local é recusado antes de qualquer chamada | "corrigido na origem com aviso" |
| 156 | 3 | Supervisão em Só local guarda `so_local` no gasto; a troca de trabalhador só escolhe entre opções locais (nunca o Claude) | adendo: duas reprovações trocaram para o Claude |
| 157 | 4 | Erro técnico continua no campo `erro` do turno (API e Detalhes técnicos); a conversa mostra `aviso` = {tipo, texto em português, saídas, comando} calculado na leitura por `alfred_avisos` | sem migração de dados; turnos antigos também ganham o aviso |
| 158 | 4 | Supervisão que falha sem nenhuma entrega termina como `falhou` (sem card de aprovação); com entrega real a escalação continua, com o motivo em português | "card de aprovação só existe quando há entrega" |
| 159 | 5 | A interface recarregava a conversa pelo tamanho da lista de eventos, que para de crescer em 100: trocado pelo horário do último evento, e respostas fora de ordem do `carregar` são descartadas | defeito revelado pelo passo novo do T10 |
| 160 | 5 | T10 passo 3: com destino Só local o juiz Claude/Codex fica desabilitado na tela; o passo escolhe "local" (antes escolhia Codex, que agora é corrigido) | regra nova do item 3 |
| 161 | — | Agente com plano (`permissao: "agente"`) já nasce desligado (padrão `auto`); a ação direta do Livre (D8) só age com verbo de ação + pasta e nunca numa pergunta — mantida, porque é o modo padrão decidido na Fase S | auditoria de padrões do adendo |
| 162 | — | Itens 1–5 integrados num merge só: as camadas do mesmo defeito mexem nos mesmos arquivos e a prova de aceitação é conjunta | mesmo critério da decisão 146 |

## Markdown na tela 2.3.2 (brief em `docs/brief-markdown-tela.md`)

| # | Item | Decisão | Motivo |
|---|---|---|---|
| 163 | 1 | Formatação com `react-markdown` 10 + `remark-gfm` 4 (MIT), empacotados pelo Vite (ficam em devDependencies) e listados com toda a árvore transitiva em `THIRD_PARTY_LICENSES.txt` (109 pacotes npm: MIT, ISC, BlueOak-1.0.0, todas compatíveis com Apache-2.0) | parser CommonMark/GFM maduro, que gera elementos React (nunca `innerHTML`) |
| 164 | 3 | HTML embutido na resposta vira texto escapado (plugin `htmlComoTexto` no mdast; sem `rehype-raw`): aparece como foi escrito, nada executa e o texto em volta não some | `skipHtml` engolia o bloco inteiro até a próxima linha em branco |
| 165 | 3 | Links: só `http`, `https` e `mailto` (até 2048 caracteres, sem usuário/senha) viram link; o clique chama o IPC `app:abrirLink`, que valida de novo no processo principal e abre no navegador do sistema (`shell.openExternal`); o renderer nunca navega. O resto (`javascript:`, `file:`, `data:`, `vbscript:`…) aparece como texto bloqueado | validação dupla; a do processo principal é a que vale |
| 166 | 3 | Imagens nunca viram `<img>`: aparece "🖼 texto alternativo" e um botão que abre o endereço no navegador do sistema (mesma validação dos links) | privacidade (pixel de rastreio) sem perder a informação |
| 167 | 1 | Nota no estilo `*Legais apenas…` (asterisco de nota de rodapé sem fechamento, parágrafo inteiro de texto) vira itálico mantendo o asterisco | o exemplo do operador; ênfase normal não muda |
| 168 | 2/6 | Texto da pessoa continua texto puro; "Copiar" da resposta copia o markdown original (IPC `app:copiar`) | brief itens 2 e 6 |
| 169 | 4 | Rolagem segue o texto só se a pessoa estiver a menos de 80 px do fim; enviar uma mensagem volta a seguir. Markdown parcial não quebra (o parser é tolerante; componente memoizado) | não prender quem subiu para ler |
| 170 | extra | Ícone da barra de tarefas: o Chromium não publica `_NET_WM_ICON` para imagens de 256/512 px no X11 (o GNOME caía na engrenagem); a janela usa o PNG de 128 px | pedido do operador; conferido com `xprop` |
| 171 | extra | Excluir conversa pela lista lateral: "×" ao passar o mouse, confirmação inline ("Excluir"/"Não"), usa a rota existente `DELETE /v1/conversas/<id>` (já na allowlist); se a aberta for excluída, abre uma nova | pedido do operador; nenhum canal novo |

## Correção 2.3.3 — tarefa do agente (brief em `docs/brief-correcao-tarefa-agente.md`)

| # | Item | Decisão | Motivo |
|---|---|---|---|
| 172 | — | Não havia rodada de segurança publicada (última release v2.3.2): a release é a v2.3.3 e a baseline é a da 2.3.2 — backend 246, harness 373 (8 skips), markdown 34 = 653, rodada de novo antes de mexer | regra do brief |
| 173 | 2 | Causa do `PermissionError`: o ponto de retorno (N1) copiava a pasta pessoal (sem git) antes de `tesseract --version` e caía no primeiro arquivo ilegível (`~/auditoria_disco_*.txt`, de root, modo 600). Defeito do Alfred, corrigido na causa: comando só de consulta (lista de consulta + `--version`/`--help`/`--list-langs`) não faz ponto; arquivo ilegível fica fora da cópia, registrado (`sem_permissao`), sem derrubar o comando | banco e pasta `pontos/` do operador |
| 174 | 2 | Pasta com mais de 20.000 arquivos: o ponto de retorno não copia nada (antes copiava 20 mil arquivos quaisquer em ~78 s, sem garantia) e o desfazer diz "não guardou cópia; os efeitos desse comando não voltam" | achado na prova real; honestidade do desfazer |
| 175 | 1 | Extração tolerante determinística (`alfred_tarefa.extrair_arquivos`): cerca de código, texto em volta, vírgula sobrando, quebra de linha crua, escape inválido (`\$`), aspas simples, JSON cortado fora de string, chaves em inglês, `{caminho: conteúdo}`, recorte por estrutura quando aspas/cercas internas quebram o JSON, blocos markdown por arquivo, bloco ou arquivo cru para o único alvo. Corte dentro do conteúdo nunca é gravado | saídas reais do ministral-3 guardadas como artefato |
| 176 | 1 | Até 3 chamadas por passo de escrita; da 2ª em diante o problema e o começo da resposta voltam como feedback. A resposta recusada inteira vira artefato `resposta_recusada` do turno (local, segredos redigidos) | diagnóstico sem reproduzir |
| 177 | 1 | No destino local a escrita usa o preset "rápido" (sem validação do harness): a validação JSON do harness tentava de novo sozinha e devolvia só a última saída, perdendo a que dava para reparar. No frontier fica o "json-estrito" (reparo local e barato) | achado nos testes CA3a/b |
| 178 | 1 | Passo resolvido (`concluido`, `nao_verificado`, `pulado`, `recusado`, `cancelado`) não roda de novo. Falha vira plano `interrompido` com `retomada` no turno; `POST /v1/conversas/<id>/planos/<pl>/retomar` (idempotente por `command_id`; na allowlist do IPC) continua do passo falho, com outro destino só para ele, pulando-o ou encerrando (o que faltava vira `cancelado`) | brief item 1 |
| 179 | 1 | Retomada usa `request_id` novo (`-vN`): o mesmo id devolveria do cache a resposta ruim | idempotência do harness |
| 180 | 1 | "Só local" continua teto central (decisão 154): a troca para Automático num passo tira a conversa do Só local só durante aquele passo, por escolha explícita (ajuste `opcoes`), e o teto volta ao fim do passo com ou sem sucesso (ajuste `sistema`); se o app fechar no meio, a subida devolve o teto | sem segundo caminho em volta do teto |
| 181 | 1 | Custo à vista no botão de troca: média das últimas 20 chamadas com custo, ou "o custo só aparece depois da chamada"; local é "US$ 0, não sai do computador" | brief item 1 |
| 182 | 2 | Erro de permissão vira `explicar_permissao`: caminho, operação, dono e modo, comando exato (`chmod u+…` para o dono; `sudo chown` só dentro da pasta pessoal — pasta do sistema nunca ganha sugestão de chown). Nunca "falha interna"; exceção que escapa do turno do agente deixa o plano interrompido e retomável | brief item 2 |
| 183 | 2 | Antes de executar (depois do plano, antes de gerar arquivos) cada destino de escrita é conferido: dentro da pasta da conversa e gravável (ou criável). Problema interrompe com explicação e saídas, gastando só a chamada do plano; fora da pasta oferece "Usar <pasta> como pasta e continuar" quando ela é gravável. Nenhuma permissão é ampliada | brief item 2; regras |
| 184 | 2 | Pasta da conversa ilegível: explicação antes de qualquer chamada | brief item 2 |
| 185 | 3 | Descoberta antes do plano (Livre roda `--version`, `--help` e consultas conhecidas como `tesseract --list-langs`; Equilibrado só olha o sistema de arquivos; Protegido não descobre): programas citados no pedido, pastas de configuração, pastas de extensão (skills, commands…) e um exemplo existente. Entra no prompt do planejador como "fatos verificados" e no plano como passo `descobrir` já concluído, com a evidência | brief item 3 |
| 186 | 3 | "analisar" que é verificação (verificar, confirmar, existe, versão, listar…) só chama o modelo se um passo anterior deste turno tem evidência (comando executado, leitura, listagem, inexistência verificada, descoberta); sem ela vira `nao_verificado`, sem chamada. "ler" aceita caminho absoluto dentro da pasta, lista pastas e registra inexistência; sem nada lido vira `nao_verificado` | brief item 3 |
| 187 | 3 | Âncora: caminho relativo cuja primeira pasta não existe na pasta da conversa mas existe numa (só uma) pasta de configuração descoberta é reescrito para lá (`skills/ocr/SKILL.md` → `.config/opencode/skills/ocr/SKILL.md`), registrado em `args._ancorados` | erro real do ministral-3 |
| 188 | 3 | Formato conferido contra o exemplo existente com o mesmo nome (SKILL.md): mesmo frontmatter, `name` em minúsculas com hífen se o exemplo é assim, `name` = pasta se o exemplo é assim. Não confere → feedback e nova tentativa; o arquivo não é gravado assim | skill sem frontmatter não é reconhecida pelo opencode |
| 189 | 3 | Imagem de teste: PNG gerado sem dependências (fonte 5×7 ampliada ×7 com suavização; "TESTE ALFRED 42", lido pelo tesseract 5.3.4 em escalas 5–9) em `<dados>/amostras`, no lugar do marcador `IMAGEM_DE_TESTE` ou de imagem suposta inexistente que a pessoa não citou. Confere pelo stdout ou pelo arquivo que o comando acabou de gravar; senão `nao_verificado`. Marcador dentro de arquivo vira `/caminho/da/imagem.png` | brief item 3 |
| 190 | 3 | Teste com a imagem gerada que falha ou não traz o texto: uma correção pelo modelo (erro + uso documentado como feedback). Se a correção tira uma opção inexistente, os arquivos deste plano que a mostram são ajustados (mesma conferência de formato; só no Livre, onde a escrita é automática) | o ministral-3 documentou `--lang` na skill |
| 191 | 3 | Teste com a imagem gerada que abriria outro assistente de IA (`opencode run`, `claude`, `codex`, `ollama run`…) não é executado: vai direto para a correção. Regra (5) do planejador pede o programa direto | o ministral-3 testou com `opencode run` (256 s) |
| 192 | 3 | Passo de escrita só de pasta (`mkdir -p`, `x/`, pasta existente) é feito pelo Alfred sem modelo; conteúdo que o plano já trouxe (`args.arquivos` com objetos ou "com o seguinte conteúdo:") é gravado sem chamada se o formato confere; script com `#!` sai executável | economia de chamadas/tempo no orçamento de 5/300 s |
| 193 | 3 | "esteira" some dos tipos do planejador sem projeto e, se vier, é `pulado` com motivo; comando sem permissão de execução vira exit 126 com o comando de ajuste | plano real do ministral-3 |
| 194 | — | Orçamento da conversa (5 chamadas/300 s no perfil do operador, persistente por conversa) não foi afrouxado. Limite esgotado vira aviso que diz qual (chamadas X de Y ou tempo N s, lidos do saldo) e onde aumentar; "Tempo por conversa (s)" entra no cartão Harness das Configurações ao lado de "Chamadas por conversa". Falha do harness com o saldo no fim ("nenhum runtime/modelo local" com prazo ~0) é explicada como limite | regras; o aviso da 2.3.1 apontava "Opções → Custo", que não tem esses campos |
| 195 | — | Em Só local o harness acrescenta "frontier desligado… nada foi enviado" a qualquer falha local: a nota sai antes de classificar a causa (tempo, memória, Ollama parado) | aviso dizia "o pedido precisava de modelo externo" num timeout |
| 196 | 4 | Prova 1 no modelo real com o backend do branch em pasta de dados separada (banco do app intocado), harness.json/app.json do operador e CLIs externos falsos que só registram. A skill final ficou instalada em `~/.config/opencode/skills/ocr/` (era o pedido do operador); os artefatos das rodadas intermediárias foram apagados | brief item 4 |
| 197 | T10 | Passo novo do T10 numa conversa própria (o orçamento da principal já foi gasto pelos passos anteriores): escrita em pasta somente leitura explicada, só a chamada do plano gasta, "Tentar de novo" pelo IPC continua do passo falho sem repetir o comando | brief item 4 |

## Acabamento 2.3.4 (brief em `docs/brief-acabamento.md`)

| # | Item | Decisão | Motivo |
|---|---|---|---|
| 198 | — | Nenhuma outra rodada saiu depois da 2.3.3: release v2.3.4; baseline real da 2.3.3 rodada antes de mexer — backend 270, harness 373 (8 skips), markdown 34 = 677 | regra do brief |
| 199 | 1 | `assistente_ia(argv)` reconhece comando que invoca outra IA: `claude`, `codex`, `gemini`, `aider`, `cursor-agent`, `llm`, `chatgpt`, `sgpt`, `copilot`, `opencode run` (ou `opencode` sozinho, que abre a interface com modelo) e `ollama run`. Versão, ajuda e subcomandos de listagem/configuração (`opencode debug skill`, `opencode models`, `claude mcp`…) não contam. Só `ollama run` de modelo que não termina em `:cloud` é "comprovadamente local" | brief item 1 |
| 200 | 1 | Em Só local, passo que invocaria IA não comprovadamente local não roda: o plano fica interrompido com aviso `ia_externa` e as saídas "Rodar mesmo assim (pode sair do computador; custo desconhecido)", "Continuar sem este passo" e "Encerrar". A autorização vale só para aquele passo (`_ia_autorizada`). Nos outros destinos roda. Todo subprocesso de IA (rodado ou não) entra em `trabalho.subprocessos_ia` com destino e custo ("desconhecido" para IA externa) | brief item 1; Só local continua teto rígido |
| 201 | 1/4 | Passo de teste/verificação que abriria outra IA não roda em destino nenhum: com a imagem gerada vai para a correção única (2.3.3); sem imagem vira "pulado" com o motivo ("não é teste de uso real; o reconhecimento é conferido pela listagem da ferramenta"). Correção que também não poderia rodar não vale como recuperação | brief item 4 |
| 202 | 4 | Reconhecimento sem modelo: arquivo criado numa pasta de extensão descoberta de uma ferramenta com listagem conhecida (`opencode` → `opencode debug skill`) é conferido no fim do plano — nome e caminho na listagem. A saída vai para um arquivo temporário, não pipe: o opencode corta a listagem em ~64 KB num pipe (com 50+ skills a "ocr" sumia) | achado na prova real |
| 203 | 4 | Evidência do teste: o trecho lido (`texto_lido`) fica no passo e vai para o resultado ("a imagem de teste virou o texto …"); exit 0 sozinho nunca é apresentado como prova. A correção do teste recebe a lista de programas descobertos que não são IA, com o uso, e um `--` solto no fim do comando corrigido é tirado | prova real: o modelo corrigiu para o programa do exemplo e depois com `--` |
| 204 | 2 | A resposta da tarefa é montada pelo Alfred, sem chamada a mais (`resumo_tarefa`): título ("Skill OCR criada e testada."), reconhecimento, evidência do teste, arquivos um por linha (com `~/`), "Para usar, peça ao <ferramenta> o que a skill descreve: <1ª frase da descrição>", recuperações, passos com erro, não verificados e pulados, limpeza, e custo/destino externo quando houver. O objetivo do plano sai da resposta e fica no log | brief item 2; sem gastar o orçamento de 5 chamadas |
| 205 | 2 | Log salvo sempre em `trabalho.passos_log` (em português) e mostrado em "Detalhes da execução" recolhido, com versão, destino, custo, tempo, passos com comando/código/explicação/recuperação/evidência, terminal, chamadas de modelo traduzidas, subprocessos de IA, reconhecimento, limpeza e contexto. Abre sozinho se algum passo falhou, se algum comando saiu com código diferente de zero ou se o turno falhou. "Copiar log" entrega o texto completo pelo IPC já existente (`app:copiar`) | brief item 2 |
| 206 | 2 | Listas são somadas por `atualizar_trabalho`: o log de uma execução retomada substitui o anterior (zerado antes), senão passos apareciam duplicados e "falhos" depois do sucesso | achado no T10 |
| 207 | 3 | Tempo real: `dur_ms` do turno do agente = do envio (ou de cada retomada) ao fim, somando as execuções; antes o plano não gravava duração e a tela dizia "0 ms" | brief item 3 |
| 208 | 3 | Cartão de alterações: um arquivo por linha (sem repetição), um botão só "Ver diff · <arquivos>" que abre todos os diffs do turno, um por arquivo, e a frase do que o Desfazer cobre (arquivos voltam; os criados pela tarefa são apagados; efeitos fora da pasta não voltam) | brief itens 3 e 8 |
| 209 | 5 | Versão: o app mostra `app.getVersion()` (fonte única: `package.json`) no rodapé da lateral; um toque abre o Sobre com app, serviço, estado da atualização e licença. O serviço tem `alfred_versao.py` (3.3.4 = app 2.3.4 com o primeiro número + 1); o Electron passa `ALFRED_APP_VERSAO` ao serviço, que grava `{app, servico, diverge}` em todo turno. Divergência vira faixa de aviso no Sobre. `tests/teste_acabamento.py` confere a regra contra o `package.json`; T10/T11 conferem a tela contra o pacote | brief item 5 |
| 210 | 6 | Tradução na tela e no log: fontes (modelo local, ferramenta externa…), situações (ok, respondeu sem validação automática…), etapas (`p6-c1` → "passo 6 (correção do teste)"), estados dos passos (feito, não verificado, terminou com erro (explicado)…). Os códigos continuam só nos campos técnicos do banco | brief item 6 |
| 211 | 7 | Comando com código diferente de zero (fora do teste com imagem, que já tem `nao_verificado`) vira estado `com_erro`, resolvido como antes (a tarefa segue — comportamento da 2.3.3 mantido) mas dito: explicação em português no passo, "Atenção, passo N…" no resultado e detalhe aberto | brief item 7 sem mudar o agente |
| 212 | 8 | O que o teste com a imagem gerada grava na pasta (argumento ou argumento + `.txt` que não existiam antes) é apagado no fim da tarefa, com "Limpeza: apaguei…" no resultado; a imagem gerada (em `<dados>/amostras`, fora da pasta pessoal) também. O que não puder ser apagado aparece em "Ficou:" | brief item 8 |
| 213 | 9 | Sugestão de recurso (sandbox, skills, supervisora, RAG, projeto) não aparece enquanto o turno mais recente for uma tarefa concluída com sucesso; volta num momento neutro (depois da próxima mensagem). Continua só na conversa em que apareceu primeiro, e dispensar/recusar é permanente | brief item 9 |
| 214 | provas | Prova 1 no modelo real com o backend do branch em pasta separada (`ALFRED_APP_VERSAO=2.3.4`), harness.json/app.json do operador e CLIs externos falsos; a skill da 2.3.3 foi guardada antes e a nova (reconhecida e testada) ficou instalada | brief provas 1 e 5 |

## Evolução de erros e orçamento — trabalho em andamento

| # | Item | Decisão | Motivo |
|---|---|---|---|
| 215 | 00A | Guardar o código principal do harness no trabalho e preservar o nome escolhido apenas como contexto técnico; timeout externo não vira ausência do fallback local | o prefixo anterior classificava qualquer falha como rejeição do modelo |
| 216 | 00B | Chamadas e tempo por conversa são ilimitados (`null`) quando não configurados; presets continuam podendo impor limites menores | liberar o padrão sem enfraquecer um preset escolhido |
| 217 | 00B | Timeout sem artefato libera a reserva de chamada; a tentativa e o custo informado continuam registrados | distinguir tentativa de consumo do limite sem inventar custo zero |
| 218 | 00B | Campos omitidos em configurações antigas ficam sem limite e geram dica dispensável; valores gravados sem informação de origem são preservados | os mesmos valores podem ter sido escolhidos explicitamente ou herdados; é preciso preservar escolhas |
| 219 | 01 | Seletor acompanha `ValidatorMode`, inclusive `custom` com identificador explícito; valor desconhecido é exibido como inválido | `schema` é nível de validação, não modo de validador |
| 220 | 00C | Ação explícita remove o limite apenas da conversa e retoma consulta não enviada ou passo interrompido; presets seguem restritivos | continuidade sem trocar destino nem repetir passos concluídos |
| 221 | 00C | Ao aproximar-se do limite, agente pausa antes de análise/escrita e antes de nova tentativa de geração, grava Markdown redigido e artefato local | reservar margem sem nova chamada de modelo |
| 222 | 00B | O saldo distingue tempo e custo observados dos valores debitados; snapshots antigos usam os valores observados como débito conservador | manter histórico visível e não debitar falha comprovada antes da geração |
| 223 | 04 | Realce de sintaxe local por tokens simples em nós React para Python, JavaScript, TypeScript, JSON, shell e SQL; acima de 100 KiB ou sem linguagem reconhecida o bloco fica em texto simples | não interpretar HTML nem carregar dependências ou conteúdo remoto |
| 224 | 06 | Estimativa de contexto distingue código/JSON (3,2 caracteres por token) e prosa (3,8), com margem de 10%; bandeja conferida visualmente e nos PNGs 22×22 e 44×44 | reduzir subestimativa e conferir os tamanhos usados pelo Electron |
| 225 | 06 | Validação do `.deb` usa Ubuntu já disponível, sem rede e sem instalar dependências; no Ubuntu 24.04 limpo a configuração do pacote 2.3.4 falhou por bibliotecas gráficas ausentes | registrar a limitação sem baixar ou instalar componentes do sistema |
| 226 | 00B | Opções grava os três limites juntos, registra origem explícita em arquivo local `0600`, preserva a configuração pendente e informa a necessidade de reinício; arquivo externo passado por `--harness-config` continua sendo editado pelo operador | evitar perda de ajustes e distinguir futuras escolhas explícitas |
| 227 | 13 | Workspace pessoal usa um projeto e uma skill própria por escopo; instruções e skills também ficam na raiz como referência, com cópias locais independentes | permitir uso no Alfred atual sem incluir a raiz comum como diretório de todos os projetos |
| 228 | 15 | A sincronização cooperativa de taint usa arquivo de trava privado separado do SQLite, com espera limitada e verificação de identidade | serializar instâncias atualizadas sem interferir nos bloqueios internos do banco |
| 229 | 15 | Após conteúdo web, comandos e passos de escrita, esteira ou ação externa são bloqueados até existir fluxo seguro de aprovação | evitar efeitos induzidos por conteúdo externo enquanto a integração permanece experimental |
| 230 | 15 | O supervisor experimental retém a reserva de perfil até o processo inicial do namespace e o grupo isolado terminarem; se o prazo esgotar, conserva a reserva | impedir reutilização enquanto o sandbox ainda está encerrando |
| 231 | 15 | O navegador experimental revalida consentimento, destino, regime e modo antes do acesso e falha fechado sem fonte de modo; mudanças de conversa usam a mesma trava | evitar uso de política antiga enquanto a pessoa altera privacidade ou autorização |
| 232 | 15 | Domínios são listas explícitas, vazias por padrão e isoladas por conversa ou projeto; a sessão revalida a lista atual e o broker ainda verifica os endereços resolvidos | impedir que conteúdo ou uma configuração antiga ampliem o acesso web |
| 233 | 15 | O modo web efetivo considera o mais restritivo entre o processo e a configuração salva; gravações cooperativas e buscas compartilham trava própria | aplicar imediatamente uma mudança para privado e impedir corrida durante requisições |
| 234 | 15 | O filtro de DNS inspeciona IPv4 embutido em NAT64 conhecido e bloqueia a faixa de tradução local, sem confiar somente em `is_global` | impedir que um endereço IPv6 aparentemente global represente destino IPv4 interno |
| 235 | 15 | O navegador experimental exige filtro seccomp por arquitetura, bloqueando conexões, aceitação, io_uring e sockets de rede, mas preservando IPC interno necessário ao Chrome | impedir acesso direto a sockets montados e falhar fechado em plataformas sem filtro |
| 236 | 15 | O broker experimental só conecta IPv4 público validado, ainda que o DNS retorne IPv6 global; redes e sites somente IPv6 falham fechados | impedir tradução NAT64 por prefixos específicos impossíveis de reconhecer pelo endereço isolado |
| 237 | 11 | A autorrecuperação recusa passos em estados resolvidos, códigos explícitos de recusa e bloqueio, e metadados malformados; código textual único é normalizado | impedir que uma recusa ou estado concluído seja replanejado como falha de formato |
| 238 | 17 | A configuração de domínios substitui listas explícitas por conversa ou projeto; as rotas são restritas por método e caminho, sem query no IPC | preparar autorização sem abrir navegador ou liberar rede |
| 239 | 0 | O job de empacotamento deixa de ignorar falhas em push no main e tags | refletir no CI a exigência de pacote e T11 efetivamente verdes |
| 240 | 17 | A consulta de estado do navegador retorna indisponível e domínios autorizados enquanto o controlador não está integrado | oferecer leitura fiel da configuração sem prometer navegação nem abrir processos |
| 241 | 17 | A consulta de domínios distingue listas locais e herdadas, além da união efetiva | evitar promover acidentalmente permissões de projeto para a conversa durante edição |
| 242 | 18 | Projeto e opções da conversa editam apenas sua própria lista de domínios e mostram as permissões herdadas separadamente | permitir configuração explícita sem promover permissões entre escopos |
| 243 | 18 | O consentimento para web externa é um controle explícito e reversível da conversa, desligado por padrão e sujeito ao modo de privacidade | permitir à pessoa autorizar ou revogar acesso sem iniciar navegação |
| 244 | 15 | A preparação do navegador valida o modo sob a mesma trava usada pelas requisições, antes de lançar o processo | impedir mudança concorrente de privacidade durante a inicialização |
| 245 | 15 | Inicialização cancelada fecha o processo mesmo quando o encerramento coincide com sua criação | não deixar navegador ativo depois de um fechamento concorrente |
| 246 | 17 | Eventos SSE de navegador aceitam somente IDs validados e estado enumerado, copiando o payload e recusando campos extras | impedir vazamento acidental de URL ou conteúdo pelo canal de eventos |
| 247 | 18 | A alteração de consentimento web fica bloqueada enquanto a gravação está pendente e só atualiza o estado exibido após confirmação | impedir cliques rápidos de produzirem uma autorização diferente da mostrada |
| 248 | 18 | Eventos válidos de handoff geram uma notificação por transição e indicador de bandeja, sem URL ou conteúdo | chamar atenção da pessoa sem duplicar avisos ou expor dados da página |
| 249 | 18 | A saída explícita pede confirmação quando há handoff aguardando, além dos trabalhos em andamento | alertar que sair fecha os navegadores e interrompe o serviço |
| 250 | 18 | O consentimento aberto é consultado periodicamente e após cada gravação, cancelando leituras anteriores | refletir alterações externas sem permitir que resposta antiga sobrescreva o estado atual |
| 251 | 18 | Login e CAPTCHA com causa estruturada não abrem detalhes automaticamente; falhas independentes continuam destacadas | tratar handoff como ação pessoal sem esconder erros reais |
| 252 | 0 | Por decisão expressa do operador, limites antigos sem origem comprovada são liberados uma vez; limites com origem explícita correspondente e arquivo externo são preservados | resolver a ambiguidade histórica sem inventar se o valor antigo foi escolhido |
| 253 | 0 | A preparação da 2.3.5 usa serviço 3.3.5 e verifica atualização a partir do AppImage 2.3.4 publicado, inclusive rejeição de pacote adulterado | garantir que a versão e o caminho de atualização correspondem aos artefatos preparados |
