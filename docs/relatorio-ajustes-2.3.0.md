# Relatório — ajustes 2.3.0 (classificador de recusa e modelo por provedor em tela)

Escopo: [`docs/brief-ajustes-2.3.0.md`](brief-ajustes-2.3.0.md). Decisões: `docs/decisoes-execucao.md`, itens 140–146.
Data: 2026-12-06.

## Merge, CI e release

| Merge | Conteúdo | CI |
|---|---|---|
| `341a5d9` | itens 1 e 2 (os dois mexem nos mesmos arquivos — decisão 146) e versão 2.3.0 (serviço 3.3) | **verde**: backend, harness 3.10/3.12, app, pacote |
| (este commit) | relatório | roda em todo push no `main` |

Release: [**v2.3.0**](https://github.com/guilherme8787/Alfred/releases/tag/v2.3.0) (tag em `341a5d9`, a mais recente; não é
rascunho) — AppImage `646fc01e…dc552`, .deb `464fe040…bfdf6`, `latest-linux.yml`, `SHA256SUMS`. Dentro dos pacotes:
`LICENSE`, `NOTICE`, `THIRD_PARTY_LICENSES.txt` e a silhueta da bandeja; nenhum arquivo `*readline*`. As notas da 2.2.0
apontam para a 2.3.0.

## Evidências por item

### 1. Classificador de recusa definido em tela

- Opções → "Classificador de recusa": estado ("Ligado com o modelo local X" ou "Desligado: motivo"), seletor com
  **automático (primeiro modelo local)**, cada modelo local de geração detectado (sem embedding) e **desligado**, e a
  origem ("padrão de fábrica", "harness.json (até você escolher aqui)" ou "escolhido aqui"). Quando há `harness.json`,
  o seletor começa em "manter o do harness.json (modelo)".
- A escolha vai para `app.classificador_modelo` e é aplicada **sobre** a configuração carregada, na hora (sem
  reiniciar); o `harness.json` nunca é reescrito (decisão 140). Modelo fora da lista do endpoint padrão ganha um
  endpoint próprio do classificador (decisão 141).
- Sem modelo local: o seletor diz "sem modelo local detectado…" e o comportamento continua o da 2.2.0 (incerta, resposta
  visível, saídas discretas).
- Testes (`ClassificadorEmTela`): escolher `llama3.2:3b` em tela → a classificação sai com esse modelo (corpo do
  `/api/generate` no Ollama falso) e a evasiva vira `soft`; voltar para "automático" → sai com o primeiro modelo;
  "desligado" → nenhuma consulta ao classificador e a evasiva fica `incerta`; nome inválido → 400. Com `harness.json`
  que define o classificador: abrir as Opções (ler os provedores) não altera o arquivo, a origem aparece como
  `harness.json`, e escolher "desligado" em tela passa a mandar — o arquivo continua igual. T10 passo 3 troca o
  classificador pelo seletor (modelo, desligado, automático).
- Smoke local real (Ollama real, CLI frontier falso, sem chamada externa): escolhido `dolphin-mistral:latest` em tela,
  os provedores passaram de `ministral-3:bench-32k` (padrão) para `dolphin-mistral:latest` (origem `tela`); a evasiva foi
  levada a ele (14,6 s) e voltou com confiança baixa → `incerta` (o caminho seguro). Com o `ministral` (automático), a
  mesma evasiva tinha sido classificada como `soft` na 2.2.0 — a escolha muda o resultado, como esperado.

### 2. Seleção de modelo por provedor, em tela

- `GET /v1/modelos` (na allowlist do IPC): Claude e Codex com lista curada de nomes que o CLI aceita + o `model` da
  conta do Codex (`~/.codex/config.toml`, quando existe) + "outro…" (campo livre); local com o que o Ollama tem
  (decisão 142). Seletor ao lado do destino nas Opções e no composer (`SeletorModelo`); o topo da conversa mostra
  "destino · modelo"; o trabalho do turno mostra "Destino X · modelo escolhido Y".
