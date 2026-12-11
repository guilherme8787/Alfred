// Configurações com escrita: modo, orçamento, harness, presets, perfis, esteiras,
// chaves, sistema, backup/restauração e atualização. Tudo validado pelo alfred.
import { useEffect, useState } from "react";
import { api, fmtData, MODOS, ponte } from "../api";
import { Cartao, Erro, Faixa, Kv, Modal, OkNao, Pagina, Selo, Vazio } from "../componentes";
import { useAlfred, useRota } from "../contexto";

function useReinicio() {
  const { recarregar, aviso } = useAlfred();
  const [jobs, setJobs] = useState<number | null>(null);
  const reiniciar = async (forcar = false) => {
    const r = await ponte().reiniciar(forcar);
    if (!r.ok && r.jobs) {
      setJobs(r.jobs);
      return false;
    }
    setJobs(null);
    aviso("Serviço local reiniciado com a configuração nova");
    await recarregar();
    return true;
  };
  const modal = (
    <Modal titulo="Reiniciar com trabalho em andamento?" aberto={jobs !== null} fechar={() => setJobs(null)}
      rodape={<><button className="sec" onClick={() => setJobs(null)}>Depois</button><button className="perigo" onClick={() => reiniciar(true)} data-testid="reiniciar-forcar">Reiniciar agora</button></>}>
      <p>A configuração foi gravada, mas só vale depois de reiniciar o serviço local. Há {jobs} trabalho(s) em andamento que serão cancelados.</p>
    </Modal>
  );
  return { reiniciar, modal };
}

function PerfilGlobal() {
  const { aviso } = useAlfred();
  const [texto, setTexto] = useState("");
  const [erro, setErro] = useState<string | null>(null);
  useEffect(() => { api.get("/v1/perfil").then((r) => setTexto(r.texto)).catch((e) => setErro(e.message)); }, []);
  async function salvar() {
    try { const r = await api.put("/v1/perfil", { texto }); setTexto(r.texto); setErro(null); aviso("Perfil global gravado"); }
    catch (e) { setErro((e as Error).message); }
  }
  return <Cartao titulo="Perfil global" id="cfg-perfil-global">
    <p className="nota">Diretrizes permanentes usadas somente nas conversas com memória global habilitada. Segredos são redigidos. Limite de 32 KiB.</p>
    <textarea rows={8} value={texto} onChange={(e) => setTexto(e.target.value)} data-testid="perfil-global-texto" />
    <button onClick={salvar} data-testid="perfil-global-salvar">Gravar perfil</button><Erro erro={erro} />
  </Cartao>;
}

function Modo() {
  const { config, aviso } = useAlfred();
  const { reiniciar, modal } = useReinicio();
  const [modo, setModo] = useState(config?.modo ?? "normal");
  const [erro, setErro] = useState<string | null>(null);
  useEffect(() => setModo(config?.modo ?? "normal"), [config?.modo]);
  async function aplicar() {
    setErro(null);
    try {
      const r = await api.put("/v1/config", { app: { modo } });
      aviso(`Modo ${modo} gravado`);
      if (r.reiniciar) await reiniciar(false);
    } catch (e) {
      setErro((e as Error).message);
    }
  }
  return (
    <Cartao titulo="Modo" id="cfg-modo">
      {Object.entries(MODOS).map(([m, t]) => (
        <label key={m} className="opcao"><input type="radio" name="cfg-modo" checked={modo === m} onChange={() => setModo(m)} data-testid={`cfg-modo-${m}`} /><span><strong>{m}</strong> — {t}</span></label>
      ))}
      <button onClick={aplicar} disabled={modo === config?.modo} data-testid="cfg-modo-aplicar">Aplicar (reinicia o serviço local)</button>
      <Erro erro={erro} />
      {modal}
    </Cartao>
  );
}

