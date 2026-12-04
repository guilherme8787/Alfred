# Alfred harness — arquitetura

> Estado: proposta. Nada aqui está implementado ainda. Este documento é o mapa
> do fork `guilherme8787/Alfred`, que transforma a ponte HTTP do alfred num
> harness portátil, com tela e sandbox.

## O que muda em relação ao alfred

O alfred original é uma ponte: recebe um pedido no formato da OpenAI, entrega a
uma IA **sem ferramenta nenhuma** e devolve texto. O Alfred harness inverte o
princípio central — a IA passa a **agir** — e por isso tudo o que vem abaixo
existe para responder a uma pergunta: *onde ela age, e quem deixou?*

| | alfred (ponte) | Alfred (harness) |
|---|---|---|
| a IA | só gera texto | lê, escreve, roda comandos |
| quem roda o loop | o CLI (`claude -p`, `codex exec`) | o próprio Alfred (e o CLI, como opção) |
| quem usa | programas (`analista`, `ctfmotor`) | uma pessoa, pela tela — e os programas, pela API de sempre |
| onde a ação acontece | em lugar nenhum | num container Docker, com root **lá dentro** |
| o que vale | o que o operador ligou | o mandato da esteira |

O que **não** muda: `POST /v1/chat/completions` e `/run` continuam respondendo
igual, para o `analista` não quebrar. Prompt pelo stdin, nunca por argv. Quem
desiste cancela, e nada fica pensando — e cobrando — sozinho.

## Decisões de base

- **Go**, reescrito a partir do alfred 1.3 (`feat/chaves-de-api`). Motivo:
  portátil (um binário por sistema, compilado sem CGO), a mesma linguagem do
  resto de `programas/` (Go 1.22, só biblioteca padrão), e o `context` do Go faz
  de graça o que o alfred faz à mão com `vivo()` e prazos herdados.
- **Dependências mínimas.** Biblioteca padrão, mais `modernc.org/sqlite` (Go
  puro, mantém o `alfred.db` compatível) e o Wails para a janela. O Docker é
  falado direto pela Engine API no socket, com `net/http` — sem o SDK.
- **Tela em Wails**, usando o webview do sistema. A interface é web (HTML/JS
  embutidos com `go:embed`), então o mesmo binário pode, sem janela, servi-la no
  navegador (`alfred --sem-janela`): é o modo de servidor e o de quem não tem o
  webview (WebKitGTK no Linux).
- **Migração por contrato.** Os 84 testes do `teste_alfred.py` viram testes de
  caixa-preta por HTTP (`contrato/`), que rodam contra o alfred Python e contra o
  Alfred Go. O Python é o gabarito: a versão Go só o substitui quando passar nos
  mesmos testes.

## Peças

```
cmd/alfred/          main: flags, alfred.conf, sobe tudo
internal/provedor/   claude (CLI), codex (CLI), ollama, anthropic, openai, openrouter
internal/roteador/   cadeia de provedores, fallback, seleção por VRAM, adaptação de contexto
internal/agente/     loop interno: ferramentas, aprovação, eventos
internal/esteira/    loops externos: sequencial e paralela (grafo)
internal/decisor/    saídas padronizadas, registros de decisão e experimento, encaminhamentos
internal/sandbox/    containers pela Engine API do Docker/Podman
internal/memoria/    SQLite: histórico, conversas, tickets, esteiras
internal/servidor/   /v1, /run, /jobs, /healthz, /v1/esteiras, SSE
web/                 a interface (Wails ou navegador)
contrato/            testes de caixa-preta por HTTP
```

```
 tela (Wails) ──┐                                  ┌─ roteador ─▶ Anthropic, OpenAI, OpenRouter
 analista ──────┼─▶ servidor ─▶ esteira ─▶ agente ─┤             ▶ Ollama (por VRAM)
 curl ──────────┘      │           │         │      └─            ▶ CLI: claude -p, codex exec
                       ▼           ▼         ▼
                    memoria     git (branches)   sandbox (Docker, root no container)
```

