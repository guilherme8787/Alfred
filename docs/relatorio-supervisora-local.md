# Supervisora local — seleção e reservas

Em Só local ou modo privado, trabalhador e juiz usam modelos locais instalados. Por padrão o juiz usa outro modelo quando disponível; é possível selecioná-lo explicitamente. Se ambos forem iguais, inclusive nomes diferentes com o mesmo digest informado pelo Ollama, o registro marca autoavaliação e a conversa mostra o aviso. O perfil escolhido acrescenta a rubrica à avaliação estruturada, sem alterar os critérios do pedido.

Cada chamada local libera a reserva do harness no `finally` antes da chamada seguinte; a prova automatizada verifica as duas liberações. A liberação da reserva é lógica: o Ollama pode manter o modelo em cache e não há garantia de que a VRAM física tenha sido descarregada imediatamente. O Alfred não descarrega modelos que possam estar sendo usados por outros processos.
