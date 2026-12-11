// Página do projeto: conversas, diretórios padrão, índice (FTS5/embeddings), permissões do agente (G37),
// memória do projeto e esteira dentro do projeto.
import { useEffect, useState } from "react";
import { api, ErroApi, fmtCusto, fmtData } from "../api";
import { Cartao, Erro, Estado, Faixa, Modal, Pagina, Selo, Vazio } from "../componentes";
import { useAlfred, useRota } from "../contexto";
import Esteiras from "./Esteiras";
import { Catalogo } from "./Skills";
import { Diretorios } from "./Conversa";
import { DominiosNavegador } from "./DominiosNavegador";

const PERMS: [string, string][] = [
  ["ler_fontes", "Ler fontes dos diretórios alvo"], ["executar_sandbox", "Executar no sandbox (sem rede)"],
  ["iniciar_esteira", "Iniciar esteira"], ["escrever_worktree", "Escrever na worktree (diff aprovado)"],
  ["aplicar_diff", "Aplicar diff no diretório principal"], ["efeito_externo", "Efeitos externos (PR, envio)"],
];
const NUNCA_AUTO = ["escrever_worktree", "aplicar_diff", "efeito_externo", "iniciar_esteira"];

export default function Projeto() {
  const { params, irPara, conversas, aviso, recarregarLateral, config, recarregar } = useAlfred();
  const pid = params.id as string;
  const { dados: p, erro, carregar, setDados } = useRota<any>(pid ? `/v1/projetos/${pid}` : null, [pid]);
  const { dados: ind, carregar: carregarInd } = useRota<any>(pid ? `/v1/projetos/${pid}/indice` : null, [pid]);
  const [err, setErr] = useState<string | null>(null);
  const [apagar, setApagar] = useState(false);
  useEffect(() => { const t = setInterval(carregarInd, 5000); return () => clearInterval(t); }, [carregarInd]);
  if (erro) return <Erro erro={erro} tentar={carregar} />;
  if (!p) return <Vazio>Carregando…</Vazio>;
  const convs = conversas.filter((c) => c.projeto_id === pid);
  const principal = p.diretorios.find((d: any) => d.papel === "trabalho");
  const esteiras: string[] = config?.app?.esteiras ?? [];
  const salvar = async (mudar: any, msg = "Projeto atualizado") => {
    setErr(null);
    try { setDados(await api.put(`/v1/projetos/${pid}`, mudar)); aviso(msg); recarregarLateral(); carregarInd(); }
    catch (e) { setErr((e as ErroApi).message); }
  };
  const indexar = async () => {
    setErr(null);
    try { await api.post(`/v1/projetos/${pid}/indexar`, {}); aviso("Indexação iniciada"); setTimeout(carregarInd, 800); }
    catch (e) { setErr((e as ErroApi).message); }
  };
  return (
    <Pagina titulo={p.nome} sub={<>{p.descricao || "Projeto local"} · modo padrão {p.modo_padrao === "worktree" ? "Worktree" : "Local"}</>}
      acoes={<>
        <button onClick={async () => { const c = await api.post("/v1/conversas", { projeto_id: pid }); await recarregarLateral(); irPara("conversa", { id: c.id }); }} data-testid="proj-nova-conversa">Nova conversa</button>
        <button className="sec" onClick={() => irPara("memoria", { projeto: pid })}>Memória</button>
      </>}>
      <Erro erro={err} />
      <Cartao titulo="Conversas" id="proj-conversas">
        {convs.length === 0 ? <Vazio>Nenhuma conversa neste projeto.</Vazio> : (
          <table className="tabela"><tbody>{convs.map((c) => (
            <tr key={c.id}><td style={{ width: 16 }}><Estado estado={c.estado} /></td>
              <td><button className="link" onClick={() => irPara("conversa", { id: c.id })}>{c.titulo || "Nova conversa"}</button></td>
              <td><Selo>{c.modo === "worktree" ? "Worktree" : "Local"}</Selo></td>
              <td className="nota">{c.n_turnos} turno(s)</td><td className="nota">{fmtData(c.atualizada)}</td></tr>))}</tbody></table>
        )}
      </Cartao>
      <Cartao titulo="Diretórios padrão do projeto" id="proj-dirs">
        <p className="nota">Novas conversas herdam estes diretórios (origem "projeto"); cada conversa pode sobrescrever.</p>
        <Diretorios itens={p.diretorios} salvar={(d) => salvar({ diretorios: d }, "Diretórios do projeto salvos")} comOrigem={false} />
      </Cartao>
      <Cartao titulo="Navegador" id="proj-navegador">
        <DominiosNavegador key={pid} escopo="projeto" id={pid} />
      </Cartao>
      <Cartao titulo="Índice local" id="proj-indice" acoes={<button className="sec pequeno" onClick={indexar} disabled={!p.indexacao} data-testid="proj-indexar">Indexar agora</button>}>
        <label className="opcao"><input type="checkbox" checked={p.indexacao} onChange={(e) => salvar({ indexacao: e.target.checked }, e.target.checked ? "Indexação consentida" : "Índice apagado")} data-testid="proj-consentimento" />
          <span>Consentimento de indexação: texto e código, respeitando .gitignore; segredos nunca entram.</span></label>
        <label className="opcao"><input type="checkbox" checked={p.embeddings} disabled={!p.indexacao} onChange={(e) => salvar({ embeddings: e.target.checked })} data-testid="proj-embeddings" />
          <span>Embeddings locais (opt-in): usa só runtime local detectado; nada é instalado.</span></label>
        {ind?.rag && <Faixa tipo={ind.rag.embeddings ? "ok" : "info"}>{ind.rag.motivo ?? (ind.rag.embeddings ? `busca híbrida com ${ind.rag.modelo}` : "busca só por FTS5")}</Faixa>}
        {ind?.raizes?.length ? (
          <table className="tabela"><thead><tr><th>Raiz</th><th>Arquivos</th><th>Trechos</th><th>Com vetor</th><th>Atualizado</th></tr></thead>
            <tbody>{ind.raizes.map((r: any) => <tr key={r.raiz}><td className="corta" title={r.raiz}>{r.raiz}</td><td>{r.arquivos}</td><td>{r.trechos}</td><td>{r.com_vetor}</td><td>{fmtData(r.indexado_em)}</td></tr>)}</tbody></table>
        ) : <p className="nota">{p.indexacao ? "Ainda sem índice — clique em Indexar agora." : "Sem consentimento: nada é indexado."}</p>}
      </Cartao>
      <Cartao titulo="Permissões do agente" id="proj-permissoes">
        <p className="nota">Padrão: leitura, análise e sandbox automáticos; escrita só em worktree com diff aprovado; efeitos externos sempre com aprovação.</p>
        <table className="tabela"><tbody>{PERMS.map(([k, rot]) => (
          <tr key={k}><td>{rot}</td><td>
            <select value={p.permissoes[k]} onChange={(e) => salvar({ permissoes: { ...p.permissoes, [k]: e.target.value } }, "Permissões salvas")} data-testid={`perm-${k}`}>
              {!NUNCA_AUTO.includes(k) && <option value="auto">automático</option>}
              <option value="perguntar">perguntar</option><option value="negar">negar</option>
            </select></td></tr>))}</tbody></table>
      </Cartao>
      <Cartao titulo="Skills e agentes do projeto" id="proj-skills"><Catalogo projeto={pid} /></Cartao>
      <Cartao titulo="Esteira do projeto" id="proj-esteira">
        {principal && esteiras.includes(principal.caminho) ? <Esteiras repoFixo={principal.caminho} embutida /> : (
          <div>
            <p className="nota">{p.detectado?.esteira ? "TASKS.md/backlog.json detectado no diretório principal." : "Sem TASKS.md detectado."}</p>
            {principal && <button className="sec" onClick={async () => {
              await api.put("/v1/config", { app: { esteiras: [...esteiras, principal.caminho] } }); await recarregar(); aviso("Repositório liberado para esteiras");
            }} data-testid="proj-liberar-esteira">Liberar este repositório para esteiras</button>}
          </div>
        )}
      </Cartao>
      <Cartao titulo="Gasto">{fmtCusto(p.custo?.custo_usd, p.custo?.custo_usd_conhecido, p.custo?.sem_custo)}</Cartao>
      <div className="acoes">
        <button className="sec" onClick={() => salvar({ arquivado: !p.arquivado }, p.arquivado ? "Projeto restaurado" : "Projeto arquivado")}>{p.arquivado ? "Desarquivar" : "Arquivar"}</button>
        <button className="perigo" onClick={() => setApagar(true)}>Excluir projeto</button>
      </div>
      <Modal titulo="Excluir projeto" aberto={apagar} fechar={() => setApagar(false)} rodape={<>
        <button className="sec" onClick={() => setApagar(false)}>Cancelar</button>
        <button className="perigo" onClick={async () => { await api.del(`/v1/projetos/${pid}`); setApagar(false); await recarregarLateral(); irPara("projetos"); }}>Excluir tudo</button>
      </>}>
        <p>Apaga as conversas, turnos, memória, índice e artefatos deste projeto no banco local. Seus arquivos e repositórios não são tocados.
          Faça um backup antes (Configurações → Backup) se quiser guardar.</p>
      </Modal>
    </Pagina>
  );
}
