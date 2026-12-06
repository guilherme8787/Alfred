import { fmtCusto, MODOS, somar } from "../api";
import { Cartao, Faixa, Kv, Pagina, Selo, Vazio } from "../componentes";
import { estadoLocal, useAlfred, useRota } from "../contexto";

export default function VisaoGeral() {
  const { saude, decisoes, jobs, config, provedores, diario, irPara, degradacoes } = useAlfred();
  const tel = useRota<any>("/v1/harness/telemetria", [decisoes.length, jobs.length]);
  const h = somar(tel.dados?.historico);
  const executando = jobs.filter((j) => j.status === "executando");
  const local = estadoLocal(provedores);  // lacuna 19: a mesma fonte do cartão e da linha "Modelo local"
  const semRuntime = !local.disponivel;
  return (
    <Pagina titulo="Visão geral" acoes={<button onClick={() => irPara("nova")} data-testid="atalho-nova">Nova consulta</button>}>
      <div className="grade-cartoes">
        <Cartao titulo="Custo (histórico)" id="cartao-custo">
          {h ? <p className="numero">{fmtCusto(h.custo_usd ?? null, h.custo_usd_conhecido, h.chamadas_sem_custo)}</p> : <p className="numero">—</p>}
          <p className="nota">{h ? `${h.chamadas ?? 0} chamada(s) · ${h.falhas ?? 0} falha(s)` : "histórico indisponível"}</p>
          <button className="link" onClick={() => irPara("custos")}>abrir custos</button>
        </Cartao>
        <Cartao titulo="Hoje" id="cartao-hoje">
          {diario ? <>
            <p className="numero">{fmtCusto(diario.custo_usd, diario.custo_usd_conhecido, diario.chamadas_sem_custo)}</p>
            <p className="nota">{diario.chamadas} chamada(s) · {diario.sem_teto ? <Selo tipo="aviso">sem teto</Selo> : `${diario.percentual}% do teto`}</p>
          </> : "—"}
        </Cartao>
        <Cartao titulo="Decisões" id="cartao-decisoes">
          <p className="numero">{decisoes.length}</p>
          <button className="link" onClick={() => irPara("decisoes")}>abrir caixa</button>
        </Cartao>
        <Cartao titulo="Jobs em andamento" id="cartao-jobs">
          <p className="numero">{executando.length}</p>
          <button className="link" onClick={() => irPara("jobs")}>abrir jobs</button>
        </Cartao>
        <Cartao titulo="Modo" id="cartao-modo">
          <p className="numero">{config?.modo ?? "—"}</p>
          <p className="nota">{MODOS[config?.modo ?? ""]}</p>
        </Cartao>
        <Cartao titulo="Fallback local" id="cartao-fallback">
          {semRuntime ? <><Selo tipo="erro">indisponível</Selo><p className="nota">Sem modelo local no ar.</p><button className="link" onClick={() => irPara("modelos")}>ver modelos</button></> :
            <><Selo tipo="ok">disponível</Selo><p className="nota">{local.modelos.join(", ")}</p></>}
        </Cartao>
      </div>
      <Cartao titulo="Serviço local">
        {saude ? <Kv itens={[["Versão", saude.versao], ["Claude CLI", saude.claude], ["Codex CLI", saude.codex],
          ["Modelo local (fallback)", local.disponivel ? `disponível: ${local.modelos.slice(0, 3).join(", ")}` : `indisponível — ${local.motivo}`],
          ["Ollama da API compatível (--ollama)", saude.ollama],
          ["Em voo", saude.em_voo], ["Tickets", saude.tickets], ["Desde", `${Math.round((saude.uptime_s ?? 0) / 60)} min`]]} /> : <Vazio>Sem dados.</Vazio>}
        {degradacoes.length === 0 && <Faixa tipo="ok">Tudo pronto.</Faixa>}
        <button className="link" onClick={() => irPara("diagnostico")}>abrir diagnóstico</button>
      </Cartao>
    </Pagina>
  );
}
