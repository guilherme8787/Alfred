/** Estados de handoff recebidos do sidecar; não conserva URLs ou conteúdo. */
export class HandoffsNavegador {
  private pendentes = new Set<string>();

  atualizar(dados: unknown): { novo: boolean; alterado: boolean; conversa: string } | null {
    if (!dados || typeof dados !== "object" || Array.isArray(dados)) return null;
    const d = dados as Record<string, unknown>;
    if (Object.keys(d).some((k) => !["conversa_id", "projeto_id", "estado"].includes(k)) ||
        typeof d.conversa_id !== "string" || d.conversa_id.length < 1 || d.conversa_id.length > 64 ||
        /[^A-Za-z0-9._-]/.test(d.conversa_id) ||
        typeof d.estado !== "string" || !["indisponivel", "fechado", "oculto", "visivel", "aguardando_handoff"].includes(d.estado) ||
        (d.projeto_id != null && (typeof d.projeto_id !== "string" || d.projeto_id.length !== 14 || !/^p-[a-f0-9]{12}$/.test(d.projeto_id)))) return null;
    const anterior = this.pendentes.has(d.conversa_id);
    if (d.estado === "aguardando_handoff") this.pendentes.add(d.conversa_id);
    else this.pendentes.delete(d.conversa_id);
    const atual = this.pendentes.has(d.conversa_id);
    return { novo: atual && !anterior, alterado: atual !== anterior, conversa: d.conversa_id };
  }
  limpar() { this.pendentes.clear(); }
  get quantidade() { return this.pendentes.size; }
  get primeira() { return this.pendentes.values().next().value as string | undefined; }
}

export function avisoSaida(trabalhos: number, handoffs: number): { message: string; detail: string } | null {
  if (trabalhos <= 0 && handoffs <= 0) return null;
  const itens = [];
  if (trabalhos > 0) itens.push(`${trabalhos} trabalho(s) em andamento`);
  if (handoffs > 0) itens.push(`${handoffs} navegador(es) aguardando sua atenção`);
  const efeitos = ["encerra o serviço local"];
  if (trabalhos > 0) efeitos.push("cancela esses trabalhos");
  if (handoffs > 0) efeitos.push("fecha os navegadores");
  return { message: `Há ${itens.join(" e ")}.`,
    detail: `Sair ${efeitos.join(" e ")}. Resultados já gravados continuam no histórico.` };
}
