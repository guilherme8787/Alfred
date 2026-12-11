// Acesso ao alfred só pela ponte do preload (o token fica no processo principal).
export type Resposta<T = any> = { status: number; corpo: T };

type Ponte = {
  pedir(metodo: string, rota: string, corpo?: unknown): Promise<Resposta>;
  estado(): Promise<EstadoApp>;
  reiniciar(forcar?: boolean): Promise<{ ok: boolean; jobs?: number }>;
  sair(forcar?: boolean): Promise<{ ok: boolean; jobs?: number; handoffs?: number }>;
  esconder(): Promise<{ ok: boolean; visivel: boolean; sidecar: string }>;
  copiarToken(): Promise<{ ok: boolean; limpaEm: number }>;
  copiar(texto: string): Promise<{ ok: boolean }>;
  abrirLink(url: string): Promise<{ ok: boolean; erro?: string }>;
  endereco(): Promise<{ porta: number | null; base: string | null }>;
  definirChave(nome: string, valor: string): Promise<{ ok: boolean; reiniciar: boolean }>;
  autostart(ligar: boolean): Promise<{ ligado: boolean }>;
  restaurarBackup(arquivo: string, forcar?: boolean): Promise<{ ok: boolean; jobs?: number; seguranca?: string | null }>;
  importarBackup(): Promise<{ ok: boolean; arquivo?: string }>;
  abrirPastaBackups(): Promise<{ ok: boolean }>;
  registro(): Promise<string[]>;
  escolher(tipo: "arquivo" | "diretorio"): Promise<{ ok: boolean; caminhos: string[] }>;
  verificarAtualizacao(): Promise<Atualizacao>;
  instalarAtualizacao(): Promise<{ ok: boolean }>;
  aoEvento(f: (e: { tipo: string; dados: any }) => void): () => void;
  aoSidecar(f: (e: EstadoSidecar) => void): () => void;
  aoNavegar(f: (tela: string) => void): () => void;
  aoAtualizacao(f: (a: Atualizacao) => void): () => void;
};

export type EstadoSidecar = {
  fase: "parado" | "subindo" | "rodando" | "reiniciando" | "falhou";
  porta: number | null; versao: string | null; erro: string | null; reinicios: number; desde: number | null;
};
export type Atualizacao = { estado: string; versao?: string; erro?: string; progresso?: number };
export type EstadoApp = {
  sidecar: EstadoSidecar; versao: string; dados: string; empacotado: boolean; teste: boolean; cofre: boolean;
  chaves: Record<string, boolean>; autostart: boolean; atualizacao: Atualizacao; decisoes: number;
  notificacoes: { tipo: string; titulo: string; em: number }[];
};

declare global {
  interface Window { alfred: Ponte }
}

export const ponte = (): Ponte => window.alfred;

export class ErroApi extends Error {
  constructor(public status: number, public tipo: string, mensagem: string, public codigo?: string, public corpo?: any) {
    super(mensagem);
  }
}

/** Mensagens de erro da API local, por status/tipo/código. */
export function explicar(status: number, tipo: string, codigo?: string, msg?: string): string {
  if (status === 0) return `Serviço local fora do ar: ${msg || "sem conexão"}. O app tenta reiniciar sozinho; veja o Diagnóstico.`;
  if (codigo === "idempotency_conflict" || status === 409 && tipo === "idempotency_conflict")
    return "Isto já foi enviado com outro texto. Gere um id novo para enviar como pedido novo.";
  if (tipo === "insufficient_quota" || codigo === "budget_exhausted")
    return `Orçamento esgotado: ${msg || ""}. Nada foi reenviado. Aumente o teto pela Caixa de decisões ou use uma conversa nova.`;
  if (status === 504 || tipo === "timeout_error") return `Passou do prazo: ${msg || ""}`;
  if (status === 429) return `Limite de taxa do provedor: ${msg || "tente mais tarde"}`;
  if (status === 403 && (tipo === "policy_blocked" || codigo === "policy_blocked"))
    return `Bloqueado pela política do produto: ${msg || ""}. Não há como contornar por consentimento.`;
  if (status === 403) return msg || "Proibido neste modo ou para este usuário.";
  if (status === 503 || tipo === "setup_required") return `Falta configurar algo: ${msg || ""}. Veja o Diagnóstico.`;
  if (status === 502) return `O provedor falhou: ${msg || ""}`;
  if (status === 410) return "Prazo encerrado; nada foi enviado.";
  if (status === 404) return msg || "Não encontrado.";
  if (status === 400) return msg || "Pedido inválido.";
  return msg || `Erro ${status}`;
}

