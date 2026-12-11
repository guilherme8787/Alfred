# Consulta investigativa — andamento

A implementação em desenvolvimento lê arquivos e trechos autorizados, registra evidências no snapshot reproduzível e limita o plano a quatro passos. Comandos de consulta explícitos são restritos a uma lista pequena e executados somente no sandbox sem rede, sobre cópias dos arquivos autorizados. Na ausência de evidência incluída no contexto, não chama o modelo nem inventa resposta. A interface mostra as fontes e avisa quando o sandbox está indisponível.

Validação local: `python3 -m unittest discover -s tests -p 'teste_investigacao.py'` — 4 testes aprovados. Em teste manual com a imagem de sandbox já existente e sem download, `cat` leu a cópia e a tentativa de criar arquivo em `/work` falhou por sistema de arquivos somente leitura.

Ainda pendente para fechar a TASK-10: ações L1 do navegador somente após aplicação efetiva das proteções da TASK-15; validação das citações geradas pelo modelo contra as evidências. Não considerar a tarefa concluída antes dessas etapas e da suíte integrada.