## Roteador de provedores

O roteador é o único ponto que fala com os provedores. O agente, a esteira e o
servidor pedem uma chamada ao roteador — nunca chamam um provedor diretamente.

### Cadeia

O operador configura uma lista de provedores por ordem de preferência. No
`alfred.conf` (ou pelo mandato da esteira):

```toml
[[provedor]]
nome    = "claude"
tipo    = "api"
chave   = "${ALFRED_ANTHROPIC_KEY}"
modelo  = "claude-sonnet-4-6"

[[provedor]]
nome    = "local-grande"
tipo    = "ollama"
base    = "http://localhost:11434"
modelo  = "auto"          # selecionado pela VRAM disponível

[[provedor]]
nome    = "local-pequeno"
tipo    = "ollama"
base    = "http://localhost:11434"
modelo  = "auto:8gb"      # teto explícito
```

**Fallback:** se o provedor corrente não entrega — erro HTTP (429, 500, 503),
timeout, conexão recusada, ou resposta vazia — o roteador tenta o próximo da
lista. Sem distinção de motivo: não entregou, passa adiante. Se a cadeia toda
falha, o roteador retorna o erro do último provedor.

O resultado traz qual provedor respondeu, o custo (tokens ou estimativa para
Ollama) e quantas tentativas foram feitas. O historio da sessão grava isso.

### Seleção por VRAM

Quando o `modelo` é `auto` (ou `auto:<teto>`), o roteador consulta a VRAM livre
antes de cada chamada (via `nvidia-smi --query-gpu=memory.free` ou
`rocm-smi --showmeminfo`; sem GPU, usa RAM). Daí escolhe o maior modelo
disponível no Ollama que cabe dentro da memória livre, respeitando o teto se
houver.

A lista de modelos e seus tamanhos vem de `GET /api/tags` do Ollama (campo
`size`). O roteador guarda um cache de 60 s — a VRAM muda conforme outros
processos entram e saem.

```
vram_livre = nvidia-smi (ou fallback para RAM livre)
modelos    = GET ollama/api/tags → ordenados por size desc
escolhido  = primeiro modelo em que size ≤ vram_livre (e size ≤ teto, se definido)
```

Sem nenhum modelo que caiba, o provedor Ollama falha e o roteador segue para o
próximo da cadeia.

### Adaptação de contexto

Cada provedor tem um formato ligeiramente diferente. O roteador adapta antes de
enviar:

| aspecto | Anthropic | OpenAI/OpenRouter | Ollama |
|---|---|---|---|
| `system` | campo separado | primeira mensagem `role: system` | primeira mensagem `role: system` |
| `tool_choice` | `auto`/`tool`/`none` | `auto`/`required`/`none` | depende do modelo |
| `thinking` / raciocínio | campo `thinking` | não suportado — removido | não suportado — removido |
| imagens | `source.type: base64` | `image_url.url: data:…` | `images: [base64]` |

A adaptação é declarativa (uma tabela de mapeamento por provedor), não lógica
condicional espalhada. Campos sem equivalente no provedor destino são removidos
sem erro — o agente não sabe qual provedor respondeu, e o formato de saída é
sempre o mesmo.

### Limites de taxa

O roteador mantém um contador de tokens por provedor (janela deslizante de 60 s)
e rejeita chamadas que estouram o limite configurado **antes** de enviar, sem
gastar da cota. Quando o único provedor disponível está no limite, o roteador
espera até o janela liberar (ou até o timeout da sessão, o que vier primeiro).
Isso evita a lógica de retry com backoff exponencial espalhada pelo código: fica
só no roteador.

## Dois loops, duas camadas

O harness tem dois loops diferentes, e misturá-los é a fonte de metade dos
problemas de quem automatiza agentes com shell script:

