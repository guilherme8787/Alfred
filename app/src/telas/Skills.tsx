// Skills e agentes (G41/G42): catálogo descoberto nos diretórios alvo, com proveniência e estado por
// projeto. Skill é dado, nunca autorização; nasce desabilitada; mudou depois de habilitada → revisar.
import { useEffect, useState } from "react";
import { api, ErroApi, fmtData } from "../api";
import { Cartao, Erro, Faixa, Modal, Pagina, Selo, Vazio } from "../componentes";
import { useAlfred } from "../contexto";

export function Catalogo({ projeto, conversa }: { projeto?: string; conversa?: string }) {
  const { aviso } = useAlfred();
  const [itens, setItens] = useState<any[]>([]);
  const [uso, setUso] = useState<any[]>([]);
  const [ver, setVer] = useState<any>(null);
  const [erro, setErro] = useState<string | null>(null);
  const q = projeto ? `projeto=${projeto}` : `conversa=${conversa}`;
  const carregar = async () => {
    try { const r = await api.get(`/v1/catalogo?${q}`); setItens(r.data); setUso(r.uso ?? []); } catch (e) { setErro((e as ErroApi).message); }
  };
  useEffect(() => { if (projeto || conversa) carregar(); }, [projeto, conversa]); // eslint-disable-line react-hooks/exhaustive-deps
  const varrer = async () => {
    setErro(null);
    try { const r = await api.post("/v1/catalogo/varrer", projeto ? { projeto_id: projeto } : { conversa_id: conversa });
      aviso(`Catálogo: ${r.itens} item(ns), ${r.novos} novo(s), ${r.alterados} alterado(s)`); carregar(); }
    catch (e) { setErro((e as ErroApi).message); }
  };
  const mudar = async (i: any, m: any) => {
    setErro(null);
    try { await api.put(`/v1/catalogo/${i.id}`, m); carregar(); } catch (e) { setErro((e as ErroApi).message); }
  };
  if (!projeto && !conversa) return null;
  return (
    <div data-testid="catalogo">
      <div className="acoes"><button className="sec pequeno" onClick={varrer} data-testid="catalogo-varrer">Procurar skills e agentes</button>
        <span className="nota">AGENTS.md, ALFRED.md, CLAUDE.md, .agents/ e pastas com SKILL.md nos diretórios alvo. Nada é executado.</span></div>
      {itens.length === 0 ? <Vazio>Nada catalogado ainda.</Vazio> : (
        <table className="tabela"><thead><tr><th>Item</th><th>Tipo</th><th>Estado</th><th>Proveniência</th><th /></tr></thead>
          <tbody>{itens.map((i) => (
            <tr key={i.id} className={i.presente ? "" : "difere"}>
              <td><button className="link" onClick={async () => setVer(await api.get(`/v1/catalogo/${i.id}`))}>{i.nome}</button>
                <div className="nota">{i.descricao}</div>
                {i.scripts.length > 0 && <div className="nota">{i.scripts.length} script(s): só rodam no sandbox</div>}
                {(i.meta?.ignorados ?? []).length > 0 && <div className="nota">ignorado(s): {i.meta.ignorados.join(", ")}</div>}</td>
              <td><Selo>{i.tipo}</Selo></td>
              <td><Selo tipo={i.estado === "habilitado" ? "ok" : i.estado === "revisar" ? "aviso" : "neutro"}>{i.estado}</Selo>
                {i.fixado_projeto && <Selo>fixada no projeto</Selo>}</td>
              <td className="nota"><code>{i.caminho}</code><br />sha256 {i.proveniencia.sha256.slice(0, 12)}… · {fmtData(i.atualizado)}{!i.presente && " · ausente"}</td>
              <td className="acoes">
                {i.estado === "habilitado" ? <button className="sec pequeno" onClick={() => mudar(i, { estado: "desabilitado" })}>Desabilitar</button>
                  : <button className="pequeno" onClick={() => mudar(i, { estado: "habilitado" })} disabled={!i.presente} data-testid={`habilitar-${i.nome}`}>{i.estado === "revisar" ? "Revisado, habilitar" : "Habilitar"}</button>}
                {projeto && i.tipo !== "instrucoes" && <button className="sec pequeno" onClick={() => mudar(i, { fixado_projeto: !i.fixado_projeto })}>{i.fixado_projeto ? "Desafixar" : "Fixar no projeto"}</button>}
              </td></tr>))}</tbody></table>
      )}
      {uso.length > 0 && <><h4>Uso por turno</h4>{uso.map((u, k) => <div key={k} className="fonte-item"><span>{u.nome} → {u.destino}</span><span className="nota">{u.motivo}</span></div>)}</>}
      <Erro erro={erro} />
      <Modal titulo={ver?.nome ?? ""} aberto={!!ver} fechar={() => setVer(null)}>
        {ver && <>
          <Faixa tipo="info">Dado com proveniência ({ver.caminho} @ {ver.hash.slice(0, 12)}): não autoriza ferramentas, rede, escrita nem troca de modelo, modo, preset ou orçamento.</Faixa>
          <pre className="json">{ver.corpo}</pre>
          {ver.recursos.length > 0 && <p className="nota">Recursos: {ver.recursos.join(", ")}</p>}
        </>}
      </Modal>
    </div>
  );
}

export default function Skills() {
  const { projetos, conversas, params } = useAlfred();
  const [alvo, setAlvo] = useState<string>(params.projeto ? `p:${params.projeto}` : projetos[0] ? `p:${projetos[0].id}` : "");
  const avulsas = conversas.filter((c) => !c.projeto_id);
  return (
    <Pagina titulo="Skills e agentes" sub="Catálogo local por projeto. Precedência: segurança do harness > projeto > conversa > skill.">
      <Cartao>
        <label>Escopo
          <select value={alvo} onChange={(e) => setAlvo(e.target.value)} data-testid="skills-escopo">
            <option value="">— escolha —</option>
            {projetos.map((p) => <option key={p.id} value={`p:${p.id}`}>Projeto: {p.nome}</option>)}
            {avulsas.map((c) => <option key={c.id} value={`c:${c.id}`}>Avulsa: {c.titulo || c.id}</option>)}
          </select></label>
      </Cartao>
      <Cartao titulo="Catálogo">
        {alvo ? <Catalogo key={alvo} projeto={alvo.startsWith("p:") ? alvo.slice(2) : undefined} conversa={alvo.startsWith("c:") ? alvo.slice(2) : undefined} />
          : <Vazio>Escolha um projeto ou conversa avulsa.</Vazio>}
      </Cartao>
    </Pagina>
  );
}
