# Transporte CDP local

A descoberta usa apenas navegadores já instalados. O perfil dedicado é privado, o processo recebe sinal quando o pai morre e não herda os segredos do ambiente. O transporte WebSocket aceita somente `127.0.0.1`, valida o handshake, limita tamanho e tempo, e implementa máscara, fragmentação e ping/pong. A árvore de acessibilidade é redigida e campos de senha são mascarados; se o tipo de um campo não puder ser verificado, seu valor também é mascarado.

Este transporte isolado ainda não autoriza navegação pelo agente. A matriz de segurança, as políticas de rede, os níveis de ação, o taint gate e o handoff pertencem às tarefas seguintes e são necessários antes de expor o navegador ao renderer ou ao modelo.

Validação adicional: com o Google Chrome já instalado, uma execução temporária sob `bwrap --unshare-net` criou o perfil em `/dev/shm`, conectou ao endpoint CDP loopback e obteve `Page.getNavigationHistory`; o processo foi encerrado e o perfil temporário removido. Nenhum endereço externo foi acessado e nenhuma instalação ocorreu.

No mesmo isolamento sem rede, uma página `data:` com campo de senha de teste foi lida pela árvore de acessibilidade real do Chrome: o valor apareceu como `[SENHA]` e o texto de teste não apareceu na saída.
