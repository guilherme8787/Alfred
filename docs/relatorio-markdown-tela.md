# Relatório — markdown na tela (2.3.2)

Escopo: [`docs/brief-markdown-tela.md`](brief-markdown-tela.md), mais dois pedidos do operador durante a rodada: o ícone da janela na barra de tarefas e a exclusão de conversas pela tela inicial.
Decisões: `docs/decisoes-execucao.md`, itens 163–171. Data: 2026-12-06.

## Merge, CI e release

| Merge | Conteúdo | CI |
|---|---|---|
| `3630398` | markdown na tela, exclusão de conversa, ícone da janela, versão 2.3.2 (serviço 3.3.2) | **verde** (run 47716128226): backend, harness 3.10/3.12, app, pacote |
| (este commit) | relatório | roda em todo push no `main` |

Release: [**v2.3.2**](https://github.com/guilherme8787/Alfred/releases/tag/v2.3.2) (tag em `3630398`, marcada como a mais recente).
- **Arquivos:** AppImage `75461592…398f7`, .deb `573aae5c…b3865`, `latest-linux.yml` e `SHA256SUMS`.
- **Dentro dos pacotes:** `LICENSE`, `NOTICE` e `THIRD_PARTY_LICENSES.txt`. Este último agora traz `react-markdown`, `remark-gfm` e as dependências transitivas deles: 109 pacotes npm, sendo 104 MIT, 2 ISC e 2 BlueOak-1.0.0.
- **Notas da 2.3.1:** abrem com o aviso que aponta para a 2.3.2.
- **Auto-update real pelo GitHub, 2.3.1 → 2.3.2:** a 2.3.1 publicada baixou a 2.3.2 sozinha. O AppImage resultante tem o SHA-256 igual ao publicado (`75461592…398f7`).

## O que é formatado

Componente `app/src/Markdown.tsx`, com `react-markdown` 10 e `remark-gfm` 4. O parser gera elementos React e nunca usa `innerHTML`.
- **Onde:** respostas do Alfred, mensagens antigas do Alfred e entregas da supervisora/agente.
- **O que aparece formatado:** títulos, negrito, itálico, listas ordenadas e não ordenadas (com aninhamento), tabelas GFM, código inline, citações, links, linha horizontal e listas de tarefas.
- **Blocos de código:** cabeçalho com a linguagem (ou "texto") e botão "Copiar".
- **Tabelas:** ficam num contêiner com rolagem horizontal.
- **Nota com asterisco:** a nota no estilo `*Legais apenas…`, com um asterisco que remete a "Legal*" e sem fechamento, vira itálico mantendo o asterisco (decisão 167). Ênfase normal não muda.
- **Texto da pessoa:** continua texto puro. O T10 confere que `**em tabela** | ok` aparece exatamente como foi digitado.
- **Copiar a resposta:** o botão "Copiar" de cada resposta copia o markdown original. O T10 compara a área de transferência com o texto da resposta, caractere a caractere.
- **Rolagem:** a tela só acompanha o texto se a pessoa estiver a menos de 80 px do fim. Ao enviar uma mensagem, volta a acompanhar.
- **Markdown parcial:** o parser é tolerante, e o componente memoizado só refaz o trabalho quando o texto muda. O teste confere tabela sem linhas, cerca de código aberta e negrito sem fechamento.
- **Visual:** preto e branco (D7) nos dois temas, com as variáveis de cor existentes. Nenhuma tela foi redesenhada.

## Conteúdo não confiável

| Entrada do modelo | O que acontece |
|---|---|
| `<script>`, `<iframe>`, `<img onerror>`, `<div onclick>` | O nó de HTML vira texto (plugin `htmlComoTexto`, sem `rehype-raw`): aparece escapado, como foi escrito. Nada executa e o texto em volta não some (decisão 164). |
| `[x](javascript:…)`, `file:`, `data:`, `vbscript:` | Não vira link: aparece como texto marcado como bloqueado, e clicar não faz nada. |
| `[x](https://…)`, `http:`, `mailto:` | O clique chama o IPC `app:abrirLink`. O processo principal valida de novo (esquema, até 2048 caracteres, sem usuário/senha) e abre no navegador do sistema. O renderer nunca navega. |
| `![alt](https://…)` | Nunca vira `<img>`: aparece "🖼 alt" e um botão "abrir no navegador", com a mesma validação dos links. Nenhum pedido sai do renderer. |

O renderer continua sem acesso direto ao backend. O único canal novo é `app:abrirLink`, no processo principal, e ele só abre URL validada. A exclusão de conversa usa a rota `DELETE /v1/conversas/<id>`, que já estava na allowlist.

## Pedidos extras do operador

- **Ícone na barra de tarefas (decisão 170).**
  - **Causa:** no X11, o Chromium não publica `_NET_WM_ICON` quando a imagem da janela tem 256 ou 512 px (conferido com `xprop`). Sem ícone na janela, o GNOME mostrava uma engrenagem.
  - **Correção:** a janela passa a usar o PNG de 128 px.
  - **Conferência:** com `xprop`, a janela principal do pacote 2.3.2 publica `Icon (128 x 128)`, tanto no `linux-unpacked` quanto no AppImage instalado.
- **Excluir conversas (decisão 171).**
  - **Como funciona:** cada conversa da lista lateral (Recentes e conversas dos projetos) mostra um "×" ao passar o mouse. Clicar pede confirmação na própria linha ("Excluir" / "Não"). Se a conversa excluída for a aberta, uma nova é aberta no lugar.
  - **Teste:** o T10 confere que "Não" mantém a conversa e que "Excluir" apaga e tira da lista.
- **Conversas existentes na máquina do operador:** apagadas a pedido, sem ler o conteúdo.
  - **Como:** com o app parado, pela função do próprio backend (`apagar_conversa`). Ela remove turnos, mensagens, supervisões, aprovações, memória da conversa, índices e chamadas.
  - **Resultado:** 11 conversas apagadas, zero restantes nas tabelas relacionadas, nenhuma worktree envolvida. A cópia de segurança temporária foi descartada depois da conferência.
  - **Ponto aberto:** os dois backups automáticos de migração em `~/.config/Alfred/backups` (de 06/12, 11:44 e 12:40) foram mantidos e podem conter conversas antigas. Apagá-los é decisão do operador.

## Testes

| Suíte | Testes | Resultado |
|---|---|---|
| backend (`tests/`) | 246 | OK (local e no CI) |
| harness (`harness/tests`) | 373 | OK, 8 skips de E2E opt-in |
| **Total unitários/funcionais Python** | **619** (246 + 373) | baseline inalterada; nenhum teste apagado |
| markdown (`app/test/markdown.mjs`, novo, no job `app` do CI) | 34 verificações | OK. Cobre o exemplo do operador (título, tabela de 4 colunas × 4 linhas, nota em itálico, nenhum `###`, `**` ou `|` visível), todos os elementos, HTML escapado, links perigosos bloqueados, imagem sem `<img>`, `urlSegura` e markdown parcial |
| T10 (Electron, fakes) | 14 passos | OK. Dois passos novos: resposta markdown completa conferida na tela e exclusão de conversa |
| T11 (AppImage e .deb 2.3.2 extraídos, `PATH` vazio) | 14 + 14 | OK (local e no job `pacote`) |
| auto-update real pelo GitHub 2.3.1 → 2.3.2 | 1 | OK (`75461592…398f7`, igual ao publicado) |
| **Total** | 619 + 34 = **653** testes/verificações, mais 14 + 28 passos de smoke e 1 update real | |

O passo novo do T10 recebe uma resposta do Claude falso com título, tabela, lista aninhada, bloco `python`, `<script>`, `<img onerror>`, link `javascript:`, link https, imagem remota e a nota do operador. Na tela, confere:
- **Formatação:** título, tabela 4×3 no corpo, 3 itens de lista e código com a linguagem "python".
- **Segurança no DOM:** nenhum `script`, `iframe`, `img`, `onerror` ou `onclick`; `window.__pwn` indefinido.
- **Links:** só `href` https. O clique registra o link para abrir fora (modo de teste) e não muda a URL da janela. O link `javascript:` clicado não abre nada.
- **Rede:** nenhum pedido ao host da imagem.
- **Cópia:** "Copiar" dá o markdown original.

Nenhuma chamada externa real nesta rodada: o teto de 10 chamadas continua esgotado, e tudo rodou com fakes.

## Lacunas e pontas soltas

| # | Lacuna | Estado |
|---|---|---|
| 1 | Sandbox real | fechada (Fase S) |
| 2 | RAG com embedding real | fechada (Fase S) |
| 3 | Agente, skills e supervisora com IA real | fechada (2.2.0); resíduo inalterado (teto esgotado); a supervisora local agora tem prova real só local |
| 4 | Teste intermitente | fechada (Fase S) |
| 5 | Busca vetorial | fechada (Fase S) |
| 6 | Manifesto sem assinatura própria | aceita pelo operador |
| 7 | Pasta de release apagada | fechada (Fase S) |
| 8 | `.deb` não instalado no sistema | pendência do operador (`sudo apt install ./Alfred-2.3.2-amd64.deb` numa máquina limpa) |
| 9 | PR não executado | inalterada (decisão 65) |
| 10 | Memória automática por marcadores | inalterada (baixa) |
| 11 | Tokens estimados | inalterada (baixa) |
| 12 | Seleção de skills por termos | inalterada (baixa) |
| 13 | Reservas e tickets | fechada (Fase S) |
| 14 | Juiz = trabalhador no modo privado | inalterada; agora vale também para Só local (o juiz local é o mesmo modelo; `juiz_mesmo_modelo: true` fica registrado) |
| 15 | Esteiras exigem `python3` | inalterada (baixa) |
| 16 | CI sem pacote | fechada (Fase S) |
| 17 | Expurgo de comandos | fechada (Fase S) |
| 18 | Ruído de threads | fechada (Fase S) |
| 19 | Estado do Ollama | fechada (Fase S); agora também explicado na conversa |
| 20 | Ícone da bandeja | conferência visual continua com o operador; o ícone da **janela** (barra de tarefas) foi corrigido nesta rodada e conferido com `xprop` (128×128) |
| 21 | LICENSE | fechada (2.2.0) |
| N1 | Desfazer sem efeitos de comando | fechada (2.2.0) |
| N2 | Livre com as permissões da pessoa | aceita por desenho (D8) |
| N3 | Soft refuse exige classificador | fechada (2.2.0) |
| N4 | Ação × consulta por heurística | **reduzida**: continua heurística, mas agora erra para o lado da conversa (pergunta nunca vira agente nem supervisão; na dúvida oferece delegar) |
| N5 | Modelo local detectado só na subida | fechada (2.2.0); a lista do Ollama também é relida a cada turno local |
| N6 | Picos de consulta sob carga | inalterada (baixa) |
| N7 | Equilibrado e aviso sem passo no T10 | inalterada |
| N8 | `ConnectionResetError` no servidor de teste | inalterada (baixa) |
| R1–R4 | Checkpoint git por comando; objetos soltos até o `gc`; tags não disparam o CI; redetecção recria dependências | inalteradas (baixas); a mudança da lista do Ollama também recria as dependências (R4) |
| S1 | Modelos Claude/Codex por lista curada | inalterada (sem chamada real) |
| S2 | Cache de dependências por combinação de modelos | inalterada (baixa) |
| S3 | Classificador fraco cai em "incerta" | inalterada (baixa) |

Lacunas da rodada 2.3.1 (P1–P5): inalteradas.

Lacunas novas desta rodada:

| # | Severidade | Item | O que falta |
|---|---|---|---|
| M1 | baixa | Sem realce de sintaxe colorido nos blocos de código: o tema é monocromático (D7) e a linguagem aparece no cabeçalho | aceitar como desenho ou adicionar realce em tons de cinza |
| M2 | baixa | HTML legítimo na resposta (como `<br>` ou `<sub>`) também aparece escapado, como texto | aceitável pelo brief, que diz "escapado ou removido" |
| M3 | baixa | A rolagem acompanha o texto por resposta concluída. O app não transmite tokens parciais (a resposta chega inteira), então o caso de streaming foi provado no teste de markdown parcial, não com tokens chegando na tela | revisitar se o streaming token a token for implementado |
| M4 | baixa | Backups de migração em `~/.config/Alfred/backups` podem guardar conversas antigas já excluídas | o operador decide se apaga |

Nada desta lista está declarado como pronto além do que diz "fechada".