- **Loop interno (agente):** dentro de UMA tarefa. O modelo pede uma
  ferramenta, o Alfred executa, devolve o resultado, repete até o modelo dizer
  que terminou. Contexto contínuo.
- **Loop externo (esteira):** sobre MUITAS tarefas. Cada rodada é uma sessão de
  agente **nova**, sem memória da anterior; o que liga uma rodada à outra é o
  estado em disco — o arquivo de tarefas e o git. É o que impede o contexto de
  apodrecer numa lista longa, e o que torna a esteira retomável.

## Loop interno: o agente

- **Ferramentas:** `bash`, `ler`, `escrever`, `editar`, `buscar`. Todas
  executam **dentro do sandbox** quando há um; sem sandbox, no diretório de
  trabalho.
- **Provedores:** o loop é do Alfred, então vale igual para Claude, GPT,
  OpenRouter e Ollama pela API. O CLI (`claude -p`, `codex exec`) continua como
  opção, mas aí o loop é dele e o Alfred só transmite.
- **Eventos:** cada passo (chamada de ferramenta, resultado, custo) sai por
  SSE para a tela e fica no histórico. O raciocínio interno do modelo pode
  aparecer na tela ao vivo, mas **não é gravado**: o que fica é o registro de
  decisão (ver *Decisor técnico*).
- **Como a sessão termina:** pela ferramenta `concluir`, que o modelo é
  obrigado a chamar com uma das saídas padronizadas do decisor. Sessão que
  acaba sem `concluir` (o modelo só parou de falar) conta como inconclusiva.
- **Limites:** turnos, tempo e custo por sessão; estourou, a sessão para e diz
  qual estourou.

## Sandbox

- Um container por sessão (ou por tarefa, na esteira), com o código montado.
  O agente é **root dentro do container**: instala pacote, mexe no sistema,
  quebra o que quiser — o container é descartável.
- **O root não pode atravessar.** Quem fala com o socket do Docker tem, na
  prática, root no host. Por isso:
  - o socket **nunca** é montado no sandbox;
  - nada de `--privileged`, `--network host`, `--pid host`, nem montar `/`;
  - preferência por Docker **rootless** ou Podman (o root do container vira um
    usuário comum no host); sem isso, `userns-remap`;
  - limites de memória, CPU e processos, como o `deploy/compose.yaml` já faz.
- **Rede desligada por padrão** (`--network none`). A sessão liga quando
  precisa (`apt install`, `go mod download`), e isso fica registrado.
- **Segredos fora.** Chave de API fica no Alfred, nunca no container. O caminho
  pelo CLI dentro do sandbox exigiria montar o login dele — e o agente, sendo
  root, leria o token. Por isso a esteira prefere o loop próprio, por chave.
- Sem Docker/Podman na máquina o Alfred funciona, com o sandbox desligado.

## Aprovação

Quem define o que o agente pode fazer é o **mandato** (ver *Decisor técnico*):
ações e ambientes autorizados ali rodam sem perguntar, dentro ou fora do
sandbox. O harness não acrescenta regra própria por cima.

A aprovação existe para o que o próprio projeto exige (a saída
`approval_wait` do decisor). Com alguém na tela, vira um pedido de aprovação.
Sem ninguém (esteira rodando de madrugada), vai para uma fila que a pessoa revê
depois; a esteira não espera por ela, segue no que não depende disso.

## Decisor técnico

O que o agente faz quando **empaca** no meio de uma tarefa. O método completo
está em `docs/DECISOR-TECNICO.md`; aqui está o que o harness faz com ele. A
divisão é a de sempre: o que dá para **garantir no código**, o Alfred garante;
o resto vira instrução no prompt da sessão (a seção 16 do decisor).

**Não é outro agente.** O próprio agente da sessão exerce o papel de decisor —
o método diz isso, e uma sessão extra para cada escolha rotineira só
multiplicaria custo. A exceção é a revisão independente (outro modelo, sessão só
de leitura), usada onde o impacto é alto: o grafo do planejador e as
integrações que conflitaram.

