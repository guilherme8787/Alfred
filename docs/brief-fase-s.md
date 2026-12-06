# Alfred — Fase S (simplificação) + fechamento das pontas soltas

Brief do operador, recebido em 2026-12-06 (registrado como veio).

Execute até acabar, sem parar para decisões. Registre decisões
menores em docs/decisoes-execucao.md. Só bloqueio externo real
documentado interrompe um bloco. Merge no main ao fechar cada
parte, push e CI verde. Ao final, publique a release v2.1.0 e
entregue o relatório no formato da última seção.

O backend, o harness e as guardas internas (token no processo
principal, IPC com allowlist, loopback) continuam como estão — o
que muda é a experiência: nada disso pode virar fricção para quem
usa.

## Parte A — Simplificação (decisão D8 do operador, 2026-12-05)

O Alfred deve funcionar como Codex, Claude Code e OpenCode: a
pessoa abre o app e já conversa, pedindo coisas, e descobre as
opções avançadas conforme usa. Ninguém é obrigado a nada: por
padrão, tudo liberado no computador da pessoa — Claude e Codex
rodam no automático, arquivos podem ser lidos, criados e editados,
comandos rodam sem pedir aprovação. Sandbox, worktree, aprovações
e demais restrições viram escolha de quem quiser, nunca obrigação.
A tela completa atual continua existindo como área de opções —
nada é removido.

### Modos (o padrão é Livre)

- **Livre** (padrão de instalação nova e de conversa nova): agente
  executa direto na pasta da conversa — lê, escreve, edita, roda
  comandos e testes, usa Claude/Codex/modelo local no automático,
  sem aprovações, sem sandbox, sem worktree obrigatória. O trabalho
  aparece recolhível na conversa, com detalhes sob demanda.
- **Equilibrado**: pergunta antes de escrever arquivos e antes de
  efeitos externos; leitura e comandos de consulta automáticos.
- **Protegido**: o comportamento restritivo atual — sandbox isolado,
  escrita só em worktree com diff aprovado, aprovações inline,
  diretórios alvo limitando contexto e sandbox.

Trocar de modo vale na hora, pelo menu de Opções ou pelo chat, e
fica registrado na conversa. Quem já configurou permissões na
v2.0.0 mantém o que configurou; a mudança de padrão vale para
instalações e conversas novas, com um aviso único e dispensável na
primeira abertura após atualizar.

### A1 — Primeira tela é a conversa

- Ao abrir, o app cai numa conversa pronta para usar: composer em
  foco, "O que vamos fazer?", sugestões tocáveis. Sem onboarding
  obrigatório, sem criar projeto antes, sem escolher pasta antes.
- A conversa nasce avulsa na última pasta usada (ou na pasta
  pessoal, na primeira vez) e a pasta pode ser trocada a qualquer
  momento pelo seletor ou conversando. Criar projeto vira ação
  opcional a partir da conversa ("transforma isso num projeto").
- Onboarding vira descoberta progressiva: dicas curtas dentro da
  conversa quando um recurso aparece pela primeira vez (skills,
  RAG, supervisora, sandbox), sempre dispensáveis e nunca
  bloqueando o envio da primeira mensagem. Orçamento, modo e
  política deixam de ser perguntas de entrada.
- Sidebar mínima: Nova conversa, recentes e projetos. Painéis
  avançados ficam atrás de Opções/Detalhes, fechados por padrão.

### A2 — Suíte completa num menu de Opções

Um botão Opções abre um menu com todas as seleções, já
configuradas nos padrões liberados, com controles de verdade
(seletores e interruptores):

- Modelo: Automático (padrão), Claude, Codex, Só local.
- Modo: Livre (padrão), Equilibrado, Protegido.
- Sandbox: desligado por padrão; ligar é um toque.
- Custo: gasto do dia visível, teto opcional (diário, por
  conversa ou nenhum), sem bloquear o primeiro uso.
- Skills e agentes: catálogo detectado com ligar/desligar por
  skill e por conversa.
- RAG: busca no projeto com citações, opt-in por projeto.
- IA supervisora: ligar/desligar e escolher o juiz.
- Pastas e projetos: diretórios alvo, memória, artefatos,
  virar projeto, esteiras, decisões, histórico e diagnóstico — as
  telas atuais, acessíveis daqui.

