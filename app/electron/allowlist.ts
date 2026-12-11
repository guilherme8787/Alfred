// Allowlist do proxy IPC: o renderer só alcança estas rotas do sidecar.
// /v1/eventos, /run, /v1/chat/completions e qualquer outra rota ficam de fora.

const RID = "[A-Za-z0-9._:-]{1,128}";
const CHOICE = "ch-[a-f0-9]{32}";
const JOB = "[a-f0-9]{16}";
const CONVERSA = "[A-Za-z0-9._-]{1,64}";
const PERFIL = "[a-z0-9][a-z0-9_-]{0,39}";
const PROJ = "p-[a-f0-9]{12}";
const TURNO = "t[a-f0-9]{15}";
const ART = "a[a-f0-9]{15}";
const APROV = "ap-[a-f0-9]{12}";
const SNAP = "[A-Za-z0-9._:-]{1,160}";
const PLANO = "pl-[a-f0-9]{12}";

type Regra = { metodo: "GET" | "POST" | "PUT" | "DELETE"; rota: RegExp; consulta?: string[] };

const r = (metodo: Regra["metodo"], padrao: string, consulta?: string[]): Regra => ({
  metodo,
  rota: new RegExp(`^${padrao}$`),
  consulta,
});

const FILTROS = ["conversa", "rota", "provedor", "ok", "desde", "ate", "antes_de", "limite"];