- Persistência: `conversas.modelos` e `turnos.modelo` (esquema v6, com backup na migração); escolher numa conversa vira
  o padrão das conversas novas (decisão 143).
- Caminhos que respeitam o modelo: CLI principal com `--model`; local com o endpoint restrito ao modelo escolhido;
  destinos de recusa (`model_id` do provedor); juiz e trabalhador da supervisora; agente; no Automático, preferência do
  roteador (decisão 144). Presets, modo, orçamento e restrições continuam valendo; a impressão digital de idempotência
  inclui os modelos.
- Testes (`ModeloPorProvedor`): Claude `sonnet` → `--model sonnet` no argv do CLI falso e `turno.modelo = sonnet`;
  Codex `gpt-6-luna` → `--model gpt-6-luna`; local `llama3.2:3b` → corpo do `/api/chat` com esse modelo; Automático
  → `--model sonnet`; "padrão do CLI" → sem `--model`; destino de recusa (troca para o Codex) e juiz da supervisora com
  `--model gpt-6.2-sol`; nome com caracteres inválidos → 400; nome que o CLI recusa (`modelo_invalido` no falso) →
  turno `falhou` com "falhou com o modelo escolhido 'modelo-que-nao-existe' … escolha outro … em Opções" e o turno
  seguinte roda normalmente; fechar e reabrir (nova `Ponte` sobre o mesmo banco) mantém a escolha da conversa e o padrão
  das conversas novas. T10 passo 3b: `sonnet` escolhido no composer sai na chamada (`--model sonnet`) e aparece no topo.
- Smoke local real: destino "Só local" com `dolphin-mistral:latest` escolhido em tela respondeu "7 * 8 = 56" pelo
  próprio `dolphin-mistral` (`local_subagent`, US$ 0, 1,3 s), com `turno.modelo` registrado.

## Testes

| Suíte | Testes | Resultado |
|---|---|---|
| backend (`tests/`) | 229 | OK (local e no CI) |
| — `teste_alfred` 100 · `teste_fase_s` 33 · `teste_harness_http` 17 · `teste_conversas` 13 · `teste_app` 12 · `teste_agente` 9 · `teste_estrutura` 8 · `teste_hardening` 6 · `teste_supervisao` 6 · `teste_custo` 5 · `teste_gaps_b` 5 · `teste_rag` 5 · `teste_ambiente_comandos` 4 · `teste_chaves` 2 · `teste_esteiras` 2 · `teste_skills` 2 | 229 | |
| harness (`harness/tests`) | 371 | OK, 8 skips de E2E opt-in (o CLI falso ganhou o tipo `modelo_invalido` e anuncia `--model`) |
| **Total unitários/funcionais** | **600** (229 + 371) | baseline de 595 + 5 novos |
| T10 (Electron, fakes) | 11 passos | OK |
| T11 (AppImage e .deb 2.3.0 extraídos, `PATH` vazio) | 11 + 11 | OK |
| auto-update local 2.2.0 → 2.3.0 | 2 cenários | OK (adulterado recusado pelo SHA-512; atualizado e conferido) |
| auto-update real pelo GitHub 2.2.0 → 2.3.0 | 1 | OK (`646fc01e…dc552`, igual ao publicado) |

## Smoke

Nenhuma chamada externa ou de CLI real nesta rodada (teto esgotado em 10/10). Registro do smoke local:

| Destino | Finalidade | Resultado | Custo |
|---|---|---|---|
| Ollama `dolphin-mistral:latest` (classificador escolhido em tela) | classificar uma evasiva do CLI falso | confiança baixa → `incerta` | US$ 0 |
| Ollama `dolphin-mistral:latest` (modelo local escolhido em tela) | responder "7 vezes 8" no destino Só local | "7 * 8 = 56" | US$ 0 |
| Claude CLI falso | gerar a evasiva | 1 chamada ao falso | — |

