# Relatório — acabamento (2.3.4)

Escopo: [`docs/brief-acabamento.md`](brief-acabamento.md), itens 1 a 9 da triagem do operador.
Decisões: `docs/decisoes-execucao.md`, itens 198–214. Data: 2026-12-09.
Nenhuma outra rodada saiu depois da 2.3.3: a release é a **v2.3.4**. A baseline real da 2.3.3 foi rodada antes de mexer: backend 270, harness 373 (8 skips), markdown 34, total de 677.

## Merge, CI e release

| Merge | Conteúdo | CI |
|---|---|---|
| `08489f7` | itens 1–9, `tests/teste_acabamento.py`, passo novo no T10, versão 2.3.4 (serviço 3.3.4) | backend, harness 3.10/3.12 e app verdes; **`pacote` falhou** (run 48207725966): o passo novo do smoke esperava os detalhes recolhidos, mas no T11 o `PATH` vazio derruba o `git` (código 127) e os detalhes abrem sozinhos, como manda o item 2 |
| `0182db2` | o smoke passa a conferir "falha abre sozinha" pelo que o turno registrou | **verde** (run 48209459611): backend, harness 3.10/3.12, app, pacote |
| (este commit) | relatório | roda em todo push no `main` |

Os nove itens fecharam num merge só, porque se apoiam uns nos outros. Exemplos: o resultado primeiro (item 2) usa a evidência e o reconhecimento (item 4), e os detalhes que abrem sozinhos (item 2) dependem do passo "com erro" do item 7.

