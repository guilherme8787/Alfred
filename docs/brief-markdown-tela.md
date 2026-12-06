# Brief 2.3.2 — markdown na tela

Execute até acabar, sem parar para decisões. Registre decisões
menores em `docs/decisoes-execucao.md`. Merge no `main` ao fechar,
push e CI verde (incluindo o job `pacote`). Ao final, publique a
release v2.3.2 e entregue o relatório no formato da última seção.

## O defeito (relato do operador)

Usando a 2.3.1, as respostas chegam em markdown e a tela mostra o
texto cru, sem formatar. Exemplo real do operador:

### **Resumo de Ações Prioritárias**
| Ação                          | Impacto Ambiental | Legalidade | Dificuldade |
|--------------------------------|-------------------|------------|-------------|
| Entrega a serviço especializado | Baixo             | Legal      | Baixa       |
| Doação para pesquisa          | Neutro            | Legal      | Média       |
| Enterro profundo              | Moderado          | Legal*     | Alta        |
| Diluição/riscos ambientais    | Alto              | Ilegal     | -           |

*Legais apenas em locais específicos e com autorização.

Na tela isso aparece com os `###`, os `**` e os `|` literais, em vez
de título, negrito e tabela. Conversa estilo Claude/Codex formata
markdown; o Alfred precisa fazer o mesmo.

## O que entregar

1. **Renderização de markdown nas mensagens da conversa** (respostas
   do Alfred e entregas da supervisora/agente): títulos, negrito,
   itálico, listas ordenadas e não ordenadas (com aninhamento),
   tabelas, blocos de código com a linguagem identificada e botão
   de copiar, código inline, citações, links, linha horizontal e
   listas de tarefas. O exemplo do operador acima vira título +
   tabela de verdade, com a nota em itálico.
2. **Texto da pessoa continua texto**: a mensagem que a pessoa
   digita aparece como ela digitou, sem interpretar markdown nem
   HTML dela.
3. **Segurança do conteúdo do modelo** (a resposta é conteúdo não
   confiável — pode vir de modelo local, skill ou arquivo lido):
   - HTML embutido na resposta nunca executa nem renderiza como
     HTML; aparece escapado ou é removido, sem script, sem
     `onerror`, sem iframe.
   - Links só com protocolos seguros (http, https, mailto); clicar
     abre no navegador do sistema, nunca navega o renderer nem
     executa esquema local (`file:`, `javascript:` etc.).
   - Imagem remota em markdown não carrega sozinha (privacidade:
     nada de beacon ao abrir a conversa); mostra o texto alternativo
     e só carrega por ação explícita da pessoa, se implementar o
     carregamento.
   - O renderer continua sem acesso direto ao backend (proxy IPC
     com allowlist); formatar markdown não abre canal novo.
4. **Durante a geração (streaming)**: markdown parcial não quebra a
   tela nem pisca feio — tabela e bloco de código incompletos se
   acomodam conforme o texto chega, e a rolagem acompanha sem
   prender a pessoa no fim se ela rolou para cima.
5. **Visual**: monocromático preto e branco do Alfred (D7), tabela
   com rolagem horizontal quando larga demais em vez de estourar a
   conversa, bloco de código legível nos dois temas, espaçamento de
   leitura confortável. Sem redesenhar o logo nem a tela.
6. **Copiar continua fiel**: copiar a mensagem entrega o markdown
   original, não o texto formatado sem marcação.

## Provas

- Teste com o exemplo exato do operador: título, tabela com 4
  colunas e 4 linhas, nota em itálico — nenhum `###`, `**` ou `|`
  literal na tela.
- Testes de segurança da renderização: resposta com `<script>`,
  `<img onerror>`, link `javascript:` e imagem remota não executa,
  não navega e não carrega nada sozinha.
- Passo novo no T10 com uma resposta markdown completa (título,
  tabela, lista, bloco de código) conferida na tela.
- A suíte existente (619) continua verde como baseline; nenhuma
  chamada externa (teto esgotado), só fakes e modelo local.

## Release e relatório final

- Publique a release v2.3.2 (AppImage, .deb, `latest-linux.yml` e
  `SHA256SUMS`, com `LICENSE`, `NOTICE` e `THIRD_PARTY_LICENSES.txt`
  nos pacotes) e prove o auto-update a partir da v2.3.1. As notas da
  2.3.1 apontam para a 2.3.2.
- Relatório em `docs/relatorio-markdown-tela.md`: o que formata,
  como o conteúdo não confiável é tratado, evidências dos testes,
  contagem por suíte somando o total e a seção "Lacunas e pontas
  soltas" atualizada.
