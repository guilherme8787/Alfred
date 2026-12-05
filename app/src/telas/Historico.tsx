// Histórico completo local, filtros, conversa, resultado detalhado, comparação de execuções e exportação.
import { useMemo, useState } from "react";
import { api, fmtCusto, fmtData, fmtDur, ponte, resultadoDe } from "../api";
import { Carregando, Cartao, Erro, Faixa, Modal, Pagina, Selo, Vazio } from "../componentes";
import { useAlfred, useRota } from "../contexto";
import Resultado from "./Resultado";

function consulta(f: Record<string, string>) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(f)) if (v) q.set(k, v);
  q.set("limite", "200");
  return q.toString();
}

function Comparar({ ids }: { ids: string[] }) {
  const [docs, setDocs] = useState<any[] | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  useMemo(() => {
    Promise.all(ids.map((i) => resultadoDe(i)))
      .then(setDocs).catch((e) => setErro((e as Error).message));
  }, [ids.join(",")]);
  if (erro) return <Erro erro={erro} />;
  if (!docs) return <Carregando />;
  const linhas: [string, (d: any) => any][] = [
    ["Status", (d) => d.result?.status], ["Fonte", (d) => d.result?.source], ["Modelo", (d) => d.result?.model ?? "—"],
    ["Validação", (d) => `${d.result?.valid ? "válido" : "não"} (${d.result?.validation_level})`],
    ["Tentativas", (d) => d.result?.attempts], ["Custo", (d) => fmtCusto(d.result?.cost_usd)],
    ["Duração", (d) => fmtDur(d.result?.duration_ms)], ["Preset", (d) => d.preset ?? "—"],
    ["Erros", (d) => (d.result?.errors ?? []).map((e: any) => e.code).join(", ") || "—"],
  ];
  return (
    <div data-testid="comparacao">
      <table className="tabela comparar">
        <thead><tr><th /> {docs.map((d, i) => <th key={i}><code>{d.request_id ?? d.result?.request_id}</code></th>)}</tr></thead>
        <tbody>
          {linhas.map(([n, f]) => {
            const vals = docs.map((d) => String(f(d) ?? "—"));
            const difere = new Set(vals).size > 1;
            return <tr key={n} className={difere ? "difere" : ""}><td>{n}</td>{vals.map((v, i) => <td key={i}>{v}</td>)}</tr>;
          })}
          <tr><td>Saída</td>{docs.map((d, i) => <td key={i}><pre className="json pequeno">{d.tool_result ?? d.result?.output ?? "—"}</pre></td>)}</tr>
        </tbody>
      </table>
    </div>
  );
}

function BuscaGlobal() {
  const { irPara, projetos } = useAlfred();
  const [q, setQ] = useState("");
  const [tipos, setTipos] = useState("");
  const [projeto, setProjeto] = useState("");
  const [res, setRes] = useState<any[] | null>(null);
  const buscar = async () => {
    const p = new URLSearchParams({ q, limite: "50" });
    if (tipos) p.set("tipos", tipos);
    if (projeto) p.set("projeto", projeto);
    try { setRes((await api.get(`/v1/busca?${p}`)).data); } catch { setRes([]); }
  };
  return (
    <Cartao titulo="Busca global (FTS5 local)" id="busca-global-historico">
      <div className="filtros">
        <label>Termos<input value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === "Enter" && q.trim() && buscar()} data-testid="historico-busca" /></label>
        <label>Tipo<select value={tipos} onChange={(e) => setTipos(e.target.value)}>
          <option value="">tudo</option><option value="turno">conversas</option><option value="memoria">memória</option>
          <option value="trecho">fontes</option><option value="artefato">artefatos</option><option value="conversa,projeto">títulos</option></select></label>
        <label>Projeto<select value={projeto} onChange={(e) => setProjeto(e.target.value)}>
          <option value="">todos</option>{projetos.map((p) => <option key={p.id} value={p.id}>{p.nome}</option>)}</select></label>
        <button onClick={buscar} disabled={!q.trim()}>Buscar</button>
      </div>
      {res && (res.length === 0 ? <Vazio>Nada encontrado.</Vazio> : (
        <table className="tabela"><tbody>{res.map((r, i) => (
          <tr key={i}><td><Selo>{r.tipo}</Selo></td>
            <td>{r.conversa_id ? <button className="link" onClick={() => irPara("conversa", { id: r.conversa_id })}>{r.titulo || r.ref}</button>
              : r.tipo === "projeto" ? <button className="link" onClick={() => irPara("projeto", { id: r.ref })}>{r.titulo}</button> : r.titulo}</td>
            <td className="nota">{r.trecho}</td></tr>))}</tbody></table>
      ))}
    </Cartao>
  );
}