async function pedir<T>(metodo: string, rota: string, corpo?: unknown, aceitar: number[] = []): Promise<T> {
  const r = await ponte().pedir(metodo, rota, corpo);
  if ((r.status >= 200 && r.status < 300) || aceitar.includes(r.status)) return r.corpo as T;
  const e = r.corpo?.error ?? {};
  throw new ErroApi(r.status, e.type ?? "", explicar(r.status, e.type ?? "", e.code, e.message), e.code, r.corpo);
}

export const api = {
  get: <T = any>(rota: string) => pedir<T>("GET", rota),
  post: <T = any>(rota: string, corpo: unknown = {}, aceitar: number[] = []) => pedir<T>("POST", rota, corpo, aceitar),
  put: <T = any>(rota: string, corpo: unknown) => pedir<T>("PUT", rota, corpo),
  del: <T = any>(rota: string) => pedir<T>("DELETE", rota),
  bruto: (metodo: string, rota: string, corpo?: unknown) => ponte().pedir(metodo, rota, corpo),
};

// ------------------------------------------------------------------ formatação
const usd = (v: number) => `US$ ${v.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: v < 0.01 && v > 0 ? 4 : 2 })}`;

/**
 * Custo nunca vira zero quando é desconhecido:
 *  - custo null e nada conhecido -> "custo desconhecido"
 *  - parte desconhecida -> "≥ US$ x · n sem custo"
 */
export function fmtCusto(custo: number | null | undefined, conhecido?: number | null, semCusto?: number | null): string {
  const n = semCusto ?? 0;
  if (custo === null || custo === undefined) {
    if (conhecido && conhecido > 0) return `≥ ${usd(conhecido)} · ${n || "?"} sem custo`;
    return n > 1 ? `custo desconhecido (${n} chamadas)` : "custo desconhecido";
  }
  return n > 0 ? `≥ ${usd(custo)} · ${n} sem custo` : usd(custo);
}

export function fmtData(v: number | string | null | undefined): string {
  if (v === null || v === undefined || v === "") return "—";
  const d = typeof v === "number" ? new Date(v < 1e12 ? v * 1000 : v) : new Date(v);
  return Number.isNaN(d.getTime()) ? String(v) : d.toLocaleString("pt-BR");
}

export function fmtDur(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${ms} ms`;
  const s = ms / 1000;
  return s < 60 ? `${s.toFixed(1)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
}

export function novoId(prefixo = "app"): string {
  const b = new Uint8Array(8);
  crypto.getRandomValues(b);
  return `${prefixo}-${Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("")}`;
}

export const MODOS: Record<string, string> = {
  normal: "CLI frontier e destinos externos permitidos (com sua escolha explícita após recusa).",
  privado: "Nada sai da máquina: sem CLI frontier e só destinos locais. Rotas antigas só com Ollama local.",
  offline: "Como o privado, para máquinas sem rede: só runtimes locais.",
};

/** Soma linhas de agregado (rota × provedor) sem esconder custo desconhecido. */
export function somar(linhas: any[] | null | undefined) {
  if (!linhas) return null;
  let chamadas = 0, falhas = 0, conhecido = 0, sem = 0;
  for (const l of linhas) {
    chamadas += l.chamadas ?? 0;
    falhas += l.falhas ?? 0;
    conhecido += l.custo_usd_conhecido ?? 0;
    sem += l.chamadas_sem_custo ?? 0;
  }
  return { chamadas, falhas, custo_usd: sem ? null : conhecido, custo_usd_conhecido: conhecido, chamadas_sem_custo: sem };
}

/** G17: resultado de um pedido pelo request_id, inclusive os que falharam (vêm em alfred_harness). */
export async function resultadoDe(rid: string): Promise<any> {
  const r = await ponte().pedir("GET", `/v1/harness/run/${encodeURIComponent(rid)}`);
  if (r.corpo?.alfred_harness) return r.corpo.alfred_harness;
  if (r.status >= 200 && r.status < 300) return r.corpo;
  const e = r.corpo?.error ?? {};
  throw new ErroApi(r.status, e.type ?? "", explicar(r.status, e.type ?? "", e.code, e.message), e.code, r.corpo);
}