function Orcamento() {
  const { config, recarregar, aviso } = useAlfred();
  const a = config?.app ?? {};
  const [usd, setUsd] = useState("");
  const [ch, setCh] = useState("");
  const [erro, setErro] = useState<string | null>(null);
  useEffect(() => {
    setUsd(a.orcamento_diario_usd ?? "");
    setCh(a.orcamento_diario_chamadas ?? "");
  }, [a.orcamento_diario_usd, a.orcamento_diario_chamadas]);
  async function gravar() {
    setErro(null);
    const n = (s: any) => (String(s).trim() === "" ? null : Number(String(s).replace(",", ".")));
    try {
      const u = n(usd), c = n(ch) === null ? null : Math.floor(n(ch)!);
      await api.put("/v1/config", { app: { orcamento_diario_usd: u, orcamento_diario_chamadas: c, orcamento_pulado: u === null && c === null } });
      aviso("Orçamento diário gravado");
      recarregar();
    } catch (e) {
      setErro((e as Error).message);
    }
  }
  return (
    <Cartao titulo="Orçamento diário" id="cfg-orcamento">
      {a.orcamento_pulado && <Faixa>Sem teto diário.</Faixa>}
      <div className="grade2">
        <label>Teto em US$ (vazio = sem teto)<input value={usd} onChange={(e) => setUsd(e.target.value)} /></label>
        <label>Teto em chamadas (vazio = sem teto)<input value={ch} onChange={(e) => setCh(e.target.value)} /></label>
      </div>
      <p className="nota">Alertas em 80% e 100%. Aqui pode reduzir; aumentar no meio do dia também pode pela Caixa de decisões (fica na auditoria).</p>
      <button onClick={gravar}>Gravar</button>
      <Erro erro={erro} />
    </Cartao>
  );
}

function Harness() {
  const { config, aviso } = useAlfred();
  const { reiniciar, modal } = useReinicio();
  const h = config?.harness;
  const [texto, setTexto] = useState("");
  const [erro, setErro] = useState<string | null>(null);
  useEffect(() => { if (h) setTexto(JSON.stringify(h, null, 2)); }, [h]);
  if (!h) return null;
  const campos = (() => { try { return JSON.parse(texto); } catch { return null; } })();
  const validadores = ["none", "json", "python", "bash", "custom"];
  const mudar = (k: string, v: any) => campos && setTexto(JSON.stringify({ ...campos, [k]: v }, null, 2));
  async function gravar() {
    setErro(null);
    let doc;
    try { doc = JSON.parse(texto); } catch (e) { setErro(`JSON inválido: ${(e as Error).message}`); return; }
    try {
      await api.put("/v1/config", { harness: doc });
      aviso("Harness gravado");
      await reiniciar(false);
    } catch (e) {
      setErro((e as Error).message);
    }
  }
  return (
    <Cartao titulo="Harness (operador)" id="cfg-harness">
      {config?.config_invalida && <Faixa tipo="aviso">O modo de validação antigo é inválido. Escolha um modo válido e grave; os demais campos serão preservados nesta correção.</Faixa>}
      {campos && (
        <div className="grade3">
          <label>CLI frontier<select value={campos.cli} onChange={(e) => mudar("cli", e.target.value)}><option>claude</option><option>codex</option></select></label>
          <label>Validação<select value={campos.validator_mode} onChange={(e) => mudar("validator_mode", e.target.value)}>
            {!validadores.includes(campos.validator_mode) && <option value={campos.validator_mode} disabled>Valor não reconhecido: {campos.validator_mode}</option>}
            {validadores.map((m) => <option key={m}>{m}</option>)}</select></label>
          {campos.validator_mode === "custom" && <label>Identificador do validador<input value={campos.validator_id ?? ""} onChange={(e) => mudar("validator_id", e.target.value || null)} placeholder="validador registrado" /></label>}
          {!validadores.includes(campos.validator_mode) && <p className="nota">O valor de validação não é reconhecido; escolha uma opção válida antes de gravar.</p>}
          <label>Reparos (max_retries)<input type="number" min={0} value={campos.max_retries} onChange={(e) => mudar("max_retries", Number(e.target.value))} /></label>
          <label>Chamadas por conversa<input type="number" min={1} value={campos.max_calls ?? ""} placeholder="sem limite" onChange={(e) => mudar("max_calls", e.target.value === "" ? null : Number(e.target.value))} /></label>
          <label>Tempo por conversa (s)<input type="number" min={1} value={campos.total_budget_s ?? ""} placeholder="sem limite" onChange={(e) => mudar("total_budget_s", e.target.value === "" ? null : Number(e.target.value))} data-testid="cfg-tempo-conversa" /></label>
          <label>US$ por conversa<input value={campos.max_cost_usd ?? ""} onChange={(e) => mudar("max_cost_usd", e.target.value === "" ? null : Number(e.target.value))} placeholder="sem teto" /></label>
          <label>Timeout por chamada (s)<input type="number" min={1} value={campos.timeout_s} onChange={(e) => mudar("timeout_s", Number(e.target.value))} /></label>
        </div>
      )}
      <details><summary>JSON completo (avançado)</summary>
        <textarea className="codigo" rows={18} value={texto} onChange={(e) => setTexto(e.target.value)} spellCheck={false} />
      </details>
      <p className="nota">Gravar valida tudo (tudo ou nada) e reinicia o serviço local.</p>
      <button onClick={gravar}>Gravar e reiniciar</button>
      <Erro erro={erro} />
      {modal}
    </Cartao>
  );
}