Comandos / (/pasta, /modelo, /modo, /sandbox, /skills,
/rag, /supervisora, /projeto, /custo) e pedidos em
linguagem natural executam as mesmas ações como atalho, com
registro do que mudou — atalho, nunca o único caminho. O Alfred
sugere o próximo recurso quando ele ajuda, uma vez por recurso,
sem repetir se recusado.

### A3 — Recusa e soft refuse resolvidos na conversa

Quando um modelo recusa — recusa direta ou soft refuse (resposta
evasiva, parcial ou censurada que não responde o pedido) — o
Alfred detecta com o classificador local já existente, explica em
uma frase o que aconteceu e oferece as saídas inline, sem a pessoa
precisar reformular nem sair da conversa:

- Responder com modelo local (mesmo fio, mesmo contexto);
- Trocar de modelo e reenviar;
- Reformular com o contexto preservado;
- Manter assim.

A escolha vira turno filho no mesmo saldo e fica registrada no
histórico, com o tipo de recusa detectado. No modo Livre, a ação
padrão destacada é o modelo local. Se o classificador estiver
incerto, o Alfred mostra a resposta e oferece as saídas
discretamente — a detecção nunca bloqueia a conversa.

### A4 — Execução direta no modo Livre

- Escrita direta na pasta da conversa, com o diff visível depois
  (recolhível) e desfazer fácil: antes de editar, o Alfred guarda
  um ponto de retorno local (cópia ou commit de checkpoint quando
  houver git) para "desfaz isso" funcionar — conveniência, não
  obrigação nem aprovação.
- Comandos rodam no terminal da conversa com saída recolhível;
  comandos destrutivos óbvios fora da pasta (apagar árvore,
  formatar, rm -rf fora da pasta) pedem uma confirmação única
  mesmo no Livre — proteção contra acidente, não contra a pessoa.
- Custo continua visível de forma passiva, sem bloquear por
  padrão; tetos continuam existindo para quem configurar.
- Modo privado continua existindo como escolha ("só local"): no
  Livre, ele é um destino de roteamento, não um cadeado.

### A5 — Migração e compatibilidade

- Instalações existentes: preservar modo e permissões já
  configurados; mostrar uma vez o aviso de que o padrão novo é
  Livre e como trocar.
- Conversas, projetos, memória, skills, RAG e supervisora da
  v2.0.0 continuam funcionando; Equilibrado e Protegido
  reaproveitam o backend de permissões, worktree e sandbox já
  entregue — nada é removido, só deixa de ser o padrão.
- README e textos do app atualizados para a experiência simples:
  abrir, conversar, pedir; opções avançadas como descoberta.

### Testes da Parte A (só o essencial, baseline verde)

- TS1 abrir o app numa instalação limpa e enviar a primeira
  mensagem sem passar por onboarding, projeto ou pasta.
- TS2 no modo Livre, pedir uma edição: arquivo alterado direto na
  pasta, testes rodados, sem nenhuma aprovação pedida; "desfaz
  isso" restaura o ponto de retorno.
- TS3 trocar para Protegido pelo menu: a mesma edição passa a
  exigir worktree, diff aprovado e sandbox.
- TS4 comandos /pasta, /modelo e /sandbox e equivalentes em
  linguagem natural produzem o mesmo efeito registrado.
- TS5 instalação v2.0.0 com permissões configuradas atualiza sem
  perder modo, conversas nem memória.
- TS6 soft refuse simulada: o Alfred detecta, oferece modelo
  local/troca/reformulação inline e a escolha responde no mesmo
  fio com o contexto preservado.
- TS7 menu Opções: modelo, modo, sandbox, custo, skills, RAG e
  supervisora selecionáveis por controles, com efeito imediato e
  sem nenhuma configuração exigida antes da primeira mensagem.

## Parte B — Fechamento das pontas soltas

Trabalhe só nestes itens, sem reabrir blocos fechados além do que
a Parte A tocar. Atualize a seção "Lacunas e pontas soltas" do
relatório com o novo estado de cada um.

