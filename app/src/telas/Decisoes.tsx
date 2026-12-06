// Caixa de decisões: recusas (escolha explícita) e aumento do teto diário (G25).
import { useEffect, useState } from "react";
import { api, fmtCusto, fmtData, novoId } from "../api";
import { Carregando, Cartao, Erro, Faixa, Kv, Modal, Pagina, Selo, Vazio } from "../componentes";
import { useAlfred } from "../contexto";
import Resultado from "./Resultado";

function Decisao({ id, fechar }: { id: string; fechar: () => void }) {
  const { irPara, recarregar, aviso, diario } = useAlfred();
  const [doc, setDoc] = useState<any>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [alvo, setAlvo] = useState<string>("");
  const [confirmado, setConfirmado] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [resultado, setResultado] = useState<any>(null);

  const carregar = async () => {
    try {
      setDoc(await api.get(`/v1/harness/escolhas/${id}`));
    } catch (e) {
      setErro((e as Error).message);
    }
  };
  useEffect(() => { carregar(); }, [id]);

  const destino = doc?.destinos?.find((d: any) => d.target_id === alvo);
  const precisaConfirmar = !!destino?.external_send;
  const bloqueadoOrc = !!diario?.bloqueado;

  async function decidir(action: string) {
    setEnviando(true);
    setErro(null);
    try {
      const corpo: any = { action };
      if (action === "consult_other") corpo.selected_target = alvo;
      const r = await api.post(`/v1/harness/escolhas/${id}`, corpo);
      if (action === "rephrase") {
        aviso("Decisão encerrada; a pergunta foi para Nova consulta");
        irPara("nova", { pergunta: doc?.pergunta ?? "" });
      } else {
        setResultado(r);
        aviso(action === "stop" ? "Decisão encerrada" : "Consulta filha concluída");
      }
      recarregar();
    } catch (e) {
      setErro((e as Error).message);
      carregar();
    } finally {
      setEnviando(false);
    }
  }

  async function cancelarDecisao() {
    try {
      await api.del(`/v1/harness/escolhas/${id}`);
      aviso("Decisão cancelada; nada foi enviado");
      recarregar();
      fechar();
    } catch (e) {
      setErro((e as Error).message);
    }
  }

  if (!doc) return erro ? <Erro erro={erro} /> : <Carregando />;
  return (
    <Cartao titulo={<>Decisão <code>{id.slice(0, 15)}…</code> <Selo tipo="aviso">{doc.sinal === "detected" ? "recusa detectada" : "possível recusa (incerta)"}</Selo></>} id="decisao-aberta">
      <Faixa tipo="info">A recusa não implica que a pergunta seja indevida. Nova consulta só com sua escolha explícita; restrições e permissões são preservadas.</Faixa>
      <Kv itens={[["Provedor", doc.provedor], ["Pedido", <code>{doc.pedido_pai}</code>], ["Estado", doc.estado],
        ["O que o provedor disse", doc.resumo_recusa], ["Expira", "nunca (decisões pendentes não expiram)"]]} />
      {doc.pergunta && <><h4>Pergunta</h4><pre className="json">{doc.pergunta}</pre></>}
      <Erro erro={erro} />
      {doc.estado === "pending" && !resultado && (
        <>
          <h4>Consultar outra IA</h4>
          {!doc.destinos?.length && <p className="nota">Nenhum destino configurado (Configurações → harness → destinos). Encerrar e Reformular continuam disponíveis.</p>}
          {bloqueadoOrc && <Faixa tipo="erro">Teto diário atingido: consultar outra IA está bloqueado até aumentar o teto (abaixo).</Faixa>}
          {(doc.destinos ?? []).map((d: any) => (
            <label key={d.target_id} className="opcao">
              <input type="radio" name="alvo" checked={alvo === d.target_id} disabled={bloqueadoOrc}
                onChange={() => { setAlvo(d.target_id); setConfirmado(false); }} data-testid={`alvo-${d.target_id}`} />
              <span>{d.label} {d.external_send ? <Selo tipo="aviso">envia para fora</Selo> : <Selo tipo="ok">local</Selo>}{" "}
                <Selo>{d.cost_known ? fmtCusto(d.cost_usd) : "custo desconhecido"}</Selo></span>
            </label>
          ))}
          {precisaConfirmar && (
            <label className="opcao confirmar">
              <input type="checkbox" checked={confirmado} onChange={(e) => setConfirmado(e.target.checked)} data-testid="confirmar-externo" />
              <span>Entendo que a pergunta e o contexto serão enviados para <strong>{destino.label}</strong>, fora desta máquina{destino.cost_known ? "" : ", com custo desconhecido"}.</span>
            </label>
          )}
          <div className="rodape-passo">
            <button className="sec" onClick={() => decidir("stop")} disabled={enviando} data-testid="encerrar">Encerrar</button>
            <button className="sec" onClick={() => decidir("rephrase")} disabled={enviando} data-testid="reformular">Reformular</button>
            <button onClick={() => decidir("consult_other")} disabled={enviando || !alvo || bloqueadoOrc || (precisaConfirmar && !confirmado)} data-testid="consultar-outra">
              Consultar outra IA
            </button>
            <button className="link" onClick={cancelarDecisao}>Cancelar decisão</button>
          </div>
        </>
      )}
      {(resultado || doc.resultado) && <Resultado doc={resultado ?? doc.resultado} id="resultado-decisao" />}
    </Cartao>
  );
}

