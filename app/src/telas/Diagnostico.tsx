import { useState } from "react";
import { api, ponte } from "../api";
import { Carregando, Cartao, Comando, Erro, Kv, OkNao, Pagina } from "../componentes";
import { useAlfred, useRota } from "../contexto";

const NOMES: Record<string, string> = {
  cli_claude: "Claude CLI", login_claude: "Login do Claude", cli_codex: "Codex CLI", login_codex: "Login do Codex",
  sandbox: "Sandbox", pasta_estado: "Pasta de estado", pasta_config: "Pasta de configuração", modo: "Modo",
  orcamento_diario: "Orçamento diário",
};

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
