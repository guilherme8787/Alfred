// Resultado de uma execução do harness (usado em Nova consulta, Jobs e Histórico).
import { fmtCusto, fmtDur } from "../api";
import { Cartao, Faixa, Json, Kv, Selo } from "../componentes";
import { useAlfred } from "../contexto";

const STATUS: Record<string, [string, "ok" | "erro" | "aviso" | "info"]> = {
  success: ["validado", "ok"], produced_unchecked: ["produzido sem validação", "aviso"],
  awaiting_user_choice: ["aguardando sua decisão", "aviso"], failed: ["falhou", "erro"], cancelled: ["cancelado", "neutro" as any],
  policy_blocked: ["bloqueado pela política", "erro"], review_required: ["revisão necessária", "aviso"],
  validation_failed: ["validação reprovou", "erro"],
};

export function rotuloStatus(s?: string) {
  const [t, tipo] = STATUS[s ?? ""] ?? [s ?? "—", "info"];
  return <Selo tipo={tipo}>{t}</Selo>;
}

export default function Resultado({ doc, id }: { doc: any; id?: string }) {
  const { irPara } = useAlfred();
  if (!doc) return null;
  const r = doc.result ?? doc;
  const escolha = r.user_choice_request ?? doc.choice_prompt;
  return (
    <Cartao titulo={<>Resultado {rotuloStatus(r.status)}</>} id={id ?? "resultado"}>
      <Kv itens={[
        ["request_id", <code>{r.request_id}</code>],
        ["Fonte", r.source ? `${r.source}${r.model ? ` · ${r.model}` : ""}` : "—"],
        ["Validação", `${r.valid ? "válido" : "não validado"} (${r.validation_level ?? "—"})`],
        ["Tentativas", `${r.attempts ?? 0} (frontier ${r.frontier_attempts ?? 0} · local ${r.local_attempts ?? 0})`],
        ["Custo", fmtCusto(r.cost_usd)],
        ["Duração", fmtDur(r.duration_ms)],
        ...(doc.preset ? [["Preset", doc.preset] as [string, string]] : []),
        ...(r.parent_request_id ? [["Pedido pai", <code>{r.parent_request_id}</code>] as [string, any]] : []),
      ]} />
      {r.status === "produced_unchecked" && <Faixa>Saída sem validação: confira antes de usar.</Faixa>}
      {r.status === "awaiting_user_choice" && escolha && (
        <Faixa>
          {r.refusal_presentation ?? "O provedor recusou."} Nenhuma nova geração acontece antes da sua escolha.{" "}
          <button onClick={() => irPara("decisoes", { choice: escolha.choice_id })} data-testid="ir-decidir">Decidir</button>
        </Faixa>
      )}
      {(r.output ?? doc.tool_result) && <><h4>Saída</h4><pre className="json saida" data-testid="saida">{doc.tool_result ?? r.output}</pre></>}
      {(r.errors ?? []).length > 0 && (
        <><h4>Erros</h4><ul>{r.errors.map((e: any, i: number) => <li key={i}><code>{e.code}</code> {e.message_sanitized}</li>)}</ul></>
      )}
      {(r.validation_errors ?? []).length > 0 && (
        <><h4>Validação</h4><ul>{r.validation_errors.map((e: any, i: number) => <li key={i}>{typeof e === "string" ? e : e.message ?? JSON.stringify(e)}</li>)}</ul></>
      )}
      {(r.attempt_log ?? []).length > 0 && (
        <>
          <h4>Tentativas</h4>
          <table className="tabela"><thead><tr><th>#</th><th>Fonte</th><th>Modelo</th><th>Resultado</th><th>Erro</th><th>Duração</th></tr></thead>
            <tbody>{r.attempt_log.map((a: any, i: number) => (
              <tr key={i}><td>{i + 1}</td><td>{a.source}</td><td>{a.model ?? "—"}</td><td>{a.outcome}</td><td>{a.error_code ?? "—"}</td><td>{fmtDur(a.duration_ms)}</td></tr>
            ))}</tbody></table>
        </>
      )}
      {(r.install_suggestions ?? []).length > 0 && (
        <><h4>Sugestões (não executadas)</h4><ul>{r.install_suggestions.map((s: string) => <li key={s}><code>{s}</code></li>)}</ul></>
      )}
      {doc.prova && (
        <>
          <h4>Prova no sandbox</h4>
          <Kv itens={[["Estado", doc.prova.estado], ["Política", doc.prova.politica],
            ...(doc.prova.execucao ? [["Execução", doc.prova.execucao.estado] as [string, string]] : [])]} />
          {doc.prova.saida && <pre className="json">{doc.prova.saida}</pre>}
          {doc.prova.execucao?.stdout && <pre className="json">{doc.prova.execucao.stdout}</pre>}
        </>
      )}
      <details><summary>JSON completo</summary><Json valor={doc} /></details>
    </Cartao>
  );
}
