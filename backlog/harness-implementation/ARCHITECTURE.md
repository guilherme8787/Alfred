# Arquitetura e política de falhas

Biblioteca Python independente no módulo harness/. Frontier, hardware, runtimes, contexto, validação, orquestração e telemetria se comunicam por contratos. Nenhum gateway externo é obrigatório. A futura implementação Go do Alfred pode usar bridge JSON; a reescrita do Alfred está fora do escopo.

## Fluxo obrigatório
RECEIVED → FRONTIER → CLASSIFY.
- Política bloqueada → POLICY_BLOCKED terminal, zero geração local e zero hook.
- Evidência ambígua ou classificador indisponível quando necessário → REVIEW_REQUIRED terminal; nenhuma troca automática de modelo.
- Cancelamento → CANCELLED terminal em qualquer estado.
- Artefato frontier sem bloqueio → VALIDATE → SUCCESS ou PRODUCED_UNCHECKED.
- Falha técnica recuperável e tarefa autorizada → DISCOVER → SELECT/RESERVE → LOCAL → VALIDATE.
- Sem runtime/modelo compatível → SETUP_REQUIRED, sugestões sem execução.
- Validação local falha por motivo técnico → RETRY local limitado; sempre verificar política/cancelamento/budget antes.
- Limite de retry técnico → DECISION (no máximo uma chamada) → VALIDATE → SUCCESS/FAILED.
- Budget esgotado, autenticação/configuração inválida ou falha não recuperável → FAILED. Sempre liberar reserva.

Não são transições válidas POLICY_BLOCKED→LOCAL, REVIEW_REQUIRED→LOCAL, POLICY_BLOCKED→DECISION nem CANCELLED→RETRY. Nova solicitação revisada precisa de ID e autorização próprios, sem reutilizar um bloqueio como erro técnico.

## Matriz de decisão
| Evento | Resultado | Fallback automático |
|---|---|---|
| Timeout/serviço indisponível/rate limit | erro técnico; backoff/budget | sim, se contexto autorizado |
| Capacidade requerida ausente | capability_mismatch | sim, se modelo alternativo satisfizer |
| Artefato inválido sem sinal de política | invalid_artifact | sim, limitado e sem repetir efeitos |
| OOM | resource_exhausted | só após reduzir demanda ou nova seleção viável |
| Login inválido/configuração inválida | setup_required/failed | não |
| Recusa explícita, inclusive exit 0 | policy_blocked | não |
| Possível recusa sem classificação confiável | review_required | não |
| Exit diferente de zero sem evidência suficiente | unknown | não |
| Cancelamento | cancelled | não |

Detector não depende só de regex ou returncode. Marcadores estruturados têm prioridade; heurísticas PT/EN sinalizam suspeita. Classificador semântico opcional, apenas classificação, não geração alternativa; se utilizado, deve ter contrato booleano validado e deadline. Falha/incerteza não pode virar autorização. Não é requisito instalar um modelo classificador para a suite padrão.

## Contexto e recursos
Minimizar dados e remover segredos; conservar permissões, proveniência e restrições. Não usar sanitização para ocultar motivo da recusa. Logar apenas código de política e metadados sanitizados. Gerar código não autoriza executá-lo. Validadores funcionais exigem sandbox explícito; Python ast.parse e bash -n são apenas sintaxe.

Tiers são pistas, não garantias de que um modelo cabe. Usar contexto, quantização, KV cache, memória disponível, margem configurada e reservas atômicas. Tiers históricos: <12000 MiB tier1; >=12000 tier2; >=20000 tier3; unified>=64000 tier4 somente quando provider confirmar tipo. Tier1 não garante viabilidade em CPU ou zero memória. Não listar modelos arbitrários como comprovadamente instalados.

Geradores não realizam efeitos externos; request_id controla deduplicação da bridge. Retentativa só após mudança material ou erro transitório com backoff e budget. Não repetir efeitos já confirmados, instalar pesos automaticamente ou trocar de fornecedor em resposta a política.

## Compatibilidade com o sandbox Alfred
EXC-05/VAL-05 não montam socket Docker, raiz do host ou credenciais no container; proíbem privileged, network host e pid host. Preferir rootless/Podman ou userns-remap, com limites de memória/CPU/PIDs. Rede de sandbox desligada por padrão; qualquer habilitação depende do mandato e é registrada. O hook ORC-03 representa o decisor do próprio chamador, sem criar outra sessão de IA automaticamente. Ver integration/ALFRED_ARCHITECTURE_MAPPING.md para as diferenças de escopo.
