# Consulta investigativa — andamento

A implementação em desenvolvimento lê arquivos e trechos autorizados, registra evidências no snapshot reproduzível e limita o plano a quatro passos. Comandos de consulta explícitos são restritos a uma lista pequena e executados somente no sandbox sem rede, sobre cópias dos arquivos autorizados. Na ausência de evidência incluída no contexto, não chama o modelo nem inventa resposta. A interface mostra as fontes e avisa quando o sandbox está indisponível.

Validação local: `python3 -m unittest discover -s tests -p 'teste_investigacao.py'` — 7 testes aprovados. Em teste manual com a imagem de sandbox já existente e sem download, `cat` leu a cópia e a tentativa de criar arquivo em `/work` falhou por sistema de arquivos somente leitura.

Ainda pendente para fechar a TASK-10: ações L1 do navegador somente após aplicação efetiva das proteções da TASK-15; validação integrada final após incorporar o navegador. Não considerar a tarefa concluída antes dessas etapas e da suíte integrada.

As citações de arquivo e linha são conferidas contra as linhas efetivamente incluídas no snapshot; a resposta não é exibida se houver referência reconhecida inválida ou não houver nenhuma referência verificável. Essa verificação não comprova que as afirmações do modelo sejam semanticamente sustentadas pela fonte.

A suíte integrada anterior identificou conflito com pedido misto de análise e implementação. A classificação foi corrigida para manter esse pedido no fluxo do agente; os cinco testes de recuperação passaram novamente. Uma suíte completa nova ainda é necessária.

Após a correção de precedência, a suíte completa da branch da consulta passou com 343 testes. Na árvore combinada com CDP, `npm run build` e `npm run smoke` passaram sem rede externa, com 17 passos no T10; a suíte completa integrada passou com 352 testes. A consulta continua parcial até contemplar navegação L1 segura.

Com o aviso de limites legados também integrado, a suíte completa passou com 354 testes. A verificação das citações reconhece formatos de arquivo e linha, mas não substitui revisão do conteúdo e não garante detectar todo formato inventado pelo modelo.
