// Layout v3: sidebar de projetos e conversas, conversa central, painel direito (na conversa) e
// ferramentas (as telas do harness) num grupo recolhível. Monocromático; logo preservado.
import type React from "react";
import { useEffect, useMemo, useState } from "react";
import { fmtCusto, ponte } from "./api";
import { Estado, Faixa, Logo, Modal } from "./componentes";
import { ProvedorAlfred, useAlfred } from "./contexto";
import Api from "./telas/Api";
import Configuracoes from "./telas/Configuracoes";
import Conversa from "./telas/Conversa";
import Custos from "./telas/Custos";
import Decisoes from "./telas/Decisoes";
import Diagnostico from "./telas/Diagnostico";
import Esteiras from "./telas/Esteiras";
import Historico from "./telas/Historico";
import Jobs from "./telas/Jobs";
import Memoria from "./telas/Memoria";
import Modelos from "./telas/Modelos";
import NovaConsulta from "./telas/NovaConsulta";
import Onboarding from "./telas/Onboarding";
import Privacidade from "./telas/Privacidade";
import Projeto from "./telas/Projeto";
import Projetos, { NovaConversa } from "./telas/Projetos";
import Skills from "./telas/Skills";
import Sobre from "./telas/Sobre";
import Validadores from "./telas/Validadores";
import VisaoGeral from "./telas/VisaoGeral";

export const TELAS: { id: string; nome: string; atalho?: string; C: () => React.JSX.Element }[] = [
  { id: "decisoes", nome: "Caixa de decisões", atalho: "Ctrl+D", C: Decisoes },
  { id: "jobs", nome: "Jobs", atalho: "Ctrl+J", C: Jobs },
  { id: "historico", nome: "Busca e histórico", atalho: "Ctrl+H", C: Historico },
  { id: "memoria", nome: "Contexto e memória", atalho: "Ctrl+M", C: Memoria },
  { id: "skills", nome: "Skills e agentes", C: Skills },
  { id: "esteiras", nome: "Esteiras", C: Esteiras },
  { id: "visao", nome: "Visão geral", C: VisaoGeral },
  { id: "nova", nome: "Consulta direta", C: NovaConsulta },
  { id: "modelos", nome: "Modelos e hardware", C: Modelos },
  { id: "validadores", nome: "Validadores e sandbox", C: Validadores },
  { id: "privacidade", nome: "Modos e privacidade", C: Privacidade },
  { id: "custos", nome: "Custos e telemetria", C: Custos },
  { id: "api", nome: "API e bridge", C: Api },
  { id: "diagnostico", nome: "Diagnóstico", C: Diagnostico },
  { id: "config", nome: "Configurações", atalho: "Ctrl+,", C: Configuracoes },
  { id: "sobre", nome: "Sobre", C: Sobre },
];
const PRINCIPAIS: Record<string, () => React.JSX.Element> = { projetos: Projetos, projeto: Projeto, conversa: Conversa };

const ATALHOS: [string, string][] = [
  ["Ctrl+N", "Nova conversa"], ["Enter", "Enviar (Shift+Enter quebra linha)"], ["/", "Comandos no composer"],
  ["Ctrl+P", "Projetos"], ["Ctrl+D", "Caixa de decisões"], ["Ctrl+J", "Jobs"], ["Ctrl+H", "Busca e histórico"],
  ["Ctrl+M", "Contexto e memória"], ["Ctrl+,", "Configurações"], ["Ctrl+R", "Recarregar dados"],
  ["Ctrl+W", "Fechar para a bandeja"], ["Ctrl+Q", "Sair (avisa se houver trabalho)"], ["?", "Esta ajuda"],
];