function Presets() {
  const { config, recarregar, aviso } = useAlfred();
  const [texto, setTexto] = useState("");
  const [erro, setErro] = useState<string | null>(null);
  useEffect(() => { if (config?.presets) setTexto(JSON.stringify(config.presets, null, 2)); }, [config?.presets]);
  async function gravar() {
    setErro(null);
    let doc;
    try { doc = JSON.parse(texto); } catch (e) { setErro(`JSON inválido: ${(e as Error).message}`); return; }
    try {
      await api.put("/v1/config", { presets: doc });
      aviso("Presets gravados");
      recarregar();
    } catch (e) {
      setErro((e as Error).message);
    }
  }
  return (
    <Cartao titulo={`Presets (${(config?.presets ?? []).length})`} id="cfg-presets">
      <table className="tabela"><thead><tr><th>Preset</th><th>Validação</th><th>Reparos</th><th>Descrição</th></tr></thead>
        <tbody>{(config?.presets ?? []).map((p: any) => <tr key={p.id}><td>{p.nome} <code>{p.id}</code></td><td>{p.validator_mode ?? "—"}</td><td>{p.max_retries ?? "—"}</td><td>{p.descricao}</td></tr>)}</tbody></table>
      <details><summary>Editar (JSON)</summary>
        <textarea className="codigo" rows={16} value={texto} onChange={(e) => setTexto(e.target.value)} spellCheck={false} />
        <p className="nota">Presets só restringem: não ligam rede, ferramentas nem frontier em modo privado.</p>
        <button onClick={gravar}>Gravar presets</button>
      </details>
      <Erro erro={erro} />
    </Cartao>
  );
}

function Perfis() {
  const { aviso } = useAlfred();
  const { reiniciar, modal } = useReinicio();
  const lista = useRota<any>("/v1/config/perfis");
  const audit = useRota<any>("/v1/config/auditoria");
  const [nome, setNome] = useState("");
  const [erro, setErro] = useState<string | null>(null);
  async function acao(n: string, a: string) {
    setErro(null);
    try {
      const r = await api.post(`/v1/config/perfis/${n}`, { acao: a });
      aviso(a === "salvar" ? `Perfil ${n} salvo` : `Perfil ${n} aplicado`);
      lista.carregar();
      audit.carregar();
      if (r.reiniciar) await reiniciar(false);
    } catch (e) {
      setErro((e as Error).message);
    }
  }
  return (
    <Cartao titulo="Perfis de configuração" id="cfg-perfis">
      <div className="filtros">
        <input placeholder="nome (a-z, 0-9, - e _)" value={nome} onChange={(e) => setNome(e.target.value)} data-testid="perfil-nome" />
        <button onClick={() => acao(nome, "salvar")} disabled={!/^[a-z0-9][a-z0-9_-]{0,39}$/.test(nome)} data-testid="perfil-salvar">Salvar atual como perfil</button>
      </div>
      {!(lista.dados?.data ?? []).length ? <Vazio>Nenhum perfil salvo.</Vazio> : (
        <ul className="lista">{lista.dados.data.map((p: any) => {
          const n = typeof p === "string" ? p : p.nome;
          return <li key={n}><code>{n}</code> <button className="sec pequeno" onClick={() => acao(n, "aplicar")}>Aplicar</button></li>;
        })}</ul>
      )}
      <details><summary>Auditoria de configuração</summary>
        <ul>{(audit.dados?.data ?? []).map((a: any, i: number) => <li key={i}>{fmtData(a.em)} — {a.evento} {a.perfil ?? ""} {a.motivo ?? ""}</li>)}</ul>
      </details>
      <Erro erro={erro} />
      {modal}
    </Cartao>
  );
}

