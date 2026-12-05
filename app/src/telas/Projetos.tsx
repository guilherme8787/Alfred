// Home "Projetos" (D1): logo em destaque, busca global, cartões com estado/modo/orçamento,
// criação com consentimento de indexação (G38). Nova conversa: projeto ou "Avulsas", modo fixo.
import { useEffect, useState } from "react";
import { api, ErroApi, fmtCusto, novoId, ponte } from "../api";
import { Cartao, Carregando, Erro, Logo, Modal, Selo, Vazio } from "../componentes";
import { useAlfred } from "../contexto";

export default function Projetos() {
  const { projetos, conversas, irPara, recarregarLateral } = useAlfred();
  const [q, setQ] = useState("");
  const [achados, setAchados] = useState<any[] | null>(null);
  const [novo, setNovo] = useState(false);
  useEffect(() => {
    if (q.trim().length < 3) { setAchados(null); return; }
    const t = setTimeout(async () => {
      try { setAchados((await api.get(`/v1/busca?q=${encodeURIComponent(q)}&limite=20`)).data); } catch { setAchados([]); }
    }, 250);
    return () => clearTimeout(t);
  }, [q]);
  const avulsas = conversas.filter((c) => !c.projeto_id);
  const abrir = (a: any) => {
    if (a.conversa_id) irPara("conversa", { id: a.conversa_id });
    else if (a.tipo === "projeto") irPara("projeto", { id: a.ref });
    else if (a.escopo && !a.escopo.startsWith("avulsa:")) irPara("projeto", { id: a.escopo });
  };
  return (
    <div data-testid="tela-projetos">
      <div className="home-topo">
        <Logo tamanho={84} />
        <h1>Projetos</h1>
        <p className="sub">Conversas, contexto, memória e esteiras de cada trabalho — tudo nesta máquina.</p>
        <div className="home-busca">
          <input placeholder="Buscar em conversas, memória, fontes e artefatos" value={q} onChange={(e) => setQ(e.target.value)}
            data-testid="busca-global" aria-label="Busca global" />
        </div>
        {achados && (
          <div className="resultados-busca cartao" data-testid="resultados-busca">
            {achados.length === 0 ? <Vazio>Nada encontrado.</Vazio> : (
              <ul className="lista">{achados.map((a, i) => (
                <li key={i}><Selo>{a.tipo}</Selo><button className="link" onClick={() => abrir(a)}>{a.titulo || a.ref}</button>
                  <span className="nota">{a.trecho}</span></li>))}</ul>
            )}
          </div>
        )}
        <div className="acoes"><button onClick={() => setNovo(true)} data-testid="novo-projeto">Novo projeto</button></div>
      </div>
      {projetos.length === 0 ? (
        <Cartao><Vazio><Logo tamanho={48} />Nenhum projeto ainda. Crie um a partir de uma pasta ou repositório — o Alfred
          detecta instruções e TASKS.md e só indexa com o seu consentimento.</Vazio></Cartao>
      ) : (
        <div className="projetos">
          {projetos.map((p) => {
            const rodando = p.conversas?.rodando ?? 0, aguardando = p.conversas?.aguardando ?? 0;
            const total = Object.values(p.conversas ?? {}).reduce((a: number, b: any) => a + Number(b), 0);
            return (
              <button key={p.id} className="projeto-cartao" onClick={() => irPara("projeto", { id: p.id })} data-testid={`cartao-${p.id}`}>
                <h3>{p.nome}</h3>
                <div>
                  <Selo>{p.modo_padrao === "worktree" ? "Worktree" : "Local"}</Selo>
                  {p.indexacao ? <Selo>indexado (FTS5{p.embeddings ? " + embeddings" : ""})</Selo> : <Selo>sem índice</Selo>}
                </div>
                <div className="nota">
                  {total} conversa(s){rodando ? ` · ${rodando} rodando` : ""}{aguardando ? ` · ${aguardando} aguardando` : ""}
                </div>
                <div className="nota">gasto: {fmtCusto(p.custo?.custo_usd, p.custo?.custo_usd_conhecido, p.custo?.sem_custo)}</div>
              </button>
            );
          })}
        </div>
      )}
      {avulsas.length > 0 && (
        <Cartao titulo="Avulsas" classe="avulsas">
          <ul className="lista">{avulsas.slice(0, 12).map((c) => (
            <li key={c.id}><button className="link" onClick={() => irPara("conversa", { id: c.id })}>{c.titulo || "Nova conversa"}</button></li>))}</ul>
        </Cartao>
      )}
      <NovoProjeto aberto={novo} fechar={() => setNovo(false)} criado={(id) => { recarregarLateral(); irPara("projeto", { id }); }} />
    </div>
  );
}

