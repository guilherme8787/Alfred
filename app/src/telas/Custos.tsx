import { useState } from "react";
import { fmtCusto, somar } from "../api";
import { Cartao, Erro, Faixa, Kv, Pagina, Vazio } from "../componentes";
import { useAlfred, useRota } from "../contexto";

export default function Custos() {
  const { diario, config } = useAlfred();
  const [desde, setDesde] = useState("");
  const [ate, setAte] = useState("");
  const q = new URLSearchParams();
  if (desde) q.set("desde", String(Date.parse(desde) / 1000));
  if (ate) q.set("ate", String(Date.parse(ate) / 1000 + 86399));
  const tel = useRota<any>(`/v1/harness/telemetria${q.toString() ? `?${q}` : ""}`);
  const orc = useRota<any>("/v1/harness/orcamento");
  const h = somar(tel.dados?.historico);
  const proc = tel.dados?.processo;
  const porProv: any[] = tel.dados?.historico ?? [];
  return (
    <Pagina titulo="Custos e telemetria" sub='Nunca "US$ 0,00" para o que é desconhecido: o total vira "≥" e mostra quantas chamadas vieram sem custo.'>
      {config?.app?.orcamento_pulado && <Faixa>Sem teto diário: o onboarding foi pulado. Defina um em Configurações.</Faixa>}
      <Cartao titulo="Período" acoes={<button className="sec pequeno" onClick={tel.carregar}>Atualizar</button>}>
        <div className="filtros">
          <label>de <input type="date" value={desde} onChange={(e) => setDesde(e.target.value)} /></label>
          <label>até <input type="date" value={ate} onChange={(e) => setAte(e.target.value)} /></label>
        </div>
      </Cartao>
      <Erro erro={tel.erro} />
      <div className="grade-cartoes">
        <Cartao titulo="Histórico no período" id="custo-historico">
          {h ? <><p className="numero">{fmtCusto(h.custo_usd ?? null, h.custo_usd_conhecido, h.chamadas_sem_custo)}</p>
            <Kv itens={[["Chamadas", h.chamadas], ["Falhas", h.falhas], ["Sem custo", h.chamadas_sem_custo]]} /></> :
            <Vazio>Histórico desligado: só os contadores do processo.</Vazio>}
        </Cartao>
        <Cartao titulo="Este processo" id="custo-processo">
          {proc && <><p className="numero">{fmtCusto(proc.custo_usd, proc.custo_usd_conhecido, proc.chamadas_sem_custo)}</p>
            <Kv itens={[["Chamadas", proc.chamadas], ["Falhas", proc.falhas], ["Em voo", proc.em_voo]]} /></>}
        </Cartao>
        <Cartao titulo="Hoje (teto diário)" id="custo-diario">
          {diario && <><p className="numero">{fmtCusto(diario.custo_usd, diario.custo_usd_conhecido, diario.chamadas_sem_custo)}</p>
            <Kv itens={[["Chamadas", diario.chamadas], ["Teto", diario.sem_teto ? "sem teto" : `${diario.limite_usd ?? "—"} US$ · ${diario.limite_chamadas ?? "—"} chamadas`],
              ["Uso", diario.percentual === null ? "—" : `${diario.percentual}%`]]} />
            {diario.percentual >= 80 && <Faixa tipo={diario.bloqueado ? "erro" : "aviso"}>{diario.bloqueado ? "Teto atingido: novas chamadas bloqueadas." : "Acima de 80% do teto."}</Faixa>}</>}
        </Cartao>
      </div>
      {porProv.length > 0 && (
        <Cartao titulo="Por rota e provedor" id="custo-por-provedor">
          <table className="tabela"><thead><tr><th>Rota</th><th>Provedor</th><th>Chamadas</th><th>Falhas</th><th>Custo</th><th>Duração média</th></tr></thead>
            <tbody>{porProv.map((p: any) => <tr key={p.rota + p.provedor}><td>{p.rota}</td><td>{p.provedor}</td><td>{p.chamadas}</td><td>{p.falhas}</td>
              <td>{fmtCusto(p.custo_usd ?? null, p.custo_usd_conhecido, p.chamadas_sem_custo)}</td><td>{p.dur_media_ms} ms</td></tr>)}</tbody></table>
        </Cartao>
      )}
      <Cartao titulo="Orçamento por conversa" id="custo-conversas">
        {!(orc.dados?.data ?? []).length ? <Vazio>Nenhuma conversa com orçamento registrado.</Vazio> : (
          <table className="tabela"><thead><tr><th>Conversa</th><th>Chamadas</th><th>Custo</th><th>Restante</th></tr></thead>
            <tbody>{orc.dados.data.map((c: any) => (
              <tr key={c.conversa}><td>{c.conversa}</td><td>{c.chamadas?.usadas}/{c.chamadas?.maximo}</td>
                <td>{fmtCusto(c.custo_usd ?? null, c.custo_usd_conhecido, c.chamadas_sem_custo)}</td><td>{Math.max(0, (c.chamadas?.maximo ?? 0) - (c.chamadas?.usadas ?? 0))} chamada(s)</td></tr>
            ))}</tbody></table>
        )}
      </Cartao>
      {tel.dados?.harness && (
        <Cartao titulo="Contadores do harness"><details><summary>ver</summary><pre className="json">{JSON.stringify(tel.dados.harness, null, 2)}</pre></details></Cartao>
      )}
    </Pagina>
  );
}