1. Teste intermitente (lacuna 4): rode a suíte do backend em laço
   até reproduzir a falha vista 1 vez em 3 na baseline, identifique
   o teste e a causa, corrija a causa (nunca afrouxe o teste) e
   prove com o laço limpo. Se não reproduzir em 20 rodadas,
   registre o experimento e rebaixe a lacuna com essa evidência.
2. Pendências de evidência do B0–B6, numa seção nova do relatório:
   contagem exata do runner por suíte do fechamento anterior
   reconciliada com os 516 por loader (142 + 3 + 371) e com a
   divergência histórica 499 × 498 explicada; tabela G01–G28
   (fechado com teste, ou bloqueio externo com o que foi tentado);
   registro das 3 chamadas reais do smoke do B5 (destino,
   finalidade, custo ou "desconhecido"); destino de cada achado da
   revisão B6. O stash local "copias locais antes do alfred 1": se
   o clone original estiver acessível, confirme com
   git stash list; se não, registre como confirmação pendente do
   operador.
3. Estado contraditório do Ollama (lacuna 19): corrija o estado
   que mostra "Ollama indisponível" junto de "fallback disponível"
   — na nova home e no menu de Opções — com teste de tela ou de
   estado.
4. Reservas do agente e tickets da API em memória (lacuna 13):
   persista reservas no SQLite com expiração, ou documente com
   teste que o reinício reconcilia sem duplicar execução.
5. CI (lacuna 16): adicione job opcional de empacotamento que rode
   dist + T11 nos pacotes extraídos, sem travar o job principal.
6. Tabela comandos (lacuna 17): expurgo por idade com teste.
7. Ruído de threads no teardown dos testes (lacuna 18): espere as
   threads no teardown; a saída da suíte fica limpa.
8. Busca vetorial (lacuna 5): meça num repositório real grande
   (tempo por consulta e tamanho do índice) e registre os números;
   se passar de 1 s por consulta, limite por raiz ou índice ANN
   simples, com teste de desempenho.
9. Lacunas 1 e 2 — instale o que faltar e feche as duas: se a
   imagem python:3.12-slim não estiver na máquina, baixe você
   mesmo (docker pull python:3.12-slim, ou o equivalente no
   Podman se for o runtime presente), rode o sandbox real (E2E com
   HARNESS_E2E_SANDBOX=1 e um turno de agente real no sandbox) e
   feche a lacuna 1. Se não houver modelo de embedding no Ollama,
   baixe você mesmo (ollama pull nomic-embed-text), reindexe um
   projeto real com embeddings, repita o TD4 com o embedding real
   e feche a lacuna 2. Os downloads não consomem o teto de smoke.
   Só se a instalação falhar (sem Docker/Podman, sem Ollama, sem
   rede), registre o erro exato como bloqueio externo com o
   comando que o operador deve rodar.

## Regras que valem para as duas partes

- Testes novos só funcionais; a suíte existente continua verde
  como baseline, sem apagar testes de segurança, idempotência,
  orçamento ou sandbox.
- Smoke real dentro do teto vigente de 6 chamadas externas/CLI
  reais no acumulado (5 já usadas; resta 1). Runtimes locais não
  contam no teto, mas cada chamada é registrada com destino,
  finalidade e custo ou "desconhecido".
- Não crie arquivo LICENSE: a licença segue como decisão pendente
  do operador.
- Nada de UI em navegador; o renderer continua sem acesso direto
  ao backend (proxy IPC com allowlist no processo principal).

## Release e relatório final

- Publique a release v2.1.0 (AppImage, .deb, latest-linux.yml e
  SHA256SUMS) e prove o auto-update a partir da v2.0.0, como na
  fase anterior.
- Relatório em docs/relatorio-fase-s-fechamento.md: evidências
  por bloco (A1–A5 e B1–B9), TS1–TS7, contagem de testes por suíte
  somando o total, registro do smoke, a seção de evidências do
  B0–B6 e a seção obrigatória "Lacunas e pontas soltas" com o
  estado atualizado de cada lacuna anterior (fechada com teste,
  rebaixada com evidência, ou pendência do operador com o comando
  exato) e qualquer lacuna nova desta fase.
