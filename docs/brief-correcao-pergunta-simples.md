# Brief — correção da pergunta simples (2.3.1)

Execute até acabar, sem parar para decisões. Registre decisões
menores em `docs/decisoes-execucao.md`. Só bloqueio externo real
documentado interrompe um bloco. Merge no `main` ao fechar cada
item, push e CI verde (incluindo o job `pacote`). Ao final, publique
a release v2.3.1 e entregue o relatório no formato da última seção.

## O defeito (relato do operador, com captura de tela)

Na 2.3.0, conversa sem pasta, destino "Só local", modo Livre, o
operador perguntou **"Por que o céu é azul?"** e não recebeu
resposta. Em vez disso: bloco de supervisão escalada (trabalhador
local, juiz codex, rodada 0/3), card de aprovação pedindo para
aprovar uma entrega que nunca existiu e o erro cru na tela:
"falha: unavailable: frontier desligado pelo modo privado/offline;
nada foi enviado; setup_required: nenhum modelo compatível com
requisitos e estimativa de memória".

Isso quebra a promessa central do produto: abrir o app e conversar.
Esta rodada corrige a causa de cada camada do defeito, não só o
sintoma. Reproduza o cenário exato antes de corrigir e prove a
correção no mesmo cenário ao final.

## 1. Pergunta simples é conversa, não tarefa delegada

- Pergunta factual ou conversa comum ("Por que o céu é azul?",
  "o que é fotossíntese?", "me conta uma piada") é respondida
  diretamente pelo destino escolhido, sem supervisora, sem plano de
  agente, sem critérios de aceite e sem card de aprovação — em
  qualquer modo e qualquer destino.
- A supervisora só entra quando estiver ligada explicitamente na
  conversa **e** o pedido for uma tarefa delegável (produzir,
  corrigir, revisar algo). Ligada por engano ou herdada de outra
  conversa nunca sequestra uma pergunta simples.
- Supervisora nasce desligada em conversa nova e em instalação
  nova. Investigue como ela estava ligada neste cenário (padrão,
  persistência entre conversas, migração) e corrija a origem.
- A distinção consulta × tarefa (hoje heurística de verbo, lacuna
  N4) passa a errar para o lado da conversa: na dúvida, responde
  direto e oferece delegar, nunca o contrário.

## 2. Modelo local de fábrica funciona

- Com Ollama no ar e pelo menos um modelo de conversa instalado,
  "Só local" responde sem `harness.json`, sem declarar estimativa
  de memória na mão e sem `setup_required`. Investigue por que o
  cenário deu "nenhum modelo compatível com requisitos e estimativa
  de memória" com modelos instalados na máquina do operador
  (ministral-3, dolphin-mistral, nomic-embed-text) e corrija a
  causa: seleção automática escolhe um modelo que caiba, estimativa
  automática quando não declarada, modelo de embedding nunca entra
  como modelo de conversa.
- O seletor de modelo local da 2.3.0 em "automático" resolve para
  um modelo utilizável; modelo escolhido que não caiba ou não
  exista gera mensagem clara com a saída, não falha de turno.
- Se realmente não houver modelo local utilizável, a conversa diz
  isso em português claro, com o comando exato para baixar um
  modelo e um botão para trocar o destino — sem jargão e sem card
  de aprovação.

## 3. Juiz e trabalhador respeitam o destino

- Com destino "Só local" ou modo privado/offline, trabalhador e
  juiz da supervisora são locais. Juiz externo configurado nessa
  situação é corrigido na origem (troca para local com aviso na
  conversa) ou a supervisão nem começa, com a explicação em
  português — nunca escala com "frontier desligado".
- Configuração inválida de supervisão (juiz incompatível com o
  destino, trabalhador indisponível) é detectada antes da primeira
  chamada, não depois de escalar para a pessoa.

## 4. Erro em linguagem de gente

