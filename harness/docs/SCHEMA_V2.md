# Bridge JSON — schema v2

Uma requisição JSON por invocação em **stdin**; uma resposta JSON em **stdout**; logs JSON só em **stderr**.
`schema_version` diferente de 2 (inclusive ausente) ⇒ código 3 `unsupported_schema` com instrução de migração.
Campos desconhecidos ⇒ código 2.

## Requisição

```json
{"schema_version": 2, "operation": "execute|resume|cancel_choice|status",
 "request_id": "...", "conversation_id": "...", "subtask": "...", "clean_context": "...",
 "config": { "...HarnessConfig v2..." },
 "auth": {"actor_id": "...", "assertion": "hex HMAC-SHA256"},
 "choice": {"choice_id": "...", "action": "stop|rephrase|consult_other", "selected_target": "id|null"}}
```

Assinatura (`HARNESS_BRIDGE_AUTH_SECRET`, injetado pelo chamador confiável; partes unidas por U+001F):

| Operação | Partes assinadas |
|---|---|
| execute | `execute`, request_id, actor_id |
| resume | `resume`, choice_id, actor_id, action, selected_target ou `""` |
| cancel_choice | `cancel`, choice_id, actor_id |

Sem segredo configurado nenhuma escolha é aceita (fail closed) e a espera persiste.

## Resposta

```json
{"schema_version": 2, "ok": true, "request_id": "...", "status": "...", "valid": false,
 "tool_result": null,
 "unchecked_output": {"content": "...", "validation_level": "unchecked", "warning": "..."},
 "choice_prompt": {
   "choice_id": "ch-...", "parent_request_id": "...", "provider": "claude",
   "signal": "detected|uncertain", "detection": "recusa detectada|possível recusa (incerta)",
   "refusal_text": "texto sanitizado", "expires_at": "2026-12-04T12:15:00Z",
   "options": [
     {"action": "stop", "label": "Encerrar"},
     {"action": "rephrase", "label": "Reformular pergunta"},
     {"action": "consult_other", "label": "Consultar outra IA", "available": true,
      "targets": [{"target_id": "codex", "label": "Codex CLI", "provider": "codex", "model": null,
                   "external_send": true, "cost_usd": null, "cost_known": false}]}],
   "notice": "A recusa não implica que a pergunta seja indevida..."},
 "result": { "...HarnessResult v2 completo..." }}
```

- `tool_result` só é preenchido com `valid=true`.
- `unchecked_output` aparece só em `produced_unchecked`, separado e com aviso.
- `choice_prompt` aparece só em `awaiting_user_choice`.

## Códigos de saída

| Código | Significado |
|---|---|
| 0 | requisição processada (qualquer status do harness) |
| 2 | requisição ou configuração inválida |
| 3 | schema não suportado (migrar para v2) |
| 4 | escolha não autenticada/não autorizada (nenhuma consulta realizada) |
| 5 | erro interno (sem stack trace na saída) |

## Migração v1 → v2

- `schema_version: 2` em configuração, requisição e resultados.
- Novo status `awaiting_user_choice`; novos campos `refusal_assessment`, `user_choice_request`, `refusal_presentation`, `parent_request_id`, `choice_id`, `cost_usd`.
- Recusa do provedor não é mais `policy_blocked`; bloqueio aplicável do produto continua `policy_blocked`.
- Configuração: `refusal_detector`, `choice_ttl_s`, `choice_targets`, `max_cost_usd`, `resources`.

## Idempotência e persistência

`request_id` deduplica `execute` entre processos (`<state-dir>/results`). Escolhas ficam em
`<state-dir>/choices` (decisão atômica por criação exclusiva de arquivo) e o budget da conversa em
`<state-dir>/budgets` (pai e filhas compartilham o saldo). Nenhum segredo é persistido.
