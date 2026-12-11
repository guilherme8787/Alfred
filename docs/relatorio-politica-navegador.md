# Política de navegador — trabalho parcial

A política local preparada diferencia ações L0–L4, bloqueia web em privado/offline/Só local, exige domínios exatos autorizados e rejeita respostas DNS com qualquer endereço interno ou especial. O taint gate preparado exige aprovação para comandos após conteúdo web e bloqueia envio após leitura local; login, CAPTCHA e pagamento ficam para handoff humano. Upload só aceita arquivo regular dentro da raiz e sem segredo detectado, retornando bytes para staging privado.

Há também uma função de conexão que usa diretamente um dos IPs aprovados, sem nova consulta DNS, e verifica o endereço conectado; o teste simula rebinding. Essas verificações ainda não são uma proteção de rede completa e não estão ligadas a uma rota de navegação. O Chromium pode refazer DNS, seguir redirecionamentos e carregar sub-recursos; conferir o DNS antes de `Page.navigate` não garante que a conexão use o endereço validado. Falta impor a política na conexão real de todas as requisições e testar rebinding, redirecionamentos e desvios antes de expor navegação. A orientação da [OWASP sobre prevenção de SSRF](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html) também exige vincular a conexão ao endereço validado.

Na integração, o parâmetro `aprovado` deve ser derivado de uma aprovação explícita persistida pelo backend para a ação específica; argumentos do modelo e conteúdo da página nunca são autorização. Também faltam ciclo de vida e exclusão segura dos perfis associados, com encerramento do processo antes da remoção.

Como não há inspeção confiável de formatos binários nesta etapa, o upload preparado aceita apenas texto UTF-8 sem controles binários; arquivos binários são recusados. O redator detecta padrões conhecidos e não constitui garantia de reconhecer qualquer segredo arbitrário.

As marcas de taint preparadas vivem no objeto de política e ainda precisam ser persistidas e associadas ao escopo antes do uso real, para que reiniciar o processo não as apague. A aprovação e a verificação devem ser feitas novamente no backend no momento da ação.