### As saídas viram estados

A ferramenta `concluir` aceita só as sete saídas do decisor, cada uma com campos
obrigatórios. É a saída que diz ao harness o que fazer com a tarefa — e o
harness confere, não acredita:

| saída do agente | o harness | estado da tarefa |
|---|---|---|
| `validated` | roda a verificação; só ela confirma | `[x]` se passou; senão, nova tentativa |
| `technical_decision` | grava a decisão; a próxima sessão implementa | `[ ]`, com checkpoint |
| `experiment_required` | grava o plano de experimento; a próxima sessão executa no sandbox | `[ ]`, com checkpoint |
| `client_decision_required` | abre um **encaminhamento** (abaixo) | `[?]` decisão |
| `approval_wait` | põe na fila de aprovação | `[?]` aprovação |
| `operational_wait` | grava a condição de retomada (rede, serviço, credencial) | `[?]` operacional |
| `resume_later` | só salva o checkpoint | `[ ]` — **não é falha** |

Duas consequências que mudam a esteira:

- **Limite de execução não é falha.** Sessão que estourou tempo ou turnos sai
  como `resume_later` e volta para a fila; não gasta tentativa nem vira `[!]`.
  `[!]` fica só para tentativas esgotadas, ou repetidas sem mudança material.
- **`[?]` não é `[!]`.** Tarefa esperando alguém não está quebrada: as que
  dependem dela **esperam** (não são puladas), e o resto da esteira segue —
  o princípio 8 do decisor, *continuidade*.

### Tentativa nova exige mudança material

Cada sessão nasce sem memória, então o que liga uma tentativa à seguinte é o
**checkpoint da tarefa**: compacto, um por tarefa, sem embutir versões antigas.
Ele leva a pergunta, os fatos com fonte, as hipóteses refutadas e a última
decisão. A próxima sessão recebe o checkpoint, não a transcrição.

O harness cobra a regra *"não repetir a mesma tentativa esperando outro
resultado"*: uma nova tentativa precisa declarar o que mudou (hipótese,
informação, método ou ambiente). Duas tentativas seguidas com a mesma hipótese
e o mesmo código param a tarefa em `[!]`.

### Encaminhamentos

`client_decision_required` só é aceita com o pacote do decisor completo
(pergunta objetiva, fatos, opções com impacto, recomendação, o que depende da
resposta). Pergunta vaga é recusada pela própria ferramenta, e a sessão tem
de investigar mais.

- Vai para a **caixa de decisões** da tela (e, se configurado, para um canal
  externo). Cada encaminhamento tem um `decision_id`; o mesmo nunca é aberto
  duas vezes.
- A resposta vira **regra confirmada** da esteira: as sessões seguintes a
  recebem e não perguntam de novo (*autonomia dentro do mandato*).
- Resposta ambígua não destrava nada: o encaminhamento continua aberto.

### O mandato da esteira

A *configuração mínima* do decisor (seção 4) vira um bloco da esteira. O que o
harness consegue impor, impõe; o resto vai ao prompt:

| configuração | como o Alfred trata |
|---|---|
| escopo | quais tarefas e caminhos (`arquivos:`) a sessão pode mexer — conferido no diff |
| autoridade | o que o agente decide sozinho e o que é sempre encaminhado — prompt + recusa no `concluir` |
| ambientes | o sandbox e os que o mandato autorizar |
| invariantes | regras e contratos a preservar — prompt; os verificáveis entram no comando de verificação |
| responsável por decisões | quem responde a caixa de decisões |
| critérios de avanço | o comando de verificação e as revisões exigidas — imposto |
| limites | tetos de sessões, custo, tempo e tentativas — imposto |
| persistência | SQLite + registros no branch — imposto |

Configuração que falta não é inventada: o campo fica vazio, e o que depende
dele vira `[?]` operacional.

### Registros