function Lateral({ novaConversa, sair, ajuda }: { novaConversa: () => void; sair: () => void; ajuda: () => void }) {
  const { projetos, conversas, tela, params, irPara, decisoes, aprovacoes, diario, config } = useAlfred();
  const [filtro, setFiltro] = useState("");
  const [abertos, setAbertos] = useState<Record<string, boolean>>({});
  const f = filtro.trim().toLowerCase();
  const porProjeto = useMemo(() => {
    const m: Record<string, any[]> = {};
    for (const c of conversas) (m[c.projeto_id ?? "_avulsas"] ??= []).push(c);
    return m;
  }, [conversas]);
  const casa = (t: string) => !f || (t ?? "").toLowerCase().includes(f);
  const pendentes = decisoes.length + aprovacoes.length;
  const modo = config?.modo ?? "…";
  const itemConversa = (c: any) => (
    <button key={c.id} className={`item ${tela === "conversa" && params.id === c.id ? "ativo" : ""}`}
      onClick={() => irPara("conversa", { id: c.id })} data-testid={`conv-${c.id}`} title={c.titulo}>
      <Estado estado={c.estado} />
      <span className="titulo">{c.titulo || "Nova conversa"}</span>
      {c.pendentes > 0 && <span className="contador alerta">{c.pendentes}</span>}
    </button>
  );
  return (
    <nav className="lateral" aria-label="Projetos e conversas">
      <div className="lateral-topo">
        <Logo tamanho={30} />
        <span className="nome">Alfred</span>
      </div>
      <div className="lateral-busca">
        <input placeholder="Buscar projetos e conversas" value={filtro} onChange={(e) => setFiltro(e.target.value)}
          data-testid="busca-lateral" aria-label="Buscar projetos e conversas" />
      </div>
      <div className="lateral-acoes">
        <button onClick={novaConversa} data-testid="nova-conversa">+ Nova conversa</button>
      </div>
      <div className="lateral-lista">
        <button className={`item ${tela === "projetos" ? "ativo" : ""}`} onClick={() => irPara("projetos")} data-testid="ir-projetos">
          <span className="titulo">Projetos</span>
        </button>
        {projetos.filter((p) => casa(p.nome) || (porProjeto[p.id] ?? []).some((c) => casa(c.titulo))).map((p) => {
          const convs = (porProjeto[p.id] ?? []).filter((c) => casa(c.titulo) || casa(p.nome));
          const aberto = abertos[p.id] ?? true;
          return (
            <div className="grupo" key={p.id}>
              <div className="grupo-cab">
                <button className="fantasma pequeno" onClick={() => setAbertos((a) => ({ ...a, [p.id]: !aberto }))}
                  aria-expanded={aberto}>{aberto ? "▾" : "▸"}</button>
                <button className="link" style={{ textDecoration: "none", flex: 1, textAlign: "left" }}
                  onClick={() => irPara("projeto", { id: p.id })} data-testid={`proj-${p.id}`}>{p.nome}</button>
              </div>
              {aberto && convs.map(itemConversa)}
            </div>
          );
        })}
        {(porProjeto._avulsas ?? []).filter((c) => casa(c.titulo)).length > 0 && (
          <div className="grupo">
            <div className="grupo-cab">Avulsas</div>
            {(porProjeto._avulsas ?? []).filter((c) => casa(c.titulo)).map(itemConversa)}
          </div>
        )}
      </div>
      <div className="ferramentas">
        <details open={TELAS.some((t) => t.id === tela)}>
          <summary>Ferramentas</summary>
          {TELAS.map((t) => (
            <button key={t.id} className={`item ${t.id === tela ? "ativo" : ""}`} onClick={() => irPara(t.id)} title={t.atalho} data-tela={t.id}>
              <span className="titulo">{t.nome}</span>
              {t.id === "decisoes" && pendentes > 0 && <span className="contador alerta">{pendentes}</span>}
            </button>
          ))}
        </details>
      </div>
      <div className="lateral-rodape">
        <div className="linha">
          <button className={pendentes ? "alerta pequeno" : "sec pequeno"} onClick={() => irPara("decisoes")} data-testid="selo-decisoes">
            decisões: {pendentes}
          </button>
          <span className="selo" title="Modo de privacidade">modo {modo}</span>
        </div>
        {diario && (
          <button className="fantasma pequeno" style={{ textAlign: "left" }} onClick={() => irPara("custos")} data-testid="orcamento-dia">
            hoje: {fmtCusto(diario.custo_usd, diario.custo_usd_conhecido, diario.chamadas_sem_custo)}
            {diario.sem_teto ? " · sem teto" : diario.percentual !== null ? ` · ${diario.percentual}% do teto` : ""}
          </button>
        )}
        <div className="linha">
          <button className="link" onClick={ajuda}>Atalhos (?)</button>
          <button className="link" onClick={sair} data-testid="sair">Sair</button>
        </div>
      </div>
    </nav>
  );
}

