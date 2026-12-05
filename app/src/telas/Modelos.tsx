import { fmtData } from "../api";
import { Carregando, Cartao, Comando, Erro, Faixa, Kv, OkNao, Pagina, Selo, Vazio } from "../componentes";
import { useAlfred, useRota } from "../contexto";

export default function Modelos() {
  const { provedores, recarregar } = useAlfred();
  const res = useRota<any>("/v1/harness/reservas");
  const diag = useRota<any>("/v1/harness/diagnostico");
  const r = res.dados;
  return (
    <Pagina titulo="Modelos, runtimes e hardware" sub="Por que o fallback usou (ou não) um modelo e se ele cabe na memória — tamanho em disco não basta."
      acoes={<button className="sec" onClick={() => { res.carregar(); diag.carregar(); recarregar(); }}>Atualizar inventário</button>}>
      <Cartao titulo="Runtimes e modelos" id="runtimes">
        {!provedores ? <Carregando /> : !(provedores.runtimes ?? []).length ? <Vazio>Nenhum runtime configurado.</Vazio> : (
          <table className="tabela"><thead><tr><th>Runtime</th><th>Endereço</th><th>Estado</th><th>Modelos</th></tr></thead>
            <tbody>{provedores.runtimes.map((rt: any) => (
              <tr key={rt.endpoint_id}><td>{rt.runtime} <code>{rt.endpoint_id}</code></td><td><code>{rt.base_url}</code></td>
                <td><OkNao ok={rt.disponivel} sim="no ar" nao="fora do ar" /></td>
                <td>{(rt.modelos ?? []).map((m: any) => (
                  <div key={m.model_id}>{m.model_id} <Selo>{m.quantization ?? "quantização ?"}</Selo>
                    {m.context_tokens && <Selo>{m.context_tokens} tokens</Selo>}
                    {m.remoto ? <Selo tipo="aviso">remoto, não usado como fallback</Selo> : m.usado_no_fallback ? <Selo tipo="ok">fallback</Selo> : null}</div>
                ))}{!rt.disponivel && <span className="nota">{rt.erro ?? "indisponível"}</span>}</td></tr>
            ))}</tbody></table>
        )}
        <p className="nota">Classificador de recusa: {provedores?.classificador?.configurado ? `${provedores.classificador.model_id} em ${provedores.classificador.endpoint_id}` : "não configurado (só sinais estruturados e regras)"}</p>
      </Cartao>
      <Erro erro={res.erro} tentar={res.carregar} />
      {r && (
        <>
          <Cartao titulo="Hardware" id="hardware">
            <Kv itens={[["Tier", r.tier?.tier ?? "—"], ["Dispositivo", r.tier?.dispositivo ?? "—"], ["Utilizável", r.tier?.utilizavel_mib ? `${r.tier.utilizavel_mib} MiB` : "—"],
              ["Observado", fmtData(r.observado_em)]]} />
            {(r.tier?.avisos ?? []).concat(r.avisos ?? []).map((a: string) => <Faixa key={a} tipo="info">{a}</Faixa>)}
            <table className="tabela"><thead><tr><th>Dispositivo</th><th>Livre</th><th>Total</th><th>Reservado</th><th>Fonte</th></tr></thead>
              <tbody>{(r.dispositivos ?? []).map((d: any) => (
                <tr key={d.id}><td>{d.id}</td><td>{d.free_mib} MiB</td><td>{d.total_mib} MiB</td><td>{d.reservado_mib} MiB</td><td>{d.fonte}</td></tr>
              ))}</tbody></table>
            {!(r.dispositivos ?? []).some((d: any) => d.kind === "gpu") && <Faixa>GPU desconhecida (nvidia-smi ausente ou sem GPU): o fallback só usa CPU se permitido.</Faixa>}
          </Cartao>
          <Cartao titulo="Reservas ativas" id="reservas">
            {!(r.reservas ?? []).length ? <Vazio>Nenhuma reserva agora.</Vazio> : (
              <table className="tabela"><thead><tr><th>Modelo</th><th>Dispositivo</th><th>Memória</th><th>Expira</th></tr></thead>
                <tbody>{r.reservas.map((x: any, i: number) => <tr key={i}><td>{x.model}</td><td>{x.device_id}</td><td>{x.mib} MiB</td><td>em {Math.round(x.expira_em_s / 60)} min</td></tr>)}</tbody></table>
            )}
          </Cartao>
          {(r.rejeicoes ?? []).length > 0 && (
            <Cartao titulo="Por que não coube" id="rejeicoes">
              <ul>{r.rejeicoes.map((x: any, i: number) => <li key={i}><code>{x.modelo}</code>: {x.motivo}</li>)}</ul>
            </Cartao>
          )}
        </>
      )}
      {(diag.dados?.sugestoes ?? []).length > 0 && (
        <Cartao titulo="Sugestões de provisionamento (nunca executadas)">
          {diag.dados.sugestoes.map((s: string) => <Comando key={s} texto={s} />)}
        </Cartao>
      )}
    </Pagina>
  );
}
