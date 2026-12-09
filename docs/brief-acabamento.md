# Brief — acabamento 2.3.4

Execute até acabar, sem parar para decisões. Registre decisões menores em `docs/decisoes-execucao.md`. Merge no
`main` ao fechar cada item, push e CI verde (incluindo o job `pacote`). Ao final, publique a próxima release (v2.3.4,
ou a seguinte se outra rodada já tiver saído) e entregue o relatório no formato da última seção.

## O contexto e o corte

A v2.3.3 corrigiu a tarefa do agente: o pedido "crie uma skill OCR para o meu opencode usando o tesseract", que
falhava nos dois destinos, agora termina em Só local, com descoberta real, arquivos no lugar certo e teste real. O
operador pediu uma revisão como concorrente da saída e depois uma triagem do que de fato compensa desenvolver. Decisão
dele: **fazer os itens 1 a 9** abaixo. Fora desta rodada, registrados como backlog e não como dívida escondida:
economia de comandos/contexto mínimo do agente (depende do modelo local pequeno; não mexer no comportamento que acabou
de funcionar) e prova de uso de ponta a ponta em linguagem natural dentro de outra ferramenta de IA (frágil e pode sair
do destino; a confirmação manual do operador cobre).

## 1. Subprocesso de IA respeita o destino
- Na saída auditada, o agente chamou `opencode run` duas vezes em destino "Só local". Outra ferramenta de IA pode
  acionar modelo externo por conta própria: comando do agente que invoca IA (opencode, claude, codex ou similar)
  respeita o destino da conversa. Em "Só local", ou roda comprovadamente local, ou não roda sem a pessoa escolher, com
  o aviso na conversa. O custo e o destino desse subprocesso entram no registro do turno.
- Consultar a outra ferramenta sem invocar modelo (versão, ajuda, listagem/descoberta de skills e configuração)
  continua permitido e é o jeito certo de verificar reconhecimento — ver item 4.
- Prove com teste: em "Só local", uma tarefa que tentaria invocar outra IA não faz nenhuma chamada externa nem delega
  sem escolha.

## 2. Resultado primeiro, log completo recolhido
- A resposta de uma tarefa lidera pelo resultado em português: o que foi feito, onde ficou e como usar, em poucas
  linhas. Exemplo para o caso da skill: "Skill OCR criada e testada. Para usar, peça ao opencode para extrair o texto
  de uma imagem."
- O log completo continua salvo e acessível na tela, recolhido: "Detalhes da execução" a um toque, com passos,
  comandos e exit codes, contexto, tokens, fases, destino, custo, tempo real e a versão do Alfred que executou o turno.
  Salvar sempre, mostrar recolhido — auditabilidade sem parede de metadados.
- Falha abre sozinha: passo que falhou ou comando com exit diferente de zero já vem expandido com a explicação.
  Recolher é para o caminho feliz, não para esconder problema.
- Botão de copiar o log do turno, para relato de defeito sem selecionar texto na tela. O log recolhido persiste ao
  fechar e reabrir a conversa.
- Custo e destino externo continuam visíveis na conversa quando houver gasto ou envio para fora, sem bloquear. O
  objetivo reescrito em linguagem de relatório some ou vira uma linha curta.

## 3. Tempo real, caminhos separados, diff rotulado
- "Trabalhou por 0 ms" com comandos rodados é defeito: o tempo exibido é o tempo real do turno, medido do envio ao fim.
- Arquivos editados aparecem separados e legíveis, um por linha ou com separador claro — nunca caminhos colados um no
  outro.
- Cada botão "Ver diff" diz qual arquivo abre ("Ver diff · SKILL.md"), ou existe um diff único com os arquivos dentro.
  Dois botões idênticos um embaixo do outro não acontecem.

## 4. Prova com evidência, incluindo reconhecimento na ferramenta
- Teste de funcionalidade mostra a evidência na conversa: no caso do OCR, o texto extraído da imagem de teste. Exit 0
  sozinho não é apresentado como prova de que a coisa funciona.
- Ao criar algo para outra ferramenta (skill do opencode), o Alfred verifica que a ferramenta reconhece o que foi
  criado — descoberta/listagem da própria ferramenta, nome e descrição válidos — sem invocar modelo. Essa verificação
  entra no resultado: "o opencode reconheceu a skill ocr".
