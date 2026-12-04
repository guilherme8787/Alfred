# Limitações conhecidas e decisões

1. **Tentativa inválida memorizada em `resume_with_choice` (ORC-04).** A chave de idempotência
   `choice:<choice_id>` envolve também as validações. Se o próprio dono enviar primeiro uma escolha
   inválida (ex.: destino desconhecido), a resposta de erro fica memorizada e uma escolha válida
   posterior para o mesmo `choice_id` recebe o mesmo erro. É seguro (zero geração, nenhuma
   permissão relaxada), mas o usuário precisa refazer a solicitação. Correção proposta, fora do
   ownership das tarefas restantes: executar as validações fora de `run_once` e usar
   `run_once("choice:<id>:<actor>")` apenas em torno de consumo + consulta filha. Encontrada pelos
   testes de integração da QLT-03; requer decisão do integrador.
2. **Cache de inventário (HWD-05).** Após uma atualização forçada que falha, leituras não forçadas
   ainda dentro do TTL podem devolver o snapshot anterior. O caminho de reserva sempre usa
   `refresh=True` (ORC-04), que nesse caso devolve memória livre desconhecida e impede a reserva.
3. **Acoplamento HWD-02 → HWD-01.** `hardware/cpu.py` reutiliza `run_command` de
   `hardware/nvidia.py`, embora o DAG declare as duas tarefas independentes. Sem efeito na execução
   serial; numa execução paralela futura, mover o utilitário para um módulo comum.
4. **Codex sem flag para desligar ferramentas.** O adapter usa `--sandbox read-only` e, com
   `permissions.tools=false`, bloqueia (`policy_blocked`) e descarta o artefato quando o stream
   mostra uso de ferramenta. O bloqueio acontece após a execução do CLI, não antes.
5. **Classificador semântico** só tem backend Ollama (`/api/generate`, temperature 0). Sem
   classificador configurado, suspeitas heurísticas viram `uncertain` (espera), o que é conservador.
   Com `semantic_scope="always"` (padrão quando configurado), toda resposta passa pelo
   classificador e falhas dele abrem espera.
6. **Heurísticas** cobrem PT e EN nos primeiros 300 caracteres; outros idiomas dependem do
   marcador estruturado ou do classificador.
7. **Budget de tempo** é cobrado por chamada (geração, espera de backoff, discovery); validação e
   overhead local não são cobrados.
8. **Persistência da bridge** usa arquivos no mesmo host (criação exclusiva + rename). Não é
   adequada a NFS nem a vários hosts.
9. **Sandbox funcional** exige podman/docker e imagem já presentes (`--pull=never`); sem eles a
   validação funcional fica indisponível (fail closed), nunca executa no host.
10. **E2E real**: apenas Ollama local foi verificado; CLIs comerciais, LM Studio, vLLM e o sandbox
    de container real não foram executados nesta execução.
11. **CI**: o workflow vive em `harness/.github/workflows/` por ownership; o GitHub só o executa se
    copiado para `.github/workflows/` na raiz.
12. **Lint**: os gates mínimos são `compileall` e `git diff --check`; não substituem análise
    estática completa (nenhum linter de terceiros foi adicionado para manter a suite sem downloads).
13. **UI**: nenhuma interface (Wails ou outra) foi implementada; a bridge e `presentation_adapter`
    são os pontos de integração.
