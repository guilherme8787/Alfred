Execute até acabar, sem parar para decisões. Registre decisões
menores em `docs/decisoes-execucao.md`. Merge no `main` ao fechar
cada item, push e CI verde (incluindo o job `pacote`). Ao final,
publique a release v2.3.3 e entregue o relatório no formato da
última seção. Se a rodada de segurança já estiver em andamento ou
publicada quando este prompt for executado, ajuste a numeração da
release para a próxima e registre a baseline real de testes.

## O defeito (relato do operador, duas tentativas seguidas)

Pedido, na pasta pessoal, modo Livre: **"Crie uma skill para o
opencode desse computador chamada OCR para o meu opencode local,
use o tesseract instalado para conseguir fazer a tarefa"**.

Tentativa 1, destino local (`ministral-3:bench-32k`): o plano foi
gerado, os passos "analisar" e "ler" foram marcados concluídos, e
o passo 3 ("escrever": criar o diretório da skill) falhou com
"o executor não devolveu arquivos JSON válidos". O turno morreu
ali: cinco passos ficaram pendentes para sempre, nada foi criado,
e a conversa só ofereceu "Tentar de novo" e "Usar Automático".

Tentativa 2, Automático: o plano foi gerado pelo frontier e o
turno morreu com "falha interna: PermissionError", sem dizer em
qual caminho, por quê, nem o que a pessoa pode fazer.

Uma tarefa simples de criar arquivos falhou nos dois destinos, por
dois motivos diferentes, e nenhuma das falhas se recuperou sozinha
nem explicou a saída. Isso quebra a promessa do modo Livre:
pedir e a coisa acontecer no computador da pessoa.

## 1. O passo "escrever" não depende de JSON perfeito do modelo

- Investigue o protocolo do executor: hoje o passo de escrita
  espera o modelo devolver arquivos em JSON válido, e um modelo
  local pequeno falha nisso com frequência. A escrita de arquivos
  passa a ser robusta a saída imperfeita: extração tolerante do
  conteúdo, reparo local da estrutura, e nova tentativa do passo
  com o erro como feedback para o modelo — sem derrubar o turno
  na primeira saída inválida.
- Se mesmo assim o modelo não produzir os arquivos, o Alfred
  oferece a saída na conversa (trocar de destino/modelo para este
  passo, com custo visível) em vez de encerrar a tarefa. Em "Só
  local", nenhuma troca externa acontece sem a pessoa escolher.
- Passo que falha não abandona o plano: o estado dos passos
  concluídos fica, e "Tentar de novo" retoma do passo que falhou,
  não recomeça a tarefa do zero nem repete o que já foi feito.

## 2. PermissionError vira explicação com saída

- Investigue a causa do `PermissionError` na tentativa Automático
  (qual caminho, qual operação, por que sem permissão — pasta
  pessoal, alvo fora da pasta da conversa, checkpoint, escrita do
  sidecar) e corrija a causa se for defeito do Alfred.
- Erro de permissão nunca aparece como "falha interna": a conversa
  diz em português qual caminho não pôde ser acessado e oferece as
  saídas reais (escolher outra pasta, ajustar a permissão com o
  comando exato, continuar sem aquele passo quando fizer sentido).
  O detalhe técnico fica recolhido em Detalhes.
- Antes de executar um plano que escreve fora da pasta da
  conversa ou em caminho que a pessoa não indicou, o Alfred
  confere se o destino existe e é gravável; se não for, resolve
  ou pergunta antes de gastar chamadas gerando plano.

## 3. O plano nasce da realidade da máquina, não de suposição

- "Analisar: verificar se o Tesseract está instalado" e "ler:
  listar a pasta" foram marcados concluídos sem evidência no
  turno — o contexto dizia "só nomes, nada é lido". Passo de
  verificação só conclui com a verificação feita de verdade
  (comando executado, saída registrada) ou é marcado como não
  verificado, nunca como concluído por suposição.
- Criar skill para uma ferramenta (opencode) exige descobrir o
  formato e o lugar certos a partir da máquina: configuração e
  pastas existentes do opencode, skills já instaladas como
  exemplo, documentação local. Inventar `ocr_skill.py` numa pasta
  suposta, sem conferir onde o opencode procura skills, é defeito
  do plano — a descoberta entra como passo real antes da escrita.
- Teste de validação usa imagem de teste gerada pelo próprio
  Alfred quando a pessoa não indicou nenhuma, em vez de supor um
  caminho como `/home/guilherme/Imagens/teste.png`.

## 4. Prova de aceitação (o cenário do operador)

1. O pedido exato, destino local com modelo local real: a skill
   OCR é criada no lugar e formato que o opencode desta máquina
   reconhece, usando o tesseract instalado, e o teste com imagem
   gerada devolve o texto esperado. Sem chamada externa, custo
   US$ 0.
2. O mesmo pedido em Automático (fakes no CI; real só se houver
   teto): termina sem `PermissionError` e sem falha interna.
3. Saída inválida do modelo no passo de escrita (fake que devolve
   JSON quebrado): o Alfred repara ou tenta de novo com feedback
   e conclui; se não concluir, oferece a troca de destino na
   conversa e retoma do passo falho.
4. Destino de escrita sem permissão (pasta somente leitura): a
   conversa explica o caminho e oferece as saídas, sem "falha
   interna" e sem gastar o plano inteiro antes de perceber.
5. Nenhum cenário deixa passos pendentes órfãos nem marca
   verificação como concluída sem evidência registrada.

Testes nomeados para cada cenário, incluindo passo novo no T10.
A suíte existente continua verde como baseline (653 verificações
na v2.3.2, ou a baseline real se a segurança já tiver entrado),
sem apagar testes de segurança, idempotência, orçamento ou
sandbox. Teto de chamadas externas esgotado: provas com fakes e
modelo local real, registradas.

## Regras

- Nada de UI em navegador; renderer sem acesso direto ao backend
  (proxy IPC com allowlist). Guardas internas não afrouxam, modo
  Livre continua o padrão (D8) e "Só local" continua teto rígido.
- Escrita fora da pasta da conversa segue as regras do modo
  escolhido; esta correção não amplia permissão nenhuma por conta
  própria — ela faz a tarefa funcionar dentro das regras atuais e
  explicar quando a regra impede.

## Release e relatório final

- Publique a release (v2.3.3, ou a próxima se a segurança já tiver
  saído) com AppImage, .deb, `latest-linux.yml` e `SHA256SUMS`,
  `LICENSE`, `NOTICE` e `THIRD_PARTY_LICENSES.txt` nos pacotes, e
  prove o auto-update a partir da versão anterior publicada.
- Relatório em `docs/relatorio-correcao-tarefa-agente.md`: causa
  raiz de cada camada (JSON do executor, PermissionError, plano
  sem verificação), evidências por item, contagem de testes por
  suíte somando o total, registro do smoke local e a seção
  "Lacunas e pontas soltas" com o estado atualizado de cada lacuna
  anterior e qualquer lacuna nova.
