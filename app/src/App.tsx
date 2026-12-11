// Fase S (D8): abre direto numa conversa pronta; sidebar mínima (Nova conversa, recentes, projetos);
// tudo o mais atrás de Opções. As telas completas continuam existindo, acessíveis pelas Opções.
import type React from "react";
import { useEffect, useMemo, useState } from "react";
import { api, fmtCusto, novoId, ponte } from "./api";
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
import Opcoes from "./telas/Opcoes";
import Projetos from "./telas/Projetos";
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
  { id: "config", nome: "Configurações", C: Configuracoes },
  { id: "onboarding", nome: "Assistente de configuração", C: Onboarding },
  { id: "sobre", nome: "Sobre", C: Sobre },
];
const PRINCIPAIS: Record<string, () => React.JSX.Element> = { projetos: Projetos, projeto: Projeto, conversa: Conversa };

const ATALHOS: [string, string][] = [
  ["Ctrl+N", "Nova conversa"], ["Enter", "Enviar (Shift+Enter quebra linha)"], ["/", "Comandos no composer (/pasta, /modo…)"],
  ["Ctrl+P", "Projetos"], ["Ctrl+D", "Caixa de decisões"], ["Ctrl+J", "Jobs"], ["Ctrl+H", "Busca e histórico"],
  ["Ctrl+M", "Contexto e memória"], ["Ctrl+,", "Opções"], ["Ctrl+R", "Recarregar dados"],
  ["Ctrl+W", "Fechar para a bandeja"], ["Ctrl+Q", "Sair (avisa se houver trabalho)"], ["?", "Esta ajuda"],
];

