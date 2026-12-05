# Revisão Codex gpt-6-luna — projeto conversacional (F1)

Revisão consolidada única, somente leitura, em clone isolado (`codex exec -m gpt-6-luna -s read-only --ephemeral`),
sobre o diff total das Partes 0–2 (`pre-reestruturacao..7b0966e`, 19 214 linhas, sem os PNGs de ícone).
Temas pedidos: vazamento entre projetos e diretórios, segredo em memória/snapshot/índice, skill como vetor de
instrução ou execução fora do sandbox, escrita fora da worktree, laço/estouro da supervisora, token no renderer,
resíduo do projeto antigo, aprovações.

Resultado: nenhum achado grave; 3 médios e 1 baixo, todos válidos e corrigidos; uma observação sobre
`command_id` também corrigida. Temas sem achado: vazamento entre escopos, segredo em memória/snapshot/índice/
artefatos, skill como autorização ou script no host, escrita fora da worktree, laço da supervisora, token no
renderer e allowlist, resíduo do projeto antigo.

| # | Severidade | Achado | Decisão | Correção | Teste |
|---|---|---|---|---|---|
| 1 | MÉDIO | Diretório alvo trocado por symlink depois do cadastro passava a alimentar índice e contexto | corrigido | `alfred_fontes.raiz_valida` revalida proibidos e exige o mesmo destino real antes de indexar, montar contexto e rodar o sandbox; leitura com `O_NOFOLLOW` | `teste_conversas.F1RaizTrocada.test_raiz_trocada_por_symlink_nao_entra` |
| 2 | MÉDIO | Valores do frontmatter de `SKILL.md` gravados no catálogo sem redação | corrigido | frontmatter passa pelo redator; chaves com cara de credencial (`pass`, `token`, `key`, `secret`…) não são guardadas | `teste_skills.TD2SkillMaliciosa` (canário no frontmatter) |
| 3 | MÉDIO | Juiz com `{"aprovado": true, "criterios": []}` aprovava sem avaliar nada | corrigido | aprovação exige exatamente um resultado `ok` para cada critério cadastrado; incompleto ou duplicado reprova e entra no feedback | `teste_supervisao.F1JulgamentoIncompleto` |
| 4 | BAIXO | `.gitignore` não cobria `*.sqlite`/`*.sqlite3` | corrigido | extensões e sufixos WAL/SHM ignorados | `teste_estrutura` (sem banco versionado) |
| — | observação | `command_id` global: reusar o id em outra ação devolvia a resposta da primeira | corrigido | o comando gravado guarda tipo e alvo; reuso em outra ação → 409 | `teste_conversas.F1RaizTrocada.test_command_id_de_outra_acao_e_conflito` |

Nenhum achado recusado. A recuperação de memória local do Codex falhou (configuração do CLI); não afeta a revisão.
