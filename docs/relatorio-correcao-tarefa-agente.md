# Relatório — correção da tarefa do agente (2.3.3)

Escopo: [`docs/brief-correcao-tarefa-agente.md`](brief-correcao-tarefa-agente.md), a partir do relato do operador (pedido da skill OCR para o opencode, que falhou nos dois destinos).
Decisões: `docs/decisoes-execucao.md`, itens 172–197. Data: 2026-12-08.
Não havia rodada de segurança publicada: a release é a **v2.3.3**, e a baseline é a da 2.3.2 (653), rodada de novo antes de qualquer mudança (decisão 172).

## Merge, CI e release

| Merge | Conteúdo | CI |
|---|---|---|
| `7236e2f` | itens 1, 2 e 3, os testes da prova, o passo novo do T10 e a versão 2.3.3 (serviço 3.3.3) | **verde** (run 48115811184): backend, harness 3.10/3.12, app, pacote |
| (este commit) | relatório | roda em todo push no `main` |

Os três itens fecharam juntos, num merge só: as provas de um item dependem dos outros. Por exemplo, a prova real do item 1 só passa com a descoberta do item 3, e a retomada do item 1 é a mesma que explica a permissão no item 2.

Release: [**v2.3.3**](https://github.com/guilherme8787/Alfred/releases/tag/v2.3.3) (tag anotada em `7236e2f`, marcada como a mais recente).
- **Arquivos:** AppImage `8c527a47…cf9dc8360`, .deb `85879ce4…6cf9dcea6`, `latest-linux.yml` e `SHA256SUMS`.
- **Dentro dos dois pacotes:** `LICENSE`, `NOTICE` e `THIRD_PARTY_LICENSES.txt`. Nenhuma dependência nova: o código novo é só biblioteca padrão.
- **Notas da 2.3.2:** abrem com o aviso que aponta para a 2.3.3.
- **Auto-update local, 2.3.2 → 2.3.3 (`test/atualizacao.sh`):** o pacote adulterado foi recusado pelo SHA-512 e a 2.3.2 ficou intacta; o pacote correto foi baixado, conferido e substituiu a 2.3.2 ao Sair.
- **Auto-update real pelo GitHub, 2.3.2 → 2.3.3:** o AppImage 2.3.2 publicado, rodando numa pasta temporária com dados próprios, achou a 2.3.3 sozinho e a baixou. O AppImage resultante tem o SHA-256 `8c527a47…`, igual ao publicado.

## Causa raiz, camada por camada

Os dois turnos do relato estão no banco do operador (conversa `82739efab37b4747`, pasta `/home/guilherme`, modo Livre). Li uma cópia do banco, sem alterar nada.

### 1. JSON do executor (tentativa 1, local)

- **Protocolo:** o passo "escrever" exigia que o modelo devolvesse `{"arquivos": [{caminho, conteudo}]}` como JSON válido. A leitura tentava só `json.loads` no texto inteiro ou entre a primeira `{` e a última `}`.
- **Primeira resposta inválida derrubava tudo:** o plano inteiro ia para `falhou`, sem nova tentativa, e os passos seguintes ficavam `pendente` para sempre.
- **No relato:** o passo 3 do `ministral-3:bench-32k` era só `mkdir -p …` com `arquivos: []`. Não havia arquivo nenhum para devolver, e a resposta veio em prosa.
- **Achado extra, nas rodadas reais:** com o preset `json-estrito`, a validação do harness tentava de novo por conta própria e devolvia só a última saída. Com isso perdia a resposta que dava para reparar (decisão 177).

### 2. PermissionError (tentativa 2, Automático)

O passo 1 do plano do frontier era `tesseract --version`. Antes de qualquer comando, o modo Livre faz um ponto de retorno (N1). A pasta da conversa é a pessoal, que não é repositório git, então o ponto é uma cópia de arquivos. A cópia tentou começar pela pasta pessoal inteira (mais de 2 milhões de arquivos) e caiu no primeiro arquivo sem permissão de leitura: `~/auditoria_disco_20261025_083123.txt`, de root, modo 600. O `PermissionError` cru subiu até o executor de turnos e virou "falha interna: PermissionError". O plano e o passo 1 ficaram `executando`, órfãos. Era defeito do Alfred, corrigido na causa (decisões 173 e 174).

### 3. Plano sem verificação

- **Passo 1 ("analisar: verificar se o Tesseract está instalado"):** chamou o modelo, que respondeu como verificar sem verificar nada, e o passo foi marcado `concluido`.
- **Passo 2 ("ler: listar `/home/guilherme/opencode`"):** o caminho absoluto virou `home/guilherme/opencode`, foi recusado, nada foi lido, e mesmo assim o passo ficou `concluido`.
- **Planejamento às cegas:** o planejador nunca viu a máquina. A pasta `~/opencode` não existe. As skills do opencode desta máquina ficam em `~/.config/opencode/skills/<nome>/SKILL.md`, com frontmatter `name`/`description`, e já havia um exemplo (`transcrever-audios`).
- **Teste suposto:** o plano supôs `ocr_skill.py` e uma imagem `~/Imagens/teste.png`.

## O que mudou, por item

### Item 1: escrita robusta, troca de destino e retomada

- **Extração tolerante e determinística** (`backend/alfred_tarefa.py`, `extrair_arquivos`). Cada forma abaixo saiu de uma resposta real ou de um teste:
  - cerca de código e texto em volta;
  - vírgula sobrando, quebra de linha crua e escape inválido (`\$ARGUMENTS`);
  - aspas simples, JSON cortado fora de string e chaves em inglês;
  - recorte por estrutura quando aspas ou cercas internas quebram o JSON;
  - blocos markdown por arquivo;
  - bloco de código ou arquivo cru, para o único alvo do passo.
- **Nunca grava pela metade:** corte dentro do conteúdo não é aproveitado.
- **Até 3 chamadas por passo**, com o problema e o começo da resposta como feedback. A resposta recusada vira artefato `resposta_recusada` do turno.
- **Sem chamada quando não precisa:** passo só de pasta, conteúdo já dado no plano e marcador de imagem dentro de arquivo são resolvidos sem modelo (decisão 192).
- **Passo falho não abandona o plano:** o plano fica `interrompido`, com `retomada` no turno.
- **Rota de retomada:** `POST /v1/conversas/<id>/planos/<pl>/retomar` é idempotente por `command_id` e está na allowlist do IPC. Ela:
  - continua do passo falho;
  - aceita outro destino só para esse passo;
  - pula o passo;
  - ou encerra a tarefa (o que faltava vira `cancelado`).
- **Botões na conversa:**
  - "Tentar de novo (do passo N)";
  - "Fazer este passo com Automático (envia para fora; …)", com o custo médio real ou "o custo só aparece depois da chamada";
  - "Fazer este passo com Só local (US$ 0…)";
  - "Encerrar a tarefa".
- **"Só local" continua teto central:** a troca só acontece pela escolha explícita da pessoa, vale só durante o passo e volta sozinha (decisão 180).

### Item 2: permissão explicada e destinos conferidos

- **Ponto de retorno corrigido na causa:**
  - comando só de consulta não faz cópia (inclui `--version`, `--help` e `--list-langs`);
  - arquivo ilegível fica fora, com registro (`sem_permissao`);
  - pasta com mais de 20 mil arquivos não é copiada, e o desfazer diz isso.
- **Permissão explicada:** `explicar_permissao` dá caminho, operação, dono e modo, mais o comando exato. É `chmod u+…` para o dono; `sudo chown` só dentro da pasta pessoal, nunca em pasta do sistema.
- **Saídas na conversa:** "Escolher outra pasta" (troca e continua), "Tentar de novo", "Continuar sem este passo" (quando o passo não é de escrita) e "Encerrar". O comando aparece com botão de copiar, e o detalhe técnico fica recolhido em "Detalhes técnicos".
- **Exceções do sistema operacional:** em qualquer passo viram explicação, nunca "falha interna". Se a exceção escapa do turno do agente, o plano fica retomável. Na subida, planos órfãos de versões anteriores viram `interrompido` (decisão 178). O plano preso da tentativa 2 do operador é reconciliado na primeira subida da 2.3.3.
- **Destinos conferidos depois do plano e antes de gerar qualquer arquivo:** cada destino de escrita precisa estar dentro da pasta da conversa e ser gravável ou criável. Destino fora da pasta oferece "Usar <pasta> como pasta e continuar". Nenhuma permissão foi ampliada.
- **Comando sem bit de execução:** vira exit 126 com o comando de ajuste. Script com `#!` criado pelo agente sai executável.

### Item 3: o plano nasce da máquina

- **Descoberta antes do plano:** programas citados no pedido, com caminho, `--version`, o uso pelo `--help` (documentação local) e consultas conhecidas (`tesseract --list-langs`). Também pastas de configuração, pastas de extensão e um exemplo existente. Tudo entra no prompt como "fatos verificados" e no plano como passo `descobrir` já concluído, com a evidência. No Equilibrado, a descoberta só olha o sistema de arquivos; no Protegido, não roda.
- **Verificação exige evidência:** "analisar" que é verificação só chama o modelo se um passo anterior deste turno tem evidência; senão vira `nao_verificado`, sem chamada.
- **Leitura que verifica de verdade:** "ler" aceita caminho absoluto dentro da pasta, lista pastas e registra inexistência como fato verificado.
- **Âncora de caminho:** `skills/ocr/SKILL.md` vira `.config/opencode/skills/ocr/SKILL.md` quando só uma pasta descoberta explica o caminho, com registro em `args._ancorados`.
- **Formato conferido contra o exemplo existente:** frontmatter, `name` em minúsculas com hífen e `name` igual à pasta, como no exemplo.
- **Imagem de teste gerada pelo Alfred:** PNG sem dependências com "TESTE ALFRED 42", colocado no lugar do marcador ou de imagem suposta que não existe. A conferência lê o stdout ou o arquivo que o comando gravou.
- **Teste corrigido uma vez:** um teste que falha ou não traz o texto ganha uma correção pelo modelo, com o uso documentado como base. Se a correção tira uma opção inexistente, os arquivos do plano que a mostram são ajustados. Um teste que abriria outro assistente de IA não roda.

## Prova de aceitação

| # | Cenário | Prova |
|---|---|---|
| 1 | Pedido exato, local real | **Smoke local real, rodada 14** (abaixo), mais os testes com fakes `test_cenario1_destino_local_cria_skill_no_lugar_do_opencode`, `test_cenario1b_plano_real_do_modelo_local_ancora_cria_pasta_e_confere`, `test_cenario1c_teste_com_opcao_errada_e_corrigido_uma_vez`, `test_cenario1d_script_criado_executavel_e_testado`, `test_cenario1e_pasta_grande_sem_copia_e_desfazer_explica` e `test_cenario1f_teste_que_abre_outro_assistente_nao_roda_e_e_corrigido` |
| 2 | Automático (fakes) | `test_cenario2_automatico_sem_permission_error`: o plano do operador, com um arquivo ilegível na pasta pessoal falsa, conclui. `--version` não faz ponto, o arquivo ilegível fica registrado em `sem_permissao`, e a análise usa a evidência dos passos 1 a 4 |
| 3 | JSON quebrado | `test_cenario3a_json_reparavel_conclui_sem_nova_chamada`, `test_cenario3b_json_irreparavel_tenta_de_novo_com_feedback`, `test_cenario3c_esgotado_oferece_troca_e_retoma_do_passo_falho` (o Só local não chama nada externo antes da escolha; depois só o passo escolhido sai, o comando feito não roda de novo, o teto volta, ajustes registrados, `command_id` idempotente), `test_cenario3d_tentar_de_novo_mesmo_destino_e_encerrar`, `test_cenario3e_limite_de_chamadas_explica_e_oferece_opcoes`, `test_cenario3f_skill_sem_frontmatter_tenta_de_novo_com_o_formato_do_exemplo` e `test_cenario3g_conteudo_dado_no_plano_grava_sem_chamar_o_modelo` |
| 4 | Somente leitura | `test_cenario4_destino_somente_leitura_explica_antes_de_gerar` (só a chamada do plano; o aviso traz o caminho e `chmod u+rwx …`; depois de ajustar, "Tentar de novo" conclui) e `test_cenario4b_escrita_fora_da_pasta_avisa_antes`. **T10**, passo novo: o mesmo pela tela e pelo IPC |
| 5 | Sem órfãos e sem verificação falsa | Todos os testes acima conferem `sem_orfaos`, mais `test_cenario5_verificacao_sem_evidencia_nao_conclui` (nenhuma chamada para supor; leitura de pasta inexistente registrada) e `test_cenario5b_plano_orfao_de_versao_anterior_fica_retomavel` |

## Registro do smoke local (modelo real)

**Como rodou:**
- backend deste branch numa pasta de dados separada, sem tocar o banco do app instalado;
- `harness.json` e `app.json` do operador;
- conversa nova na pasta pessoal real, modo Livre, destino Só local, modelo `ministral-3:bench-32k`, o pedido exato;
- Claude e Codex apontando para um CLI falso que só registra chamadas.

Quando a tarefa parava, o roteiro seguia a saída que a conversa oferecia, como a pessoa faria. Cada rodada que falhou mostrou um defeito, que foi corrigido antes da seguinte:

| Rodada | Resultado | Achado → correção |
|---|---|---|
| 1 | parou no passo "criar a pasta" | passo só de pasta com `skills/ocr/` → o Alfred cria a pasta, sem modelo |
| 2 | criou `SKILL.md` com `IMAGEM_DE_TESTE` no texto e `-l por` | marcador vazado e idioma suposto → marcador trocado em arquivo; `--list-langs` entra na descoberta |
| 3 | skill criada, teste **conferiu**, parou no limite de tempo | `SKILL.md` sem frontmatter → conferência contra o exemplo |
| 4 | 3 tentativas recusadas | aspas e cercas internas sem escape → recorte por estrutura |
| 5 | parou por timeout com aviso "precisava de modelo externo" | nota do Só local confundia o aviso → nota removida antes de classificar |
| 6 | concluiu; teste `tesseract IMG -l eng saida` não conferiu | sintaxe errada → uso do `--help` nos fatos |
| 7 | concluiu; o teste abriu `opencode run` por 256 s | regra (5) do planejador |
| 8 | concluiu; nome `ocr-com-tesseract`, `--lang` | nome na forma do exemplo; conteúdo do plano gravado sem chamada |
| 9 | 3 tentativas recusadas, inclusive depois de aumentar o limite | `\$ARGUMENTS` → reparo de escape inválido |
| 10 | "nenhum runtime/modelo local" | era o tempo da conversa no fim → classificado como limite |
| 11 | "sem permissão de leitura" em `.local/bin/ocr` | script sem bit de execução → `#!` sai executável; exit 126 explicado; pasta enorme sem cópia (78 s → 0) |
| 12 | limite: "chamadas desta conversa acabou (5 de 5)" → aumentou → "Tentar de novo" do passo 9 → **concluiu** | teste por `opencode run` ainda → não executado, vai para a correção |
| 13 | **concluiu em 94 s**, teste corrigido (`--lang` → `tesseract IMG saida`) e **conferiu** | os arquivos ainda documentavam `--lang` → ajuste dos arquivos do plano |
| 14 | **concluiu em 176 s**, dentro do limite do operador | — |

**Rodada 14, a prova do cenário 1:**
- **Passos:** `descobrir`, `ls` da pasta de skills, pasta criada sem modelo, `SKILL.md` e `commands/ocr.md` gravados a partir do conteúdo do plano (âncora `skills/…` → `.config/opencode/skills/…`), e o teste `/usr/bin/tesseract IMAGEM_DE_TESTE saida --lang eng`.
- **Teste:** falhou com "unknown command line argument '--lang'", foi corrigido para `tesseract <imagem gerada> saida`, e o `saida.txt` trouxe "TESTE ALFRED 42" (`confere: true`).
- **Ajuste:** os dois arquivos foram ajustados para não mostrar mais `--lang`.
- **Chamadas de modelo:** 4 (plano, correção, dois ajustes), todas locais.
- **Chamadas externas:** nenhuma; só os 4 `--version` de diagnóstico. Custo US$ 0.
- **Reconhecimento:** o próprio opencode lista a skill (`opencode debug skill` → `"name": "ocr"`, `location: ~/.config/opencode/skills/ocr/SKILL.md`).

A skill final ficou instalada em `~/.config/opencode/skills/ocr/SKILL.md`, com o comando `~/.config/opencode/commands/ocr.md`, porque era o pedido do operador. Os artefatos das rodadas intermediárias foram apagados.

## Testes

| Suíte | Testes | Resultado |
|---|---|---|
| backend (`tests/`) | 270 (246 + 24 novos em `teste_tarefa_agente.py`) | OK, local e no CI. O teste com o tesseract real é pulado onde o tesseract não está instalado |
| harness (`harness/tests`) | 373 | OK, 8 skips de E2E opt-in (sem mudança) |
| **Total unitários/funcionais Python** | **643** (270 + 373) | baseline de 619 intacta; nenhum teste apagado |
| markdown (`app/test/markdown.mjs`) | 34 verificações | OK |
| **Total** | 643 + 34 = **677** testes/verificações (baseline 653) | |
| T10 (Electron, fakes) | 15 passos (1 novo: escrita sem permissão explicada; "Tentar de novo" pelo IPC continua do passo falho) | OK, local e no CI |
| T11 (AppImage e .deb 2.3.3 extraídos, `PATH` vazio) | 15 + 15 | OK, local e no job `pacote` |
| atualização local 2.3.2 → 2.3.3 | 2 (adulterado recusado; correto aplicado) | OK |
| atualização real pelo GitHub 2.3.2 → 2.3.3 | 1 | OK (`8c527a47…`, igual ao publicado) |
| smoke local real (modelo local) | 14 rodadas, a última com a prova completa | registradas acima |

Nenhuma chamada externa real nesta rodada: o teto continua esgotado, e o cenário 2 foi provado com fakes.

## Lacunas e pontas soltas

| # | Lacuna | Estado |
|---|---|---|
| 1, 2, 4, 5, 7, 13, 16–19, 21 | (fechadas em rodadas anteriores) | fechadas |
| 3 | Agente, skills e supervisora com IA real | inalterada; o agente agora tem prova real só local (a skill OCR) |
| 6 | Manifesto sem assinatura própria | aceita pelo operador |
| 8 | `.deb` não instalado no sistema | pendência do operador (`sudo apt install ./Alfred-2.3.3-amd64.deb` numa máquina limpa) |
| 9–12, 14, 15 | PR não executado; memória por marcadores; tokens estimados; skills por termos; juiz = trabalhador; esteiras exigem `python3` | inalteradas |
| 20 | Ícone da bandeja | conferência visual com o operador |
| N1 | Desfazer sem efeitos de comando | fechada (2.2.0). Mudança: numa pasta com mais de 20 mil arquivos (como a pessoal), comando não tem mais cópia parcial, e o desfazer diz que os efeitos não voltam (T8) |
| N2 | Livre com as permissões da pessoa | aceita por desenho (D8); esta rodada não ampliou nada |
| N4 | Ação × consulta por heurística | inalterada (o teste do cenário 5 precisou de `permissao: agente`) |
| N3, N5 | | fechadas |
| N6–N8, R1–R4, S1–S3 | | inalteradas (baixas) |
| P1–P4 | | inalteradas |
| P5 | `max_calls: 5` por conversa no perfil antigo | **reduzida**: o aviso diz qual limite acabou (chamadas X de Y, ou tempo de N s, lidos do saldo) e onde aumentar; "Tempo por conversa (s)" entrou nas Configurações. O limite não foi afrouxado (T1) |
| M1–M4 | | inalteradas |

Lacunas novas desta rodada:

| # | Severidade | Item | O que falta |
|---|---|---|---|
| T1 | média | O orçamento por conversa do perfil do operador (5 chamadas, 300 s de modelo, persistente) é apertado para tarefas de agente com modelo local. Em 14 rodadas reais, 4 bateram no limite antes do fim (agora com aviso preciso e retomada) | o operador decide se aumenta em Configurações → Harness; regra mantida |
| T2 | média | Qualidade do texto gerado por modelo local pequeno. O Alfred confere lugar, formato, sintaxe testada e o OCR de verdade, mas não o mérito de cada frase. Em rodadas intermediárias apareceram "osd = português" e "-l ptb" | revisão humana do conteúdo; modelo local maior quando couber na memória |
| T3 | baixa | O plano do modelo local varia: passos redundantes, teste por outro assistente (barrado só para testes com a imagem gerada) | aceitar; a retomada cobre o resto |
| T4 | baixa | A descoberta só acha programas citados pelo nome no pedido. "OCR" sozinho não acha o tesseract. Consultas extras conhecidas só existem para o tesseract | ampliar a tabela quando aparecer outro caso |
| T5 | baixa | A âncora só age quando exatamente uma pasta de configuração descoberta explica o caminho | aceitar (ambíguo não é adivinhado) |
| T6 | baixa | O teto "Só local" cobre as chamadas do Alfred, não programas que os comandos do plano lançam (ex.: `opencode run`, que aqui usa o Ollama local). Fora dos testes com a imagem gerada, isso continua permitido no Livre | aceitar por D8 ou barrar assistentes em Só local |
| T7 | baixa | O ajuste dos arquivos depois da correção do teste só acontece no Livre (no Equilibrado a escrita pede aprovação) | levar o ajuste para a aprovação do Equilibrado |
| T8 | baixa | Pasta com mais de 20 mil arquivos: comandos sem ponto de retorno (dito no desfazer); pastas vazias criadas pelo Alfred não somem no desfazer | aceitar ou usar git/instantâneo do sistema de arquivos |
| T9 | baixa | A imagem de teste é fixa ("TESTE ALFRED 42") e só vale no host: com o sandbox ligado, o marcador não é trocado | gerar a imagem dentro do sandbox |
| T10 | baixa | O cenário 2 (Automático) só foi provado com fakes (teto de chamadas externas esgotado) | prova real quando houver teto |

Nada desta lista está declarado como pronto além do que diz "fechada".
