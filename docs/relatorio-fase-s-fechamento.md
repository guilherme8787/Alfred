# Relatório — Fase S (simplificação) e fechamento das pontas soltas

Escopo: [`docs/brief-fase-s.md`](brief-fase-s.md) (decisão D8 do operador). Decisões: `docs/decisoes-execucao.md`,
itens 95–122. Data: 2026-12-06.

Merges no `main`, cada um com push e CI verde:

| Merge | Conteúdo | CI |
|---|---|---|
| `d5b6741` | Parte A (A1–A5) | verde: backend, harness 3.10/3.12, app |
| `fcd4167` | Parte B (B1–B9) | verde: backend, harness 3.10/3.12, app, **pacote** (dist + T11) |
| `1cdcf2b` | correção 2.1.1 (comando do Livre sem segredos do Alfred) | verde: os 5 jobs |
| `4a70357` | correção 2.1.2 (conversa na pasta pessoal lê arquivos e vê a pasta) | verde: os 5 jobs |

Releases, cada uma com AppImage, .deb, `latest-linux.yml` e `SHA256SUMS`:

| Release | Tag | AppImage (SHA-256) | .deb (SHA-256) | Por quê |
|---|---|---|---|---|
| [v2.1.0](https://github.com/guilherme8787/Alfred/releases/tag/v2.1.0) | `fcd4167` | `90589f1a…56b89` | `d40927fa…dad2e` | a release pedida no brief (A + B) |
| [v2.1.1](https://github.com/guilherme8787/Alfred/releases/tag/v2.1.1) | `1cdcf2b` | `4a39ac83…03f3e` | `bf7086fc…30189` | revisão de segurança depois da 2.1.0: comandos do Livre herdavam as chaves de API do cofre (decisão 121) |
| [**v2.1.2**](https://github.com/guilherme8787/Alfred/releases/tag/v2.1.2) (a recomendada) | `4a70357` | `8ca4d7d1…64cac` | `fd6cd519…bcbf8` | revisão do caminho padrão: na pasta pessoal, o passo "ler" falhava e a consulta não via a pasta (decisão 122) |

As notas da 2.1.0 e da 2.1.1 apontam para a 2.1.2.

## Evidências por bloco

### Parte A — simplificação

| Bloco | Entrega | Evidência |
|---|---|---|
| A1 | Na pasta pessoal (sem diretório alvo), o contexto leva o primeiro nível da pasta, só nomes (2.1.2). Abre direto numa conversa pronta (`POST /v1/conversas/inicial`): composer em foco, "O que vamos fazer?", sugestões tocáveis; sem onboarding, projeto ou pasta; conversa avulsa na última pasta (ou na pessoal), trocável pelo topo, por `/pasta` ou falando; "transforma isso num projeto"; sidebar mínima (Nova conversa, Recentes, Projetos); Opções e Detalhes fechados; dicas dispensáveis, uma por vez | TS1 (backend e T10 passo 2), `TS4Atalhos.test_virar_projeto_leva_memoria`, T10 passos 2 e 8 |
| A2 | Menu **Opções** (gaveta) com seletor de modelo, segmentos de modo, interruptores de sandbox/skills/supervisora, juiz, tetos de custo, catálogo de skills, RAG por projeto, modo padrão de conversa nova e todas as telas de antes; comandos `/pasta /modelo /modo /sandbox /skills /rag /supervisora /projeto /custo /desfazer` e linguagem natural com o mesmo efeito, registrado por origem | TS4, TS7 (T10 passo 3: 7 ajustes com origem `opcoes`), T10 passo 8 (20 telas pelas Opções) |
| A3 | Recusa direta, soft ou incerta explicada em uma frase; saídas inline local / trocar / reformular / manter; a escolha vira turno filho no mesmo saldo, registrada com o tipo de recusa; incerta mostra a resposta e as saídas discretas; no Livre o destaque é o modelo local; destinos de recusa e modelo local funcionam de fábrica | TS6 (2 testes), TC5 intacto, T10 passo 5 |
| A4 | Livre: comandos sem nenhuma variável `ALFRED_*`/`HARNESS_*` (chaves do cofre; 2.1.1); escrita direta com ponto de retorno e desfazer (recusa sobrescrever mudança posterior), diff e saída de comandos recolhíveis, comandos na pasta (ou no sandbox), destrutivo fora da pasta pede uma confirmação; Equilibrado pergunta antes de escrever (com o diff) e de comando que não é consulta; Protegido é o comportamento da 2.0 | TS2 (5 testes: edição e desfazer, arquivo novo, ambiente recebido pelo comando, pasta sem diretório principal, destrutivo), `Equilibrado`, TS3, T10 passo 4 |
| A5 | Migração v5 com backup: conversas da 2.0 viram Protegido (modo, permissões e memória preservados), aviso único dispensável; README, AGENTS.md, arquitetura e textos do app na experiência simples | TS5 (com dump real da 2.0.0), `MigracaoBackup` |

### Parte B — fechamento das pontas soltas

| Bloco | Lacuna | Entrega | Evidência |
|---|---|---|---|
| B1 | 4 | Laço de 20 rodadas da suíte do backend na baseline (`main` 074bbe5): **reproduzido** na rodada 17 — `teste_alfred.ChavesDeAPI.test_prazo_encerra_a_chamada` ("não consegui falar com … TimeoutError" no lugar de "passou de 7s"). Causa: o timeout do socket da chamada de API vencia o vigia de prazo (a mesma corrida que a decisão 12 corrigiu só para o Ollama). Corrigido na causa; teste determinístico força o caminho. Achado também o TD3 (RAG) intermitente por `hash()` aleatório no embedding falso (7 de 1501 sementes; `PYTHONHASHSEED=617` reproduz) | `Lacuna4PrazoDaApi`, `teste_rag` com `PYTHONHASHSEED=617/12/282`, laço de prova (seção Testes) |
| B2 | — | Seção "Evidências pendentes do B0–B6" abaixo; 5 gaps que só tinham cobertura indireta ganharam teste direto | `teste_gaps_b` (G11, G14, G18, G21, G24) |
| B3 | 19 | Causa: o `/healthz` declarava o Ollama "indisponível" quando faltava só `/api/version`, enquanto o fallback usa `/api/tags`. Agora cai para `/api/tags`; `provedores.local` é a fonte única da home, das Opções e da Visão geral | `Lacuna19EstadoLocal`, T10 passos 3 e 8 |
| B4 | 13 | Reservas do agente no SQLite com expiração (15 min, renovada pelo dono; vencidas limpas na subida); tickets da API seguem só em memória (decisão do B) e o reinício não reexecuta nada | `Lacuna13Reservas` (2 testes), TC7 |
| B5 | 16 | Job `pacote` no CI: `dist` + T11 nos pacotes extraídos (`app/test/t11.sh`), `continue-on-error`, em push no `main`, tags e disparo manual | `.github/workflows/ci.yml`; verde nos merges `fcd4167` e `1cdcf2b` |
| B6 | 17 | Expurgo de `comandos` com 30 dias na subida | `Lacuna17ExpurgoComandos` |
| B7 | 18 | Threads de fundo num `Fundo` que o fechamento espera; canos do subprocesso fechados por quem os lê; servidores, conexões e arquivos de teste fechados | saída da suíte (seção Testes) |
| B8 | 5 | Medido num repositório real grande; `ranquear` com `math.sumprod` + top-k; busca parcial avisada no rótulo | `Lacuna5Desempenho`; números abaixo |
| B9 | 1 e 2 | `docker pull python:3.12-slim` e `ollama pull nomic-embed-text` feitos; E2E do sandbox real 3/3; turno de agente real no sandbox; projeto real reindexado com embedding real e TD4 repetido com ele | seção Smoke |

**B8, números (repositório real de 1985 arquivos, máquina com RTX 4060 Ti):** 10.831 trechos, todos com vetor
`nomic-embed-text` (768 dimensões); vetores 31,7 MiB; banco 84 MiB; indexação 345 s. Rota de contexto completa
(FTS5 + embedding da pergunta + vetorial + montagem): **~470 ms por consulta** com a máquina quieta (16 consultas
entre 466 e 564 ms). Com três suítes rodando em paralelo na mesma máquina houve picos de 8,8 s e 10,7 s. Decomposição
(quieta): embedding da pergunta 10–20 ms, SELECT 26–41 ms, desempacotar 6–18 ms, cosseno 390–415 ms. Depois da
otimização: 10.831 vetores em ~220 ms (antes ~360–400 ms, mesmo top-1); 20.000 × 768 (o limite do índice) em
~0,40 s. ANN não foi necessário.

## TS1–TS7

| Teste | Onde | Resultado |
|---|---|---|
| TS1 instalação limpa: primeira mensagem sem onboarding, projeto ou pasta | `TS1PrimeiraMensagem` + T10 passo 2 | ok |
| TS2 Livre: edição direta, testes rodados, nenhuma aprovação; "desfaz isso" restaura | `TS2Livre` (3) + T10 passo 4 | ok |
| TS3 Protegido pelo menu: worktree, diff aprovado e sandbox | `TS3Protegido` | ok |
| TS4 `/pasta`, `/modelo`, `/sandbox` e linguagem natural: mesmo efeito registrado | `TS4Atalhos` (2) | ok |
| TS5 instalação 2.0.0 com permissões atualiza sem perder modo, conversas nem memória | `TS5Atualizacao` (dump da 2.0.0) | ok |
| TS6 soft refuse: detecta, oferece saídas inline, responde no mesmo fio com contexto | `TS6SoftRefuse` (2) + T10 passo 5 | ok |
| TS7 Opções: modelo, modo, sandbox, custo, skills, RAG e supervisora por controles, efeito imediato | T10 passo 3 | ok |

## Testes

| Suíte | Testes | Resultado |
|---|---|---|
| backend (`tests/`) | 209 | OK (local e no CI dos quatro merges); laço de prova (abaixo) |
| — `teste_alfred` 100 · `teste_harness_http` 17 · `teste_fase_s` 18 · `teste_conversas` 13 · `teste_app` 12 · `teste_agente` 9 · `teste_estrutura` 7 · `teste_hardening` 6 · `teste_supervisao` 6 · `teste_custo` 5 · `teste_gaps_b` 5 · `teste_rag` 5 · `teste_chaves` 2 · `teste_esteiras` 2 · `teste_skills` 2 | 209 | |
| harness (`harness/tests`) | 371 | OK, 8 skips de E2E opt-in |
| E2E real do sandbox (`HARNESS_E2E_SANDBOX=1`, Docker, `python:3.12-slim`) | 3 | OK (rede, privilégio/socket/somente leitura, timeout) |
| T10 (Electron, fakes) | 10 passos | OK |
| T11 (AppImage e .deb extraídos, `PATH` vazio) | 10 + 10 passos | OK na 2.1.0, 2.1.1 e 2.1.2 (local) e no job `pacote` do CI |
| auto-update local (`app/test/atualizacao.sh`) | 2 cenários × 6 caminhos | OK: 2.0.0→2.1.0; 2.0.0 e 2.1.0→2.1.1; 2.0.0, 2.1.0 e 2.1.1→2.1.2 (adulterado recusado pelo SHA-512 e anterior intacto; atualizado e conferido) |
| auto-update real pelo GitHub | 6 | OK, sempre com o SHA-256 publicado: v2.0.0 → 2.1.0; v2.0.0 e v2.1.0 → 2.1.1; **v2.0.0, v2.1.0 e v2.1.1 → 2.1.2** (`8ca4d7d1…64cac`); o AppImage atualizado migrou o banco da 2.0.0 de v4 para v5 |
| **Total unitários/funcionais** | **580** (209 + 371) | |

Laço da lacuna 4: baseline 20 rodadas — 19 OK, 1 falha (rodada 17, acima). Laço de prova no `main` corrigido (`fcd4167`, 207 testes): **20 de 20 OK**.
Saída da suíte (lacuna 18): baseline com ~250 `ResourceWarning` por rodada e "Cannot operate on a closed database"
em 7 de 20 rodadas; depois (laço de prova, 20 rodadas): **0** `ResourceWarning` e **0** "closed database"; resta um `ConnectionResetError` impresso pelo `socketserver` de teste em 5 de 20 rodadas (cliente fecha a conexão antes do servidor ler; não falha teste — ver N8).

## Smoke e chamadas reais

Teto acumulado de 6 chamadas externas/CLI: 5 usadas antes; **0 nesta fase** (resta 1). Runtimes locais não contam,
mas ficam registrados:

| # | Destino | Finalidade | Resultado | Custo |
|---|---|---|---|---|
| L1 | Ollama `ministral-3:bench-32k` (local, GPU) | planejador do turno de agente real (lacuna 1) | plano JSON de 2 passos | US$ 0 |
| L2 | idem | revisor do mesmo turno (passo "analisar") | concluído | US$ 0 |
| L3 | Docker `python:3.12-slim` (sem rede) | passo sandbox: `python -m unittest -v` | exit 0, 1 teste ok, rede desligada, 2 arquivos copiados | — |
| L4 | Ollama `nomic-embed-text` (local) | embeddings: clone do Alfred (1111 trechos), TD4 real, repositório grande (10.831 trechos), consultas | todos vetorizados; TD4 trocou só os 5 trechos do arquivo alterado (1106 intactos) | US$ 0 |
| L5 | Docker `python:3.12-slim` | E2E `RealSandboxTest` | 3/3 | — |

Turno de agente real: conversa Protegida em perfil temporário e modo privado (nenhum envio externo possível), 79 s,
plano aprovado, sandbox com exit 0, repositório intacto (`git status` vazio), token ausente do log.

## Evidências pendentes do B0–B6

### Contagem do fechamento anterior (v1.0.0, `ec5937a`), reconciliada

Medido agora num worktree da tag, por loader (`countTestCases`) e pelo runner (`Ran N`):

| Suíte | Loader | Runner |
|---|---|---|
| ponte (`teste_*.py` da raiz) | 142 | Ran 142, OK |
| controlador (`tools/test_alfred_backlog.py` 1 + `tools/test_backlog_generico.py` 2) | 3 | Ran 1 + Ran 2, OK |
| `backlog/harness-implementation/tools/test_tools.py` | 0 | Ran 0 |
| harness | 371 | Ran 371, OK (8 skips) |
| **Total** | **516** | **516** (508 executados + 8 E2E opt-in pulados) |

**499 × 498.** No fechamento das lacunas L1–L6 (`0bd4917`), o texto dizia "499 testes", mas a tabela do mesmo
relatório somava 371 + 124 + 3 = **498**, e o runner nesse commit dá exatamente 498 (ponte 124, controlador 3,
harness 371). Era erro de soma no resumo, não teste a mais nem a menos. De 498 para 516: +18 testes da ponte
(B1–B5: hardening, app, esteiras), controlador e harness iguais.

### G01–G28

| Gap | Estado | Teste |
|---|---|---|
| G01 Presets | fechado | `teste_app.T1Preset` (2) |
| G02 Fases em tempo real | fechado | `teste_app.T6Job` (fase no ticket) |
| G03 Linha do tempo por tentativa | fechado | `teste_app.T2JsonEstrito` |
| G04 Cancelar execução | fechado | `teste_app.T6Job`, `teste_alfred.Cancelamento` |
| G05 Listar tickets | fechado | `teste_app.T6Job` |
| G06 Login dos CLIs | fechado | `teste_harness_http.Leituras.test_provedores_sem_chamar_modelo` |
| G07 Configuração efetiva redigida | fechado | `teste_app.T7Config`, `teste_gaps_b.G21Decisor` |
| G08 Gravar configuração | fechado | `teste_app.T7Config` |
| G09 Validadores e sandbox | fechado | `teste_app.T8Sandbox` (4) + E2E real 3/3 |
| G10 Status das esteiras | fechado | `teste_app.T9Esteira` |
| G11 Diagnóstico | fechado | `teste_gaps_b.G11Diagnostico` (novo) |
| G12 Filtros do histórico | fechado | `teste_alfred.Historico` |
| G13 Telemetria por período | fechado | `teste_harness_http.Leituras.test_reservas_orcamento_telemetria` |
| G14 Eventos SSE | fechado | `teste_gaps_b.G14Eventos` (novo), T10 (notificação) |
| G15 Defesa do navegador | fechado | `teste_hardening` (6) |
| G16 Servir UI | removido no B0 (a UI é o Electron) | — |
| G17 Reabrir resultado por `request_id` | fechado | `teste_harness_http.RotaHarness`, `teste_app.T6Job` |
| G18 Pergunta na decisão | fechado | `teste_gaps_b.G18PerguntaNaDecisao` (novo) |
| G19 Checklist de primeiro uso | fechado (o assistente continua, opcional) | T10 passo 8 (tela "Assistente de configuração") |
| G20 Conversas com orçamento | fechado | `teste_harness_http` (G20) |
| G21 Decisor técnico | fechado | `teste_gaps_b.G21Decisor` (novo) |
| G22 Trocar modo sem reiniciar | fechado por G27 (troca pela tela reinicia o sidecar, avisando jobs) | `teste_app.T7Config` |
| G23 Tier e rejeições | fechado | `teste_harness_http.Leituras.test_reservas_orcamento_telemetria` |
| G24 Bridge × alfred no mesmo estado | fechado | `teste_gaps_b.G24MesmoEstado` (novo) |
| G25 Orçamento diário + teto auditado | fechado | `teste_app.T4Orcamento`, `teste_custo` |
| G26 Política do sandbox | fechado | `teste_app.T8Sandbox` |
| G27 Troca de modo pela tela | fechado | `teste_app.T7Config.test_put_invalido_nao_grava_e_modo_reinicia` |
| G28 Controle de esteiras | fechado | `teste_app.T9Esteira`, `teste_esteiras` |

Nenhum gap em bloqueio externo.

### As 3 chamadas reais do smoke do B5

| # | Destino | Finalidade | Custo |
|---|---|---|---|
| 1 | Claude CLI 2.1.332 (preset Rápido) | "Responda somente com a palavra OK." pelo app | US$ 0,0213 (2,0 s) |
| 2 | Codex CLI 0.164.0 (preset Rápido) | idem | desconhecido (5,5 s) |
| 3 | Ollama `dolphin-mistral:latest`, modo privado | idem | US$ 0 (1,7 s, CPU) |

### Destino dos achados da revisão B6 (`docs/revisao-codex-luna-electron.md`)

| # | Achado | Destino |
|---|---|---|
| 1 | Corrida na porta efêmera (token a outro processo) | corrigido: token só depois do anúncio do `bind` do próprio filho (`sidecar.ts`) |
| 2 | Feed de atualização via HTTP; manifesto sem assinatura | corrigido em parte (feed alternativo só em teste e HTTPS fora do loopback); assinatura recusada por ora — lacuna 6 |
| 3 | Renderer poderia copiar o token | corrigido: confirmação nativa e limpeza em 30 s |

### Stash local

`git stash list` no clone original (acessível): `stash@{0}: On feat/harness: copias locais antes do alfred 1` —
confirmado presente e intocado.

## Lacunas e pontas soltas

Estado de cada lacuna do relatório anterior:

| # | Lacuna anterior | Estado agora |
|---|---|---|
| 1 | Sandbox real não exercitado | **fechada com teste**: imagem baixada; E2E real 3/3; turno de agente real com passo no sandbox (exit 0, sem rede) |
| 2 | RAG com embedding real não testado | **fechada com teste**: `nomic-embed-text` baixado; projeto real reindexado com embeddings; TD4 repetido com o embedding real (só o arquivo alterado trocou de vetores) |
| 3 | Agente, skills e supervisora sem IA real | **parcial**: agente real com modelo local (plano + revisão + sandbox). Skills e supervisora seguem só com fakes; Claude/Codex reais no Livre não exercitados (teto: resta 1 chamada externa). Pendência do operador: ampliar o teto para 2–4 chamadas |
| 4 | Teste da ponte intermitente | **fechada com teste**: reproduzido (rodada 17 de 20), causa corrigida, teste determinístico; laço de prova 20/20 OK |
| 5 | Busca vetorial lenta | **fechada com teste**: medida (~470 ms por consulta em 10.831 vetores reais), otimizada (~0,40 s no limite de 20 mil), corte avisado no rótulo; teste de desempenho |
| 6 | Manifesto de atualização sem assinatura independente | **pendência do operador**: decidir a infraestrutura de chave (o electron-updater no Linux não verifica assinatura de editor); confiança atual: TLS do GitHub + SHA-512 |
| 7 | Janela do app aberta de `release/` apagada no build | **fechada**: a 2.1.0 foi gerada em `app/release-2.1.0/` (ignorada pelo git), sem tocar na pasta da 2.0.0 |
| 8 | `.deb` não instalado no sistema | **pendência do operador**: `sudo apt install ./Alfred-2.1.0-amd64.deb` numa máquina limpa (o agente não instala pacote de sistema) |
| 9 | PR não é executado | inalterada (decisão 65); no Livre, `git push`/`gh pr create` pedidos como comando rodam na pasta |
| 10 | Memória automática só por marcadores | inalterada (baixa) |
| 11 | Tokens estimados em 4 caracteres | inalterada (baixa) |
| 12 | Seleção de skills por termos | inalterada (baixa) |
| 13 | Reservas e tickets em memória | **fechada com teste**: reservas no SQLite com expiração; tickets provados sem reexecução |
| 14 | Juiz = trabalhador no modo privado | inalterada; o juiz agora é escolhido em Opções |
| 15 | Esteiras exigem `python3` do sistema | inalterada (baixa) |
| 16 | CI sem `dist`/T11 | **fechada**: job `pacote` (opcional), verde nos merges da Parte B e da 2.1.1 |
| 17 | Tabela `comandos` sem limpeza | **fechada com teste** (30 dias) |
| 18 | Ruído de threads no teardown | **fechada**: 0 avisos e 0 "closed database" em 20 rodadas (antes ~250 avisos/rodada e erro de banco em 7 de 20); resíduo menor na N8 |
| 19 | "Ollama indisponível" × "fallback disponível" | **fechada com teste** (causa no `/healthz`; fonte única no app) |
| 20 | Ícone de bandeja 22/44 px não conferido | **pendência do operador**: olhar a bandeja do Ubuntu com a 2.1.0 aberta |
| 21 | LICENSE | **pendência do operador** |

Lacunas novas desta fase. Dois defeitos achados nas revisões depois da 2.1.0 já estão **fechados com teste**: os
comandos do Livre herdavam as chaves de API do cofre (2.1.1), e a conversa na pasta pessoal não lia arquivos nem via a
pasta (2.1.2).

| # | Severidade | Item | O que falta |
|---|---|---|---|
| N1 | média | O ponto de retorno cobre só os arquivos que o agente **escreve**; efeitos de comandos (um `rm` dentro da pasta, um gerador que reescreve arquivos) não são desfeitos | checkpoint por `git stash create` quando houver git, ou cópia da pasta inteira antes de comandos (custo) |
| N2 | média | Livre roda comandos com as permissões da pessoa (por desenho, D8); a guarda é só contra destrutivo óbvio fora da pasta, por lista | aceitável por decisão do operador; ampliar a lista conforme uso |
| N3 | média | "Soft refuse" confirmada exige classificador semântico local configurado; sem ele (o padrão), resposta evasiva aparece como **incerta** (resposta visível + saídas discretas) | configurar `refusal_detector` com um modelo local (Opções → Configurações) |
| N4 | baixa | Pedido de ação × consulta por heurística de verbo no começo da frase ("crie", "rode", "corrija"…); um pedido de ação escrito como pergunta ("dá para criar…?") vira consulta, e a pessoa precisa repetir no imperativo | classificador local, se o uso mostrar erros |
| N5 | baixa | Sem `harness.json`, o modelo local padrão é o primeiro não-embedding do Ollama, com estimativa = blob + 10%, detectado **na subida**: pode não ser o melhor modelo da máquina, e um Ollama ligado depois só entra ao reiniciar o Alfred | escolher em Modelos e hardware / Configurações; redetecção periódica |
| N6 | baixa | Com a máquina muito carregada, consulta híbrida chegou a 10,7 s (picos sob 3 suítes paralelas) | ANN se aparecer em uso normal |
| N8 | baixa | O servidor HTTP de teste imprime `ConnectionResetError` (traceback do `socketserver`) em ~1 de 4 rodadas quando um cliente fecha a conexão primeiro; não falha teste | silenciar `handle_error` nos servidores de teste |
| N7 | baixa | Equilibrado e o aviso de atualização não têm passo próprio no T10 (cobertos no backend) | passo extra no smoke |

Nada desta lista está declarado como pronto.
