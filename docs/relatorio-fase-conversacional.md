# Relatório final — novo projeto no fork (Parte 0, Fase C, roadmap, fechamento)

Escopo: `docs/brief-novo-projeto.md`. Decisões: `docs/decisoes-execucao.md` (itens 49–91 e tabelas C0, P0).
Revisão: `docs/revisao-codex-luna-conversacional.md`. Data: 2026-12-05.

## Evidências por bloco

| Bloco | Entrega | Commits no `main` | Evidência |
|---|---|---|---|
| Parte 0 | tag `pre-reestruturacao`; `backend/`, `tests/`, `harness/`, `app/`, `docs/`; legado removido com classificação registrada; README e AGENTS.md novos | `4c51fd3`, `a9fbf39`, `6624bb6` | TE1 (`teste_estrutura`, 7 testes); CI verde a partir de `6624bb6` (o CI de `4c51fd3`/`521c202`/`d092cab` falhou no job harness por `harness/docs/EVIDENCE.md` removido por engano — restaurado) |
| C0 | auditoria de premissas e logo (viewBox 0 0 512 512, paleta registrada) | — | `docs/decisoes-execucao.md`, seção C0 |
| C1 | G29–G33, G40: projetos, conversas, turnos, diretórios alvo, modo fixo, pacote de contexto com snapshot, memória, FTS5, migração com backup | `efead5a` | TC1, TC2, TC3, TC5, TC6, TC7, TC8, TC9 (contexto), migração+restore |
| C2 | G34–G38: agente, papéis, reservas, aprovações, worktree, diff por trecho, terminal no sandbox, eventos, artefatos, permissões, importação | `521c202` | TC4, TC9 (escrita, symlink), G37, G38 |
| C3 | layout v3 (Projetos, conversa, painéis, Contexto e memória, Sobre, telas estendidas), tema monocromático, G39 ícones | `d092cab` | T10 9/9 (inclui todas as 19 telas e 4 abas); teste G39 (SHA-256 da origem) |
| C4 | AppImage/.deb 2.0.0, instalação limpa com projeto de exemplo, auto-update | tag `v2.0.0` (`f18bd68`) | T11 9/9 no AppImage e no .deb extraídos com `PATH` vazio; auto-update local (adulterado recusado; 1.0.0→2.0.0) e **real pelo GitHub**: a v1.0.0 publicada baixou a 2.0.0 e o arquivo final tem o SHA-256 publicado (`764c1798…1cf7e`) |
| R1 | G41/G42: catálogo, seleção, adaptação por destino, uso por turno, guardas | `7b0966e` | TD1, TD2 |
| R2 | G43: embeddings locais, vetores no SQLite, híbrida, incremental, degradação | `7b0966e` | TD3 (2), TD4, opt-in |
| R3 | G44: supervisora | `7b0966e`, `e8ac22d` | TD5, TD6 (rodadas, teto, pausa/intervenção, privado), T10 passo 4b |
| F1 | revisão Codex gpt-6-luna | `4d78a5f` | 0 grave, 3 médios, 1 baixo + 1 observação; todos corrigidos com teste; 0 recusados |

Release: https://github.com/guilherme8787/Alfred/releases/tag/v2.0.0 — `Alfred-2.0.0-x86_64.AppImage`
(`764c1798…1cf7e`), `Alfred-2.0.0-amd64.deb` (`d581f23d…59885`), `latest-linux.yml`, `SHA256SUMS`.

## G29–G44

| Gap | Estado | Teste |
|---|---|---|
| G29 Projetos/conversas/turnos, Avulsas | fechado | TC1, TC2, TC7, `MigracaoBackup`, T10 |
| G30 Turno → execução | fechado | TC2, TC5, TC6, TC7 |
| G31 Pacote de contexto, snapshot, prévia | fechado | TC2, TC3, TC9 |
| G32 Memória, resumo rolante, handoff | fechado | TC3, TC8 |
| G33 Busca FTS5 | fechado | TC1, TC8, TC9 |
| G34 Agente (plano, steps, papéis, reservas, command_id) | fechado | TC4, `test_modo_local_nao_escreve` |
| G35 Eventos SSE | fechado | TC4 (turno/aprovação/passo/artefato), T10 (notificação) |
| G36 Artefatos com hash | fechado | TC2, TC4 |
| G37 Permissões por projeto | fechado | `G37Permissoes` |
| G38 Importação com consentimento | fechado | `G38Importacao`, T10/T11 |
| G39 Logo e ícones | fechado | `G39Logo`, T10 (logo carregado), T11 (hicolor 16–1024) |
| G40 Diretórios alvo e modo | fechado | TC9 (3 testes), `F1RaizTrocada` |
| G41 Descoberta de skills | fechado | TD1, TD2 |
| G42 Redirecionamento de skills | fechado | TD1, TD2 |
| G43 RAG local | fechado (com embedding falso; ver lacunas) | TD3, TD4 |
| G44 Supervisora | fechado | TD5, TD6, T10 |

Nenhum gap ficou em bloqueio externo.

## Testes

