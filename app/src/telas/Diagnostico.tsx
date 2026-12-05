import { useEffect, useState } from "react";
import { api, ponte } from "../api";
import { Carregando, Cartao, Comando, Erro, Kv, OkNao, Pagina } from "../componentes";
import { useAlfred, useRota } from "../contexto";

const NOMES: Record<string, string> = {
  cli_claude: "Claude CLI", login_claude: "Login do Claude", cli_codex: "Codex CLI", login_codex: "Login do Codex",
  sandbox: "Sandbox", pasta_estado: "Pasta de estado", pasta_config: "Pasta de configuração", modo: "Modo",
  orcamento_diario: "Orçamento diário",
};

function SaudeContexto() {
  const { projetos } = useAlfred();
  const [ind, setInd] = useState<Record<string, any>>({});
  const [busca, setBusca] = useState<string>("…");
  useEffect(() => {
    Promise.all(projetos.map((p) => api.get(`/v1/projetos/${p.id}/indice`).then((r) => [p.id, r]).catch(() => [p.id, null])))
      .then((pares) => setInd(Object.fromEntries(pares)));
    api.get("/v1/busca?q=alfred&limite=1").then(() => setBusca("ok")).catch((e) => setBusca(`falhou: ${(e as Error).message}`));
  }, [projetos.length]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Cartao titulo="Saúde do contexto" id="diag-contexto">
      <p className="nota">Busca local (FTS5): {busca}</p>
      {projetos.length === 0 ? <p className="nota">Nenhum projeto.</p> : (
        <table className="tabela"><thead><tr><th>Projeto</th><th>Consentimento</th><th>Arquivos</th><th>Trechos</th><th>Embeddings</th></tr></thead>
          <tbody>{projetos.map((p) => { const i = ind[p.id]; const arq = (i?.raizes ?? []).reduce((a: number, r: any) => a + r.arquivos, 0);
            const tr = (i?.raizes ?? []).reduce((a: number, r: any) => a + r.trechos, 0);
            return <tr key={p.id}><td>{p.nome}</td><td>{p.indexacao ? "sim" : "não"}</td><td>{arq}</td><td>{tr}</td>
              <td>{i?.rag?.embeddings ? i.rag.modelo : <span className="nota">{i?.rag?.motivo ?? "desligado"}</span>}</td></tr>; })}</tbody></table>
      )}
    </Cartao>
  );
}

export default function Diagnostico() {
  const { app, recarregar, aviso } = useAlfred();
  const d = useRota<any>(app?.sidecar.fase === "rodando" ? "/v1/harness/diagnostico" : null, [app?.sidecar.fase]);
  const [registro, setRegistro] = useState<string[] | null>(null);
  const [reiniciando, setReiniciando] = useState(false);
  async function reiniciar() {
    setReiniciando(true);
    const r = await ponte().reiniciar(false);
    if (!r.ok && r.jobs) {
      if (confirm(`${r.jobs} trabalho(s) em andamento serão cancelados. Reiniciar mesmo assim?`)) await ponte().reiniciar(true);
    }
    setReiniciando(false);
    recarregar();
  }
  return (
    <Pagina titulo="Diagnóstico" sub="Resolver “não funciona” sem abrir o terminal. Nada aqui instala ou executa comandos sugeridos."
      acoes={<><button className="sec" onClick={async () => { try { await api.post("/v1/harness/diagnostico"); } catch { /* */ } d.carregar(); }}>Rodar de novo</button>
        <button className="sec" onClick={reiniciar} disabled={reiniciando}>Reiniciar serviço local</button></>}>
      <SaudeContexto />
      <Cartao titulo="App" id="diag-app">
        <Kv itens={[["Versão do app", app?.versao], ["Serviço local", <>{app?.sidecar.fase} {app?.sidecar.erro && <em>— {app.sidecar.erro}</em>}</>],
          ["Reinícios", app?.sidecar.reinicios], ["Dados", <code>{app?.dados}</code>],
          ["Cofre do sistema", <OkNao ok={app?.cofre} sim="disponível" nao="indisponível (token só nesta sessão; chaves de API não podem ser guardadas)" />],
          ["Atualização", app?.atualizacao?.estado]]} />
      </Cartao>
      <Erro erro={d.erro} tentar={d.carregar} />
      <Cartao titulo="Checagens" id="diag-itens">
        {!d.dados ? <Carregando /> : (
          <table className="tabela"><thead><tr><th>Item</th><th>Estado</th><th>Detalhe</th><th>Próximo passo</th></tr></thead>
            <tbody>{d.dados.itens.map((i: any) => (
              <tr key={i.item}><td>{NOMES[i.item] ?? i.item.replace("runtime_", "Runtime ")}</td><td><OkNao ok={i.ok} sim="ok" nao="atenção" /></td>
                <td><code>{i.detalhe}</code></td><td>{i.proximo_passo ? <Comando texto={i.proximo_passo} /> : "—"}</td></tr>
            ))}</tbody></table>
        )}
        {(d.dados?.sugestoes ?? []).map((s: string) => <p key={s} className="nota">{s}</p>)}
      </Cartao>
      <Cartao titulo="Registro do serviço local" acoes={<button className="sec pequeno" onClick={async () => setRegistro(await ponte().registro())}>Carregar</button>}>
        {registro ? <><pre className="json registro">{registro.join("\n")}</pre>
          <button className="sec pequeno" onClick={async () => { await ponte().copiar(registro.join("\n")); aviso("Registro copiado (sem token)"); }}>Copiar</button></> :
          <p className="nota">As últimas linhas do alfred, já sem token nem chaves.</p>}
      </Cartao>
    </Pagina>
  );
}