- Comando malformado como prova (ex.: `opencode run` recebendo caminho de programa ou de imagem como prompt) não conta
  como teste de uso real e não é gerado como passo de validação.

## 5. Versão do Alfred exibida na tela
- A versão do app fica visível sem caçar: rodapé discreto da barra lateral (ex.: "Alfred 2.3.4"), nos dois temas, sem
  competir com a conversa.
- Tocar na versão abre o Sobre: versão do app, versão do serviço backend, estado da atualização (atualizado,
  atualização disponível, baixando) e a licença. Divergência entre versão do app e do backend aparece como aviso
  claro, não como número solto.
- A versão exibida vem da fonte única do empacotamento, nunca de texto fixo na tela; teste garante que a tela mostra a
  versão da release instalada.
- Em Detalhes da execução, a versão do Alfred que executou aquele turno fica registrada, para relato de defeito ser
  reproduzível.

## 6. Jargão interno fora da conversa
- Fases e estados internos (`produced_unchecked`, `local_subagent`, códigos de passo) não aparecem na conversa nem no
  log recolhido sem tradução. Em português claro: o que foi verificado é "verificado", o que não foi é dito como não
  verificado com a saída para verificar — ou a verificação acontece de verdade antes de concluir.

## 7. Exit diferente de zero explicado no passo
- Comando com exit diferente de zero dentro de um passo nunca fica escondido num passo "concluído": ou o passo explica
  a falha e a recuperação em português, com o detalhe expandido (item 2), ou o passo não conclui. A conversa nunca
  mistura falha e sucesso no mesmo passo sem dizer.

## 8. Limpeza de resíduo
- Arquivo de teste (`saida.txt`), amostras e temporários da tarefa são limpos ao final ou ficam num lugar temporário
  declarado, fora da pasta pessoal. A conversa diz o que ficou, se algo ficar.
- Desfazer continua visível e claro sobre o que cobre, incluindo os arquivos criados pela tarefa.

## 9. Sem fricção no momento de vitória
- Banner oferecendo sandbox (ou qualquer recurso) não aparece logo após uma tarefa bem-sucedida no modo Livre.
  Sugestão de recurso aparece uma vez, em momento neutro, e dispensar é permanente para aquela sugestão.

## Provas
1. O pedido exato da skill OCR, destino local com modelo real: a conversa lidera pelo resultado com o texto extraído
   no teste e o reconhecimento da skill pelo opencode, log completo recolhido e copiável, tempo real, arquivos
   separados, diff rotulado, nenhum jargão interno, nenhum resíduo na pasta pessoal, nenhum banner após o sucesso e
   nenhuma invocação de outra IA fora do destino.
2. Tarefa com comando que falha no meio e se recupera: a conversa explica em português o que falhou e como recuperou,
   com o detalhe expandido.
3. Versão visível na barra lateral e no Sobre, batendo com a versão empacotada; turno registra a versão que o executou.
4. Passo novo no T10 cobrindo resultado primeiro com log recolhido, diff rotulado e versão exibida.
5. Suíte existente verde como baseline real da versão corrente, sem apagar testes; teto de chamadas externas
   esgotado, provas com fakes e modelo local real registradas.

## Regras
- Nada de UI em navegador; renderer sem acesso direto ao backend (proxy IPC com allowlist). Guardas internas não
  afrouxam, modo Livre continua o padrão (D8), "Só local" continua teto rígido e recursos avançados continuam
  desligados de início.
- Acabamento não muda comportamento de permissão nem o comportamento do agente que a v2.3.3 entregou: é apresentação,
  prova honesta, trava de destino para subprocesso de IA e limpeza dentro das regras atuais. Economia de comandos e
  contexto mínimo ficam fora, registrados como backlog no relatório.

## Release e relatório final
- Publique a release com AppImage, .deb, `latest-linux.yml` e `SHA256SUMS`, `LICENSE`, `NOTICE` e
  `THIRD_PARTY_LICENSES.txt` nos pacotes, e prove o auto-update a partir da versão anterior.
- Relatório em `docs/relatorio-acabamento.md`: evidências por item (1–9) com a saída antes/depois do cenário da skill,
  contagem de testes por suíte somando o total, registro do smoke local, os itens fora do corte registrados como
  backlog e a seção "Lacunas e pontas soltas" atualizada.
