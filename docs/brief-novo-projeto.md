# Alfred — novo projeto (fork): reestruturação + Fase C + roadmap

> Brief do operador, recebido em 2026-12-05 e salvo sem alterações de conteúdo. É a fonte de
> verdade desta fase; decisões menores ficam em `docs/decisoes-execucao.md`.

Execute até acabar, sem parar para decisões. Este prompt é autossuficiente:
ele contém o brief, a tabela de gaps G29–G44, as decisões D1–D7 e a
especificação do layout v3. Antes de codar, salve este documento em
docs/brief-novo-projeto.md no repositório e trabalhe a partir dele.
Decisões menores seguem os defaults abaixo e são registradas em
docs/decisoes-execucao.md. Só um bloqueio externo real e documentado
interrompe um bloco; nesse caso, registre o que foi tentado e siga nos
demais blocos. Produto definitivo, escopo completo, nada em navegador:
a interface é só Electron sobre o Python preservado. Nunca crie arquivo
LICENSE (a licença é decisão pendente do operador). Nunca instale
modelo, runtime, imagem ou dependência de sistema automaticamente.
Nunca grave custo desconhecido como zero. O token nunca chega ao
renderer. O isolamento do sandbox nunca afrouxa (rede desligada, sem
privilégio, sem socket do Docker); só a aprovação é configurável.

## Contexto e decisões fechadas

O Alfred é um harness local de IA em Python com app Electron para Ubuntu,
distribuído para outras pessoas, cada uma com sua instalação e seu save
local, sem servidor compartilhado e sem contas. O backend B0–B6 já foi
fechado e publicado (main com hardening, presets, gaps G01–G28, Electron
completo, release v1.0.0 com AppImage e .deb, revisão do Codex). Agora o
projeto muda de natureza: este repositório é um fork que vira um projeto
novo, um ambiente conversacional estilo Codex em que projetos agrupam
conversas, contexto, memória, esteiras e artefatos; o harness gerencia o
contexto de cada conversa, guarda tudo localmente e executa em modo
agente usando as IAs disponíveis (Claude CLI, Codex, runtimes locais).

Decisões confirmadas pelo operador em 2026-12-05:

- **D1.** Entrada: home "Projetos"; conversas sem projeto no grupo "Avulsas".
- **D2.** Permissões do agente: leitura, análise e sandbox automáticos;
  escrita em repositório só em worktree com diff aprovado na conversa;
  efeitos externos sempre com aprovação inline. Aprovações no formato
  "uma vez" ou "nesta conversa". Decisões pendentes nunca expiram.
- **D3.** Memória: grava fatos e decisões com fonte automaticamente, sempre
  visível, editável e apagável; segredos nunca entram em memória,
  snapshot ou índice.
- **D4.** Indexação: só texto/código respeitando .gitignore, com
  consentimento; FTS5 primeiro; embeddings locais desligados por padrão
  e opt-in por projeto.
- **D5.** Roteamento: o preset define o destino; troca manual de modelo por
  turno permitida sem perder contexto. Presets nunca afrouxam restrições
  e entram na impressão digital de idempotência.
- **D6.** Diretórios alvo e modo: cada conversa define seus diretórios alvo
  (o contexto dela) com papel (Trabalho/principal, Leitura, Referência),
  padrões incluídos (globs), indexação ligada ou desligada e origem
  (padrão do projeto ou sobrescrita da conversa). Modo Local ou Worktree
  escolhido na criação e fixo na conversa. O pacote de contexto e o
  sandbox só enxergam diretórios incluídos; escrita só no diretório
  principal em worktree com diff aprovado.
- **D7.** Identidade visual: layout majoritariamente preto e branco,
  amigável, monocromático nos temas claro e escuro; área de conversa no
  padrão Codex (detalhes na seção Layout v3); logo de docs/logo.svg
  preservado sem redesenho, distorção ou troca de cores no uso principal,
  como ícone do app, bandeja, abertura, onboarding, estados vazios,
  avatar das mensagens do Alfred, Sobre e README.

