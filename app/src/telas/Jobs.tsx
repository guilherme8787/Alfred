import { useEffect, useState } from "react";
import { api, fmtData, fmtDur, resultadoDe } from "../api";
import { Cartao, Pagina, Selo, Vazio } from "../componentes";
import { useAlfred } from "../contexto";
import Resultado from "./Resultado";

export default function Jobs() {
  const { jobs, recarregar, aviso, irPara, projetos, eventos } = useAlfred();
  const [aberto, setAberto] = useState<any>(null);
  const [projeto, setProjeto] = useState("");
  const [estado, setEstado] = useState("");
  const [turnos, setTurnos] = useState<any[]>([]);
  useEffect(() => {
    const q = [projeto && `projeto=${encodeURIComponent(projeto)}`, estado && `estado=${estado}`].filter(Boolean).join("&");
    api.get(`/v1/turnos${q ? `?${q}` : ""}`).then((r) => setTurnos(r.data ?? [])).catch(() => setTurnos([]));
  }, [projeto, estado, eventos.at(-1)?.em]);
  async function abrir(j: any) {
    if (j.request_id) {
      try {
        setAberto(await resultadoDe(j.request_id));
        return;
      } catch { /* ainda executando */ }
    }
    const r = await api.bruto("GET", `/v1/jobs/${j.id}`);
    setAberto(r.corpo);
  }
  async function cancelar(id: string) {
    try {
      await api.del(`/v1/jobs/${id}`);
      aviso("Cancelado");
      recarregar();
    } catch (e) {
      aviso((e as Error).message, "erro");
    }
  }
  return (
    <Pagina titulo="Jobs" sub="Trabalhos longos (tickets). Não sobrevivem a reinício do serviço; o resultado do harness sim (abra pelo Histórico)."
      acoes={<button className="sec" onClick={recarregar}>Atualizar</button>}>
      <Cartao titulo="Turnos das conversas" id="lista-turnos" acoes={<div className="filtros">
        <select value={projeto} onChange={(e) => setProjeto(e.target.value)} aria-label="Projeto" data-testid="jobs-projeto">
          <option value="">todos os projetos</option><option value="avulsas">Avulsas</option>
          {projetos.map((p) => <option key={p.id} value={p.id}>{p.nome}</option>)}
        </select>
        <select value={estado} onChange={(e) => setEstado(e.target.value)} aria-label="Estado">
          <option value="">qualquer estado</option>
          {["executando", "aguardando_decisao", "aguardando_aprovacao", "concluido", "falhou", "cancelado"].map((x) => <option key={x}>{x}</option>)}
        </select></div>}>
        {!turnos.length ? <Vazio>Nenhum turno com esses filtros.</Vazio> : (
          <table className="tabela"><thead><tr><th>Atualizado</th><th>Projeto</th><th>Conversa</th><th>Turno</th><th>Estado</th><th>Duração</th></tr></thead>
            <tbody>{turnos.map((t) => (
              <tr key={t.id}><td>{fmtData(t.atualizado)}</td><td>{t.projeto_nome ?? "Avulsas"}</td>
                <td><button className="link" onClick={() => irPara("conversa", { id: t.conversa_id })}>{t.conversa_titulo || t.conversa_id}</button></td>
                <td className="corta" title={t.pedido}>{t.n}. {t.pedido}</td>
                <td><Selo tipo={t.estado === "falhou" ? "erro" : t.estado === "concluido" ? "ok" : t.estado.startsWith("aguardando") ? "aviso" : "info"}>{t.estado}</Selo></td>
                <td>{fmtDur(t.dur_ms)}</td></tr>))}</tbody></table>
        )}
      </Cartao>
      <Cartao titulo="Tickets da API" id="lista-jobs">
        {!jobs.length ? <Vazio>Nenhum ticket.</Vazio> : (
          <table className="tabela"><thead><tr><th>Criado</th><th>Rota</th><th>request_id</th><th>Estado</th><th>Fase</th><th>Decorrido</th><th /></tr></thead>
            <tbody>{jobs.map((j) => (
              <tr key={j.id}>
                <td>{fmtData(j.criado)}</td><td>{j.rota}</td><td><code>{j.request_id ?? "—"}</code></td>
                <td>{j.status === "executando" ? <Selo tipo="info">executando</Selo> : j.status === "cancelado" ? <Selo>cancelado</Selo> : j.ok ? <Selo tipo="ok">pronto</Selo> : <Selo tipo="erro">pronto com erro</Selo>}</td>
                <td>{j.fase ? `${j.fase}${j.tentativas ? ` · ${j.tentativas}` : ""}` : "—"}</td>
                <td>{fmtDur(j.decorrido_ms)}</td>
                <td className="acoes">
                  <button className="sec pequeno" onClick={() => abrir(j)}>Abrir</button>
                  {j.status === "executando" && <button className="perigo pequeno" onClick={() => cancelar(j.id)}>Cancelar</button>}
                </td>
              </tr>
            ))}</tbody></table>
        )}
      </Cartao>
      {aberto && (aberto.object === "alfred.job" ? <Cartao titulo="Ainda executando"><pre className="json">{JSON.stringify(aberto, null, 2)}</pre></Cartao> :
        <>
          <Resultado doc={aberto} />
          {aberto.result?.status === "awaiting_user_choice" && <button onClick={() => irPara("decisoes")}>Ir para a decisão</button>}
        </>)}
    </Pagina>
  );
}
