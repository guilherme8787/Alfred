const HANDOFF = new Set(["login_necessario", "captcha_detectado"]);

/** Handoff pede ação pessoal; outras falhas continuam destacadas. */
export function deveAbrirDetalhes(t: any): boolean {
  const w = t?.trabalho ?? {};
  const handoff = HANDOFF.has(w.causa_erro) || HANDOFF.has(w.retomada?.falha);
  const passoHandoff = w.retomada?.passo;
  const passos = Array.isArray(w.passos_log) ? w.passos_log : [];
  const terminal = Array.isArray(w.terminal) ? w.terminal : [];
  return (t?.estado === "falhou" && !handoff) ||
    passos.some((p: any) => !!p?.falha && !HANDOFF.has(p.falha) &&
      !(handoff && passoHandoff != null && p.n === passoHandoff)) ||
    terminal.some((x: any) => x?.exit !== null && x?.exit !== undefined && x.exit !== 0);
}