function EsteirasCfg() {
  const { config, recarregar, aviso } = useAlfred();
  const [novo, setNovo] = useState("");
  const [erro, setErro] = useState<string | null>(null);
  const repos: string[] = config?.app?.esteiras ?? [];
  async function gravar(l: string[]) {
    setErro(null);
    try {
      await api.put("/v1/config", { app: { esteiras: l } });
      aviso("Esteiras gravadas");
      setNovo("");
      recarregar();
    } catch (e) {
      setErro((e as Error).message);
    }
  }
  return (
    <Cartao titulo="Repositórios de esteira" id="cfg-esteiras">
      <ul className="lista">{repos.map((r) => <li key={r}><code>{r}</code> <button className="link" onClick={() => gravar(repos.filter((x) => x !== r))}>remover</button></li>)}</ul>
      <div className="filtros">
        <input placeholder="/caminho/absoluto/do/repositório" value={novo} onChange={(e) => setNovo(e.target.value)} />
        <button onClick={() => gravar([...repos, novo.trim()])} disabled={!novo.trim().startsWith("/")}>Adicionar</button>
      </div>
      <Erro erro={erro} />
    </Cartao>
  );
}

const NOMES_CHAVES: Record<string, string> = {
  ALFRED_ANTHROPIC_KEY: "Anthropic (API)", ALFRED_OPENAI_KEY: "OpenAI (API)", ALFRED_OPENROUTER_KEY: "OpenRouter (API)",
  HARNESS_BRIDGE_AUTH_SECRET: "Segredo HMAC da bridge",
};

