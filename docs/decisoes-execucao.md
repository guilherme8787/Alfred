# Decisões de execução (Alfred definitivo)

Decisões menores tomadas durante a execução autônoma, pelo critério: segurança e privacidade →
preservar dados e compatibilidade → local antes de externo → consistência com o código existente.

| # | Bloco | Decisão | Motivo |
|---|---|---|---|
| 1 | B0 | Ajustes A1–A5 registrados na seção 0 do blueprint, que prevalece sobre o texto antigo | evitar reescrever o documento inteiro e manter o histórico da aprovação |
| 2 | B0 | Novos gaps numerados G25–G28; G16 removido (não há UI servida pelo alfred) | o critério de pronto pede G01–G28 |
| 3 | B4/B5 | Build com Node 22.20 do nvm já instalado; o Node 16 do sistema não é alterado | Vite e electron-builder atuais exigem Node ≥ 18 |
| 4 | B1 | Não havia histórico SQLite em uso (`~/.local/share/alfred/alfred.db` ausente; nenhum `alfred.db` em ~/.local, ~/.config ou no repositório): nada a copiar. Backup/restauração entra no app (B4) | preservar dados quando existirem |
| 5 | B1 | Varredura do histórico inteiro do `main` (103 commits): só canários de teste e placeholders de documentação; nenhum arquivo sensível já versionado | repo público |
| 6 | B1 | Token obrigatório no processo: sem `ALFRED_TOKEN`, o `main()` gera e persiste em `~/.config/alfred/token` (0600). Testes que montam o `Handler` direto continuam sem token | "token obrigatório sempre" sem apagar testes |
| 7 | B1 | `Host` precisa ser localhost/127.0.0.1/::1 ou um host de `--addr`; pedido sem `Host` é recusado | DNS rebinding |
| 8 | B1 | Qualquer `Origin` é recusada, salvo `ALFRED_ORIGENS` (vazio por padrão); o Electron chama pelo processo principal, sem `Origin` | não há UI em navegador |
| 9 | B1 | POST sem `Content-Type: application/json` = 415 (inclusive rotas antigas) | CSRF por formulário |
| 10 | B1 | Bind fora do loopback exige `--permitir-rede`; o teste antigo de vários endereços passou a passar a flag | "bind loopback" preservando o uso em rede Docker de forma explícita |
| 11 | B1 | `log()` do alfred escreve com `os.write(2, …)`; CI da ponte roda `python -u` | CI abortava no encerramento (`_enter_buffered_busy`) com threads daemon escrevendo no stderr bufferizado |
| 12 | B1 | Timeout de socket no Ollama vira "a chamada passou de Ns" | corrida entre o timeout do socket e o vigia de prazo deixava o teste intermitente |
