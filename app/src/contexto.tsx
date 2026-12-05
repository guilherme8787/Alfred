// Estado compartilhado do shell: saúde do sidecar, decisões, jobs, orçamento e
// degradações (runtime local, sandbox, CLIs). Atualiza por SSE e por polling lento.
import { createContext, ReactNode, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api, EstadoApp, ponte } from "./api";

export type Degradacao = { id: string; texto: string; tela: string };

type Ctx = {
  app: EstadoApp | null;
  saude: any;
  config: any;
  provedores: any;
  validadores: any;
  diario: any;
  decisoes: any[];
  jobs: any[];
  degradacoes: Degradacao[];
  eventos: { tipo: string; dados: any; em: number }[];
  recarregar: () => Promise<void>;
  tela: string;
  irPara: (t: string, params?: Record<string, any>) => void;
  params: Record<string, any>;
  aviso: (texto: string, tipo?: "ok" | "erro") => void;
  avisos: { id: number; texto: string; tipo: string }[];
};

const Contexto = createContext<Ctx | null>(null);
export const useAlfred = () => useContext(Contexto)!;

export function degradacoes(prov: any, val: any, app: EstadoApp | null, cfg: any): Degradacao[] {
  const d: Degradacao[] = [];
  if (app && app.sidecar.fase !== "rodando") {
    d.push({ id: "sidecar", texto: `Serviço local ${app.sidecar.fase}${app.sidecar.erro ? `: ${app.sidecar.erro}` : ""}`, tela: "diagnostico" });
    return d;
  }
  if (prov) {
    const runtimes = prov.runtimes ?? [];
    const locais = runtimes.filter((r: any) => r.disponivel).flatMap((r: any) => (r.modelos ?? []).filter((m: any) => !m.remoto));
    if (!runtimes.length) d.push({ id: "runtime", texto: "Nenhum runtime local configurado: fallback e reparo locais indisponíveis", tela: "modelos" });
    else if (!locais.length) d.push({ id: "runtime", texto: "Runtime local fora do ar ou sem modelo local: fallback e reparo locais indisponíveis", tela: "modelos" });
    const clis = prov.clis ?? {};
    for (const nome of ["claude", "codex"]) {
      const c = clis[nome];
      if (!c || String(c.versao ?? "").startsWith("indisponível")) d.push({ id: `cli_${nome}`, texto: `${nome} CLI ausente`, tela: "diagnostico" });
      else if (c.login === false) d.push({ id: `login_${nome}`, texto: `${nome} CLI sem login`, tela: "diagnostico" });
    }
  }
  if (val?.sandbox && !val.sandbox.disponivel) {
    d.push({ id: "sandbox", texto: `Sandbox indisponível (${val.sandbox.engine ?? "sem engine"} / ${val.sandbox.imagem}): saídas ficam sem prova funcional`, tela: "validadores" });
  }
  if (cfg?.app?.orcamento_pulado) d.push({ id: "teto", texto: "Sem teto de orçamento diário (onboarding pulado)", tela: "custos" });
  return d;
}

export function ProvedorAlfred({ children }: { children: ReactNode }) {
  const [app, setApp] = useState<EstadoApp | null>(null);
  const [saude, setSaude] = useState<any>(null);
  const [config, setConfig] = useState<any>(null);
  const [provedores, setProvedores] = useState<any>(null);
  const [validadores, setValidadores] = useState<any>(null);
  const [diario, setDiario] = useState<any>(null);
  const [decisoes, setDecisoes] = useState<any[]>([]);
  const [jobs, setJobs] = useState<any[]>([]);
  const [eventos, setEventos] = useState<Ctx["eventos"]>([]);
  const [tela, setTela] = useState("visao");
  const [params, setParams] = useState<Record<string, any>>({});
  const [avisos, setAvisos] = useState<Ctx["avisos"]>([]);
  const seq = useRef(0);
  const rodando = useRef(false);

  const aviso = useCallback((texto: string, tipo: "ok" | "erro" = "ok") => {
    const id = ++seq.current;
    setAvisos((a) => [...a.slice(-3), { id, texto, tipo }]);
    setTimeout(() => setAvisos((a) => a.filter((x) => x.id !== id)), tipo === "erro" ? 9000 : 4000);
  }, []);

  const recarregar = useCallback(async () => {
    const est = await ponte().estado();
    setApp(est);
    if (est.sidecar.fase !== "rodando") return;
    const pega = async (rota: string, set: (v: any) => void) => {
      try {
        set(await api.get(rota));
      } catch {
        /* cada cartão mostra o próprio erro */
      }
    };
    await Promise.all([
      pega("/healthz", setSaude),
      pega("/v1/config", setConfig),
      pega("/v1/harness/provedores", setProvedores),
      pega("/v1/harness/validadores", setValidadores),
      pega("/v1/harness/orcamento-diario", setDiario),
      pega("/v1/harness/decisoes", (v) => setDecisoes(v.data ?? [])),
      pega("/v1/jobs", (v) => setJobs(v.data ?? [])),
    ]);
  }, []);

  const leve = useCallback(async () => {
    if (rodando.current) return;
    rodando.current = true;
    try {
      const est = await ponte().estado();
      setApp(est);
      if (est.sidecar.fase === "rodando") {
        const [d, j, o] = await Promise.allSettled([api.get("/v1/harness/decisoes"), api.get("/v1/jobs"),
          api.get("/v1/harness/orcamento-diario")]);
        if (d.status === "fulfilled") setDecisoes(d.value.data ?? []);
        if (j.status === "fulfilled") setJobs(j.value.data ?? []);
        if (o.status === "fulfilled") setDiario(o.value);
      }
    } finally {
      rodando.current = false;
    }
  }, []);

  useEffect(() => {
    recarregar();
    const t = setInterval(leve, 15000);
    const fora = [
      ponte().aoEvento((e) => {
        setEventos((ev) => [...ev.slice(-99), { ...e, em: Date.now() }]);
        if (e.tipo === "config_alterada" || e.tipo === "sidecar_reiniciado") recarregar();
        else leve();
      }),
      ponte().aoSidecar((s) => {
        setApp((a) => (a ? { ...a, sidecar: s } : a));
        if (s.fase === "rodando") recarregar();
      }),
      ponte().aoNavegar((t) => setTela(t)),
    ];
    return () => {
      clearInterval(t);
      fora.forEach((f) => f());
    };
  }, [recarregar, leve]);

  const irPara = useCallback((t: string, p: Record<string, any> = {}) => {
    setParams(p);
    setTela(t);
  }, []);

  return (
    <Contexto.Provider value={{
      app, saude, config, provedores, validadores, diario, decisoes, jobs, eventos, recarregar, tela, irPara, params,
      aviso, avisos, degradacoes: degradacoes(provedores, validadores, app, config),
    }}>
      {children}
    </Contexto.Provider>
  );
}

/** Carrega uma rota e recarrega quando pedir. */
export function useRota<T = any>(rota: string | null, deps: unknown[] = []) {
  const [dados, setDados] = useState<T | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [carregando, setCarregando] = useState(false);
  const carregar = useCallback(async () => {
    if (!rota) return;
    setCarregando(true);
    setErro(null);
    try {
      setDados(await api.get<T>(rota));
    } catch (e) {
      setErro((e as Error).message);
    } finally {
      setCarregando(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rota, ...deps]);
  useEffect(() => {
    carregar();
  }, [carregar]);
  return { dados, erro, carregando, carregar, setDados };
}