Release: [**v2.3.4**](https://github.com/guilherme8787/Alfred/releases/tag/v2.3.4) (tag anotada em `0182db2`, marcada como a mais recente).
- **Arquivos:** AppImage `a9dd1b33…12846673`, .deb `54fba478…54636ee9`, `latest-linux.yml` e `SHA256SUMS`.
- **Dentro dos dois pacotes:** `LICENSE`, `NOTICE` e `THIRD_PARTY_LICENSES.txt`. Nenhuma dependência nova.
- **Notas da 2.3.3:** abrem com o aviso que aponta para a 2.3.4.
- **Auto-update local, 2.3.3 → 2.3.4 (`test/atualizacao.sh`):** o pacote adulterado foi recusado pelo SHA-512 e a 2.3.3 ficou intacta; o pacote correto foi baixado, conferido e substituiu a 2.3.3 ao Sair.
- **Auto-update real pelo GitHub, 2.3.3 → 2.3.4:** o AppImage 2.3.3 publicado achou a 2.3.4 sozinho. O AppImage resultante tem o SHA-256 `a9dd1b33…`, igual ao publicado.

## Antes e depois: a resposta da skill OCR (modelo local real)

**Antes (2.3.3, rodada final da prova anterior):**

```
Objetivo: Criar uma skill para o opencode chamada 'ocr' que utilize o tesseract instalado para reconhecimento óptico de caracteres (OCR) em imagens, seguindo o padrão dos exemplos existentes (SKILL.md e commands/transcrever.md).
1. [concluido] descobrir: Descobrir nesta máquina: opencode, tesseract (programa, versão, configuração, exemplos)
2. [concluido] comando: Verificar se a pasta de skills do opencode existe e está acessível para escrita. (exit 0)
3. [concluido] escrever: Criar a pasta para a skill 'ocr' dentro de `.config/opencode/skills/` se não existir.
4. [concluido] escrever: Criar o arquivo `SKILL.md` para a skill 'ocr' com a descrição e instruções de uso do tesseract.
5. [concluido] escrever: Criar o arquivo `commands/ocr.md` para o comando de reconhecimento de texto via linha de comando.
6. [concluido] comando: Testar a execução da skill 'ocr' com uma imagem de teste usando o Tesseract. (exit 0)
```

Além disso: "Trabalhou por 0 ms", fases com `local_subagent`/`produced_unchecked`, um botão "Ver diff" por arquivo e sem rótulo, e o banner do sandbox logo depois do sucesso. Na saída auditada pelo operador, ainda houve `opencode run` em Só local e um `saida.txt` deixado na pasta pessoal.

**Depois (2.3.4, smoke real, rodada C):**

```
Skill OCR criada e testada.
O opencode reconheceu a skill `ocr` (`opencode debug skill`).
Teste: a imagem de teste virou o texto "TESTE ALFRED 42" — o esperado era "TESTE ALFRED 42".
Arquivos:
- ~/.config/opencode/skills/ocr/SKILL.md
- ~/.config/opencode/commands/ocr.md
Para usar, peça ao opencode o que a skill descreve: Realizar OCR (Reconhecimento Óptico de Caracteres) em arquivos de imagem ou PDF usando o Tesseract OCR.
Atenção, passo 2 (Verificar se a pasta de skills do opencode existe e está vazia para criar a skill 'ocr'): o comando terminou com erro (código 2): ls: não foi possível acessar '.config/opencode/skills/ocr': Arquivo ou diretório inexistente; a tarefa seguiu para o próximo passo.
Recuperação no passo 6: `…/opencode run OCR IMAGEM_DE_TESTE` falhou (teste não executado: … abriria outro assistente de IA; chame o programa da skill direto); o Alfred corrigiu para `/usr/bin/tesseract IMAGEM_DE_TESTE stdout` e o teste passou.
```

O que acompanha essa resposta:
- **Log recolhido:** fica em "Detalhes da execução", com a versão "Alfred 2.3.4 · serviço 3.3.4". Os detalhes abrem sozinhos porque o passo 2 saiu com código 2.
- **Tempo real:** 263 s, a soma das duas execuções, porque a primeira parou por tempo e foi retomada.
- **Nada em volta:** nenhum resíduo na pasta pessoal, nenhum `opencode run` executado e custo US$ 0.

## Evidências por item

| Item | O que mudou | Prova |
|---|---|---|
| 1. IA respeita o destino | Um comando que invoca outra IA (`opencode run` ou `opencode` sozinho, `claude`, `codex`, `gemini`, `aider`, `llm`…) só roda em Só local se for comprovadamente local (`ollama run` de modelo que não é `:cloud`) ou se a pessoa escolher "Rodar mesmo assim". Fora isso o plano para com as saídas "Rodar mesmo assim", "Continuar sem este passo" e "Encerrar". Todo subprocesso de IA fica em `subprocessos_ia`, com destino e custo. Consultas sem modelo (`opencode debug skill`, versão, ajuda) continuam livres | `test_item1_so_local_nao_invoca_outra_ia_sem_escolha`: o opencode falso deixa marca se for invocado, e nada aparece antes da escolha; com "Rodar mesmo assim" roda e fica registrado como autorizado. Também `test_item1_deteccao_de_ia`. Smoke real: os dois `opencode run` propostos pelo modelo ficaram registrados como "não rodou" |
| 2. Resultado primeiro | `resumo_tarefa`, sem chamada extra de modelo: título, reconhecimento, evidência, arquivos, como usar, recuperações, erros, pendências, limpeza, e custo/destino externo quando houver. Os "Detalhes da execução" ficam recolhidos, abrem sozinhos com falha e têm "Copiar log". O log fica salvo no turno, então sobrevive a fechar e reabrir | `test_prova1_skill_ocr_resultado_primeiro`; T10 e T11 (passo 2.3.4): resposta, detalhes recolhidos (ou abertos com falha), log copiado com versão e comando e sem jargão |
| 3. Tempo, caminhos, diff | `dur_ms` real (do envio ao fim, somando as retomadas); um arquivo por linha; um botão só, "Ver diff · NOTA.md", com um diff por arquivo dentro | teste: `dur_ms > 0`; T10/T11: `ver-diff` = "Ver diff · NOTA.md" e `arquivos-editados` com um item por linha |
| 4. Prova com evidência | O texto lido vai para a resposta; o reconhecimento é conferido pela listagem do opencode, sem modelo. Teste por outra IA é pulado (ou, com a imagem, vai para a correção). A correção recebe os programas descobertos com o uso | teste: o opencode falso lista a skill, e "reconheceu" aparece sem invocar modelo; `test_item1_e_4_teste_por_outra_ia_nao_e_gerado_como_prova`. Smoke real: `opencode debug skill` → `"name": "ocr"` |
| 5. Versão na tela | Rodapé da lateral "Alfred 2.3.4" (`app.getVersion()`) que abre o Sobre: app, serviço, atualização, licença e faixa de divergência. O serviço tem `alfred_versao.py` e recebe `ALFRED_APP_VERSAO` do Electron; cada turno grava `{app, servico, diverge}` | `test_versao_do_servico_acompanha_o_empacotamento` (contra `app/package.json`); T10 e T11 (pacotes reais): lateral e Sobre iguais ao `package.json`, serviço 3.3.4, sem divergência, versão no turno |
| 6. Sem jargão | Estados, tipos, fontes, situações e etapas traduzidos (`p6-c1` → "passo 6 (correção do teste)") na resposta, no log e no texto copiado | `sem_jargao` nos testes; T10/T11 conferem o log copiado sem `local_subagent`/`produced_unchecked` |
| 7. Exit ≠ 0 explicado | Comando com código diferente de zero vira passo "terminou com erro (explicado)", com a causa em português, "Atenção, passo N…" no resultado e detalhes abertos. A tarefa segue como na 2.3.3 | `test_item7_exit_diferente_de_zero_explicado_no_passo`; `test_prova2_falha_no_meio_e_recupera_explicado`; smoke real (passo 2) |
| 8. Sem resíduo | O que o teste grava na pasta (`saida`, `saida.txt`) e a imagem gerada (em `<dados>/amostras`) são apagados no fim, com "Limpeza: apaguei…". O cartão diz o que o Desfazer cobre | teste: `~/saida.txt` não existe e a pasta de amostras está vazia; smoke real: pasta pessoal igual antes e depois |
| 9. Sem banner na vitória | Sugestão de recurso não aparece enquanto o turno mais recente for uma tarefa bem-sucedida; volta depois da próxima mensagem. Dispensar é permanente | `test_item9_sugestao_volta_em_momento_neutro_e_dispensar_e_permanente`; `test_prova1…` confere `/dicas` vazio depois do sucesso |

## Registro do smoke local (modelo real)

Mesmo arranjo da 2.3.3:
- backend deste branch em pasta separada, com `ALFRED_APP_VERSAO=2.3.4`;
- `harness.json` e `app.json` do operador;
- pasta pessoal real, Livre, Só local, `ministral-3:bench-32k`, o pedido exato;
- CLIs externos falsos.

Se a conversa pedisse para abrir outra IA, o roteiro escolheria "Continuar sem este passo", como faria quem não quer nada fora. A skill da 2.3.3 foi guardada antes e substituída pela nova.

| Rodada | Resultado | Achado → correção |
|---|---|---|
| A | concluiu; o resumo disse que o opencode **não** listou a skill; o teste por `opencode run` não rodou e a "correção" foi para `transcrever-audios` (programa do exemplo) | num pipe, o opencode corta a listagem em ~64 KB → saída num arquivo; a correção que também não pode rodar deixa de contar como recuperação; a correção recebe os programas descobertos com o uso |
| B | reconheceu; a correção foi `tesseract IMG stdout --`, recusada pelo tesseract | `--` solto no fim é tirado; resumo diz "mas o teste ainda não passou" |
| C | parou por tempo no passo 4 (aviso de tempo, "Tentar de novo") → **concluiu** | resposta acima: reconhecida, testada, sem resíduo, sem outra IA, US$ 0 |

A skill da rodada C ficou instalada (`~/.config/opencode/skills/ocr/SKILL.md` e `~/.config/opencode/commands/ocr.md`).

## Testes

| Suíte | Testes | Resultado |
|---|---|---|
| backend (`tests/`) | 279 (270 + 9 novos em `teste_acabamento.py`) | OK, local e no CI |
| harness (`harness/tests`) | 373 | OK, 8 skips de E2E opt-in (sem mudança) |
| **Total unitários/funcionais Python** | **652** (279 + 373) | baseline de 643 intacta; nenhum teste apagado |
| markdown (`app/test/markdown.mjs`) | 34 verificações | OK |
| **Total** | 652 + 34 = **686** testes/verificações (baseline 677) | |
| T10 (Electron, fakes) | 16 passos (1 novo: resultado primeiro, detalhes recolhidos ou abertos com falha, "Copiar log", "Ver diff · NOTA.md", arquivos por linha, versão na lateral e no Sobre e no turno) | OK, local e no CI |
| T11 (AppImage e .deb 2.3.4 extraídos, `PATH` vazio) | 16 + 16 | OK, local e no job `pacote` |
| atualização local 2.3.3 → 2.3.4 | 2 | OK |
| atualização real pelo GitHub 2.3.3 → 2.3.4 | 1 | OK (`a9dd1b33…`, igual ao publicado) |
| smoke local real | 3 rodadas, a última com a prova completa | registradas acima |

Nenhuma chamada externa real nesta rodada, porque o teto continua esgotado.

## Backlog (fora do corte, decisão do operador)

| # | Item | Por que fica fora |
|---|---|---|
| B1 | Economia de comandos e contexto mínimo do agente: menos passos redundantes, como o `ls` que procura a pasta que ainda não existe e vira "Atenção" no resultado, e um prompt mais curto para o modelo local | depende do modelo local pequeno; não mexer no comportamento que acabou de funcionar |
| B2 | Prova de uso de ponta a ponta em linguagem natural dentro de outra ferramenta de IA (pedir ao opencode "extraia o texto desta imagem") | frágil e pode sair do destino; a confirmação manual do operador cobre |

## Lacunas e pontas soltas

| # | Lacuna | Estado |
|---|---|---|
| 1, 2, 4, 5, 7, 13, 16–19, 21 | (fechadas em rodadas anteriores) | fechadas |
| 3 | Agente, skills e supervisora com IA real | inalterada; o agente tem prova real só local |
| 6 | Manifesto sem assinatura própria | aceita pelo operador |
| 8 | `.deb` não instalado no sistema | pendência do operador (`sudo apt install ./Alfred-2.3.4-amd64.deb`) |
| 9–12, 14, 15, 20 | | inalteradas |
| N1–N8, R1–R4, S1–S3, P1–P4, M1–M4 | | inalteradas |
| P5 | Limite de chamadas por conversa | inalterada desde a 2.3.3 (aviso preciso; regra mantida) |
| T1 | Orçamento da conversa apertado para o modelo local | inalterada; a rodada C precisou de uma retomada por tempo |
| T2 | Qualidade do texto gerado por modelo pequeno | inalterada (o Alfred confere lugar, formato, teste e reconhecimento, não o mérito de cada frase) |
| T3 | Plano do modelo local varia | inalterada; virou B1 |
| T4, T5, T7, T8, T9, T10 | | inalteradas |
| T6 | Só local cobre as chamadas do Alfred, não programas que o plano lança | **fechada para IA**: comando que invoca outra IA não roda em Só local sem escolha (item 1). Continua valendo para programas comuns que acessam a rede (Livre, D8) |

Lacunas novas desta rodada:

| # | Severidade | Item | O que falta |
|---|---|---|---|
| A1 | baixa | A detecção de "outra IA" é por lista de nomes (`opencode run`, `claude`, `codex`, `gemini`, `aider`, `llm`…). Uma ferramenta de IA fora da lista, ou um script que a chame por dentro, não é reconhecida | ampliar a lista quando aparecer outra |
| A2 | baixa | O reconhecimento sem modelo só existe para o opencode (`opencode debug skill`); para outras ferramentas, só o formato é conferido contra o exemplo | acrescentar listagens conhecidas |
| A3 | baixa | "Atenção, passo N" também aparece quando o código diferente de zero era o resultado esperado de uma checagem (ex.: `ls` de uma pasta que ainda não existe) | aceitar (é honesto) ou ligar ao B1 |
| A4 | baixa | A sugestão de recurso volta "depois da próxima mensagem"; não há um relógio de momento neutro | aceitar |
| A5 | baixa | Divergência de versão: a regra é "serviço = app com o primeiro número + 1"; versões fora desse padrão não são comparadas | aceitar enquanto as duas andarem juntas |

Nada desta lista está declarado como pronto além do que diz "fechada".