function AumentoTeto() {
  const { diario, recarregar, aviso } = useAlfred();
  const [aberto, setAberto] = useState(false);
  const [usd, setUsd] = useState("");
  const [chamadas, setChamadas] = useState("");
  const [motivo, setMotivo] = useState("");
  const [erro, setErro] = useState<string | null>(null);
  if (!diario) return null;
  const alerta = diario.bloqueado || (diario.percentual ?? 0) >= 80;
  async function enviar() {
    setErro(null);
    const n = (s: string) => (s.trim() ? Number(s.replace(",", ".")) : null);
    try {
      await api.post("/v1/harness/orcamento-diario/aumento", { limite_usd: n(usd), limite_chamadas: n(chamadas) === null ? null : Math.floor(n(chamadas)!), motivo });
      aviso("Teto diário aumentado (registrado na auditoria)");
      setAberto(false);
      recarregar();
    } catch (e) {
      setErro((e as Error).message);
    }
  }
  return (
    <Cartao titulo={<>Orçamento diário {diario.bloqueado ? <Selo tipo="erro">100% — bloqueado</Selo> : alerta ? <Selo tipo="aviso">{diario.percentual}%</Selo> : null}</>} id="decisao-teto">
      <Kv itens={[["Hoje", `${diario.chamadas} chamada(s) · ${fmtCusto(diario.custo_usd, diario.custo_usd_conhecido, diario.chamadas_sem_custo)}`],
        ["Teto", diario.sem_teto ? "sem teto" : `${diario.limite_usd ?? "—"} US$ · ${diario.limite_chamadas ?? "—"} chamadas`]]} />
      {diario.sem_teto ? <p className="nota">Sem teto: nada a aumentar. Defina um teto em Configurações.</p> :
        <button className={alerta ? "" : "sec"} onClick={() => setAberto(true)} data-testid="aumentar-teto">Aumentar teto</button>}
      {(diario.auditoria ?? []).length > 0 && (
        <details><summary>Aumentos anteriores</summary>
          <ul>{diario.auditoria.map((a: any, i: number) => <li key={i}>{fmtData(a.em)} — {JSON.stringify(a.antes)} → {JSON.stringify(a.depois)}: {a.motivo}</li>)}</ul>
        </details>
      )}
      <Modal titulo="Aumentar o teto diário" aberto={aberto} fechar={() => setAberto(false)}
        rodape={<><button className="sec" onClick={() => setAberto(false)}>Cancelar</button><button onClick={enviar} disabled={!motivo.trim()}>Aumentar</button></>}>
        <div className="grade2">
          <label>Novo teto em US$<input value={usd} onChange={(e) => setUsd(e.target.value)} placeholder={String(diario.limite_usd ?? "")} /></label>
          <label>Novo teto em chamadas<input value={chamadas} onChange={(e) => setChamadas(e.target.value)} placeholder={String(diario.limite_chamadas ?? "")} /></label>
        </div>
        <label>Motivo (fica na auditoria)<input value={motivo} onChange={(e) => setMotivo(e.target.value)} /></label>
        <Erro erro={erro} />
      </Modal>
    </Cartao>
  );
}

