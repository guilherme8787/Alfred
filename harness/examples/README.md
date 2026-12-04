# Exemplos de integração (ORC-05)

A bridge é um processo separado, chamado por stdin/stdout com JSON schema v2.
Ela **não altera** a ponte Alfred existente (`/run`, `/v1/chat/completions`).

```bash
export HARNESS_BRIDGE_AUTH_SECRET='segredo-do-chamador'   # injetado pelo chamador confiável
python3 examples/sign_and_run.py examples/execute_request.json \
    --config examples/config.example.json --state-dir /tmp/harness-state
```

Respostas:
- `tool_result`: preenchido **somente** quando `valid=true`.
- `unchecked_output`: saída produzida sem validação (`produced_unchecked`), separada e com aviso.
- `choice_prompt`: quando `status=awaiting_user_choice`. Mostra provedor, se a recusa foi
  detectada ou é incerta, texto sanitizado da recusa e as opções **Encerrar**,
  **Reformular pergunta** e **Consultar outra IA** (com destino, envio externo e custo
  conhecido/desconhecido). Nada é consultado sem uma requisição `resume` autenticada.

Códigos de saída: 0 processado; 2 requisição/configuração inválida; 3 schema não
suportado (migrar para v2); 4 escolha não autenticada; 5 erro interno. Logs JSON vão
apenas para stderr.

Assinatura (Go, para o futuro chamador Alfred):

```go
mac := hmac.New(sha256.New, []byte(secret))
mac.Write([]byte(strings.Join([]string{"resume", choiceID, actorID, action, target}, "\x1f")))
assertion := hex.EncodeToString(mac.Sum(nil))
```