export default function Historico() {
  const { aviso, recarregar } = useAlfred();
  const [f, setF] = useState<Record<string, string>>({ conversa: "", rota: "", provedor: "", ok: "", desde: "", ate: "" });
  const [aplicado, setAplicado] = useState(f);
  const rota = `/v1/historico?${consulta({ ...aplicado, desde: aplicado.desde ? String(Date.parse(aplicado.desde) / 1000) : "", ate: aplicado.ate ? String(Date.parse(aplicado.ate) / 1000 + 86399) : "" })}`;
  const hist = useRota<any>(rota);
  const [aberto, setAberto] = useState<any>(null);
  const [marcados, setMarcados] = useState<string[]>([]);
  const [comparando, setComparando] = useState(false);
  const [apagar, setApagar] = useState<string | null>(null);
  const [confirmacao, setConfirmacao] = useState("");
  const linhas: any[] = hist.dados?.data ?? [];

  async function abrir(l: any) {
    if (l.rota === "/v1/harness/run" && l.id?.startsWith("harness-")) {
      try {
        setAberto({ tipo: "harness", doc: await resultadoDe(l.id.slice(8)) });
        return;
      } catch { /* sem resultado salvo: mostra a linha */ }
    }
    setAberto({ tipo: "linha", doc: l });
  }

  async function exportar() {
    const r = await api.get(`/v1/exportar?${consulta(aplicado)}`);
    await ponte().copiar(JSON.stringify(r, null, 2));
    aviso("Exportação (JSON) copiada para a área de transferência");
  }

  async function apagarConversa() {
    if (!apagar || confirmacao !== apagar) return;
    try {
      await api.del(`/v1/conversas/${encodeURIComponent(apagar)}`);
      aviso("Conversa apagada");
      setApagar(null);
      setConfirmacao("");
      hist.carregar();
      recarregar();
    } catch (e) {
      aviso((e as Error).message, "erro");
    }
  }

  const harnessIds = (l: any) => l.rota === "/v1/harness/run" && l.id?.startsWith("harness-") ? l.id.slice(8) : null;

  return (
    <Pagina titulo="Busca e histórico" sub="Busca em conversas, memória, fontes e artefatos; histórico completo de chamadas. Tudo fica nesta máquina."
      acoes={<><button className="sec" onClick={exportar}>Exportar JSON</button>
        <button disabled={marcados.length < 2} onClick={() => setComparando(true)} data-testid="comparar">Comparar ({marcados.length})</button></>}>
      <BuscaGlobal />
      <Cartao titulo="Filtros" id="filtros-historico">
        <div className="filtros">
          <input placeholder="conversa" value={f.conversa} onChange={(e) => setF({ ...f, conversa: e.target.value })} />
          <select value={f.rota} onChange={(e) => setF({ ...f, rota: e.target.value })}>
            <option value="">todas as rotas</option><option value="/v1/harness/run">harness</option>
            <option value="/v1/chat/completions">chat/completions</option><option value="/run">/run</option>
          </select>
          <input placeholder="provedor (ex.: harness:frontier_cli)" value={f.provedor} onChange={(e) => setF({ ...f, provedor: e.target.value })} />
          <select value={f.ok} onChange={(e) => setF({ ...f, ok: e.target.value })}>
            <option value="">ok e falhas</option><option value="1">só ok</option><option value="0">só falhas</option>
          </select>
          <label>de <input type="date" value={f.desde} onChange={(e) => setF({ ...f, desde: e.target.value })} /></label>
          <label>até <input type="date" value={f.ate} onChange={(e) => setF({ ...f, ate: e.target.value })} /></label>
          <button onClick={() => setAplicado(f)}>Filtrar</button>
        </div>
      </Cartao>
      <Erro erro={hist.erro} tentar={hist.carregar} />
      <Cartao id="lista-historico">
        {hist.carregando && !hist.dados ? <Carregando /> : !linhas.length ? <Vazio>Nada ainda (ou nada com esses filtros).</Vazio> : (
          <table className="tabela"><thead><tr><th /><th>Quando</th><th>Rota</th><th>Provedor</th><th>Conversa</th><th>Pedido</th><th>Estado</th><th>Custo</th><th>Duração</th><th /></tr></thead>
            <tbody>{linhas.map((l) => {
              const hid = harnessIds(l);
              return (
                <tr key={l.id}>
                  <td>{hid && <input type="checkbox" checked={marcados.includes(hid)} onChange={(e) => setMarcados(e.target.checked ? [...marcados, hid].slice(-4) : marcados.filter((x) => x !== hid))} aria-label="comparar" />}</td>
                  <td>{fmtData(l.criada)}</td><td>{l.rota}</td><td>{l.provedor}</td>
                  <td>{l.conversa_id ? <button className="link" onClick={() => { const n = { ...f, conversa: l.conversa_id }; setF(n); setAplicado(n); }}>{l.conversa_id}</button> : "—"}</td>
                  <td className="corta" title={l.entrada}>{l.entrada}</td>
                  <td>{l.ok ? <Selo tipo="ok">ok</Selo> : <Selo tipo="erro" titulo={l.erro}>falha</Selo>}</td>
                  <td>{fmtCusto(l.custo_usd)}</td><td>{fmtDur(l.dur_ms)}</td>
                  <td className="acoes"><button className="sec pequeno" onClick={() => abrir(l)}>Abrir</button>
                    {l.conversa_id && <button className="link" onClick={() => setApagar(l.conversa_id)}>apagar conversa</button>}</td>
                </tr>
              );
            })}</tbody></table>
        )}
      </Cartao>
      {aberto?.tipo === "harness" && <Resultado doc={aberto.doc} />}
      {aberto?.tipo === "linha" && (
        <Cartao titulo="Chamada">
          {aberto.doc.custo_usd === null && aberto.doc.ok && <Faixa tipo="info">Custo desconhecido (o provedor não informou ou a linha é antiga/migrada).</Faixa>}
          <pre className="json">{JSON.stringify(aberto.doc, null, 2)}</pre>
        </Cartao>
      )}
      <Modal titulo="Comparar execuções" aberto={comparando} fechar={() => setComparando(false)}>
        {comparando && <Comparar ids={marcados} />}
      </Modal>
      <Modal titulo="Apagar conversa" aberto={!!apagar} fechar={() => setApagar(null)}
        rodape={<><button className="sec" onClick={() => setApagar(null)}>Cancelar</button><button className="perigo" disabled={confirmacao !== apagar} onClick={apagarConversa}>Apagar</button></>}>
        <p>Isto apaga do histórico local todas as chamadas da conversa <code>{apagar}</code>. Faça um backup antes, se quiser.</p>
        <label>Digite o id da conversa para confirmar<input value={confirmacao} onChange={(e) => setConfirmacao(e.target.value)} /></label>
      </Modal>
    </Pagina>
  );
}