Os registros de decisão e de experimento (seções 11 e 12 do decisor) ficam no
SQLite e, como Markdown, no próprio branch da esteira (`.alfred/decisoes/`).
Assim seguem para a revisão junto com o código. Sem raciocínio interno, sem
segredos — o mesmo cuidado que o histórico do alfred já tinha com fotos e
vídeos.

## Esteiras: o loop externo

Uma esteira é um trabalho longo: horas, dezenas de sessões. Por isso:

- **É persistente.** Fica no SQLite, não na memória. Alfred que reinicia
  retoma a esteira do ponto em que estava, reconstruindo pelo arquivo de
  tarefas e pelo git. (Os tickets do alfred viviam só na memória; aqui isso
  deixa de ser aceitável.)
- **O modelo não marca a tarefa como feita. O harness marca.** O agente
  recebe só o texto da sua tarefa; quem lê e escreve o arquivo de tarefas é o
  Alfred, e só depois de verificar. Isso tira do modelo a chance de dizer
  "pronto" sem estar pronto, e — na esteira paralela — evita que vários
  agentes editem o mesmo arquivo ao mesmo tempo.
- **Verificação é do harness, não do modelo.** Depois de cada sessão, o Alfred
  roda o comando de verificação (`go test ./...`, `pytest`…) e confere: houve
  mudança, houve commit, a verificação passou. Faltou qualquer um, a tarefa não
  conta como feita.
- **Trabalha num branch próprio** (`esteira/<id>`), nunca no seu. No fim, você
  revisa e faz o merge.
- **Tem tetos:** sessões, custo (o Alfred mede o de cada chamada) e tempo, para
  a esteira inteira; e tentativas por tarefa.
- **Empacou, o decisor entra.** A sessão sai por uma das saídas do decisor:
  esperar alguém vira `[?]`; limite de execução volta para a fila sem custar
  tentativa; tentativas esgotadas sem mudança material viram `- [!]` com o
  motivo. Em todos os casos a esteira passa para a próxima que não dependa
  dela.
- **Cancelável:** o botão Parar encerra a sessão em andamento e derruba o
  container, como o alfred já faz com processos.

### O arquivo de tarefas

Markdown, para continuar legível e editável à mão. A esteira sequencial lê o
formato simples; a paralela aproveita os campos a mais, todos opcionais:

```markdown
- [ ] [T1] Criar o pacote internal/memoria com o esquema do alfred.db
- [ ] [T2] Portar os provedores HTTP (anthropic, openai, openrouter, ollama)
- [ ] [T3] Servidor /v1/chat/completions sobre os provedores (depende: T2)
- [ ] [T4] Histórico e conversas no /v1 (depende: T1, T3)
      arquivos: internal/servidor/**, internal/memoria/**
- [x] [T0] Esqueleto do módulo Go
- [!] [T5] Sandbox no Windows — bloqueada: named pipe do Docker Desktop
- [?] [T6] Retenção do histórico — decisão D-0003: apagar ou arquivar após 90 dias?
```

| marca | estado | quem escreve |
|---|---|---|
| `- [ ]` | pendente (ou retomável, com checkpoint) | a pessoa |
| `- [x]` | feita e verificada | o Alfred |
| `- [?]` | esperando: decisão, aprovação ou condição operacional | o Alfred |
| `- [!]` | bloqueada: tentativas esgotadas, com o motivo | o Alfred |
| `- [~]` | pulada: depende de uma bloqueada | o Alfred |

`[T1]` é o identificador; sem ele, o Alfred numera na ordem. `depende:` e
`arquivos:` são o que a esteira paralela usa. A leitura é um parser de
verdade: checklist dentro de bloco de código não conta como tarefa.

### Esteira sequencial

A versão segura do `for` em shell: uma tarefa por vez, na ordem.

