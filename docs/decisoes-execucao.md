# Decisões de execução (Alfred definitivo)

Decisões menores tomadas durante a execução autônoma, pelo critério: segurança e privacidade →
preservar dados e compatibilidade → local antes de externo → consistência com o código existente.

| # | Bloco | Decisão | Motivo |
|---|---|---|---|
| 1 | B0 | Ajustes A1–A5 registrados na seção 0 do blueprint, que prevalece sobre o texto antigo | evitar reescrever o documento inteiro e manter o histórico da aprovação |
| 2 | B0 | Novos gaps numerados G25–G28; G16 removido (não há UI servida pelo alfred) | o critério de pronto pede G01–G28 |
| 3 | B4/B5 | Build com Node 22.20 do nvm já instalado; o Node 16 do sistema não é alterado | Vite e electron-builder atuais exigem Node ≥ 18 |