function Aprovacoes() {
  const { aprovacoes, irPara, recarregarLateral, aviso } = useAlfred();
  const [erro, setErro] = useState<string | null>(null);
  const decidir = async (a: any, decisao: string) => {
    setErro(null);
    try { await api.post(`/v1/aprovacoes/${a.id}`, { decisao, command_id: novoId("apr") }); aviso("Decisão registrada"); recarregarLateral(); }
    catch (e) { setErro((e as Error).message); }
  };
  return (
    <Cartao titulo={`Aprovações do agente (${aprovacoes.length})`} id="lista-aprovacoes">
      {!aprovacoes.length ? <Vazio>Nenhuma aprovação pendente.</Vazio> : (
        <table className="tabela"><thead><tr><th>Criada</th><th>Ação</th><th>Resumo</th><th /></tr></thead>
          <tbody>{aprovacoes.map((a) => (
            <tr key={a.id}><td>{fmtData(a.criado)}</td><td><Selo tipo="aviso">{a.acao}</Selo></td><td>{a.resumo}</td>
              <td className="acoes">
                <button className="pequeno" onClick={() => decidir(a, "aprovar_uma_vez")}>Aprovar uma vez</button>
                {a.duravel_permitido && <button className="sec pequeno" onClick={() => decidir(a, "aprovar_conversa")}>Nesta conversa</button>}
                <button className="sec pequeno" onClick={() => decidir(a, "recusar")}>Recusar</button>
                <button className="link" onClick={() => irPara("conversa", { id: a.conversa_id })}>abrir conversa</button>
              </td></tr>))}</tbody></table>
      )}
      <Erro erro={erro} />
    </Cartao>
  );
}

export default function Decisoes() {
  const { decisoes, params, irPara, eventos } = useAlfred();
  const [aberta, setAberta] = useState<string | null>(params.choice ?? null);
  const [daConversa, setDaConversa] = useState<Record<string, string>>({});
  useEffect(() => { if (params.choice) setAberta(params.choice); }, [params.choice]);
  useEffect(() => {
    api.get("/v1/turnos?estado=aguardando_decisao").then((r) => setDaConversa(Object.fromEntries((r.data ?? []).filter((t: any) => t.choice_id).map((t: any) => [t.choice_id, t.conversa_id])))).catch(() => null);
  }, [decisoes.length, eventos.at(-1)?.em]);
  return (
    <Pagina titulo="Caixa de decisões" sub="Recusas aguardando sua escolha, aprovações do agente e aumento de teto. Decisões pendentes não expiram; as de conversas também aparecem inline.">
      <Aprovacoes />
      <AumentoTeto />
      <Cartao titulo={`Recusas pendentes (${decisoes.length})`} id="lista-decisoes">
        {!decisoes.length ? <Vazio>Nenhuma decisão pendente.</Vazio> : (
          <table className="tabela"><thead><tr><th>Criada</th><th>Provedor</th><th>Sinal</th><th>Resumo</th><th>Destinos</th><th /></tr></thead>
            <tbody>{decisoes.map((d) => (
              <tr key={d.choice_id} className={aberta === d.choice_id ? "selecionada" : ""}>
                <td>{fmtData(d.criada_em)}</td><td>{d.provedor}</td>
                <td>{d.sinal === "detected" ? <Selo tipo="aviso">detectada</Selo> : <Selo>incerta</Selo>}</td>
                <td>{d.resumo_recusa}</td><td>{d.destinos.length}</td>
                <td className="acoes"><button className="pequeno" onClick={() => setAberta(d.choice_id)} data-testid="abrir-decisao">Abrir</button>
                  {daConversa[d.choice_id] && <button className="link" onClick={() => irPara("conversa", { id: daConversa[d.choice_id] })}>abrir conversa</button>}</td>
              </tr>
            ))}</tbody></table>
        )}
      </Cartao>
      {aberta && <Decisao key={aberta} id={aberta} fechar={() => setAberta(null)} />}
    </Pagina>
  );
}
