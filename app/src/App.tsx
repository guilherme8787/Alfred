import type React from "react";
import { useEffect, useState } from "react";
import { fmtCusto, MODOS, ponte } from "./api";
import { Faixa, Modal, Selo } from "./componentes";
import { ProvedorAlfred, useAlfred } from "./contexto";
import Api from "./telas/Api";
import Configuracoes from "./telas/Configuracoes";
import Custos from "./telas/Custos";
import Decisoes from "./telas/Decisoes";
import Diagnostico from "./telas/Diagnostico";
import Esteiras from "./telas/Esteiras";
import Historico from "./telas/Historico";
import Jobs from "./telas/Jobs";
import Modelos from "./telas/Modelos";
import NovaConsulta from "./telas/NovaConsulta";
import Onboarding from "./telas/Onboarding";
import Privacidade from "./telas/Privacidade";
import Validadores from "./telas/Validadores";
import VisaoGeral from "./telas/VisaoGeral";

export const TELAS: { id: string; nome: string; atalho?: string; C: () => React.JSX.Element }[] = [
  { id: "visao", nome: "Visão geral", atalho: "Alt+1", C: VisaoGeral },
  { id: "nova", nome: "Nova consulta", atalho: "Ctrl+N", C: NovaConsulta },
  { id: "jobs", nome: "Jobs", atalho: "Ctrl+J", C: Jobs },
  { id: "decisoes", nome: "Caixa de decisões", atalho: "Ctrl+D", C: Decisoes },
  { id: "historico", nome: "Histórico e auditoria", atalho: "Ctrl+H", C: Historico },
  { id: "esteiras", nome: "Esteiras", atalho: "Alt+6", C: Esteiras },
  { id: "modelos", nome: "Modelos e hardware", atalho: "Alt+7", C: Modelos },
  { id: "validadores", nome: "Validadores e sandbox", atalho: "Alt+8", C: Validadores },
  { id: "privacidade", nome: "Contexto e privacidade", atalho: "Alt+9", C: Privacidade },
  { id: "custos", nome: "Custos e telemetria", atalho: "Alt+0", C: Custos },
  { id: "api", nome: "API e bridge", C: Api },
  { id: "diagnostico", nome: "Diagnóstico", C: Diagnostico },
  { id: "config", nome: "Configurações", atalho: "Ctrl+,", C: Configuracoes },
];

const ATALHOS: [string, string][] = [
  ["Ctrl+N", "Nova consulta"], ["Ctrl+Enter", "Enviar a consulta"], ["Ctrl+D", "Caixa de decisões"],
  ["Ctrl+J", "Jobs"], ["Ctrl+H", "Histórico"], ["Ctrl+,", "Configurações"], ["Alt+1…0", "Telas na ordem do menu"],
  ["Ctrl+R", "Recarregar dados"], ["Ctrl+W", "Fechar para a bandeja"], ["Ctrl+Q", "Sair (avisa se houver job)"],
  ["?", "Esta ajuda"], ["Esc", "Fechar janela de diálogo"],
];

function Cabecalho() {
  const { app, config, decisoes, jobs, diario, irPara } = useAlfred();
  const modo = config?.modo ?? "…";
  const fase = app?.sidecar.fase;
  const executando = jobs.filter((j) => j.status === "executando").length;
  return (
    <header className="topo">
      <div className="marca">Alfred</div>
      <Selo tipo={modo === "normal" ? "info" : "ok"} titulo={MODOS[modo] ?? ""}>modo {modo}</Selo>
      <span className={`conexao conexao-${fase}`} data-testid="conexao" title={app?.sidecar.erro ?? ""}>
        <span className="ponto" /> {fase === "rodando" ? `local · ${app?.sidecar.versao ?? ""}` : fase ?? "…"}
      </span>
      <div className="topo-dir">
        {diario && (
          <button className="sec pequeno" onClick={() => irPara("custos")} title="Orçamento diário">
            hoje: {diario.chamadas} chamada(s) · {fmtCusto(diario.custo_usd, diario.custo_usd_conhecido, diario.chamadas_sem_custo)}
            {diario.sem_teto ? " · sem teto" : diario.percentual !== null ? ` · ${diario.percentual}% do teto` : ""}
          </button>
        )}
        <button className="sec pequeno" onClick={() => irPara("jobs")} data-testid="selo-jobs">jobs: {executando}</button>
        <button className={decisoes.length ? "alerta pequeno" : "sec pequeno"} onClick={() => irPara("decisoes")} data-testid="selo-decisoes">
          decisões: {decisoes.length}
        </button>
      </div>
    </header>
  );
}