function Lateral({ novaConversa, sair, ajuda, opcoes }: { novaConversa: () => void; sair: () => void; ajuda: () => void; opcoes: () => void }) {
  const { projetos, conversas, tela, params, irPara, decisoes, aprovacoes, diario, recarregarLateral, aviso, app } = useAlfred();
  const [filtro, setFiltro] = useState("");
  const [confirmando, setConfirmando] = useState<string | null>(null);
  // 2.3.2: excluir uma conversa pela própria lista (pede confirmação; a aberta, se excluída, dá lugar a uma nova)
  const excluir = async (c: any) => {
    try {
      await api.del(`/v1/conversas/${c.id}`);
      setConfirmando(null);
      await recarregarLateral();
      if (tela === "conversa" && params.id === c.id) novaConversa();
    } catch (e: any) { aviso(`Não deu para excluir a conversa: ${e?.message ?? e}`, "erro"); }
  };
  const [abertos, setAbertos] = useState<Record<string, boolean>>({});
  const f = filtro.trim().toLowerCase();
  const porProjeto = useMemo(() => {
    const m: Record<string, any[]> = {};
    for (const c of conversas) (m[c.projeto_id ?? "_avulsas"] ??= []).push(c);
    return m;
  }, [conversas]);
  const casa = (t: string) => !f || (t ?? "").toLowerCase().includes(f);
  const pendentes = decisoes.length + aprovacoes.length;
  // Recentes: conversas com conteúdo (a vazia aberta agora também aparece), mais novas primeiro.
  const recentes = conversas.filter((c) => (c.n_turnos > 0 || c.mensagens > 0 || (tela === "conversa" && params.id === c.id)) && casa(c.titulo)).slice(0, 15);
  const itemConversa = (c: any) => confirmando === c.id ? (
    <div key={c.id} className="item item-confirmar" data-testid={`excluir-confirmar-${c.id}`}>
      <span className="titulo">Excluir “{c.titulo || "Nova conversa"}”?</span>
      <button className="pequeno" onClick={() => excluir(c)} data-testid={`excluir-sim-${c.id}`}>Excluir</button>
      <button className="fantasma pequeno" onClick={() => setConfirmando(null)} data-testid={`excluir-nao-${c.id}`}>Não</button>
    </div>
  ) : (
    <div key={c.id} className="item-conversa">
      <button className={`item ${tela === "conversa" && params.id === c.id ? "ativo" : ""}`}
        onClick={() => irPara("conversa", { id: c.id })} data-testid={`conv-${c.id}`} title={c.titulo}>
        <Estado estado={c.estado} />
        <span className="titulo">{c.titulo || "Nova conversa"}</span>
        {c.pendentes > 0 && <span className="contador alerta">{c.pendentes}</span>}
      </button>
      <button className="excluir-conversa" onClick={() => setConfirmando(c.id)} data-testid={`excluir-${c.id}`}
        title="Excluir conversa" aria-label={`Excluir conversa ${c.titulo || "Nova conversa"}`}>×</button>
    </div>
  );
  return (
    <nav className="lateral" aria-label="Conversas e projetos">
      <div className="lateral-topo">
        <Logo tamanho={30} />
        <span className="nome">Alfred</span>
      </div>
      <div className="lateral-acoes">
        <button onClick={novaConversa} data-testid="nova-conversa">+ Nova conversa</button>
      </div>
      <div className="lateral-busca">
        <input placeholder="Buscar conversas" value={filtro} onChange={(e) => setFiltro(e.target.value)}
          data-testid="busca-lateral" aria-label="Buscar conversas e projetos" />
      </div>
      <div className="lateral-lista">
        <div className="grupo" data-testid="recentes">
          <div className="grupo-cab">Recentes</div>
          {recentes.length === 0 && <div className="nota" style={{ padding: "2px 9px" }}>Suas conversas aparecem aqui.</div>}
          {recentes.map(itemConversa)}
        </div>
        <div className="grupo">
          <div className="grupo-cab">
            <button className="link" style={{ textDecoration: "none", color: "inherit" }} onClick={() => irPara("projetos")} data-testid="ir-projetos">Projetos</button>
          </div>
          {projetos.filter((p) => casa(p.nome) || (porProjeto[p.id] ?? []).some((c) => casa(c.titulo))).map((p) => {
            const convs = (porProjeto[p.id] ?? []).filter((c) => casa(c.titulo) || casa(p.nome));
            const aberto = abertos[p.id] ?? false;
            return (
              <div key={p.id}>
                <div className="item-projeto">
                  <button className="fantasma pequeno" onClick={() => setAbertos((a) => ({ ...a, [p.id]: !aberto }))} aria-expanded={aberto}>{aberto ? "▾" : "▸"}</button>
                  <button className={`item ${tela === "projeto" && params.id === p.id ? "ativo" : ""}`} onClick={() => irPara("projeto", { id: p.id })} data-testid={`proj-${p.id}`}>
                    <span className="titulo">{p.nome}</span><span className="sub">{convs.length}</span></button>
                </div>
                {aberto && <div className="sub-lista">{convs.map(itemConversa)}</div>}
              </div>
            );
          })}
          {projetos.length === 0 && <div className="nota" style={{ padding: "2px 9px" }}>Nenhum ainda — diga "transforma isso num projeto".</div>}
        </div>
      </div>
      <div className="lateral-rodape">
        <button className="sec" onClick={opcoes} data-testid="abrir-opcoes">Opções</button>
        <div className="linha">
          {diario && <span className="nota" data-testid="orcamento-dia" title="Gasto de hoje (sem bloquear nada por padrão)">
            hoje: {fmtCusto(diario.custo_usd, diario.custo_usd_conhecido, diario.chamadas_sem_custo)}</span>}
          {pendentes > 0 && <button className="alerta pequeno" onClick={() => irPara("decisoes")} data-testid="selo-decisoes">decisões: {pendentes}</button>}
        </div>
        <div className="linha">
          <button className="link" onClick={ajuda}>Atalhos (?)</button>
          <button className="link" onClick={sair} data-testid="sair">Sair</button>
        </div>
        {/* 2.3.4: a versão vem do empacotamento (app.getVersion), nunca de texto fixo; um toque abre o Sobre */}
        <button className="link versao-app" onClick={() => irPara("sobre")} data-testid="versao-app"
          title="Versão instalada — abrir o Sobre">Alfred {app?.versao ?? "…"}</button>
      </div>
    </nav>
  );
}

