# Revisão Codex (gpt-6-luna) — app Electron e distribuição (B6)

Revisão única, adversarial e estática, feita pelo Codex CLI 0.164.0 com o modelo `gpt-6-luna`,
em sandbox somente leitura, num clone isolado da branch `feat/b5-distribuicao` (commit `313a54b`),
sobre o diff do app Electron e das mudanças no `alfred.py` desde `ed1ad5f`.

Temas pedidos: token no renderer, IPC, CSP e conteúdo remoto, CSRF/DNS rebinding, segredos no
repositório público, bypass da política do sandbox, integridade do auto-update, backup/restauração.

## Achados e o que foi feito

| # | Severidade | Achado | Decisão | Onde |
|---|---|---|---|---|
| 1 | Médio | Corrida na porta efêmera: o app libera a porta reservada antes do sidecar abrir, e o health check autenticado poderia mandar o token a outro processo local que tomasse a porta | **Corrigido.** O processo principal só envia o token depois que o *próprio* processo filho anuncia no stderr que abriu `127.0.0.1:<porta>` (o alfred só escreve essa linha depois do `bind`); se o filho avisar que a porta está em uso, é encerrado e reiniciado com outra porta | `app/electron/sidecar.ts` (`anunciou`) |
| 2 | Médio | Feed de atualização aceitava HTTP via `ALFRED_APP_UPDATE_URL`; o manifesto não tem assinatura independente | **Corrigido em parte.** O feed alternativo só vale com `ALFRED_APP_TESTE=1` e exige HTTPS fora do loopback; em uso normal o feed é fixo: release do GitHub por HTTPS. **Recusado em parte (assinatura do manifesto):** o electron-updater no Linux não tem verificação de assinatura de editor; a confiança fica no TLS do GitHub + SHA-512 do pacote contra o `latest-linux.yml`. Assinar o manifesto exige infraestrutura de chave fora do escopo; fica como pendência registrada | `app/electron/main.ts` (`configurarAtualizacao`) |
| 3 | Baixo | Código malicioso no renderer poderia chamar `copiarToken` e pôr o token na área de transferência | **Corrigido.** Copiar o token agora exige confirmação em diálogo nativo do processo principal (o renderer não consegue responder por ele), e a área de transferência é limpa em 30 s | `app/electron/main.ts` (`app:token:copiar`) |

## Temas sem achado (segundo o revisor)

- IPC: remetente validado (janela, frame principal, origem `app://alfred`); allowlist por método, rota e nomes de parâmetro.
- CSP e conteúdo remoto: navegação externa, `window.open`, `webview` e permissões negados; DevTools desligado no pacote.
- CSRF/DNS rebinding: `Host`, `Origin` e `Content-Type` conferidos no sidecar; proxy só em loopback.
- Repositório público: nenhum banco, token, `.env` ou configuração local versionados; `.gitignore` cobre bancos, pacotes e builds.
- Sandbox: `manual` exige aprovação; `testes_verdes` só executa com testes verdes; rede desligada, sem privilégio e sem socket.
- Backup/restauração: nome restrito por regex, caminho conferido, cópia de segurança antes de trocar o banco.

## Verificação depois das correções

- T10 (smoke com fakes, 7 passos), T11 (AppImage e `.deb` extraídos, `PATH` sem Python) e o teste de
  auto-update (0.9.0 → 1.0.0; pacote adulterado recusado pelo SHA-512) rodaram de novo com o código corrigido.
- Suites Python sem mudança de comportamento (o `alfred.py` não mudou nesta etapa).