Defaults já vigentes do fechamento anterior (manter): orçamento com teto
diário e por conversa pedido no onboarding, pular significa sem teto com
aviso permanente na barra de status, alertas em 80% e 100%, aumento de
teto pela Caixa de Decisões com auditoria; testes novos reduzidos ao
funcional essencial, mantendo a suíte existente verde como baseline sem
apagar testes de segurança, idempotência, orçamento ou sandbox; fallback
automático para modelo local dentro do orçamento, com aprovação quando
muda destino externo ou custo; histórico completo visível localmente;
tela só local em loopback; token obrigatório em todas as rotas exceto
/healthz mínimo, com checagens de Host, Origin e Content-Type; modos
privado/offline valendo também nas rotas antigas com erro classificado.

## Layout v3 (especificação visual aprovada)

Benchmark: app Codex — sidebar de projetos e threads, modos Local e
Worktree por conversa, conversa central limpa explicando e mostrando o
trabalho, painéis laterais de arquivos, terminal e diff, diff com
preparar/reverter por trecho, terminal por conversa, composer inferior
com anexo, modelo, projeto e permissão, aprovações "uma vez" ou "nesta
sessão". Adaptação sem Cloud e sem painel de navegador.

- **Tema monocromático:** claro com fundo branco, superfícies em cinzas
  neutros claros, texto quase preto, bordas cinza claro; escuro com
  fundo quase preto, superfícies em cinzas escuros, texto quase branco.
  Ação primária é preto no tema claro e branco no escuro. Cor só em
  estados semânticos pontuais indispensáveis, nunca como identidade.
  Cantos arredondados generosos, sombras suaves, espaçamento confortável.
- **Sidebar esquerda:** logo e nome Alfred, busca de projetos e conversas,
  botão Nova conversa, projetos com suas conversas e indicador de estado
  (rodando, aguardando decisão, concluída), rodapé com decisões
  pendentes, orçamento do dia e modo.