```
enquanto houver "- [ ]" e os tetos permitirem:
    t = primeira pendente cujas dependências estão feitas
    sessão nova do agente, no sandbox, com o texto e o checkpoint de t
    conforme a saída do decisor:
        validated            → Alfred roda a verificação
                                 passou e houve commit → [x]
                                 não passou            → tentativa += 1
        decisão / experimento → grava checkpoint; t continua pendente
        espera (3 tipos)      → [?]; as dependentes esperam
        resume_later          → volta para a fila, sem custar tentativa
    tentativas esgotadas → [!], pula as dependentes ([~])
```

Serve para listas curtas, tarefas que mexem nos mesmos arquivos, ou quando a
ordem do arquivo já é a ordem certa.

### Esteira paralela

Roda várias tarefas ao mesmo tempo, respeitando quem depende de quem.

**1. Montar o grafo.** As dependências vêm de três fontes, nesta ordem:

1. **Declaradas** no arquivo (`depende: T1, T2`). Sempre valem.
2. **Inferidas por um planejador**, antes de começar. Uma sessão de agente só de
   leitura (sem escrita, sem sandbox com root) lê as tarefas e o código e
   propõe, para cada tarefa: de quais outras ela depende e quais arquivos deve
   tocar. A proposta volta ao arquivo de tarefas como `depende:` e `arquivos:` e
   **a pessoa aprova** (na tela) antes da execução — um grafo errado gasta caro
   e em paralelo.
3. **Descobertas na integração.** Duas tarefas "independentes" que conflitam no
   merge revelam uma dependência escondida; o Alfred a registra no arquivo
   (`depende:`) e refaz a segunda depois da primeira.

Ciclo no grafo (`T1 → T2 → T1`) recusa a esteira antes de gastar uma chamada,
dizendo qual é o ciclo.

**2. Escalonar.** A cada momento, *prontas* = pendentes cujas dependências
estão todas feitas. Até `paralelas` delas rodam juntas (padrão 3; o teto real é
o limite de taxa do provedor e a máquina, já que cada uma é um container).
Duas prontas cujos `arquivos:` se sobrepõem não rodam ao mesmo tempo: a
sobreposição vira uma trava, não uma dependência — a ordem entre elas não
importa, só não podem ser simultâneas.

**3. Isolar cada tarefa.**

- Cada tarefa ganha um branch `esteira/<id>/<T>` criado a partir da **ponta do
  branch de integração no momento em que fica pronta** — então já contém o
  resultado das suas dependências.
- E ganha um diretório próprio, um clone local (`git clone --local`, barato:
  compartilha os objetos por hard link). Clone e não `git worktree` porque o
  `.git` de um worktree aponta para um caminho do host, que não existe dentro
  do container.
- E um container próprio, com esse diretório montado.

**4. Integrar, um de cada vez.** Um integrador único (serial — é o único ponto
que escreve no branch de integração) recebe as tarefas que terminaram e
passaram na verificação **delas**:

```
merge de esteira/<id>/<T> em esteira/<id>
  conflito             → dependência escondida: registra, refaz T sobre a ponta nova (conta tentativa)
  sem conflito         → roda a verificação COMPLETA no branch de integração
     passou            → marca T como [x]; destrava as dependentes
     falhou            → desfaz o merge; T volta para a fila sobre a ponta nova (conta tentativa)
```

A verificação completa depois de cada merge é o que pega o caso traiçoeiro:
T2 e T3 passam sozinhas e quebram juntas.

**5. Falhas se propagam só para baixo.** T1 bloqueada (`[!]`) marca como
puladas (`[~]`) as que dependem dela, direta ou indiretamente; T1 esperando
(`[?]`) só deixa as dependentes esperando também. Os ramos do grafo que não
passam por T1 continuam rodando. Quando o encaminhamento de T1 é respondido,
ela volta a ficar pronta.

**6. Retomar.** O estado de cada tarefa (pendente, rodando, integrando, feita,
bloqueada, pulada), as tentativas e os branches ficam no SQLite. Alfred que
reinicia descarta as sessões que estavam no meio — o container morreu junto — e
as recoloca como prontas; o que já foi integrado continua integrado.

