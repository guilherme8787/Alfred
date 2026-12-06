# Relatório — correção da pergunta simples (2.3.1)

Escopo: [`docs/brief-correcao-pergunta-simples.md`](brief-correcao-pergunta-simples.md), com o adendo do operador.
Decisões: `docs/decisoes-execucao.md`, itens 147–162. Data: 2026-12-06.

## Merge, CI e release

| Merge | Conteúdo | CI |
|---|---|---|
| `3f65008` | itens 1–5 e o adendo (as camadas do mesmo defeito mexem nos mesmos arquivos; decisão 162), versão 2.3.1 (serviço 3.3.1) | **verde** (run 47710167654): backend, harness 3.10/3.12, app, pacote |
| (este commit) | relatório | roda em todo push no `main` |

Release: [**v2.3.1**](https://github.com/guilherme8787/Alfred/releases/tag/v2.3.1) (tag em `3f65008`, marcada como a mais recente).
- **Arquivos:** AppImage `88af420a…3684f`, .deb `8ecbc013…9f3254`, `latest-linux.yml` e `SHA256SUMS`.
- **Dentro dos pacotes:** `LICENSE`, `NOTICE`, `THIRD_PARTY_LICENSES.txt`; nenhum arquivo `*readline*`.
- **Notas da 2.3.0:** abrem com o aviso que aponta para a 2.3.1.
- **Auto-update real pelo GitHub, 2.3.0 → 2.3.1:** a 2.3.0 publicada baixou a 2.3.1 sozinha. O AppImage resultante tem o SHA-256 igual ao publicado (`88af420a…3684f`).

## Causa raiz, camada por camada

Reproduzi no banco do operador (`~/.config/Alfred/alfred.db`, só leitura), conversa `e14d57ade8074de2`.

| Camada | O que aconteceu | Causa | Correção |
|---|---|---|---|
| Supervisão numa pergunta | "Por que o céu é azul?" virou turno `supervisao` com critérios e juiz | Com a supervisora ligada, a rota de turnos delegava **todo** texto que não fosse comando. A supervisora foi ligada pelas Opções, nessa mesma conversa, em 05/12 (ajustes 11 e 13, origem `opcoes`), com juiz Codex. Nenhum padrão, herança ou migração a ligou | Só tarefa delegável vai para a supervisora. Pergunta e conversa comum respondem direto, com a oferta "Delegar à supervisora" (decisões 147–149) |
| `setup_required` com modelos instalados | "nenhum modelo compatível com requisitos e estimativa de memória" | O `harness.json` gravado pelo onboarding antigo tem `estimated_memory_mib: null` e endpoint sem lista de modelos. O seletor do harness não escolhe modelo sem estimativa. O padrão de fábrica só funcionava sem `harness.json`. O `nomic-embed-text` também entraria como candidato | Estimativa por modelo (blob do Ollama + 10%) quando o operador não declarou nenhuma; o automático fica com o primeiro modelo que cabe; embedding e `:cloud` ficam fora (decisões 150–151) |
| "frontier desligado pelo modo privado/offline" | O mesmo turno juntou essa mensagem ao `setup_required` | Era o fallback do trabalhador local: o frontier está desligado em "Só local" (correto), mas o erro técnico subiu cru | Checagem antes da chamada e aviso em português (decisões 152, 157) |
| Card de aprovação sem entrega | "Aprovar uma vez" para "aceitar a última entrega", que estava vazia (rodada 0) | Qualquer falha da supervisão escalava para aprovação | Falha sem entrega termina o turno como `falhou`, sem card; a escalação só acontece com entrega real (decisão 158) |
| Adendo: juiz Codex e troca para o Claude em "Só local" | 2º turno: duas rodadas com juiz Codex e a 3ª com trabalhador Claude (6 chamadas, US$ 0,0528 conhecido + 2 de custo desconhecido) | A supervisora usava as opções do **modo global** (normal = claude, codex, local), sem olhar o destino da conversa; a troca de trabalhador escolhia "a outra" opção | Teto rígido central em `HarnessHttp.executar` (destino externo recusado, `auto` vira `local`); juiz externo corrigido na origem com aviso; troca só entre opções locais (decisões 154–156) |

## Evidências por item

### 1. Pergunta simples é conversa, não tarefa delegada
- `e_pergunta`/`e_tarefa` em `alfred_atalhos`: interrogativos, "me conta", saudações e texto terminado em "?" sem verbo de ação são conversa. Tarefa exige verbo de ação ou de produção/revisão no início. Na dúvida, conversa.
- Vale em `criar_turno` (pergunta nunca vira agente, nem com `permissao: "agente"`) e na rota da supervisora.
- Testes:
  - `PS2PerguntaSimplesOutrosDestinos.test_auto_claude_codex_respondem_direto`: Automático, Claude e Codex com a supervisora ligada e permissão "agente" fazem uma chamada só, sem plano, juiz ou aprovação.
  - `test_classificacao_erra_para_o_lado_da_conversa`.
  - `PS1…test_perfil_do_operador_com_supervisora_ligada_juiz_codex`: o estado exato do relato responde direto e o turno oferece delegar.
- **Supervisora nasce desligada** (`InstalacaoNovaEPadroes.test_padroes_de_fabrica_nao_sequestram`). Ligar numa conversa não liga em outra. A investigação da origem está na tabela acima.

### 2. Modelo local de fábrica funciona
- `HarnessHttp.estimativas()`: um `ModelOverride` por modelo local quando o operador não declarou estimativa.
- `HarnessHttp.locais()`: a lista do Ollama mudou (modelo baixado ou removido) → as dependências são refeitas sem reiniciar.
- O adaptador Ollama do harness ignora embedding (`is_embedding_model`).
- `problema_local()`: Ollama fora do ar, nenhum modelo de conversa ou modelo escolhido inexistente viram mensagem clara antes de qualquer chamada.
- Testes:
  - `PS1…test_fabrica_responde_direto_sem_harness_json` e `test_perfil_migrado_do_operador_responde_direto`: conversa em `ministral-3:latest`, nunca no `nomic-embed-text` nem no `:cloud`.
  - `test_automatico_local_escolhe_modelo_que_cabe`: um modelo de 60 GiB não cabe, o de 4 GiB responde.
  - `PS4…test_modelo_escolhido_que_nao_existe`.
  - Harness: `test_modelo_conversa` (2 testes).

### 3. Juiz e trabalhador respeitam o destino
- Em "Só local" (ou modo privado), trabalhador e juiz são locais.
- Juiz Claude/Codex vira `local`:
  - ao mudar o destino para Só local (ajuste de origem `sistema`);
  - ao criar a supervisão (aviso no turno: "O juiz estava como Codex, mas esta conversa é Só local…").
- Nas Opções, Claude e Codex ficam desabilitados como juiz quando o destino é Só local.
- Trabalhador externo pedido numa conversa Só local, CLI ausente ou modelo local ausente: detectados **antes** da primeira chamada; a supervisão nem começa.
- Testes:
  - `PS3…test_so_local_tarefa_roda_so_local_do_inicio_ao_fim`: duas reprovações e aprovação na 3ª rodada, sempre `("local", "local")`. Zero chamadas a Claude e Codex, 6 chamadas ao Ollama, US$ 0, nenhuma aprovação.
  - `test_so_local_recusa_chamada_externa_em_qualquer_caminho`: `executar` direto com destino claude/codex → `privacy_mode`; `auto` → `local_subagent`; supervisão com trabalhador Claude → 403 em português.
  - `PS4…test_perfil_do_operador_sem_modelo_com_supervisora`.

### 4. Erro em linguagem de gente
- `alfred_avisos.aviso()` mapeia cada erro técnico conhecido para `{tipo, texto, saidas, comando}`. O turno que falhou ganha `aviso` na leitura (inclusive turnos antigos). O `erro` técnico continua na API e em "Detalhes técnicos", recolhido.
- Saídas: tentar de novo, trocar destino (Automático ou Só local), abrir Opções, desligar a supervisora e copiar o comando (`ollama pull ministral-3`, `ollama serve`).
- A escalação da supervisora (com entrega) também fala português ("A supervisão parou: as rodadas acabaram sem o juiz aprovar a entrega").
- Testes:
  - `PS5…test_falha_da_supervisao_antes_da_entrega_nao_pede_aprovacao`.
  - `test_avisos_cobrem_os_erros_conhecidos`: inclui a mensagem exata do relato, que vira `sem_modelo`.
  - Todos os cenários PS4 conferem que o texto e os botões não têm `unavailable:`, `setup_required`, `frontier`, `resource_exhausted`, `privacy_mode` nem `budget_exhausted`.

### 5. Prova de aceitação (cenário do operador)

| # | Cenário | Teste (CI, fakes) | Prova com modelo local real |
|---|---|---|---|
| 1 | Sem pasta, Só local, Livre: "Por que o céu é azul?" | `PS1` (fábrica e perfil migrado) | fábrica e cópia do perfil do operador: resposta direta do `ministral-3:bench-32k`, US$ 0, sem supervisão nem aprovação |
| 2 | Mesma pergunta em Automático, Claude, Codex | `PS2` | — (sem chamada externa: teto esgotado) |
| 3 | Supervisora ligada de propósito: tarefa delega com juiz compatível; pergunta responde direto | `PS3.test_tarefa_delega_e_pergunta_responde_direto`, `PS3.test_so_local_…` | tarefa em Só local: supervisão `local`/`local`, aprovada na 1ª rodada, US$ 0, `so_local: true` |
| 4 | Sem modelo local utilizável | `PS4` (Ollama parado, só embedding, modelo ausente, com supervisora) | Ollama inalcançável: aviso `sem_ollama` com `ollama serve` e "Usar Automático" |
| 5 | Nenhum erro cru nem aprovação sem entrega | `PS4`, `PS5`, T10 passo 3c | todos os cenários: 0 aprovações pendentes |
| adendo | Tarefa delegável com supervisora em Só local, só local do início ao fim | `PS3.test_so_local_tarefa_roda_so_local_do_inicio_ao_fim` (chamadas monitoradas) | ver linha 3 |
| adendo | Instalação nova responde a primeira pergunta simples | `InstalacaoNovaEPadroes.test_primeira_pergunta_da_instalacao_nova` | — |

**T10, passo novo (3c),** numa conversa própria:
1. Supervisora ligada com juiz Codex em Só local: o juiz é corrigido para local.
2. "Por que o céu é azul?" responde direto pelo local: sem bloco de supervisão, sem card de aprovação, sem chamada ao Claude; aparece o botão "Delegar à supervisora".
3. Modelo local "sumiu:7b": o aviso em português aparece, e o botão "Usar Automático" troca o destino.

## Auditoria dos padrões que poderiam sequestrar a conversa

| Recurso | Padrão de fábrica | Herda de outra conversa / migração? | Evidência |
|---|---|---|---|
| IA supervisora | desligada (`{ligada: false, juiz: "auto"}`) | não | `_conv_dict`; `test_padroes_de_fabrica_nao_sequestram` (ligar numa conversa não liga na próxima); ajustes do operador mostram ligação manual |
| Supervisora × pergunta | mesmo ligada, nunca pega pergunta | — | `PS1`, `PS2`, `PS3` |
| Agente com plano (`permissao: "agente"`) | desligado (padrão `auto`) | não | `criar_conversa`; teste acima |
| Ação direta do Livre (D8) | ligada, mas só com verbo de ação **e** pasta; nunca em pergunta | não | `criar_turno` (decisão 161) |
| RAG por significado | desligado no projeto (`embeddings: false`) | não | `test_padroes_de_fabrica_nao_sequestram`, TC1 |
| Skills | desabilitadas por item (só as instruções do projeto, AGENTS.md/CLAUDE.md, entram automaticamente quando há pasta) | não | `alfred_skills` (estado `desabilitado` na descoberta) |
| Esteiras | nenhuma (`app.esteiras: []`) | não | `test_padroes_de_fabrica_nao_sequestram` |
| Sandbox | desligado no Livre | não | idem |
| Teto de gasto da conversa | sem teto | não | idem |
| Classificador de recusa | ligado com modelo local, só em respostas suspeitas | — | Não sequestra: resposta incerta continua visível com saídas discretas (A3); em Só local é local |
| Modelo por provedor | padrão das conversas novas = última escolha (`preferencias.modelos_padrao`) | sim, por desenho (2.3.0) | Não sequestra: só escolhe o modelo do destino |

## Testes

| Suíte | Testes | Resultado |
|---|---|---|
| backend (`tests/`) | 246 | OK (local e no CI) |
| — `teste_alfred` 100 · `teste_fase_s` 33 · **`teste_pergunta_simples` 17** · `teste_harness_http` 17 · `teste_conversas` 13 · `teste_app` 12 · `teste_agente` 9 · `teste_estrutura` 8 · `teste_hardening` 6 · `teste_supervisao` 6 · `teste_custo` 5 · `teste_gaps_b` 5 · `teste_rag` 5 · `teste_ambiente_comandos` 4 · `teste_chaves` 2 · `teste_esteiras` 2 · `teste_skills` 2 | 246 | |
| harness (`harness/tests`) | 373 | OK, 8 skips de E2E opt-in (+2: `test_modelo_conversa`) |
| **Total unitários/funcionais** | **619** (246 + 373) | baseline de 600 + 19 novos; nenhum teste apagado |
| T10 (Electron, fakes) | 12 passos | OK (passo novo 3c; passo 3 escolhe juiz local, decisão 160) |
| T11 (AppImage e .deb 2.3.1 extraídos, `PATH` vazio) | 12 + 12 | OK (local e no job `pacote`) |
| auto-update real pelo GitHub 2.3.0 → 2.3.1 | 1 | OK (`88af420a…3684f`, igual ao publicado) |

O auto-update local com o pacote adulterado (recusa pelo SHA-512) não foi repetido nesta rodada; o mecanismo não mudou desde a 2.3.0. A prova desta rodada é o update real pelo GitHub.

## Smoke local (modelo local real, sem chamada externa)

CLIs Claude e Codex **falsos**, só para contar chamadas: ficaram em 0 em todos os cenários. Ollama real com `ministral-3`, `dolphin-mistral`, `qwen3-coder`, `nomic-embed-text` e `deepseek-v4.1-flash:cloud`.

| Perfil | Cenário | Resultado | Modelo | Custo | Tempo |
|---|---|---|---|---|---|
| fábrica | Só local, "Por que o céu é azul?" | resposta direta (Rayleigh), `consulta`, 0 supervisões, 0 aprovações | `ministral-3:bench-32k` | US$ 0 | 30,1 s |
| cópia do perfil do operador | a conversa do relato (Só local, supervisora ligada, juiz Codex), mesma pergunta | resposta direta, sem supervisão nova, 0 aprovações pendentes | `ministral-3:bench-32k` | US$ 0 | 23,1 s |
| cópia do perfil do operador | conversa nova Só local, automático | resposta direta | `ministral-3:bench-32k` | US$ 0 | 18,0 s |
| cópia do perfil do operador | supervisora ligada com juiz Codex → corrigido para local; "Escreva um resumo de três frases sobre o ciclo da água" | supervisão local/local aprovada na 1ª rodada (2 chamadas locais), `so_local: true` | `ministral-3:bench-32k` | US$ 0 | 22,1 s |
| fábrica, Ollama inalcançável | Só local, mesma pergunta | aviso `sem_ollama` em português, comando `ollama serve`, botão "Usar Automático" | — | — | 1,0 s |

Chamadas externas ou de CLI real nesta rodada: **nenhuma** (teto 10/10 esgotado).

Na máquina do operador, o AppImage 2.3.1 substituiu o 2.3.0 em `~/Aplicativos/alfred`, com o checksum conferido. Não há migração de banco nesta versão.

## Lacunas e pontas soltas

| # | Lacuna | Estado |
|---|---|---|
| 1 | Sandbox real | fechada (Fase S) |
| 2 | RAG com embedding real | fechada (Fase S) |
| 3 | Agente, skills e supervisora com IA real | fechada (2.2.0); resíduo inalterado (teto esgotado); a supervisora local agora tem prova real só local |
| 4 | Teste intermitente | fechada (Fase S) |
| 5 | Busca vetorial | fechada (Fase S) |
| 6 | Manifesto sem assinatura própria | aceita pelo operador |
| 7 | Pasta de release apagada | fechada (Fase S) |
| 8 | `.deb` não instalado no sistema | pendência do operador (`sudo apt install ./Alfred-2.3.1-amd64.deb` numa máquina limpa) |
| 9 | PR não executado | inalterada (decisão 65) |
| 10 | Memória automática por marcadores | inalterada (baixa) |
| 11 | Tokens estimados | inalterada (baixa) |
| 12 | Seleção de skills por termos | inalterada (baixa) |
| 13 | Reservas e tickets | fechada (Fase S) |
| 14 | Juiz = trabalhador no modo privado | inalterada; agora vale também para Só local (o juiz local é o mesmo modelo; `juiz_mesmo_modelo: true` fica registrado) |
| 15 | Esteiras exigem `python3` | inalterada (baixa) |
| 16 | CI sem pacote | fechada (Fase S) |
| 17 | Expurgo de comandos | fechada (Fase S) |
| 18 | Ruído de threads | fechada (Fase S) |
| 19 | Estado do Ollama | fechada (Fase S); agora também explicado na conversa |
| 20 | Ícone da bandeja | conferência visual continua com o operador |
| 21 | LICENSE | fechada (2.2.0) |
| N1 | Desfazer sem efeitos de comando | fechada (2.2.0) |
| N2 | Livre com as permissões da pessoa | aceita por desenho (D8) |
| N3 | Soft refuse exige classificador | fechada (2.2.0) |
| N4 | Ação × consulta por heurística | **reduzida**: continua heurística, mas agora erra para o lado da conversa (pergunta nunca vira agente nem supervisão; na dúvida oferece delegar) |
| N5 | Modelo local detectado só na subida | fechada (2.2.0); a lista do Ollama também é relida a cada turno local |
| N6 | Picos de consulta sob carga | inalterada (baixa) |
| N7 | Equilibrado e aviso sem passo no T10 | inalterada |
| N8 | `ConnectionResetError` no servidor de teste | inalterada (baixa) |
| R1–R4 | Checkpoint git por comando; objetos soltos até o `gc`; tags não disparam o CI; redetecção recria dependências | inalteradas (baixas); a mudança da lista do Ollama também recria as dependências (R4) |
| S1 | Modelos Claude/Codex por lista curada | inalterada (sem chamada real) |
| S2 | Cache de dependências por combinação de modelos | inalterada (baixa) |
| S3 | Classificador fraco cai em "incerta" | inalterada (baixa) |

Lacunas novas desta rodada:

| # | Severidade | Item | O que falta |
|---|---|---|---|
| P1 | média | A classificação pergunta × tarefa é por padrões de texto em português e inglês; pedidos fora dos padrões ("Cálculo de juros compostos") viram conversa, e a supervisora só entra pelo botão "Delegar" | aceitar como desenho (o brief pede errar para a conversa) ou usar o classificador local opcional no futuro |
| P2 | baixa | A estimativa automática usa o tamanho do arquivo do modelo + 10% (mesma regra da Fase S); um modelo com contexto muito grande pode precisar de mais memória do que o estimado (o harness soma KV cache e margem) | declarar `estimated_memory_mib` no `harness.json` quando necessário |
| P3 | baixa | O comando sugerido para baixar modelo é fixo (`ollama pull ministral-3`) | tornar configurável se o operador quiser outro modelo de referência |
| P4 | baixa | Só local com juiz igual ao trabalhador (um único modelo local de conversa) julga a própria entrega | escolher um segundo modelo local como juiz, quando houver |
| P5 | baixa | O `harness.json` do onboarding antigo continua com `max_calls: 5` por conversa; numa conversa longa ou com supervisão de várias rodadas, o limite aparece (agora com aviso em português e saída) | ajustar o limite em Opções/harness.json se o uso pedir |

Nada desta lista está declarado como pronto além do que diz "fechada".