- **Conversa central:** topo com título da conversa, projeto, modo
  Local/Worktree e atalhos de Diff e Terminal; mensagem do usuário em
  bolha neutra alinhada à direita; respostas do Alfred em texto limpo sem
  bolha pesada; trabalho do turno recolhível numa linha ("Trabalhou por
  2m 14s · leu 4 arquivos, editou 2, rodou 3 comandos") que expande para
  evidências (arquivos lidos, fases, tentativas, reparo, sandbox,
  orçamento); cartão de aprovação com "Aprovar uma vez", "Aprovar nesta
  conversa" e "Recusar"; cartão de diff com arquivos alterados e botão
  de revisão; decisão de recusa inline na conversa.
- **Painel direito** com abas Contexto, Diff, Arquivos e Terminal. Contexto:
  diretórios alvo editáveis (adicionar, remover, tornar principal, papel,
  globs, indexação), contexto usado com fontes e orçamento de tokens.
  Diff: trechos com preparar/reverter, commit e PR sob aprovação.
  Arquivos: fontes do contexto. Terminal: preso ao diretório principal
  ou à worktree da conversa, com saídas como evidência.
- **Composer inferior arredondado:** chips dos diretórios alvo ativos com
  botão "Definir diretórios", área de texto com "/" para comandos,
  anexar, seletor de preset, seletor de modelo/roteamento, seletor de
  permissão (perguntar antes de escrever, agente com plano aprovado, só
  conversar) e botão de enviar. Selo de envio externo visível antes de
  qualquer envio para fora da máquina. Enter envia, Shift+Enter quebra
  linha.
- **Home de Projetos:** logo em destaque, busca global, cartões de projeto
  com estado, modo e orçamento, criação de projeto com consentimento de
  indexação (detectar repositório, instruções e TASKS.md; indexar texto e
  código respeitando .gitignore; embeddings opcionais desligados; nunca
  instalar nada).

## Tabela de gaps G29–G44

| Gap | Descrição |
|---|---|
| G29 | Projetos e conversas: schema SQLite (projetos, conversas, turnos), CRUD e vínculo com pastas/repositórios; grupo "Avulsas". |
| G30 | Turno → execução: turno dispara o harness com conversation_id, preset e snapshot de contexto; resultado volta como bloco da conversa. |
| G31 | Pacote de contexto: seleção de fontes, orçamento de tokens, minimização e redação, snapshot por request_id, prévia "contexto usado" com fontes, trechos e omitidos. |
| G32 | Memória: resumo rolante de conversa, fatos e decisões de projeto com fonte e CRUD visível, checkpoint/handoff como projeção do estado. |
| G33 | Busca local: FTS5 em conversas, fontes e artefatos. |
| G34 | Agente: plano e steps persistidos, dispatch para jobs e esteiras, papéis configuráveis com pacotes compactos, reservas de worktree e recursos, comandos com command_id e confirmação real, sem UI otimista. |
| G35 | Eventos da conversa: SSE de turno, fase, decisão e artefato para a tela e a bandeja. |
| G36 | Artefatos: arquivos, diffs e resultados versionados com hash, ligados a turno e execução. |
| G37 | Permissões de agente por projeto: ler fontes, executar sandbox, iniciar esteira, escrever em worktree, aplicar diff; padrão D2. |
| G38 | Importação de projeto: detectar repositório, instruções e TASKS.md, indexar com consentimento, nunca instalar nada. |
| G39 | Logo: pipeline de ícones a partir de docs/logo.svg preservado (app 1024–16, bandeja, notificações, instaladores), com geometria e paleta reais registradas no relatório. |
| G40 | Diretórios alvo e modo da conversa: lista por conversa com papel, globs, indexação e origem; modo Local/Worktree fixo; contexto e sandbox limitados aos diretórios incluídos. |
| G41 | Descoberta de agentes e skills: varredura de AGENTS.md, ALFRED.md, .agents/ e diretórios de skills no padrão SKILL.md (frontmatter com nome e descrição, corpo e recursos) nos diretórios alvo; catálogo com proveniência, escopo e estado por projeto. |
| G42 | Redirecionamento de skill/agente: seleção por tarefa, adaptação por destino (Claude, Codex, local), registro de uso por turno, precedência segurança do harness > projeto > conversa > skill; skill é dado com proveniência, nunca autorização; scripts de skill só no sandbox; skill nunca afrouxa preset, modo, orçamento ou diretórios. |
| G43 | RAG local: chunking de texto/código respeitando .gitignore e globs, embeddings só de runtime local detectado (Ollama, LM Studio, vLLM; nunca instalar), vetores no SQLite, reindexação incremental por hash, busca híbrida FTS5 + similaridade com citações arquivo:linha, degradação visível para FTS5 sem embedding, opt-in por projeto. |
| G44 | Orquestração supervisora: uma IA supervisora delega a outra IA com critérios de aceite, acompanha fases, tentativas e artefatos, julga o resultado contra os critérios com registro auditável, pede retrabalho com feedback específico, troca de trabalhador ou escala para decisão do usuário; limites de rodadas e orçamento compartilhado visível; juiz de modelo diferente do trabalhador quando disponível; blocos na conversa com pausa e intervenção do usuário. |

## PARTE 0 — Novo projeto no fork: reestruturação do diretório base

Este repositório é um fork que vira um projeto novo, completamente
diferente do Alfred original (a ponte HTTP). O diretório base deve conter
todo o novo projeto e nada do anterior, exceto o que funciona e serve ao
novo produto. O README atual é o do projeto antigo e deve ser substituído.

- **0.1.** Confirme o remote do fork e a branch de trabalho; crie a tag
  pre-reestruturacao no estado atual antes de mover qualquer arquivo.
- **0.2.** Inventarie cada item da raiz e classifique com evidência:
  preservar (funciona e serve ao novo projeto), adaptar (serve com
  mudança) ou remover (legado do projeto antigo). Preservar no mínimo:
  o backend Python que funciona (alfred.py com as rotas do harness e
  o hardening, alfred_harness.py, alfred_config.py,
  alfred_eventos.py), harness/, o app Electron de app/ com o
  sidecar, os testes verdes, o CI em .github/, docs/logo.svg,
  docs/decisoes-execucao.md e as revisões do Codex. Candidatos a
  remoção ou arquivamento, salvo prova de uso pelo novo projeto:
  backlog/, deploy/ do servidor antigo, START.md, TASKS.md,
  executar-backlog.sh, iniciar.sh, alfred.conf.exemplo, docs do
  projeto antigo (docs/ux-harness.md, docs/ARQUITETURA-HARNESS.md,
  docs/BACKLOG-INTEGRATION.md, docs/REFUSAL-USER-CHOICE.md) e o
  conteúdo antigo de .agents/ (que vira insumo do catálogo G41, não
  estrutura do produto). Registre a classificação e o destino de cada
  item em docs/decisoes-execucao.md.
- **0.3.** Reorganize a base para o novo projeto, com a suíte verde antes e
  depois de cada movimento: app/ (Electron), backend/ (Python do
  sidecar e do harness, movendo os módulos preservados com imports
  ajustados), harness/ se permanecer separado do backend, tests/
  (testes hoje soltos na raiz), docs/ (só documentos do novo
  projeto), .github/ e os arquivos de raiz mínimos. Nenhum arquivo
  do projeto antigo pode restar na base sem justificativa registrada.
- **0.4.** Reescreva o README.md para o novo produto: o que é o Alfred
  conversacional, instalação do app (AppImage e .deb com checksums),
  primeiro uso, projetos e conversas, diretórios alvo, agente,
  skills, RAG local, IA supervisora, segurança e privacidade, como
  compilar. Remova toda referência à ponte antiga como produto
  principal; a API local pode ser citada como detalhe interno.
- **0.5.** Atualize .gitignore, CI e scripts de build para a nova estrutura;
  a busca de segredos no histórico continua obrigatória antes de
  qualquer push. O histórico git do fork é mantido; a reestruturação
  entra como commits normais, sem reescrever histórico.

## PARTE 1 — Fase C: chat, projetos e layout v3 (G29–G40)

- **C0.** Auditoria de premissas no código reestruturado: o que existe de
  conversas, orçamento por conversa, idempotência e endpoints de
  leitura; inspecione docs/logo.svg (geometria, cores, viewBox) e
  registre a paleta sem redesenhar; liste divergências com evidência
  arquivo:linha antes de codar.
- **C1.** Backend G29–G33 e G40: projetos/conversas/turnos, diretórios alvo
  por conversa e modo Local/Worktree, turno→execução, pacote de
  contexto limitado aos diretórios incluídos com snapshot e prévia,
  memória com CRUD, busca FTS5. Migrações com backup e restore testado.
- **C2.** Backend G34–G38: plano/steps de agente, papéis e reservas, eventos
  SSE, artefatos com hash, permissões por projeto, importação de
  projeto com consentimento.
- **C3.** Electron no layout v3 especificado acima: home de Projetos, conversa
  estilo Codex, painéis Contexto/Diff/Arquivos/Terminal, tela de
  diretórios alvo, Contexto & Memória, melhorias nas telas existentes
  (Jobs com filtro por projeto e volta à conversa, Caixa de Decisões
  global com decisão também inline, Histórico como busca global,
  Esteiras dentro do projeto, Configurações com Projetos, Conversas,
  Agente e Memória, Diagnóstico com saúde de contexto). Logo G39 em
  ícone do app, bandeja, abertura, onboarding, estados vazios, avatar
  do Alfred e Sobre. Fundação mantida: contextIsolation, sandbox,
  CSP estrita sem conteúdo remoto, instância única, sidecar
  supervisionado em 127.0.0.1 com porta efêmera e healthcheck, token
  gerado por instalação com safeStorage e proxy IPC com allowlist,
  fechar minimiza para a bandeja mantendo jobs, "Sair" encerra avisando
  job ativo, degradação visível cruzada entre telas.
- **C4.** Distribuição: release com a feature, README do novo projeto,
  instalação limpa com projeto de exemplo, atualização automática
  provada a partir da versão anterior.

## PARTE 2 — Roadmap (G41–G44)

- **R1.** Agentes e skills locais (G41/G42): descoberta nos diretórios alvo,
  catálogo com proveniência e estado por projeto, tela de skills e
  agentes (habilitar, desabilitar, fixar por projeto e conversa),
  redirecionamento para a IA consumida com adaptação por destino e
  registro de uso por turno, precedência de instruções e guardas.
- **R2.** RAG local (G43): chunking, embeddings de runtime local detectado,
  vetores no SQLite, reindexação incremental, busca híbrida com
  citações, estado de indexação visível, opt-in por projeto e
  degradação para FTS5.
- **R3.** IA supervisora (G44): delegação com critérios de aceite,
  julgamento auditável, retrabalho com feedback, limites de rodadas e
  orçamento compartilhado, escalação para decisão do usuário, blocos na
  conversa com pausa e intervenção.

## PARTE 3 — Fechamento e relatório de lacunas

- **F1.** Revisão consolidada única do Codex gpt-6-luna em clone isolado
  sobre o diff total das Partes 0–2: vazamento de contexto entre
  projetos e diretórios, segredo em memória, snapshot ou índice, skill
  como vetor de instrução ou execução fora do sandbox, escrita fora do
  principal em worktree, loop ou estouro de orçamento da supervisora,
  token no renderer, resíduo do projeto antigo na base. Corrija os
  achados válidos, justifique os recusados e republica a release se
  algo mudar.
- **F2.** Relatório final único, para auditoria de lacunas do operador:
  evidências por bloco (Parte 0, C1–C4, R1–R3, F1); tabela G29–G44 com
  fechado (e o teste correspondente) ou bloqueio externo (e o que foi
  tentado); contagem exata de testes por suíte com o total somando;
  chamadas reais do smoke (quantidade, destino, custo ou
  "desconhecido"); decisões registradas; e uma seção obrigatória
  "Lacunas e pontas soltas" listando tudo que ficou aberto, frágil ou
  degradado, com severidade e o que falta para fechar cada item —
  inclusive itens considerados aceitáveis, para o operador decidir.
  Não declare pronto o que estiver nessa lista sem evidência.

## Testes funcionais (só o essencial, baseline preservada)

Suíte existente verde em cada merge, sem apagar testes de segurança,
idempotência, orçamento ou sandbox. Skips explícitos com motivo detectado
programaticamente. Smoke real mínimo dentro do teto já definido de 6
chamadas reais no total, cada uma registrada.

- **TC1** criar projeto e indexar com consentimento.
- **TC2** turno com contexto usado e snapshot reproduzível.
- **TC3** compactação preserva decisão anterior.
- **TC4** plano → worktree → sandbox → diff aprovado.
- **TC5** recusa inline → consulta filha no mesmo saldo.
- **TC6** troca de modelo no fio em modo privado sem envio externo.
- **TC7** fechar e reabrir no meio da execução sem duplicar.
- **TC8** memória responde com fonte; apagar fato remove do contexto.
- **TC9** diretórios alvo limitam contexto e sandbox; escrita fora do
  principal em worktree é recusada.
- **TD1** skill detectada é catalogada e redirecionada ao turno certo, com
  uso registrado.
- **TD2** skill com script malicioso não executa fora do sandbox nem
  afrouxa preset ou modo.
- **TD3** RAG recupera o trecho certo com citação arquivo:linha; sem
  embedding, degrada para FTS5 com aviso.
- **TD4** reindexação incremental atualiza só os chunks do arquivo alterado.
- **TD5** supervisora delega, trabalhador erra, julgamento pede retrabalho,
  segunda entrega é aprovada com critérios registrados.
- **TD6** supervisora esgota rodadas ou orçamento e escala para decisão do
  usuário sem loop infinito.
- **TE1** reestruturação: base sem resíduo do projeto antigo, README do novo
  produto, suíte verde e app instalável a partir da nova estrutura.

Merge no main ao fechar cada bloco, push e CI verde. Critério de pronto:
G29–G44 fechados ou com bloqueio externo documentado, TC1–TC9, TD1–TD6
e TE1 verdes, release publicada com checksums e o relatório final
completo, incluindo a seção de lacunas e pontas soltas.