function Chaves() {
  const { app, aviso, recarregar } = useAlfred();
  const { reiniciar, modal } = useReinicio();
  const [editando, setEditando] = useState<string | null>(null);
  const [valor, setValor] = useState("");
  const [erro, setErro] = useState<string | null>(null);
  async function gravar(nome: string, v: string) {
    setErro(null);
    try {
      await ponte().definirChave(nome, v);
      setEditando(null);
      setValor("");
      aviso(v ? "Chave guardada no cofre do sistema" : "Chave removida");
      await recarregar();
      await reiniciar(false);
    } catch (e) {
      setErro((e as Error).message.replace(/^Error invoking remote method '[^']+': (Error: )?/, ""));
    }
  }
  return (
    <Cartao titulo="Chaves e segredos" id="cfg-chaves">
      {!app?.cofre && <Faixa tipo="erro">Cofre do sistema indisponível: chaves não podem ser guardadas com segurança.</Faixa>}
      <table className="tabela"><tbody>{Object.entries(NOMES_CHAVES).map(([k, n]) => (
        <tr key={k}><td>{n}</td><td><OkNao ok={!!app?.chaves?.[k]} sim="configurada" nao="ausente" /></td>
          <td className="acoes"><button className="sec pequeno" onClick={() => { setEditando(k); setValor(""); }} disabled={!app?.cofre}>Definir</button>
            {app?.chaves?.[k] && <button className="link" onClick={() => gravar(k, "")}>remover</button>}</td></tr>
      ))}</tbody></table>
      <p className="nota">Os valores nunca voltam para a tela: só "configurada/ausente".</p>
      <Modal titulo={`Definir ${editando ? NOMES_CHAVES[editando] : ""}`} aberto={!!editando} fechar={() => setEditando(null)}
        rodape={<><button className="sec" onClick={() => setEditando(null)}>Cancelar</button><button disabled={!valor} onClick={() => gravar(editando!, valor)}>Guardar</button></>}>
        <input type="password" autoComplete="off" value={valor} onChange={(e) => setValor(e.target.value)} />
      </Modal>
      <Erro erro={erro} />
      {modal}
    </Cartao>
  );
}

function Sistema() {
  const { app, recarregar, aviso } = useAlfred();
  const [at, setAt] = useState(app?.atualizacao);
  useEffect(() => ponte().aoAtualizacao(setAt), []);
  useEffect(() => setAt(app?.atualizacao), [app?.atualizacao]);
  async function autostart(ligar: boolean) {
    await ponte().autostart(ligar);
    try { await api.put("/v1/config", { app: { iniciar_com_sistema: ligar } }); } catch { /* o arquivo .desktop já reflete */ }
    aviso(ligar ? "Iniciar com o sistema: ligado" : "Iniciar com o sistema: desligado");
    recarregar();
  }
  return (
    <Cartao titulo="Sistema e atualização" id="cfg-sistema">
      <label className="opcao"><input type="checkbox" checked={!!app?.autostart} onChange={(e) => autostart(e.target.checked)} data-testid="autostart" />
        <span>Iniciar com o sistema (minimizado na bandeja)</span></label>
      <p className="nota">Fechar a janela mantém o Alfred na bandeja com os jobs rodando; "Sair" encerra tudo.</p>
      <Kv itens={[["Versão", app?.versao], ["Atualização", <>{at?.estado}{at?.versao ? ` · ${at.versao}` : ""}{at?.progresso ? ` · ${at.progresso}%` : ""}{at?.erro ? <em> — {at.erro}</em> : null}</>]]} />
      <div className="rodape-passo">
        <button className="sec" onClick={async () => setAt(await ponte().verificarAtualizacao())}>Verificar atualização</button>
        {at?.estado === "pronta" && <button onClick={() => ponte().instalarAtualizacao()}>Reiniciar e atualizar</button>}
      </div>
      <p className="nota">Atualizações vêm da página de releases do projeto; o pacote é conferido por SHA-512 antes de instalar.</p>
    </Cartao>
  );
}

function Backup() {
  const { aviso, recarregar } = useAlfred();
  const lista = useRota<any>("/v1/backup");
  const [restaurar, setRestaurar] = useState<string | null>(null);
  const [jobs, setJobs] = useState<number | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  async function criar() {
    setErro(null);
    try {
      const r = await api.post("/v1/backup", {});
      aviso(`Backup criado: ${r.arquivo}`);
      lista.carregar();
    } catch (e) {
      setErro((e as Error).message);
    }
  }
  async function confirmar(forcar = false) {
    if (!restaurar) return;
    setErro(null);
    try {
      const r = await ponte().restaurarBackup(restaurar, forcar);
      if (!r.ok && r.jobs) { setJobs(r.jobs); return; }
      aviso(`Restaurado. Cópia de segurança do estado anterior: ${r.seguranca ?? "nenhuma"}`);
      setRestaurar(null);
      setJobs(null);
      await recarregar();
      lista.carregar();
    } catch (e) {
      setErro((e as Error).message.replace(/^Error invoking remote method '[^']+': (Error: )?/, ""));
    }
  }
  return (
    <Cartao titulo="Backup e restauração do histórico" id="cfg-backup"
      acoes={<><button onClick={criar} data-testid="backup-criar">Criar backup</button>
        <button className="sec" onClick={async () => { const r = await ponte().importarBackup(); if (r.ok) { aviso(`Importado: ${r.arquivo}`); lista.carregar(); } }}>Importar…</button>
        <button className="sec" onClick={() => ponte().abrirPastaBackups()}>Abrir pasta</button></>}>
      {!(lista.dados?.data ?? []).length ? <Vazio>Nenhum backup ainda.</Vazio> : (
        <table className="tabela"><thead><tr><th>Arquivo</th><th>Criado</th><th>Tamanho</th><th /></tr></thead>
          <tbody>{lista.dados.data.map((b: any) => (
            <tr key={b.arquivo}><td><code>{b.arquivo}</code></td><td>{fmtData(b.criado)}</td><td>{Math.round(b.bytes / 1024)} KiB</td>
              <td><button className="sec pequeno" onClick={() => setRestaurar(b.arquivo)} data-testid="backup-restaurar">Restaurar</button></td></tr>
          ))}</tbody></table>
      )}
      <p className="nota">Backups ficam na pasta de dados do app (0600). Restaurar para o serviço, guarda uma cópia do estado atual e troca o banco.</p>
      <Modal titulo="Restaurar backup" aberto={!!restaurar} fechar={() => { setRestaurar(null); setJobs(null); }}
        rodape={<><button className="sec" onClick={() => setRestaurar(null)}>Cancelar</button>
          <button className="perigo" onClick={() => confirmar(jobs !== null)} data-testid="backup-confirmar">{jobs !== null ? "Cancelar jobs e restaurar" : "Restaurar"}</button></>}>
        <p>O histórico atual será substituído por <code>{restaurar}</code>. Antes disso o app guarda uma cópia de segurança do estado atual.</p>
        {jobs !== null && <Faixa tipo="erro">{jobs} trabalho(s) em andamento serão cancelados.</Faixa>}
      </Modal>
      <Erro erro={erro} />
    </Cartao>
  );
}

function ProjetosConversas() {
  const { projetos, conversas, irPara, definirTema, tema } = useAlfred();
  const [papeis, setPapeis] = useState<any>(null);
  useEffect(() => { api.get("/v1/agente/papeis").then((r) => setPapeis(r.papeis)).catch(() => null); }, []);
  return (
    <>
      <Cartao titulo="Projetos" id="cfg-projetos">
        {projetos.length === 0 ? <p className="nota">Nenhum projeto.</p> : (
          <table className="tabela"><tbody>{projetos.map((p) => (
            <tr key={p.id}><td><button className="link" onClick={() => irPara("projeto", { id: p.id })}>{p.nome}</button></td>
              <td>{p.modo_padrao}</td><td>{p.indexacao ? "indexado" : "sem índice"}</td>
              <td className="nota">{Object.entries(p.permissoes).filter(([, v]) => v !== "perguntar").map(([k, v]) => `${k}: ${v}`).join(" · ")}</td></tr>))}</tbody></table>
        )}
        <p className="nota">Permissões, diretórios padrão, índice e esteira ficam na página de cada projeto.</p>
      </Cartao>
      <Cartao titulo="Conversas" id="cfg-conversas">
        <p className="nota">{conversas.length} conversa(s) ({conversas.filter((c) => !c.projeto_id).length} avulsas). Os diretórios ficam nos detalhes da conversa; o modelo fica no composer e o regime em Opções → Modo.</p>
      </Cartao>
      <Cartao titulo="Agente" id="cfg-agente">
        <p className="nota">No Livre, o agente escreve e executa direto na pasta, com ponto de retorno. No Equilibrado, pede aprovação para escrita e efeitos externos. No Protegido, usa sandbox e worktree com diff aprovado.
          Papéis com instrução, destino e orçamento de contexto próprios (pacote compacto):</p>
        {papeis && <table className="tabela"><tbody>{Object.entries(papeis).map(([k, v]: any) => (
          <tr key={k}><td><b>{k}</b></td><td>{v.destino}</td><td>{v.tokens} tokens</td><td className="nota">{v.instrucao}</td></tr>))}</tbody></table>}
      </Cartao>
      <Cartao titulo="Memória" id="cfg-memoria">
        <p className="nota">Fatos e decisões são gravados com fonte (linhas "Decisão: …", "Fato: …", /lembrar, /decisao e decisões após recusa), sempre editáveis e apagáveis. Segredos nunca entram.</p>
        <button className="sec" onClick={() => irPara("memoria")}>Abrir Contexto e memória</button>
      </Cartao>
      <Cartao titulo="Aparência" id="cfg-tema">
        <div className="acoes"><span className="nota">Tema atual: {tema}</span>
          <button className="sec pequeno" onClick={() => definirTema("claro")}>claro</button>
          <button className="sec pequeno" onClick={() => definirTema("escuro")}>escuro</button>
          <button className="sec pequeno" onClick={() => definirTema("sistema")}>do sistema</button></div>
      </Cartao>
    </>
  );
}

export default function Configuracoes() {
  const { config } = useAlfred();
  return (
    <Pagina titulo="Configurações" sub={<>Gravadas na pasta de dados do app. <Selo>modo: {config?.modo}</Selo></>}>
      <ProjetosConversas />
      <PerfilGlobal />
      <Modo />
      <Orcamento />
      <Harness />
      <Presets />
      <Perfis />
      <EsteirasCfg />
      <Chaves />
      <Sistema />
      <Backup />
    </Pagina>
  );
}