- Nenhum erro cru chega à conversa: nada de `unavailable:`,
  `setup_required:`, `frontier`, código interno ou inglês técnico.
  Cada falha vira uma frase curta em português dizendo o que
  aconteceu e o que a pessoa pode fazer, com botões de saída
  quando houver (tentar de novo, trocar destino, desligar a
  supervisora, baixar modelo).
- Card de aprovação só existe quando há uma entrega real para
  aprovar. Falha antes da entrega não pede aprovação de nada.
- O detalhe técnico continua disponível recolhido em Detalhes, para
  diagnóstico, sem poluir a conversa.

## 5. Prova de aceitação (o cenário do operador)

Com perfil de fábrica e também com o perfil migrado do operador:

1. Sem pasta, "Só local", Livre: "Por que o céu é azul?" recebe
   resposta direta em português, sem supervisão, sem aprovação,
   custo US$ 0 — prova com modelo local real registrada.
2. A mesma pergunta em Automático, Claude e Codex (fakes no CI)
   responde direto, sem delegar.
3. Com a supervisora ligada de propósito, uma tarefa delegável
   continua delegando com juiz compatível com o destino; uma
   pergunta simples na mesma conversa responde direto.
4. Sem nenhum modelo local utilizável (Ollama parado ou só
   embedding), "Só local" mostra a mensagem clara com o comando de
   download e o botão de trocar destino.
5. Nenhum dos cenários mostra erro cru nem card de aprovação sem
   entrega.

Testes nomeados para cada cenário, incluindo um passo novo no T10
com a pergunta simples. A suíte existente (600) continua verde como
baseline, sem apagar testes de segurança, idempotência, orçamento
ou sandbox.

## Regras

- O teto de smoke está esgotado (10 de 10): nenhuma chamada externa
  ou de CLI real. Provas com fakes no CI e modelo local real,
  registradas.
- Nada de UI em navegador; o renderer continua sem acesso direto ao
  backend (proxy IPC com allowlist no processo principal). As
  guardas internas não afrouxam e o modo Livre continua o padrão
  (D8).
- O app continua sem instalar nada sozinho; baixar modelo é ação da
  pessoa, com o comando mostrado na conversa.

## Release e relatório final

- Publique a release v2.3.1 (AppImage, .deb, `latest-linux.yml` e
  `SHA256SUMS`, com `LICENSE`, `NOTICE` e `THIRD_PARTY_LICENSES.txt`
  nos pacotes) e prove o auto-update a partir da v2.3.0. As notas da
  2.3.0 apontam para a 2.3.1.
- Relatório em `docs/relatorio-correcao-pergunta-simples.md`: causa
  raiz de cada camada do defeito, evidências por item (1–5),
  contagem de testes por suíte somando o total, registro do smoke
  local, e a seção "Lacunas e pontas soltas" com o estado atualizado
  de cada lacuna anterior e qualquer lacuna nova desta rodada.

## Adendo do operador (segundo teste)

Adendo do operador (segundo teste): com o modelo local selecionado
e destino "Só local", a supervisora fez duas rodadas de retrabalho
com juiz Codex e trocou o trabalhador para o Claude (6 chamadas,
custo ≥ US$ 0,05). Princípio novo desta rodada: muita coisa vem
desativada de início para a pessoa conseguir usar. Supervisora,
agente com plano, RAG, skills automáticas e esteiras nascem
desligados e só entram por escolha explícita na conversa ou
projeto, sem herança silenciosa de outra conversa, migração ou
padrão de fábrica; ligado de fábrica só o que não sequestra a
conversa. E "Só local" é teto rígido: nenhuma chamada externa em
trabalhador, juiz, classificador, reparo, fallback ou troca de
trabalhador, provado com teste que monitora as chamadas. Audite os
padrões de todos os recursos que podem sequestrar uma conversa e
liste cada padrão com evidência no relatório. Cenários novos na
prova de aceitação: tarefa delegável com supervisora ligada em
"Só local" roda só local do início ao fim com custo US$ 0; e
instalação nova responde a primeira pergunta simples sem bloco de
supervisão, plano ou aprovação.