export function NovoProjeto({ aberto, fechar, criado }: { aberto: boolean; fechar: () => void; criado: (id: string) => void }) {
  const { aviso } = useAlfred();
  const [caminho, setCaminho] = useState("");
  const [det, setDet] = useState<any>(null);
  const [nome, setNome] = useState("");
  const [indexar, setIndexar] = useState<boolean | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [cmd] = useState(() => novoId("proj"));
  useEffect(() => { if (!aberto) { setCaminho(""); setDet(null); setNome(""); setIndexar(null); setErro(null); } }, [aberto]);
  const escolher = async () => {
    const r = await ponte().escolher("diretorio");
    if (r.ok && r.caminhos[0]) { setCaminho(r.caminhos[0]); detectar(r.caminhos[0]); }
  };
  const detectar = async (c = caminho) => {
    setErro(null); setOcupado(true);
    try {
      const d = await api.post("/v1/projetos/importar", { caminho: c, apenas_detectar: true });
      setDet(d); setNome(d.caminho.split("/").pop() || "Projeto");
    } catch (e) { setErro((e as ErroApi).message); } finally { setOcupado(false); }
  };
  const criar = async () => {
    setErro(null); setOcupado(true);
    try {
      const p = await api.post("/v1/projetos/importar", { caminho: det.caminho, nome, indexacao: indexar === true, command_id: cmd });
      aviso(indexar ? "Projeto criado; indexando texto e código (respeitando .gitignore)" : "Projeto criado sem índice");
      fechar(); criado(p.id);
    } catch (e) { setErro((e as ErroApi).message); } finally { setOcupado(false); }
  };
  return (
    <Modal titulo="Novo projeto" aberto={aberto} fechar={fechar} rodape={<>
      <button className="sec" onClick={fechar}>Cancelar</button>
      <button onClick={criar} disabled={!det || indexar === null || !nome.trim() || ocupado} data-testid="criar-projeto">Criar projeto</button>
    </>}>
      <label>Pasta ou repositório
        <div className="acoes">
          <input style={{ flex: 1 }} value={caminho} onChange={(e) => setCaminho(e.target.value)} placeholder="/home/voce/projetos/app" data-testid="proj-caminho" />
          <button className="sec" onClick={escolher}>Escolher…</button>
          <button className="sec" onClick={() => detectar()} disabled={!caminho || ocupado} data-testid="proj-detectar">Detectar</button>
        </div>
      </label>
      {ocupado && <Carregando texto="Lendo a pasta (nada é instalado nem executado)…" />}
      {det && (
        <div data-testid="proj-deteccao">
          <p className="nota">
            {det.repositorio ? "Repositório git" : "Pasta sem git"} · {det.arquivos_texto} arquivo(s) de texto/código
            {det.omitidos_segredo ? ` · ${det.omitidos_segredo} arquivo(s) de segredo ignorado(s)` : ""}
          </p>
          <div>{det.instrucoes.map((i: string) => <span key={i} className="chip">{i}</span>)}
            {det.skills?.length > 0 && <span className="chip">{det.skills.length} skill(s)</span>}</div>
          <label>Nome<input value={nome} onChange={(e) => setNome(e.target.value)} data-testid="proj-nome" /></label>
          <h4>Indexação (consentimento)</h4>
          <label className="opcao"><input type="radio" name="idx" checked={indexar === true} onChange={() => setIndexar(true)} data-testid="idx-sim" />
            <span>Indexar texto e código para busca local (FTS5), respeitando .gitignore. Arquivos de segredo nunca entram.</span></label>
          <label className="opcao"><input type="radio" name="idx" checked={indexar === false} onChange={() => setIndexar(false)} data-testid="idx-nao" />
            <span>Não indexar agora (dá para ligar depois).</span></label>
          <p className="nota">Embeddings locais ficam desligados; ligue por projeto se tiver um runtime local. Nada é instalado.</p>
        </div>
      )}
      <Erro erro={erro} />
    </Modal>
  );
}

export function NovaConversa({ aberto, fechar }: { aberto: boolean; fechar: () => void }) {
  const { projetos, irPara, recarregarLateral, tela, params } = useAlfred();
  const [projeto, setProjeto] = useState<string>("");
  const [modo, setModo] = useState<"local" | "worktree">("local");
  const [erro, setErro] = useState<string | null>(null);
  const [cmd, setCmd] = useState(() => novoId("conv"));
  useEffect(() => {
    if (!aberto) return;
    setCmd(novoId("conv")); setErro(null);
    const atual = tela === "projeto" ? params.id : "";
    setProjeto(atual || "");
    const p = projetos.find((x) => x.id === atual);
    setModo(p?.modo_padrao ?? "local");
  }, [aberto]); // eslint-disable-line react-hooks/exhaustive-deps
  const criar = async () => {
    setErro(null);
    try {
      const c = await api.post("/v1/conversas", { projeto_id: projeto || null, modo, command_id: cmd });
      fechar(); await recarregarLateral(); irPara("conversa", { id: c.id });
    } catch (e) { setErro((e as ErroApi).message); }
  };
  const p = projetos.find((x) => x.id === projeto);
  const temRepo = p?.detectado?.repositorio || p?.diretorios?.some((d: any) => d.papel === "trabalho");
  return (
    <Modal titulo="Nova conversa" aberto={aberto} fechar={fechar} rodape={<>
      <button className="sec" onClick={fechar}>Cancelar</button>
      <button onClick={criar} data-testid="criar-conversa">Criar conversa</button>
    </>}>
      <label>Projeto
        <select value={projeto} onChange={(e) => { setProjeto(e.target.value); const x = projetos.find((y) => y.id === e.target.value); setModo(x?.modo_padrao ?? "local"); }} data-testid="nc-projeto">
          <option value="">Avulsas (sem projeto)</option>
          {projetos.map((x) => <option key={x.id} value={x.id}>{x.nome}</option>)}
        </select>
      </label>
      <h4>Modo (fixo nesta conversa)</h4>
      <label className="opcao"><input type="radio" checked={modo === "local"} onChange={() => setModo("local")} data-testid="nc-local" />
        <span><b>Local</b> — lê, analisa e roda no sandbox; não escreve nos seus arquivos.</span></label>
      <label className="opcao"><input type="radio" checked={modo === "worktree"} onChange={() => setModo("worktree")} disabled={!temRepo} data-testid="nc-worktree" />
        <span><b>Worktree</b> — escreve só numa worktree git da conversa; vira commit com o diff aprovado.
          {!temRepo && " (precisa de um projeto com diretório principal em repositório git)"}</span></label>
      <Erro erro={erro} />
    </Modal>
  );
}