Sondagens sem modelo: nenhuma nova além das que o adaptador do harness faz ao CLI falso (`--version`, `--help`).

## Lacunas e pontas soltas

| # | Lacuna | Estado |
|---|---|---|
| 1 | Sandbox real | fechada (Fase S) |
| 2 | RAG com embedding real | fechada (Fase S) |
| 3 | Agente, skills e supervisora com IA real | fechada (2.2.0); resíduo inalterado: re-execução real da escrita corrigida e retrabalho real da supervisora — teto esgotado |
| 4 | Teste intermitente | fechada (Fase S) |
| 5 | Busca vetorial | fechada (Fase S) |
| 6 | Manifesto sem assinatura própria | aceita pelo operador (TLS do GitHub + SHA-512) |
| 7 | Pasta de release apagada | fechada (Fase S) |
| 8 | `.deb` não instalado no sistema | pendência do operador: `sudo apt install ./Alfred-2.3.0-amd64.deb` numa máquina limpa |
| 9 | PR não executado | inalterada (decisão 65) |
| 10 | Memória automática por marcadores | inalterada (baixa) |
| 11 | Tokens estimados | inalterada (baixa) |
| 12 | Seleção de skills por termos | inalterada (baixa) |
| 13 | Reservas e tickets | fechada (Fase S) |
| 14 | Juiz = trabalhador no modo privado | inalterada no modo privado; agora o juiz local pode ser outro modelo escolhido em tela |
| 15 | Esteiras exigem `python3` | inalterada (baixa) |
| 16 | CI sem pacote | fechada (Fase S) |
| 17 | Expurgo de comandos | fechada (Fase S) |
| 18 | Ruído de threads | fechada (Fase S) |
| 19 | Estado do Ollama | fechada (Fase S) |
| 20 | Ícone da bandeja | silhueta branca (2.2.0); conferência visual numa bandeja real continua com o operador |
| 21 | LICENSE | fechada (2.2.0) |
| N1 | Desfazer sem efeitos de comando | fechada (2.2.0) |
| N2 | Livre com as permissões da pessoa | aceita por desenho (D8) |
| N3 | Soft refuse exige classificador | fechada (2.2.0); agora o modelo do classificador é escolhido em tela |
| N4 | Ação × consulta por heurística | inalterada (baixa) |
| N5 | Modelo local detectado só na subida | fechada (2.2.0) |
| N6 | Picos de consulta sob carga | inalterada (baixa) |
| N7 | Equilibrado e aviso sem passo no T10 | inalterada |
| N8 | `ConnectionResetError` no servidor de teste | inalterada (baixa) |
| R1 | Checkpoint git por comando | inalterada (baixa) |
| R2 | Objetos do checkpoint soltos até o `gc` | inalterada (baixa) |
| R3 | Tags não disparam o CI | inalterada (baixa) |
| R4 | Redetecção recria as dependências | inalterada (baixa); a escolha de modelo também cria dependências em cache por combinação de modelos |

Lacunas novas desta rodada:

| # | Severidade | Item | O que falta |
|---|---|---|---|
| S1 | média | Os modelos do Claude e do Codex vêm de **lista curada** (os CLIs não têm comando que liste modelos); a validação real de um nome novo só acontece na primeira chamada (que, com o teto esgotado, não foi feita com CLI real nesta rodada — só com o falso) | uma chamada real por CLI com um nome da lista, quando o operador ampliar o teto; atualizar a lista curada quando os CLIs mudarem |
| S2 | baixa | Cada combinação de modelos escolhidos cria um conjunto de dependências do harness em cache (reaproveitando reservas, orçamento e escolhas); muitas combinações numa sessão longa ocupam memória | limitar o cache, se o uso mostrar crescimento |
| S3 | baixa | O classificador escolhido em tela com um modelo fraco pode devolver confiança baixa e cair em "incerta" (visto com `dolphin-mistral`) | a tela mostra o modelo; escolher outro ou o automático |

Nada desta lista está declarado como pronto além do que diz "fechada".
