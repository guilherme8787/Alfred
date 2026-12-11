// Contexto e memória (G32/D3): fatos e decisões com fonte, sempre visíveis, editáveis e apagáveis;
// segredos nunca entram. Escolha por projeto ou conversa avulsa; estado do índice por projeto.
import { useEffect, useState } from "react";
import { api, ErroApi, fmtData } from "../api";
import { Cartao, Erro, Pagina, Selo, Vazio } from "../componentes";
import { useAlfred } from "../contexto";

function fonteTexto(f: any): string {
  if (!f) return "";
  if (f.manual) return "registrada pelo usuário";
  if (f.extracao_local) return `sugerida por modelo local (turno ${f.turno})`;
  if (f.importacao) return `importação (${f.arquivo})`;
  const p = [f.turno ? `turno ${f.turno}` : "", f.papel ? `(${f.papel === "usuario" ? "usuário" : "Alfred"}${f.linha ? `, linha ${f.linha}` : ""})` : "",
    f.comando ? f.comando : "", f.choice_id ? "decisão após recusa" : "", f.editado ? "· editado" : "", f.redacoes ? `· ${f.redacoes} segredo(s) redigido(s)` : ""];
  return p.filter(Boolean).join(" ");
}

export default function Memoria() {
  const { projetos, conversas, params, aviso, irPara } = useAlfred();
  const [alvo, setAlvo] = useState<string>(params.projeto ? `p:${params.projeto}` : params.conversa ? `c:${params.conversa}` : projetos[0] ? `p:${projetos[0].id}` : "");
  const [itens, setItens] = useState<any[]>([]);
  const [novo, setNovo] = useState("");
  const [tipo, setTipo] = useState("fato");
  const [editando, setEditando] = useState<{ id: number; texto: string } | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [indice, setIndice] = useState<any>(null);
  const consulta = alvo === "global" ? "escopo=global" : alvo.startsWith("p:") ? `projeto=${alvo.slice(2)}` : alvo.startsWith("c:") ? `conversa=${alvo.slice(2)}` : "";
  const carregar = async () => {
    if (!consulta) { setItens([]); return; }
    try { setItens((await api.get(`/v1/memoria?${consulta}`)).data); } catch (e) { setErro((e as ErroApi).message); }
    if (alvo.startsWith("p:")) api.get(`/v1/projetos/${alvo.slice(2)}/indice`).then(setIndice).catch(() => setIndice(null)); else setIndice(null);
  };
  useEffect(() => { carregar(); }, [alvo]); // eslint-disable-line react-hooks/exhaustive-deps
  const avulsas = conversas.filter((c) => !c.projeto_id);
  const criar = async () => {
    setErro(null);
    try {
      await api.post("/v1/memoria", { ...(alvo === "global" ? { escopo: "global" } : alvo.startsWith("p:") ? { projeto_id: alvo.slice(2) } : { conversa_id: alvo.slice(2) }), tipo, texto: novo });
      setNovo(""); aviso("Memória gravada"); carregar();
    } catch (e) { setErro((e as ErroApi).message); }
  };
  const resolver = async (id: number, acao: string) => {
    setErro(null);
    try { await api.post(`/v1/memoria/${id}/resolver`, { acao }); aviso("Conflito resolvido"); carregar(); }
    catch (e) { setErro((e as ErroApi).message); }
  };
  return (
    <Pagina titulo="Contexto e memória" sub="Fatos e decisões com fonte. Entram no contexto das conversas do mesmo projeto; apagar tira do contexto na hora.">
      <Cartao>
        <label>Escopo
          <select value={alvo} onChange={(e) => setAlvo(e.target.value)} data-testid="mem-escopo">
            <option value="">— escolha —</option>
            <option value="global">Global: compartilhada entre conversas habilitadas</option>
            {projetos.map((p) => <option key={p.id} value={`p:${p.id}`}>Projeto: {p.nome}</option>)}
            {avulsas.map((c) => <option key={c.id} value={`c:${c.id}`}>Avulsa: {c.titulo || c.id}</option>)}
          </select>
        </label>
        {alvo && <div className="acoes">
          <select value={tipo} onChange={(e) => setTipo(e.target.value)} aria-label="Tipo"><option value="fato">fato</option><option value="decisao">decisão</option></select>
          <input style={{ flex: 1 }} value={novo} onChange={(e) => setNovo(e.target.value)} placeholder="Ex.: o deploy é sempre às sextas" data-testid="mem-novo" />
          <button onClick={criar} disabled={!novo.trim()} data-testid="mem-gravar">Gravar</button>
        </div>}
        <Erro erro={erro} />
      </Cartao>
      <Cartao titulo={`Memória (${itens.length})`} id="mem-lista">
        {!alvo ? <Vazio>Escolha um projeto ou conversa.</Vazio> : itens.length === 0 ? <Vazio>Nada gravado ainda. Linhas como "Decisão: …" nas conversas e os comandos /lembrar e /decisao gravam aqui.</Vazio> : (
          <table className="tabela"><tbody>{itens.map((m) => (
            <tr key={m.id}>
              <td style={{ width: 80 }}><Selo tipo={m.tipo === "decisao" ? "info" : "neutro"}>{m.tipo === "decisao" ? "decisão" : m.tipo}</Selo> <span className="nota">#{m.id}</span></td>
              <td>{editando?.id === m.id
                ? <div className="acoes"><input style={{ flex: 1 }} value={editando?.texto ?? ""} onChange={(e) => setEditando({ id: m.id, texto: e.target.value })} />
                  <button className="pequeno" onClick={async () => { try { await api.put(`/v1/memoria/${m.id}`, { texto: editando?.texto ?? "" }); setEditando(null); carregar(); } catch (e) { setErro((e as ErroApi).message); } }}>Salvar</button></div>
                : <>{m.texto}{m.estado === "conflito" && <div className="nota">Possível conflito com memória #{m.conflito_com}; não entra no contexto até resolução.</div>}{m.estado === "substituido" && <div className="nota">Substituída; não entra no contexto.</div>}<div className="nota">fonte: {fonteTexto(m.fonte)} · {fmtData(m.atualizado)}
                  {m.fonte?.conversa_id && <> · <button className="link" onClick={() => irPara("conversa", { id: m.fonte.conversa_id })}>abrir conversa</button></>}</div></>}</td>
              <td style={{ width: 150 }} className="acoes">
                {m.estado === "conflito" && <><button className="sec pequeno" onClick={() => resolver(m.id, "manter_existente")}>Manter anterior</button><button className="sec pequeno" onClick={() => resolver(m.id, "aceitar_novo")}>Aceitar novo</button></>}
                <button className="sec pequeno" onClick={() => setEditando({ id: m.id, texto: m.texto })}>Editar</button>
                <button className="sec pequeno" onClick={async () => { await api.del(`/v1/memoria/${m.id}`); aviso("Memória apagada; não entra mais no contexto"); carregar(); }} data-testid={`mem-apagar-${m.id}`}>Apagar</button>
              </td>
            </tr>))}</tbody></table>
        )}
      </Cartao>
      {indice && <Cartao titulo="Índice do projeto">
        <p className="nota">{indice.consentido ? "Indexação consentida" : "Sem consentimento de indexação"} · {indice.rag?.embeddings ? `embeddings: ${indice.rag.modelo}` : (indice.rag?.motivo ?? "busca só por FTS5")}</p>
        {(indice.raizes ?? []).map((r: any) => <div key={r.raiz} className="fonte-item"><span>{r.raiz}</span><span className="nota">{r.arquivos} arquivo(s) · {r.trechos} trecho(s) · {r.com_vetor} com vetor</span></div>)}
      </Cartao>}
    </Pagina>
  );
}