| Suíte | Testes | Resultado |
|---|---|---|
| backend (`tests/`, `unittest discover`) | 185 | OK |
| — `teste_alfred` 100 · `teste_harness_http` 17 · `teste_app` 12 · `teste_conversas` 13 · `teste_agente` 9 · `teste_estrutura` 7 · `teste_hardening` 6 · `teste_supervisao` 6 · `teste_custo` 5 · `teste_rag` 4 · `teste_chaves` 2 · `teste_esteiras` 2 · `teste_skills` 2 | 185 | |
| harness (`harness/tests`) | 371 | OK, 8 skips de E2E real opt-in (detectados por variável de ambiente) |
| app T10 (smoke Electron, fakes) | 9 passos | OK |
| app T11 (AppImage e .deb extraídos, sem Python) | 9 + 9 passos | OK |
| auto-update local (`app/test/atualizacao.sh`) | 2 cenários | OK |
| auto-update real (GitHub, v1.0.0 → v2.0.0) | 1 | OK |
| **Total de testes unitários/funcionais** | **556** (185 + 371) | |

Baseline antes da Parte 0: ponte 142 + controlador de backlog 3 + harness 371. Nenhum teste de segurança,
idempotência, orçamento ou sandbox foi apagado; removido só `tools/test_alfred_backlog.py` (pacote antigo), com
justificativa no inventário.

## Chamadas reais

Teto acumulado de 6; 3 usadas no B5. Nesta fase: **2** (total 5).

| # | Destino | Finalidade | Resultado |
|---|---|---|---|
| 4 | Claude CLI 2.1.332 | turno numa conversa de projeto indexado (API do app, perfil temporário) | concluído, citou `src/juros.py:1-2`, US$ 0,0240, 2,7 s |
| 5 | Ollama `dolphin-mistral:latest` (local, CPU) | mesmo fio, troca de modelo: "qual foi a minha pergunta anterior?" | concluído, repetiu a pergunta do turno 1, US$ 0, 6,9 s |

A revisão F1 (Codex gpt-6-luna, leitura) é a revisão exigida, não smoke.

## Lacunas e pontas soltas

| # | Severidade | Item | O que falta para fechar |
|---|---|---|---|
| 1 | média | Sandbox real (Docker/Podman) não exercitado nesta fase: terminal e passos de sandbox só com sandbox falso; a imagem `python:3.12-slim` não está na máquina e não foi baixada | operador baixar a imagem e rodar os E2E `HARNESS_E2E_SANDBOX=1` + um turno de agente real |
| 2 | média | RAG com embedding real não testado: nenhum modelo de embedding no Ollama local; híbrida provada só com servidor falso | `ollama pull nomic-embed-text` (decisão do operador) e reindexar um projeto |
| 3 | média | Agente, skills e supervisora não rodaram com IA real (teto de chamadas); só fakes | 2–4 chamadas reais extras, se o operador ampliar o teto |
| 4 | média | Teste da ponte intermitente: 1 falha em 3 rodadas na baseline, não reproduzida depois (não identificado qual) | rodar a suíte em laço e capturar o caso |
| 5 | média | Busca vetorial em Python puro (varre até 20 000 trechos por consulta): lenta em repositórios grandes | índice ANN ou limite por raiz, medido num repo real |
| 6 | média (herdada) | Manifesto de atualização sem assinatura independente (confiança = TLS do GitHub + SHA-512) | chave de assinatura e verificação no app |
| 7 | baixa | O Alfred que estava aberto rodava de `app/release/linux-unpacked`, apagado no build; aquela janela pode falhar | fechar e abrir a 2.0.0 (AppImage ou `release/linux-unpacked/alfred`) |
| 8 | baixa | `.deb` não se atualiza sozinho e não foi instalado no sistema (só extraído) | instalar com `apt` numa máquina limpa |
| 9 | baixa | PR não é executado: aprovado, só mostra os comandos (decisão 65) | aceitável; mudar exige decisão sobre efeito externo automatizado |
| 10 | baixa | Memória automática só por marcadores (`Decisão:`, `/lembrar`…); resumo rolante extrativo, sem modelo | aceitável; extração por modelo custaria chamadas |
| 11 | baixa | Tokens estimados em 4 caracteres/token | contador por modelo, se precisar de precisão |
| 12 | baixa | Seleção de skills por termos (sem semântica) | usar o RAG quando houver embedding |
| 13 | baixa | Reservas do agente e tickets da API ficam em memória (turnos e planos sobrevivem a reinício) | persistir reservas, se houver uso concorrente |
| 14 | baixa | No modo privado o juiz da supervisora é o mesmo modelo do trabalhador (sinalizado na tela) | ter dois modelos locais e escolher o juiz |
| 15 | baixa | Esteiras no binário ainda exigem `python3` do sistema (herdado) | empacotar o controlador no sidecar |
| 16 | baixa | CI roda T10, mas não `dist`/T11 nem auto-update | job opcional de empacotamento |
| 17 | baixa | Tabela `comandos` (idempotência) cresce sem limpeza | expurgo por idade |
| 18 | baixa | Ruído "Cannot operate on a closed database" de threads após o fim de alguns testes | esperar threads no teardown |
| 19 | baixa | Visão geral mostrou "Ollama indisponível" junto de "fallback disponível" com os fakes (visto nas capturas) | conferir com Ollama real; não investigado |
| 20 | baixa | Ícone de bandeja 22/44 px não conferido visualmente numa bandeja real | olhar no Ubuntu |
| 21 | pendente do operador | LICENSE não criada | decisão do operador |

Nada desta lista está declarado como pronto.
