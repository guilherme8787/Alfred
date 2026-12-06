# Alfred — ajustes 2.3.0 (classificador de recusa e modelo por provedor em tela)

Brief do operador, recebido em 2026-12-06 (resumo fiel; o texto integral está no histórico da conversa).

Execute até acabar, sem parar para decisões; decisões menores em `docs/decisoes-execucao.md`; merge no `main` ao
fechar cada item, push e CI verde (inclusive o job `pacote`); ao final, release v2.3.0 e relatório.

Contexto: a 2.2.0 está publicada e auditada (595 testes, Apache-2.0, lacuna 3 fechada com prova real, N1 e N3
fechadas, teto de smoke esgotado em 10/10). Esta rodada entrega só dois ajustes de tela.

## 1. Classificador de recusa definido em tela
- Em Opções, seletor com os modelos locais detectados (não-embedding), "automático" (o padrão atual) e desligar; a
  escolha persiste na configuração do app, vale na hora, sem reiniciar; estado visível.
- Quem definiu `refusal_detector` no `harness.json` continua com o que definiu; a tela mostra essa origem e só passa a
  mandar quando a pessoa escolher algo nela.
- Sem modelo local, o seletor explica o motivo e o comportamento atual continua.
- Teste: escolher um modelo em tela e provar (fake no CI) que a classificação usa esse modelo; "automático" e
  desligado também; `harness.json` não é sobrescrito ao abrir as Opções. Prova com modelo local real no smoke local.

## 2. Seleção de modelo por provedor, em tela
- Ao lado do seletor de destino, em Opções e no composer, um seletor de modelo do destino: Claude (modelos que o CLI
  aceita, "padrão do CLI" inicial), Codex (idem), Só local (modelos do Ollama, "automático" inicial).
- Lista do que o CLI/runtime oferece quando houver consulta; senão lista curada + campo livre validado na primeira
  chamada, com erro claro se o CLI recusar.
- Persiste por conversa e como padrão de conversas novas, vale no próximo turno, aparece no topo junto do destino e
  fica registrada no turno. Presets e roteamento respeitam o modelo quando o destino é fixo; no Automático vira
  preferência do roteador, sem afrouxar modo, orçamento ou restrições. Destinos de recusa e juiz da supervisora
  também respeitam o modelo do provedor.
- Teste: modelo do Claude e do Codex em tela saem na chamada (fakes); modelo local idem; modelo inválido no campo
  livre dá erro claro sem travar a conversa; a escolha sobrevive a fechar e reabrir o app.

## Regras
- Testes novos só funcionais; suíte existente (595) verde; nada de apagar testes de segurança, idempotência,
  orçamento ou sandbox.
- Teto de smoke esgotado: nenhuma chamada externa ou de CLI real; fakes no CI e runtimes locais, registrados;
  sondagens sem modelo (`--help`) permitidas e registradas.
- Renderer sem acesso direto ao backend; guardas internas não afrouxam; o app não instala nada; lacuna 6 aceita.

## Release e relatório
- Release v2.3.0 (AppImage, .deb, `latest-linux.yml`, `SHA256SUMS`, com `LICENSE`, `NOTICE` e
  `THIRD_PARTY_LICENSES.txt` nos pacotes), auto-update provado a partir da v2.2.0; notas da 2.2.0 apontam para a 2.3.0.
- Relatório em `docs/relatorio-ajustes-2.3.0.md`: evidências por item, contagem de testes por suíte, smoke local e
  "Lacunas e pontas soltas" (1–21, N1–N8, R1–R4 e novas).