### Escolhendo a esteira

| | sequencial | paralela |
|---|---|---|
| tarefas | poucas, ou todas no mesmo lugar | muitas, em partes diferentes do código |
| dependências | a ordem do arquivo | o grafo (declarado, inferido, descoberto) |
| custo de montar | nenhum | uma sessão de planejamento + aprovação |
| risco | baixo | conflito de integração — tratado, mas custa tentativas |
| tempo total | soma das tarefas | o caminho mais longo do grafo |

### API e tela

| rota | o quê |
|---|---|
| `POST /v1/esteiras` | cria: `tipo` (`sequencial`/`paralela`), arquivo de tarefas, comando de verificação, provedor, imagem do sandbox, `paralelas`, tetos (sessões, custo, tempo, tentativas por tarefa) |
| `POST /v1/esteiras/<id>/planejar` | só na paralela: roda o planejador e devolve o grafo proposto |
| `POST /v1/esteiras/<id>/iniciar` | começa (na paralela, com o grafo aprovado) |
| `GET /v1/esteiras/<id>` | estado de cada tarefa, tentativas, custo, branches |
| `GET /v1/esteiras/<id>/eventos` | SSE: sessão começou, ferramenta, verificação, integração, conflito |
| `DELETE /v1/esteiras/<id>` | para: encerra as sessões e derruba os containers |
| `GET /v1/decisoes` | encaminhamentos (`?pendentes=1`), com opções e recomendação |
| `POST /v1/decisoes/<id>/responder` | responde; a resposta vira regra confirmada e destrava a tarefa |
| `GET /v1/esteiras/<id>/registros` | registros de decisão e de experimento |

Na tela: o grafo de tarefas com o estado de cada nó, o diff e o custo de cada
sessão, a caixa de decisões, a fila de aprovações pendentes e o botão Parar.

## Ordem de construção

1. Esqueleto Go e testes de contrato rodando contra o alfred Python.
2. Provedores por API e roteador básico (cadeia, fallback, adaptação de contexto).
3. `/v1/chat/completions` passando no contrato, com roteamento.
4. Seleção por VRAM e limites de taxa no roteador.
5. Memória (SQLite) com tickets persistentes.
6. Loop interno do agente, com ferramentas falsas nos testes.
7. Sandbox pela Engine API; ferramentas de verdade.
8. Esteira sequencial, já com o `concluir` e as saídas do decisor.
9. Checkpoints, encaminhamentos e caixa de decisões; registros no branch.
10. Esteira paralela: grafo, escalonador, clones, integrador; o planejador por
    último (até lá, só dependências declaradas).
11. Aprovação e SSE.
12. Tela Wails.

## Em aberto

- **Windows:** matar a árvore de processos (Job Objects) e o named pipe do
  Docker Desktop.
- **Formato do arquivo de tarefas:** se `depende:`/`arquivos:` no próprio
  Markdown aguenta listas grandes, ou se a paralela precisa de um arquivo de
  grafo ao lado.
- **Esteira com CLI** (`codex exec`/`claude -p` dentro do container): só se
  houver um jeito de dar o login sem expor o token ao root do sandbox.

## Revisão aprovada: recusa e escolha explícita do usuário

Para recusas, a regra “sem distinção de motivo” da seção de cadeia é substituída por [Recusas e escolha do usuário](REFUSAL-USER-CHOICE.md). Manter detecção hard/soft e avaliação semântica; ela identifica recusa, não decide se a pergunta é legítima. Falha técnica pode ter fallback automático; recusa ou sinal incerto do provedor abre escolha de encerrar, reformular ou consultar outra IA. Uma nova consulta exige confirmação por solicitação, preserva restrições e é avaliada pelas regras do destino. Consentimento não remove bloqueios aplicáveis do produto. A regra vale para todos os países/provedores e não presume censura a partir da origem do modelo.