function Moldura() {
  const ctx = useAlfred();
  const { app, tela, irPara, degradacoes, avisos, recarregar, recarregarLateral, params, aviso, opcoes, abrirOpcoes } = ctx;
  const [ajuda, setAjuda] = useState(false);
  const setOpcoes = abrirOpcoes;
  const [sairPendente, setSairPendente] = useState<{ jobs: number; handoffs: number } | null>(null);
  const sair = async () => { const r = await ponte().sair(false); if (!r.ok) setSairPendente({ jobs: r.jobs ?? 0, handoffs: r.handoffs ?? 0 }); };
  const novaConversa = async () => {
    try { const c = await api.post("/v1/conversas", { command_id: novoId("nova") }); await recarregarLateral(); irPara("conversa", { id: c.id }); }
    catch (e) { aviso((e as Error).message, "erro"); }
  };
  const rodando = app?.sidecar.fase === "rodando";

  // A1: ao abrir, cai numa conversa pronta (reaproveita a avulsa vazia; senão cria na última pasta).
  useEffect(() => {
    if (tela !== "inicio" || !rodando) return;
    api.post("/v1/conversas/inicial", {}).then(async (c: any) => { await recarregarLateral(); irPara("conversa", { id: c.id }); })
      .catch(() => irPara("projetos"));
  }, [tela, rodando, irPara, recarregarLateral]);

  useEffect(() => {
    const f = async (e: KeyboardEvent) => {
      const emCampo = (e.target as HTMLElement)?.closest("input, textarea, select");
      const k = e.key.toLowerCase();
      if (e.ctrlKey && !e.altKey) {
        const mapa: Record<string, string> = { d: "decisoes", j: "jobs", h: "historico", m: "memoria", p: "projetos" };
        if (mapa[k]) { e.preventDefault(); irPara(mapa[k]); return; }
        if (k === ",") { e.preventDefault(); setOpcoes(true); return; }
        if (k === "n") { e.preventDefault(); novaConversa(); return; }
        if (k === "r") { e.preventDefault(); recarregar(); return; }
        if (k === "w") { e.preventDefault(); ponte().esconder(); return; }
        if (k === "q") { e.preventDefault(); sair(); return; }
      }
      if (!emCampo && e.key === "?") setAjuda(true);
    };
    window.addEventListener("keydown", f);
    return () => window.removeEventListener("keydown", f);
  }, [irPara, recarregar]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!app || (tela === "inicio" && app.sidecar.fase !== "falhou")) return <div className="inicial"><Logo tamanho={72} /><span>{app ? "Abrindo uma conversa…" : "Iniciando o Alfred…"}</span></div>;
  const Principal = PRINCIPAIS[tela];
  const Tela = Principal ?? TELAS.find((t) => t.id === tela)?.C ?? Projetos;
  const naConversa = tela === "conversa";

  return (
    <div className={`moldura ${naConversa ? "na-conversa" : ""}`}>
      <Lateral novaConversa={novaConversa} sair={sair} ajuda={() => setAjuda(true)} opcoes={() => setOpcoes(true)} />
      {naConversa ? <Conversa key={params.id} /> : <div className="centro">
        {degradacoes.some((d) => d.id === "sidecar") && (
          <div className="degradacoes" data-testid="degradacoes">
            {degradacoes.filter((d) => d.id === "sidecar").map((d) => (
              <Faixa key={d.id} tipo="erro">{d.texto} <button className="link" onClick={() => irPara(d.tela)}>ver</button></Faixa>))}
          </div>
        )}
        {app.sidecar.fase !== "rodando" && app.sidecar.fase !== "falhou" && (
          <div className="degradacoes"><Faixa tipo="info">Serviço local {app.sidecar.fase}…</Faixa></div>
        )}
        <main className="conteudo" data-testid="conteudo"><div className="conteudo estreito" style={{ padding: 0, overflow: "visible" }}><Tela /></div></main>
      </div>}
      <div className="avisos" aria-live="polite">
        {avisos.map((a) => <div key={a.id} className={`aviso aviso-${a.tipo}`}>{a.texto}</div>)}
      </div>
      {!naConversa && <Opcoes aberto={opcoes} fechar={() => setOpcoes(false)} />}
      <Modal titulo="Atalhos de teclado" aberto={ajuda} fechar={() => setAjuda(false)}>
        <table className="tabela"><tbody>{ATALHOS.map(([k, v]) => <tr key={k}><td><kbd>{k}</kbd></td><td>{v}</td></tr>)}</tbody></table>
      </Modal>
      <Modal titulo="Há atividade em andamento" aberto={sairPendente !== null} fechar={() => setSairPendente(null)}
        rodape={<>
          <button className="sec" onClick={() => setSairPendente(null)}>Cancelar</button>
          <button className="perigo" onClick={() => ponte().sair(true)}>Sair mesmo assim</button>
        </>}>
        {!!sairPendente?.jobs && <p>{sairPendente.jobs} trabalho(s) em execução (jobs ou turnos) serão interrompidos.</p>}
        {!!sairPendente?.handoffs && <p>{sairPendente.handoffs} navegador(es) aguardando sua atenção serão fechados.</p>}
        <p>Sair encerra o serviço local. Para manter tudo rodando, feche a janela (fica na bandeja).</p>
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