export const REGRAS: Regra[] = [
  r("GET", "/healthz"),
  r("GET", "/v1/models"),
  r("GET", "/v1/perfil"),
  r("PUT", "/v1/perfil"),
  r("GET", "/v1/config"),
  r("PUT", "/v1/config"),
  r("GET", "/v1/config/(perfis|auditoria)"),
  r("POST", `/v1/config/perfis/${PERFIL}`),
  r("GET", "/v1/harness/(presets|provedores|reservas|orcamento|decisoes|validadores|orcamento-diario|diagnostico)"),
  r("GET", "/v1/harness/telemetria", ["desde", "ate"]),
  r("POST", "/v1/harness/diagnostico"),
  r("POST", "/v1/harness/orcamento-diario/aumento"),
  r("POST", "/v1/harness/run"),
  r("GET", `/v1/harness/run/${RID}`),
  r("POST", `/v1/harness/run/${RID}/provar`),
  r("GET", `/v1/harness/escolhas/${CHOICE}`),
  r("POST", `/v1/harness/escolhas/${CHOICE}`),
  r("DELETE", `/v1/harness/escolhas/${CHOICE}`),
  r("GET", "/v1/jobs"),
  r("GET", `/v1/jobs/${JOB}`),
  r("DELETE", `/v1/jobs/${JOB}`),
  r("GET", "/v1/backup"),
  r("POST", "/v1/backup"),
  r("GET", "/v1/historico", FILTROS),
  // Fase C: projetos, conversas, turnos, contexto, memória, busca, agente (G29–G40)
  r("GET", "/v1/projetos", ["arquivados"]),
  r("POST", "/v1/projetos"),
  r("POST", "/v1/projetos/importar"),
  r("GET", `/v1/projetos/${PROJ}`),
  r("PUT", `/v1/projetos/${PROJ}`),
  r("GET", `/v1/projetos/${PROJ}/navegador`),
  r("PUT", `/v1/projetos/${PROJ}/navegador`),
  r("DELETE", `/v1/projetos/${PROJ}`),
  r("GET", `/v1/projetos/${PROJ}/(conversas|indice)`),
  r("POST", `/v1/projetos/${PROJ}/indexar`),
  r("GET", "/v1/conversas", ["limite", "projeto", "avulsas"]),
  r("POST", "/v1/conversas"),
  r("GET", `/v1/conversas/${CONVERSA}`),
  r("PUT", `/v1/conversas/${CONVERSA}`),
  r("DELETE", `/v1/conversas/${CONVERSA}`),
  r("GET", `/v1/conversas/${CONVERSA}/(diretorios|handoff|artefatos|turnos|diff|planos|permissoes)`),
  r("GET", `/v1/conversas/${CONVERSA}/aprovacoes`, ["pendentes"]),
  r("PUT", `/v1/conversas/${CONVERSA}/diretorios`),
  r("POST", `/v1/conversas/${CONVERSA}/(indexar|contexto|turnos|terminal)`),
  r("POST", `/v1/conversas/${CONVERSA}/diff/(trecho|commit|aplicar|pr)`),
  // 2.3.3: tarefa que parou num passo continua dele (outro destino, pular ou encerrar)
  r("GET", `/v1/conversas/${CONVERSA}/navegador`),
  r("POST", `/v1/conversas/${CONVERSA}/navegador/dominio`),
  r("POST", `/v1/conversas/${CONVERSA}/planos/${PLANO}/retomar`),
  r("DELETE", `/v1/conversas/${CONVERSA}/permissoes`),
  r("GET", `/v1/conversas/${CONVERSA}/turnos/${TURNO}`),
  r("GET", `/v1/conversas/${CONVERSA}/turnos/${TURNO}/contexto`),
  r("POST", `/v1/conversas/${CONVERSA}/turnos/${TURNO}/decisao`),
  r("POST", `/v1/conversas/${CONVERSA}/turnos/${TURNO}/julgar`),
  r("POST", `/v1/conversas/${CONVERSA}/turnos/${TURNO}/continuar-limite`),
  r("GET", "/v1/turnos", ["estado", "projeto", "limite"]),
  r("GET", `/v1/contexto/${SNAP}`),
  r("GET", `/v1/artefatos/${ART}`),
  r("GET", "/v1/memoria", ["projeto", "conversa", "tipo", "escopo"]),
  r("POST", "/v1/memoria"),
  r("POST", "/v1/memoria/[0-9]{1,12}/resolver"),
  r("PUT", "/v1/memoria/[0-9]{1,12}"),
  r("DELETE", "/v1/memoria/[0-9]{1,12}"),
  r("GET", "/v1/busca", ["q", "projeto", "conversa", "tipos", "limite"]),
  r("GET", "/v1/aprovacoes", ["todas"]),
  r("POST", `/v1/aprovacoes/${APROV}`),
  r("GET", "/v1/agente/(papeis|reservas)"),
  // Roadmap: skills (G41/G42), supervisora (G44)
  r("GET", "/v1/catalogo", ["projeto", "conversa"]),
  r("POST", "/v1/catalogo/varrer"),
  r("GET", "/v1/catalogo/sk-[a-f0-9]{16}"),
  r("PUT", "/v1/catalogo/sk-[a-f0-9]{16}"),
  r("GET", `/v1/conversas/${CONVERSA}/(skills|supervisoes)`),
  r("PUT", `/v1/conversas/${CONVERSA}/skills`),
  r("POST", `/v1/conversas/${CONVERSA}/supervisao`),
  r("GET", "/v1/supervisao/sv-[a-f0-9]{12}"),
  r("POST", "/v1/supervisao/sv-[a-f0-9]{12}/(pausar|retomar|intervir|cancelar)"),
  // Fase S: conversa inicial, regime/pasta (PUT da conversa), ajustes, dicas, desfazer, preferências
  r("POST", "/v1/conversas/inicial"),
  r("GET", `/v1/conversas/${CONVERSA}/(ajustes|dicas|pontos)`),
  r("POST", `/v1/conversas/${CONVERSA}/desfazer`),
  r("POST", "/v1/dicas/(aviso_regime|orcamento_liberado|orcamento_origem_desconhecida|orcamento_migracao_falhou|skills|sandbox|supervisora|rag|projeto)"),
  r("GET", "/v1/preferencias"),
  r("GET", "/v1/modelos"),
  r("PUT", "/v1/preferencias"),
  r("GET", "/v1/exportar", FILTROS),
  r("GET", "/v1/backlog/status", ["repo"]),
  r("POST", "/v1/backlog/(iniciar|pausar|retomar|concluir)"),
];

export const LIMITE_CORPO = 8 * 1024 * 1024;

/** Devolve o caminho normalizado (rota + consulta filtrada) ou null se não permitido. */
export function permitido(metodo: unknown, alvo: unknown): string | null {
  if (typeof metodo !== "string" || typeof alvo !== "string" || alvo.length > 2048) return null;
  if (!alvo.startsWith("/") || alvo.startsWith("//") || alvo.includes("\\") || alvo.includes("#")) return null;
  let url: URL;
  try {
    url = new URL(alvo, "http://127.0.0.1");
  } catch {
    return null;
  }
  if (url.host !== "127.0.0.1") return null;
  const rota = url.pathname;
  if (rota.includes("..") || rota.includes("%")) return null;
  const regra = REGRAS.find((x) => x.metodo === metodo && x.rota.test(rota));
  if (!regra) return null;
  const consulta = new URLSearchParams();
  for (const [k, v] of url.searchParams) {
    if (!regra.consulta?.includes(k) || v.length > 256) return null;
    consulta.append(k, v);
  }
  const q = consulta.toString();
  return q ? `${rota}?${q}` : rota;
}