function Moldura() {
  const ctx = useAlfred();
  const { app, config, tela, irPara, degradacoes, avisos, recarregar, params } = ctx;
  const [ajuda, setAjuda] = useState(false);
  const [nova, setNova] = useState(false);
  const [sairJobs, setSairJobs] = useState<number | null>(null);
  const sair = async () => { const r = await ponte().sair(false); if (!r.ok) setSairJobs(r.jobs ?? 1); };

  useEffect(() => {
    const f = async (e: KeyboardEvent) => {
      const emCampo = (e.target as HTMLElement)?.closest("input, textarea, select");
      const k = e.key.toLowerCase();
      if (e.ctrlKey && !e.altKey) {
        const mapa: Record<string, string> = { d: "decisoes", j: "jobs", h: "historico", m: "memoria", ",": "config", p: "projetos" };
        if (mapa[k]) { e.preventDefault(); irPara(mapa[k]); return; }
        if (k === "n") { e.preventDefault(); setNova(true); return; }
        if (k === "r") { e.preventDefault(); recarregar(); return; }
        if (k === "w") { e.preventDefault(); ponte().esconder(); return; }
        if (k === "q") { e.preventDefault(); sair(); return; }
      }
      if (!emCampo && e.key === "?") setAjuda(true);
    };
    window.addEventListener("keydown", f);
    return () => window.removeEventListener("keydown", f);
  }, [irPara, recarregar]);

  if (!app) return <div className="inicial"><Logo tamanho={72} /><span>Iniciando o Alfred…</span></div>;
  const precisaOnboarding = config && !config.app?.onboarding_concluido;
  const Principal = PRINCIPAIS[tela];
  const Tela = Principal ?? TELAS.find((t) => t.id === tela)?.C ?? Projetos;
  const naConversa = tela === "conversa" && !precisaOnboarding;

  return (
    <div className={`moldura ${naConversa ? "com-painel" : ""}`}>
      <Lateral novaConversa={() => setNova(true)} sair={sair} ajuda={() => setAjuda(true)} />
      {naConversa ? <Conversa key={params.id} /> : <div className="centro">
        {degradacoes.length > 0 && !precisaOnboarding && (
          <div className="degradacoes" data-testid="degradacoes">
            {degradacoes.map((d) => (
              <Faixa key={d.id} tipo={d.id === "sidecar" ? "erro" : "aviso"}>
                {d.texto} <button className="link" onClick={() => irPara(d.tela)}>ver</button>
              </Faixa>
            ))}
          </div>
        )}
        {app.sidecar.fase !== "rodando" && app.sidecar.fase !== "falhou" && (
          <div className="degradacoes"><Faixa tipo="info">Serviço local {app.sidecar.fase}…</Faixa></div>
        )}
        {precisaOnboarding ? <main className="conteudo"><Onboarding /></main>
          : <main className="conteudo" data-testid="conteudo"><div className="conteudo estreito" style={{ padding: 0, overflow: "visible" }}><Tela /></div></main>}
      </div>}
      <div className="avisos" aria-live="polite">
        {avisos.map((a) => <div key={a.id} className={`aviso aviso-${a.tipo}`}>{a.texto}</div>)}
      </div>
      <NovaConversa aberto={nova} fechar={() => setNova(false)} />
      <Modal titulo="Atalhos de teclado" aberto={ajuda} fechar={() => setAjuda(false)}>
        <table className="tabela"><tbody>{ATALHOS.map(([k, v]) => <tr key={k}><td><kbd>{k}</kbd></td><td>{v}</td></tr>)}</tbody></table>
      </Modal>
      <Modal titulo="Há trabalho em andamento" aberto={sairJobs !== null} fechar={() => setSairJobs(null)}
        rodape={<>
          <button className="sec" onClick={() => setSairJobs(null)}>Cancelar</button>
          <button className="perigo" onClick={() => ponte().sair(true)}>Sair mesmo assim</button>
        </>}>
        <p>{sairJobs} trabalho(s) em execução (jobs ou turnos). Sair encerra o serviço local; turnos em execução
          continuam do mesmo ponto quando o Alfred abrir de novo. Para manter tudo rodando, feche a janela (fica na bandeja).</p>
      </Modal>
    </div>
  );
}

export default function App() {
  return (
    <ProvedorAlfred>
      <Moldura />
    </ProvedorAlfred>
  );
}