function Moldura() {
  const ctx = useAlfred();
  const { app, config, tela, irPara, degradacoes, avisos, recarregar } = ctx;
  const [ajuda, setAjuda] = useState(false);
  const [sairJobs, setSairJobs] = useState<number | null>(null);

  useEffect(() => {
    const f = async (e: KeyboardEvent) => {
      const emCampo = (e.target as HTMLElement)?.closest("input, textarea, select");
      const k = e.key.toLowerCase();
      if (e.ctrlKey && !e.altKey) {
        const mapa: Record<string, string> = { n: "nova", d: "decisoes", j: "jobs", h: "historico", ",": "config" };
        if (mapa[k]) { e.preventDefault(); irPara(mapa[k]); return; }
        if (k === "r") { e.preventDefault(); recarregar(); return; }
        if (k === "w") { e.preventDefault(); ponte().esconder(); return; }
        if (k === "q") {
          e.preventDefault();
          const r = await ponte().sair(false);
          if (!r.ok) setSairJobs(r.jobs ?? 1);
          return;
        }
      }
      if (e.altKey && !e.ctrlKey && /^[0-9]$/.test(e.key)) {
        const i = e.key === "0" ? 9 : Number(e.key) - 1;
        const alvo = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map((n) => TELAS[n])[i];
        if (alvo) { e.preventDefault(); irPara(alvo.id); }
        return;
      }
      if (!emCampo && e.key === "?") setAjuda(true);
    };
    window.addEventListener("keydown", f);
    return () => window.removeEventListener("keydown", f);
  }, [irPara, recarregar]);

  if (!app) return <div className="inicial">Iniciando o Alfred…</div>;
  const precisaOnboarding = config && !config.app?.onboarding_concluido;
  const Tela = TELAS.find((t) => t.id === tela)?.C ?? VisaoGeral;

  return (
    <div className="moldura">
      <Cabecalho />
      <nav className="lateral" aria-label="Telas">
        {TELAS.map((t) => (
          <button key={t.id} className={t.id === tela ? "ativo" : ""} onClick={() => irPara(t.id)} title={t.atalho} data-tela={t.id}>
            {t.nome}
            {t.id === "decisoes" && ctx.decisoes.length > 0 && <span className="contador">{ctx.decisoes.length}</span>}
          </button>
        ))}
        <div className="lateral-rodape">
          <button className="link" onClick={() => setAjuda(true)}>Atalhos (?)</button>
          <button className="link" onClick={async () => { const r = await ponte().sair(false); if (!r.ok) setSairJobs(r.jobs ?? 1); }} data-testid="sair">Sair</button>
        </div>
      </nav>
      <main className="conteudo">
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
          <Faixa tipo="info">Serviço local {app.sidecar.fase}…</Faixa>
        )}
        {precisaOnboarding ? <Onboarding /> : <Tela />}
      </main>
      <div className="avisos" aria-live="polite">
        {avisos.map((a) => <div key={a.id} className={`aviso aviso-${a.tipo}`}>{a.texto}</div>)}
      </div>
      <Modal titulo="Atalhos de teclado" aberto={ajuda} fechar={() => setAjuda(false)}>
        <table className="tabela"><tbody>{ATALHOS.map(([k, v]) => <tr key={k}><td><kbd>{k}</kbd></td><td>{v}</td></tr>)}</tbody></table>
      </Modal>
      <Modal titulo="Há trabalho em andamento" aberto={sairJobs !== null} fechar={() => setSairJobs(null)}
        rodape={<>
          <button className="sec" onClick={() => setSairJobs(null)}>Cancelar</button>
          <button className="perigo" onClick={() => ponte().sair(true)}>Sair mesmo assim</button>
        </>}>
        <p>{sairJobs} trabalho(s) em execução. Sair encerra o serviço local e cancela esses trabalhos; resultados já
          gravados continuam no histórico. Para manter os jobs rodando, feche a janela (fica na bandeja).</p>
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
