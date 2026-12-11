// Conversa (Fase S): abre pronta para pedir. Fio central limpo, trabalho recolhível (arquivos, diff,
// saída de comandos), alterações com "Desfazer", recusa resolvida inline (modelo local, trocar,
// reformular, manter), dicas dispensáveis. Pasta, modo e Opções no topo; Detalhes (contexto, diff,
// arquivos, terminal) fechado por padrão. Sem UI otimista: a mensagem só aparece depois que o
// serviço local confirma o turno.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ErroApi, fmtCusto, fmtDur, novoId, ponte } from "../api";
import { Carregando, Erro, Faixa, Logo, Modal, Selo, Vazio } from "../componentes";
import { useAlfred } from "../contexto";
import Opcoes, { MODELOS, REGIMES, SeletorModelo } from "./Opcoes";
import { Markdown } from "../Markdown";

type Dir = { caminho: string; papel: string; globs: string[]; indexar: boolean; origem?: string; incluido?: boolean };
const PAPEIS: Record<string, string> = { trabalho: "Trabalho (principal)", leitura: "Leitura", referencia: "Referência" };
const COMANDOS: [string, string][] = [["/pasta", "troca a pasta"], ["/modelo", "auto|claude|codex|local"], ["/modo", "livre|equilibrado|protegido"],
  ["/sandbox", "on|off"], ["/desfazer", "volta a última edição"], ["/skills", "on|off"], ["/rag", "on|off"], ["/supervisora", "on|off [juiz]"],
  ["/projeto", "vira projeto"], ["/julgar", "avalia a última resposta"], ["/custo", "gasto e teto"], ["/lembrar", "grava um fato"], ["/fato", "grava um fato"], ["/decisao", "grava uma decisão"], ["/esquecer", "apaga uma memória pelo ID"], ["/memoria", "lista a memória"], ["/handoff", "resumo"]];
const SUGESTOES = ["Explique o que tem nesta pasta", "Rode os testes e me diga o que falhou", "Crie um README para este projeto", "Revise o último commit e aponte riscos"];

export function Diretorios({ itens, salvar, comOrigem = true }: { itens: Dir[]; salvar: (d: Dir[]) => Promise<void> | void; comOrigem?: boolean }) {
  const [lista, setLista] = useState<Dir[]>(itens);
  const [sujo, setSujo] = useState(false);
  useEffect(() => { setLista(itens); setSujo(false); }, [itens]);
  const mudar = (i: number, m: Partial<Dir>) => { setLista((l) => l.map((d, j) => (j === i ? { ...d, ...m } : m.papel === "trabalho" && d.papel === "trabalho" ? { ...d, papel: "leitura" } : d))); setSujo(true); };
  const adicionar = async () => {
    const r = await ponte().escolher("diretorio");
    if (!r.ok || !r.caminhos[0]) return;
    setLista((l) => [...l, { caminho: r.caminhos[0], papel: l.some((d) => d.papel === "trabalho") ? "leitura" : "trabalho", globs: ["**/*"], indexar: true, origem: "conversa", incluido: true }]);
    setSujo(true);
  };
  return (
    <div className="painel-corpo" style={{ padding: 0 }} data-testid="diretorios">
      {lista.length === 0 && <p className="nota">Nenhum diretório alvo: a conversa só usa memória e o que você escrever.</p>}
      {lista.map((d, i) => (
        <div key={d.caminho} className={`dir-item ${d.incluido === false ? "excluido" : ""}`}>
          <div className="caminho">{d.caminho}</div>
          <div className="acoes">
            <select value={d.papel} onChange={(e) => mudar(i, { papel: e.target.value })} aria-label="Papel">
              {Object.entries(PAPEIS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
            {comOrigem && <Selo>{d.origem === "projeto" ? "do projeto" : "da conversa"}</Selo>}
            <label className="opcao" style={{ margin: 0 }}><input type="checkbox" checked={d.indexar} onChange={(e) => mudar(i, { indexar: e.target.checked })} />indexar</label>
            {comOrigem && <label className="opcao" style={{ margin: 0 }}><input type="checkbox" checked={d.incluido !== false} onChange={(e) => mudar(i, { incluido: e.target.checked })} data-testid={`incluir-${i}`} />incluído</label>}
            <button className="fantasma pequeno" onClick={() => { setLista((l) => l.filter((_, j) => j !== i)); setSujo(true); }} aria-label="Remover">remover</button>
          </div>
          <label style={{ margin: 0 }}>padrões (globs, ! exclui)
            <input value={d.globs.join(", ")} onChange={(e) => mudar(i, { globs: e.target.value.split(",").map((x) => x.trim()).filter(Boolean) })} />
          </label>
        </div>
      ))}
      <div className="acoes">
        <button className="sec pequeno" onClick={adicionar} data-testid="dir-adicionar">Adicionar diretório</button>
        <button className="pequeno" disabled={!sujo} onClick={() => salvar(lista)} data-testid="dir-salvar">Salvar diretórios</button>
      </div>
    </div>
  );
}

// 2.3.4: nada de código interno na tela — fontes, situações e etapas em português.
const FONTES: Record<string, string> = { local_subagent: "modelo local", frontier_cli: "ferramenta externa (Claude/Codex)",
  api: "API externa", none: "nenhum modelo", setup_required: "sem modelo local pronto", sandbox: "sandbox" };
const SITUACOES: Record<string, string> = { success: "ok", produced_unchecked: "respondeu (sem validação automática)",
  failed: "falhou", setup_required: "sem modelo local pronto", awaiting_user_choice: "esperando sua escolha",
  policy_blocked: "bloqueado pela política", cancelled: "cancelado", review_required: "precisa de revisão" };
const VALIDACAO: Record<string, string> = { unchecked: "sem validação automática", validated: "validado",
  syntax: "sintaxe conferida", functional: "testado", none: "sem validação" };
const DESTINOS_PT: Record<string, string> = { auto: "Automático", local: "Só local", claude: "Claude", codex: "Codex" };
function etapaPt(e: string): string {
  if (e === "plano") return "planejamento";
  const m = /^p(\d+)(a\d+)?(?:-v(\d+))?(?:-c\d+)?(?:-r(\d+))?(-c\d+)?$/.exec(e ?? "");
  if (!m) return String(e ?? "");
  const extra = [m[2] && "ajuste de arquivo", m[3] && "retomada", m[4] && `tentativa ${Number(m[4]) + 1}`,
    (m[5] || /-c\d/.test(e)) && "correção do teste"].filter(Boolean);
  return `passo ${m[1]}${extra.length ? ` (${extra.join(", ")})` : ""}`;
}

function linhaTrabalho(t: any): string {
  const w = t.trabalho ?? {};
  if (w.tentou_executar === false) return "Não enviado";
  const partes = [`Trabalhou por ${fmtDur(t.dur_ms ?? w.duracao_ms ?? 0)}`];
  const lidos = (w.arquivos_lidos ?? []).length, editados = new Set(w.arquivos_editados ?? []).size, cmds = (w.comandos ?? []).length;
  const det = [lidos && `leu ${lidos} arquivo(s)`, editados && `editou ${editados}`, cmds && `rodou ${cmds} comando(s)`].filter(Boolean);
  if (det.length) partes.push(det.join(", "));
  return partes.join(" · ");
}

function versaoTexto(v: any): string {
  if (!v) return "versão não registrada";
  return `Alfred ${v.app ?? "?"} · serviço ${v.servico ?? "?"}${v.diverge ? " (versões diferentes)" : ""}`;
}

// Log completo do turno em texto puro, para relato de defeito (botão Copiar log).
function logTexto(t: any): string {
  const w = t.trabalho ?? {};
  const l: string[] = [`${versaoTexto(w.versao)}`, `Turno ${t.n} · ${t.estado} · destino ${DESTINOS_PT[t.destino] ?? t.destino} · ` +
    `${w.tentou_executar === false ? "não enviado" : `tempo ${fmtDur(t.dur_ms ?? w.duracao_ms ?? 0)}`} · custo ${t.custo_conhecido === false ? "desconhecido" : `US$ ${(t.custo_usd ?? 0).toFixed(4)}`}`,
    `Pedido: ${t.pedido}`];
  if (w.objetivo) l.push(`Objetivo do plano: ${w.objetivo}`);
  for (const p of w.passos_log ?? []) {
    l.push(`${p.n}. [${p.estado}] ${p.tipo}: ${p.descricao}`);
    if (p.comando) l.push(`   $ ${p.comando}${p.exit !== undefined ? `  (código de saída ${p.exit})` : ""}`);
    for (const k of ["explicacao", "recuperacao", "evidencia"]) if (p[k]) l.push(`   ${k === "explicacao" ? "motivo" : k === "recuperacao" ? "recuperação" : "evidência"}: ${p[k]}`);
    if (p.arquivos) l.push(`   arquivos: ${p.arquivos.join(" | ")}`);
  }
  for (const x of w.terminal ?? []) l.push(`$ ${x.comando}  [código ${x.exit ?? "?"} · ${x.onde === "sandbox" ? "sandbox" : "na pasta"}]\n${x.saida ?? ""}`);
  for (const f of w.fases ?? []) l.push(`modelo · ${etapaPt(f.etapa)}: ${SITUACOES[f.status] ?? f.status} · ${FONTES[f.fonte] ?? f.fonte}${f.modelo ? ` (${f.modelo})` : ""}${f.destino ? ` · destino ${DESTINOS_PT[f.destino] ?? f.destino}` : ""}`);
  for (const s of w.subprocessos_ia ?? []) l.push(`outra IA · passo ${s.passo}: ${s.comando} · ${s.destino} · custo ${s.custo} · ${s.executado ? "rodou" : `não rodou (${s.motivo})`}`);
  for (const r of w.reconhecimento ?? []) l.push(`reconhecimento · ${r.ferramenta}: ${r.item} ${r.reconhecido ? "reconhecido" : `não reconhecido (${r.motivo})`} — ${r.comando}`);
  if (w.limpeza) l.push(`limpeza: removidos ${(w.limpeza.removidos ?? []).join(" | ") || "nada"}; ficou ${(w.limpeza.ficou ?? []).join(" | ") || "nada"}`);
  if (w.contexto) l.push(`contexto: ${w.contexto.itens} item(ns), ${w.contexto.omitidos} omitido(s), ${w.contexto.tokens}/${w.contexto.orcamento} tokens (estimados)`);
  if (t.erro) l.push(`detalhe técnico: ${t.erro}`);
  return l.join("\n");
}

function Trabalho({ t }: { t: any }) {
  const w = t.trabalho ?? {};
  const [copiado, setCopiado] = useState(false);
  if (t.tipo === "comando") return null;
  // Falha abre sozinha: passo que falhou, comando com código diferente de zero ou turno que falhou.
  const comFalha = t.estado === "falhou" || (w.passos_log ?? []).some((p: any) => p.falha) ||
    (w.terminal ?? []).some((x: any) => x.exit !== null && x.exit !== undefined && x.exit !== 0);
  return (
    <details className="trabalho" data-testid={`trabalho-${t.n}`} open={comFalha || undefined} data-falha={comFalha ? "1" : "0"}>
      <summary>{t.estado === "executando" ? <><span className="girando" /> Trabalhando…</> : <>Detalhes da execução · {linhaTrabalho(t)}</>}</summary>
      <div className="evid">
        <div className="linha"><span className="nota" data-testid={`versao-turno-${t.n}`}>{versaoTexto(w.versao)}</span>
          <button className="fantasma pequeno" data-testid={`copiar-log-${t.n}`}
            onClick={async () => { await ponte().copiar(logTexto(t)); setCopiado(true); setTimeout(() => setCopiado(false), 1500); }}>{copiado ? "Log copiado" : "Copiar log"}</button></div>
        <div>Destino {DESTINOS_PT[t.destino] ?? t.destino}{t.modelo ? ` · modelo ${t.modelo}` : ""} · custo {t.custo_conhecido === false ? fmtCusto(null, t.custo_usd, 1) : fmtCusto(t.custo_usd ?? 0)} · {w.tentou_executar === false ? "não enviado" : `tempo ${fmtDur(t.dur_ms ?? w.duracao_ms ?? 0)}`}</div>
        {(w.passos_log ?? []).length > 0 && <ol className="passos-log" data-testid={`passos-${t.n}`}>
          {(w.passos_log ?? []).map((p: any) => (
            <li key={p.n} className={p.falha ? "passo-falha" : ""} data-testid={`passo-${t.n}-${p.n}`}>
              <b>{p.tipo}</b> — {p.descricao} <span className="nota">· {p.estado}</span>
              {p.comando && <div><code>$ {p.comando}</code>{p.exit !== undefined && <span className="nota"> · código {p.exit}</span>}</div>}
              {p.explicacao && <div className="nota">{p.falha ? "O que houve: " : ""}{p.explicacao}</div>}
              {p.recuperacao && <div className="nota">Recuperação: {p.recuperacao}</div>}
              {p.evidencia && <div className="nota">Evidência: {p.evidencia}</div>}
              {p.arquivos && <ul className="arquivos">{p.arquivos.map((a: string) => <li key={a}><code>{a}</code></li>)}</ul>}
            </li>))}
        </ol>}
        {w.pasta_listada && <div data-testid={`pasta-listada-${t.n}`}>Pasta: {w.pasta_listada.enviados} nome(s) enviados ao modelo, {w.pasta_listada.fora} fora
          {w.pasta_listada.fora > 0 && ` (${w.pasta_listada.motivos.segredo} de segredo, ${w.pasta_listada.motivos.dados_do_alfred} dados do Alfred, ${w.pasta_listada.motivos.acima_do_limite} acima de 120)`} · só nomes, nada é lido</div>}
        {w.contexto && <div>Contexto: {w.contexto.itens} item(ns), {w.contexto.omitidos} omitido(s), {w.contexto.tokens}/{w.contexto.orcamento} tokens (estimados) · busca {w.contexto.busca ?? "fts5"}</div>}
        {(w.arquivos_lidos ?? []).length > 0 && <div>Arquivos lidos: <ul className="arquivos">{[...new Set<string>(w.arquivos_lidos)].map((a) => <li key={a}><code>{a}</code></li>)}</ul></div>}
        {(w.terminal ?? []).map((x: any, i: number) => (
          <details key={i} className="saida-cmd" open={x.exit !== null && x.exit !== undefined && x.exit !== 0 || undefined}><summary><code>$ {x.comando}</code> <span className="nota">código {x.exit ?? "?"} · {x.onde === "sandbox" ? "sandbox, sem rede" : "na pasta"}</span></summary>
            <pre className="terminal-saida">{x.saida || "(sem saída)"}</pre></details>))}
        {!(w.terminal ?? []).length && (w.comandos ?? []).length > 0 && <div>Comandos: {(w.comandos ?? []).map((a: string, i: number) => <code key={i} className="chip">{a}</code>)}</div>}
        {w.fonte && <div>Respondeu: {FONTES[w.fonte] ?? w.fonte}{w.modelo ? ` · ${w.modelo}` : ""} · {w.tentativas ?? 0} tentativa(s){w.reparo ? " · reparo local" : ""} · {VALIDACAO[w.validacao] ?? w.validacao ?? "sem validação"}</div>}
        {(w.fases ?? []).length > 0 && <div>Chamadas de modelo: <ul className="arquivos">{(w.fases ?? []).map((f: any, i: number) =>
          <li key={i}>{etapaPt(f.etapa ?? f.n)} · {SITUACOES[f.resultado ?? f.status] ?? (f.resultado ?? f.status)} · {FONTES[f.fonte] ?? f.fonte}{f.modelo ? ` (${f.modelo})` : ""}</li>)}</ul></div>}
        {(w.subprocessos_ia ?? []).length > 0 && <div data-testid={`subprocessos-ia-${t.n}`}>Outra IA: <ul className="arquivos">{w.subprocessos_ia.map((s: any, i: number) =>
          <li key={i}><code>{s.comando}</code> · {s.destino} · custo {s.custo} · {s.executado ? "rodou" : `não rodou: ${s.motivo}`}</li>)}</ul></div>}
        {(w.reconhecimento ?? []).map((r: any, i: number) => <div key={i}>Reconhecimento: {r.ferramenta} {r.reconhecido ? "reconheceu" : "não reconheceu"} <code>{r.item}</code> · <code>{r.comando}</code></div>)}
        {w.limpeza && <div>Limpeza: {(w.limpeza.removidos ?? []).length ? `removidos ${w.limpeza.removidos.join(" · ")}` : "nada removido"}{(w.limpeza.ficou ?? []).length ? ` · ficou ${w.limpeza.ficou.join(" · ")}` : ""}</div>}
        {w.sandbox && !Array.isArray(w.sandbox) && <div>Sandbox: {w.sandbox.estado}</div>}
        {w.erros?.length > 0 && <div className="nota">Erros: {w.erros.join("; ")}</div>}
      </div>
    </details>
  );
}

function JulgarResposta({ cid, turno, conv, privado, mudou }: { cid: string; turno: any; conv: any; privado: boolean; mudou: () => void }) {
  const [destino, setDestino] = useState("auto");
  const [modelo, setModelo] = useState("");
  const [perfil, setPerfil] = useState("padrao");
  const [criterio, setCriterio] = useState("");
  const [confirmar, setConfirmar] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [opcoes, setOpcoes] = useState<any>(null);
  async function enviar() {
    setOcupado(true); setErro(null);
    try {
      await api.post(`/v1/conversas/${cid}/turnos/${turno.id}/julgar`, {
        command_id: novoId("julgar"), destino, modelo: modelo.trim() || null, perfil, criterio,
        confirmar_envio_externo: confirmar,
      });
      mudou();
    } catch (e) { setErro((e as ErroApi).message); } finally { setOcupado(false); }
  }
  const lista: string[] = opcoes?.destinos?.[destino]?.opcoes ?? [];
  return <details className="nota" onToggle={(e) => { if (e.currentTarget.open && !opcoes) api.get("/v1/modelos").then(setOpcoes).catch(() => null); }}>
    <summary data-testid={`julgar-abrir-${turno.n}`}>Julgar</summary>
    <div className="grade2">
      <label>Destino<select value={destino} onChange={(e) => { setDestino(e.target.value); setModelo(""); }} aria-label="Destino do julgamento">
        {Object.entries(MODELOS).map(([k, v]) => <option key={k} value={k} disabled={privado && (k === "claude" || k === "codex")}>{v}</option>)}
      </select></label>
      <label>Modelo (opcional)<input value={modelo} onChange={(e) => setModelo(e.target.value)} list={`modelos-juiz-${turno.id}`} aria-label="Modelo do julgamento" />
        <datalist id={`modelos-juiz-${turno.id}`}>{lista.map((m) => <option key={m} value={m} />)}</datalist></label>
      <label>Perfil<select value={perfil} onChange={(e) => setPerfil(e.target.value)} aria-label="Perfil do julgamento">
        <option value="padrao">Padrão</option><option value="revisor_tecnico">Revisor técnico</option>
        <option value="auditor_financeiro">Auditor financeiro</option><option value="critico_premissas">Crítico de premissas</option>
      </select></label>
      <label>Critério adicional<input value={criterio} onChange={(e) => setCriterio(e.target.value)} maxLength={1000} /></label>
    </div>
    {conv.regime !== "livre" && !privado && destino !== "local" && <label><input type="checkbox" checked={confirmar} onChange={(e) => setConfirmar(e.target.checked)} /> Confirmo o envio da resposta ao destino externo, se necessário</label>}
    <button className="sec pequeno" disabled={ocupado} onClick={enviar} data-testid={`julgar-enviar-${turno.n}`}>Julgar resposta</button>
    <Erro erro={erro} />
  </details>;
}

// 2.3.2: copiar a mensagem entrega o markdown original (não o texto formatado sem marcação)
function CopiarResposta({ texto, n }: { texto: string; n: number }) {
  const [ok, setOk] = useState(false);
  return <button className="fantasma pequeno copiar-resposta" data-testid={`copiar-${n}`}
    onClick={async () => { await ponte().copiar(texto); setOk(true); setTimeout(() => setOk(false), 1500); }}>{ok ? "Copiado" : "Copiar"}</button>;
}

// 2.3.1: falha em linguagem de gente — frase curta, saídas em botões e o detalhe técnico recolhido.
function AvisoFalha({ t, acao }: { t: any; acao: (s: any) => void }) {
  const a = t.aviso;
  const [copiado, setCopiado] = useState(false);
  if (!a) return <Faixa tipo="erro">Não consegui responder desta vez. Tente de novo.</Faixa>;
  return (
    <div className="aviso-falha" data-testid={`aviso-${t.n}`} data-tipo={a.tipo}>
      <div>{a.texto}</div>
      {a.comando && <div className="aviso-comando"><code data-testid={`aviso-comando-${t.n}`}>{a.comando}</code>
        <button className="sec pequeno" onClick={() => { navigator.clipboard?.writeText(a.comando).catch(() => undefined); setCopiado(true); }}>{copiado ? "Copiado" : "Copiar"}</button></div>}
      {(a.saidas ?? []).length > 0 && <div className="linha">
        {a.saidas.map((s: any) => <button key={s.id} className="sec pequeno" onClick={() => acao(s)} data-testid={`saida-${s.id}-${t.n}`}>{s.rotulo}</button>)}
      </div>}
      <details className="nota" data-testid={`detalhe-tecnico-${t.n}`}><summary>Detalhes técnicos</summary><code className="detalhe-tecnico">{t.erro}</code></details>
    </div>
  );
}

function Recusa({ cid, t, recarregar, regime }: { cid: string; t: any; recarregar: () => void; regime: string }) {
  const d = t.trabalho?.decisao ?? {};
  const r = t.trabalho?.recusa ?? { tipo: "direta", explicacao: "O provedor recusou o pedido." };
  const alvos: any[] = d.alvos ?? [];
  const local = alvos.find((a) => !a.envio_externo);
  const outros = alvos.filter((a) => a.envio_externo);
  const [alvo, setAlvo] = useState(outros[0]?.target_id ?? "");
  const [conf, setConf] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const confirmar = regime !== "livre";
  const info = outros.find((a) => a.target_id === alvo);
  const enviar = async (acao: string) => {
    setErro(null); setOcupado(true);
    try { await api.post(`/v1/conversas/${cid}/turnos/${t.id}/decisao`, { acao, alvo: acao === "trocar" ? alvo : undefined, confirmar_envio_externo: conf }); recarregar(); }
    catch (e) { setErro((e as ErroApi).message); } finally { setOcupado(false); }
  };
  if (t.trabalho?.decisao_tomada) return null;
  if (r.tipo === "incerta") return (
    <div className="recusa-discreta" data-testid="recusa-incerta">
      <span className="nota">{r.explicacao}</span>
      <span className="acoes">
        {local && <button className="link" onClick={() => enviar("local")} disabled={ocupado} data-testid="recusa-local">responder com modelo local</button>}
        {outros.length > 0 && !confirmar && <button className="link" onClick={() => enviar("trocar")} disabled={ocupado || !alvo}>trocar para {info?.rotulo ?? alvo}</button>}
        <button className="link" onClick={() => enviar("reformular")} disabled={ocupado}>reformular</button>
      </span>
      <Erro erro={erro} />
    </div>
  );
  return (
    <div className="cartao-acao" data-testid="decisao-inline">
      <b>{r.explicacao}</b>
      {d.recusa && <span className="nota citacao">{d.recusa}</span>}
      <span className="nota">Nada foi reenviado. Escolha uma saída — ela responde aqui mesmo, com o mesmo contexto e no mesmo saldo.</span>
      <div className="acoes">
        <button className={regime === "livre" ? "" : "sec"} onClick={() => enviar("local")} disabled={ocupado || !local} data-testid="recusa-local"
          title={local ? `${local.rotulo} (nada sai da máquina)` : "nenhum modelo local disponível"}>Responder com modelo local</button>
        {outros.length > 0 && <span className="acoes" style={{ gap: 4 }}>
          <select value={alvo} onChange={(e) => { setAlvo(e.target.value); setConf(false); }} aria-label="Outro modelo" data-testid="recusa-alvo">
            {outros.map((a) => <option key={a.target_id} value={a.target_id}>{a.rotulo ?? a.target_id}</option>)}</select>
          <button className="sec" onClick={() => enviar("trocar")} disabled={ocupado || !alvo || (confirmar && !conf)} data-testid="recusa-trocar">Trocar e reenviar</button></span>}
        <button className="sec" onClick={() => enviar("reformular")} disabled={ocupado} data-testid="recusa-reformular">Reformular</button>
        <button className="fantasma" onClick={() => enviar("manter")} disabled={ocupado} data-testid="recusa-manter">Manter assim</button>
      </div>
      {confirmar && info && <label className="opcao confirmar"><input type="checkbox" checked={conf} onChange={(e) => setConf(e.target.checked)} data-testid="confirmar-externo" />
        Confirmo enviar para {info.provedor ?? info.target_id} (fora da máquina; custo {info.custo_usd == null ? "desconhecido" : fmtCusto(info.custo_usd)}).</label>}
      <Erro erro={erro} />
    </div>
  );
}

function Alteracoes({ cid, t, recarregar }: { cid: string; t: any; recarregar: () => void }) {
  const { aviso } = useAlfred();
  const [ver, setVer] = useState<any[] | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const w = t.trabalho ?? {};
  const direto = (w.pontos ?? []).length > 0;
  const arquivos = [...new Set<string>(w.arquivos_editados ?? [])];
  const nomes = [...new Set(arquivos.map((a) => a.split("/").pop()))];
  const desfazer = async (forcar = false) => {
    setErro(null);
    try {
      const r = await api.post(`/v1/conversas/${cid}/desfazer`, { command_id: novoId("desf"), forcar });
      aviso(`Desfeito: ${r.arquivos.join(", ") || "nada mudou"}${(r.fora ?? []).length ? ` · ficou de fora: ${r.fora.join("; ")}` : ""}`);
      recarregar();
    }
    catch (e) { setErro((e as ErroApi).message); }
  };
  // 2.3.4: um botão só, que diz o que abre; dentro, um diff por arquivo
  const abrirDiff = async () => setVer(await Promise.all((w.diffs ?? []).map((a: string) => api.get(`/v1/artefatos/${a}`))));
  return (
    <div className="cartao-acao alteracoes" data-testid="cartao-diff">
      <div><b>{direto ? (arquivos.length ? "Alterou na pasta" : "Rodou comandos na pasta") : "Alterações na worktree"}</b></div>
      {arquivos.length > 0 && <ul className="arquivos" data-testid="arquivos-editados">{arquivos.map((a) => <li key={a}><code>{a}</code></li>)}</ul>}
      <div className="acoes">
        {(w.diffs ?? []).length > 0 && <button className="sec pequeno" onClick={abrirDiff} data-testid="ver-diff">Ver diff · {nomes.join(", ") || `${(w.diffs ?? []).length} alteração(ões)`}</button>}
        {direto && <button className="sec pequeno" onClick={() => desfazer()} data-testid="desfazer">Desfazer</button>}
        {erro && direto && /mudaram depois/.test(erro) && <button className="perigo pequeno" onClick={() => desfazer(true)}>Desfazer mesmo assim</button>}
      </div>
      {direto && <span className="nota" data-testid="desfazer-cobre">Desfazer volta {arquivos.length ? "estes arquivos ao que eram antes (os criados pela tarefa são apagados)" : "a pasta ao ponto de antes dos comandos"}; efeitos fora da pasta não voltam.</span>}
      <Erro erro={erro} />
      <Modal titulo={`Diff · ${nomes.join(", ")}`} aberto={!!ver} fechar={() => setVer(null)}>{ver && ver.map((a: any) =>
        <div key={a.id}><div className="nota">{(a.meta?.arquivos ?? []).join(", ") || a.nome}</div><pre className="diff">{linhasDiff(a.conteudo)}</pre></div>)}</Modal>
    </div>
  );
}

function Dicas({ itens, cid, recarregar, aplicar }: { itens: any[]; cid: string; recarregar: () => void; aplicar: (d: any) => void }) {
  const marcar = async (id: string, acao: string) => { try { await api.post(`/v1/dicas/${id}`, { acao }); } finally { recarregar(); } };
  if (!itens.length) return null;
  return <>{itens.map((d) => (
    <div key={d.id} className={`dica ${d.aviso ? "dica-aviso" : ""}`} data-testid={`dica-${d.id}`}>
      <span>{d.texto}</span>
      <span className="acoes">
        {d.acao && <button className="sec pequeno" onClick={async () => { await marcar(d.id, "aceitar"); aplicar(d.acao); }} data-testid={`dica-aceitar-${d.id}`}>{d.acao.rotulo}</button>}
        <button className="fantasma pequeno" onClick={() => marcar(d.id, d.aviso ? "dispensar" : "recusar")} data-testid={`dica-dispensar-${d.id}`} aria-label="Dispensar">{d.aviso ? "Entendi" : "Agora não"}</button>
      </span>
      <span hidden>{cid}</span>
    </div>))}</>;
}

function Aprovacao({ ap, recarregar, abrirDiff }: { ap: any; recarregar: () => void; abrirDiff: () => void }) {
  const [erro, setErro] = useState<string | null>(null);
  const [cmd] = useState(() => novoId("apr"));
  const decidir = async (decisao: string) => {
    setErro(null);
    try { await api.post(`/v1/aprovacoes/${ap.id}`, { decisao, command_id: `${cmd}-${decisao}` }); recarregar(); }
    catch (e) { setErro((e as ErroApi).message); }
  };
  const det = ap.detalhe ?? {};
  return (
    <div className="cartao-acao" data-testid={`aprovacao-${ap.acao}`}>
      <div><Selo tipo="aviso">aprovação</Selo> <b>{ap.resumo}</b></div>
      {ap.acao === "plano" && <ol>{(det.passos ?? []).map((p: any) => <li key={p[0]}><Selo>{p[1]}</Selo> {p[2]}</li>)}</ol>}
      {ap.acao === "diff" && <div className="nota">+{det.mais ?? 0} −{det.menos ?? 0} em {(det.arquivos ?? []).join(", ")} <button className="link" onClick={abrirDiff}>revisar diff</button></div>}
      {ap.acao === "externo" && det.comandos && <><Faixa tipo="aviso">Efeito externo: o Alfred não executa; aprovado, mostra os comandos.</Faixa>{det.comandos.map((c: string) => <code key={c} className="chip">{c}</code>)}</>}
      {ap.acao === "supervisao" && <span className="nota">{det.motivo}. Aprovar = aceitar a última entrega sem o aval do juiz; Recusar = encerrar; ou retome com mais rodadas no bloco da supervisão.</span>}
      {ap.acao === "aplicar_diff" && <span className="nota">Aplica os commits da worktree como alterações no seu diretório principal (sem commit).</span>}
      <div className="acoes">
        <button onClick={() => decidir("aprovar_uma_vez")} data-testid="aprovar-uma-vez">Aprovar uma vez</button>
        {ap.duravel_permitido && <button className="sec" onClick={() => decidir("aprovar_conversa")} data-testid="aprovar-conversa">Aprovar nesta conversa</button>}
        <button className="sec" onClick={() => decidir("recusar")} data-testid="recusar">Recusar</button>
      </div>
      <Erro erro={erro} />
    </div>
  );
}

function Supervisao({ sid, recarregar }: { sid: string; recarregar: () => void }) {
  const { eventos } = useAlfred();
  const [s, setS] = useState<any>(null);
  const [fb, setFb] = useState("");
  const [extra, setExtra] = useState(1);
  const [erro, setErro] = useState<string | null>(null);
  const carregar = useCallback(async () => { try { setS(await api.get(`/v1/supervisao/${sid}`)); } catch (e) { setErro((e as ErroApi).message); } }, [sid]);
  useEffect(() => { carregar(); }, [carregar, eventos.at(-1)?.em]);
  useEffect(() => { if (s?.estado !== "executando") return; const t = setInterval(carregar, 1500); return () => clearInterval(t); }, [s?.estado, carregar]);
  const acao = async (a: string, corpo: any = {}) => {
    setErro(null);
    try { setS(await api.post(`/v1/supervisao/${sid}/${a}`, { command_id: novoId("sv"), ...corpo })); recarregar(); }
    catch (e) { setErro((e as ErroApi).message); }
  };
  if (!s) return null;
  const g = s.gasto ?? {};
  return (
    <div className="cartao-acao" data-testid="supervisao">
      <div><Selo tipo="info">supervisão</Selo> <b>{s.estado}</b> · trabalhador {s.trabalhador} · juiz {s.juiz}
        {(g.autoavaliacao ?? g.juiz_mesmo_modelo) && <Selo tipo="aviso">Autoavaliação: mesmo modelo do trabalhador</Selo>}</div>
      <div className="nota">rodada {s.rodada}/{s.max_rodadas} · {g.chamadas ?? 0} chamada(s){s.teto_chamadas ? ` de ${s.teto_chamadas}` : ""} ·
        {" "}{fmtCusto(g.sem_custo ? null : g.usd_conhecido ?? 0, g.usd_conhecido, g.sem_custo)}{s.teto_usd ? ` (teto US$ ${s.teto_usd})` : ""} · orçamento da conversa compartilhado</div>
      <details><summary>Critérios de aceite ({s.criterios.length})</summary><ol>{s.criterios.map((c: string) => <li key={c}>{c}</li>)}</ol></details>
      {s.rodadas.map((r: any) => (
        <details key={r.id} className="trabalho">
          <summary>Rodada {r.n}: {r.trabalhador} → {r.veredito ?? "julgando…"} {r.juiz ? `(juiz ${r.juiz})` : ""}</summary>
          <div className="evid">
            {(r.julgamento?.criterios ?? []).map((c: any, i: number) => <div key={i}>{c.ok ? "✓" : "✗"} {c.criterio} <span className="nota">{c.motivo}</span></div>)}
            {r.feedback && <div className="nota">Feedback: {r.feedback}</div>}
            <div className="entrega-md"><Markdown texto={String(r.entrega ?? "")} /></div>
          </div>
        </details>))}
      {s.motivo && <span className="nota">{s.motivo}</span>}
      <div className="acoes">
        {s.estado === "executando" && <button className="sec pequeno" onClick={() => acao("pausar")} data-testid="sv-pausar">Pausar</button>}
        {["executando", "pausada", "escalada"].includes(s.estado) && <>
          <input value={fb} onChange={(e) => setFb(e.target.value)} placeholder="orientação para a próxima rodada" style={{ flex: 1 }} />
          <button className="sec pequeno" disabled={!fb.trim()} onClick={() => { acao("intervir", { feedback: fb }); setFb(""); }}>Intervir</button></>}
        {["pausada", "escalada"].includes(s.estado) && <>
          <input type="number" min={0} max={5} value={extra} onChange={(e) => setExtra(Number(e.target.value))} style={{ width: 60 }} aria-label="Rodadas extras" />
          <button className="pequeno" onClick={() => acao("retomar", { rodadas_extra: extra })}>Retomar</button></>}
        {!["concluida", "encerrada", "aceita_pelo_usuario"].includes(s.estado) && <button className="sec pequeno" onClick={() => acao("cancelar")}>Cancelar</button>}
      </div>
      <Erro erro={erro} />
    </div>
  );
}

function NovaSupervisao({ cid, aberto, fechar, recarregar }: { cid: string; aberto: boolean; fechar: () => void; recarregar: () => void }) {
  const { config } = useAlfred();
  const [objetivo, setObjetivo] = useState("");
  const [criterios, setCriterios] = useState("");
  const [trab, setTrab] = useState("auto");
  const [juiz, setJuiz] = useState("auto");
  const [rodadas, setRodadas] = useState(3);
  const [tetoCh, setTetoCh] = useState("");
  const [tetoUsd, setTetoUsd] = useState("");
  const [erro, setErro] = useState<string | null>(null);
  const normal = (config?.modo ?? "normal") === "normal";
  const criar = async () => {
    setErro(null);
    try {
      await api.post(`/v1/conversas/${cid}/supervisao`, { command_id: novoId("sup"), objetivo, criterios: criterios.split("\n").map((c) => c.trim()).filter(Boolean),
        trabalhador: trab, juiz, max_rodadas: rodadas, teto_chamadas: tetoCh ? Number(tetoCh) : undefined, teto_usd: tetoUsd ? Number(tetoUsd.replace(",", ".")) : undefined });
      fechar(); recarregar();
    } catch (e) { setErro((e as ErroApi).message); }
  };
  const opcoes = normal ? ["auto", "claude", "codex", "local"] : ["auto", "local"];
  return (
    <Modal titulo="Supervisionar um trabalho" aberto={aberto} fechar={fechar} rodape={<>
      <button className="sec" onClick={fechar}>Cancelar</button>
      <button onClick={criar} disabled={!objetivo.trim() || !criterios.trim()} data-testid="sv-criar">Delegar</button></>}>
      <label>Objetivo<textarea rows={3} value={objetivo} onChange={(e) => setObjetivo(e.target.value)} data-testid="sv-objetivo" /></label>
      <label>Critérios de aceite (um por linha)<textarea rows={4} value={criterios} onChange={(e) => setCriterios(e.target.value)} data-testid="sv-criterios" /></label>
      <div className="grade3">
        <label>Trabalhador<select value={trab} onChange={(e) => setTrab(e.target.value)}>{opcoes.map((o) => <option key={o}>{o}</option>)}</select></label>
        <label>Juiz (outro modelo quando houver)<select value={juiz} onChange={(e) => setJuiz(e.target.value)}>{opcoes.map((o) => <option key={o}>{o}</option>)}</select></label>
        <label>Rodadas (máx.)<input type="number" min={1} max={10} value={rodadas} onChange={(e) => setRodadas(Number(e.target.value))} /></label>
        <label>Teto de chamadas<input value={tetoCh} onChange={(e) => setTetoCh(e.target.value)} placeholder="sem teto próprio" /></label>
        <label>Teto em US$<input value={tetoUsd} onChange={(e) => setTetoUsd(e.target.value)} placeholder="sem teto próprio" /></label>
      </div>
      <p className="nota">Esgotou rodadas ou orçamento: a decisão volta para você. Tudo usa o orçamento desta conversa.</p>
      <Erro erro={erro} />
    </Modal>
  );
}

function SkillsDaConversa({ conv, ultimo }: { conv: any; ultimo: any }) {
  const [itens, setItens] = useState<any[]>([]);
  const carregar = useCallback(() => { api.get(`/v1/conversas/${conv.id}/skills`).then((r) => setItens(r.data ?? [])).catch(() => setItens([])); }, [conv.id]);
  useEffect(() => { carregar(); }, [carregar]);
  const usadas: any[] = ultimo?.trabalho?.skills ?? [];
  const habilitadas = itens.filter((i) => i.estado === "habilitado" && i.tipo !== "instrucoes");
  const fixar = async (id: string, on: boolean) => {
    const fixadas = itens.filter((i) => i.fixado_conversa && i.id !== id).map((i) => i.id).concat(on ? [id] : []);
    await api.put(`/v1/conversas/${conv.id}/skills`, { fixadas }); carregar();
  };
  return (
    <>
      <h4>Skills</h4>
      {usadas.length > 0 && <div className="nota">No último turno: {usadas.map((u) => <span key={u.id} className="chip">{u.titulo}</span>)}</div>}
      {habilitadas.length === 0 ? <p className="nota">Nenhuma skill habilitada no escopo (veja Skills e agentes).</p> :
        habilitadas.map((i) => <label key={i.id} className="opcao" style={{ margin: 0 }}><input type="checkbox" checked={i.fixado_conversa} onChange={(e) => fixar(i.id, e.target.checked)} />fixar {i.nome}</label>)}
    </>
  );
}

function PainelContexto({ conv, ultimo, recarregar, textoAtual }: { conv: any; ultimo: any; recarregar: () => void; textoAtual: string }) {
  const { aviso } = useAlfred();
  const [snap, setSnap] = useState<any>(null);
  const [previa, setPrevia] = useState<any>(null);
  const [erro, setErro] = useState<string | null>(null);
  useEffect(() => {
    setSnap(null);
    if (ultimo && ultimo.tipo !== "comando" && ultimo.trabalho?.contexto)
      api.get(`/v1/conversas/${conv.id}/turnos/${ultimo.id}/contexto`).then(setSnap).catch(() => setSnap(null));
  }, [conv.id, ultimo?.id, ultimo?.estado]); // eslint-disable-line react-hooks/exhaustive-deps
  const pac = previa ?? snap?.pacote;
  return (
    <div className="painel-corpo" data-testid="painel-contexto">
      <h4 style={{ marginTop: 0 }}>Diretórios alvo</h4>
      <Diretorios itens={conv.diretorios} salvar={async (d) => {
        setErro(null);
        try { await api.put(`/v1/conversas/${conv.id}/diretorios`, { diretorios: d }); aviso("Diretórios salvos"); recarregar(); }
        catch (e) { setErro((e as ErroApi).message); }
      }} />
      <div className="acoes">
        <button className="sec pequeno" onClick={async () => { try { await api.post(`/v1/conversas/${conv.id}/indexar`, {}); aviso("Indexando os diretórios incluídos"); } catch (e) { setErro((e as ErroApi).message); } }}>Indexar diretórios</button>
        <button className="sec pequeno" onClick={async () => { try { setPrevia(await api.post(`/v1/conversas/${conv.id}/contexto`, { texto: textoAtual })); } catch (e) { setErro((e as ErroApi).message); } }} data-testid="previa-contexto">Prévia do contexto</button>
      </div>
      <Erro erro={erro} />
      <SkillsDaConversa conv={conv} ultimo={ultimo} />
      <h4>{previa ? "Prévia (não enviada)" : "Contexto usado no último turno"}</h4>
      {!pac ? <p className="nota">Envie um turno ou peça a prévia.</p> : (
        <div data-testid="contexto-usado">
          <div className="nota">{pac.usados_tokens}/{pac.orcamento_tokens} tokens · busca {pac.busca ?? "fts5"}{pac.redacoes ? ` · ${pac.redacoes} segredo(s) redigido(s)` : ""}</div>
          <div className="barra-tokens"><span style={{ width: `${Math.min(100, (100 * pac.usados_tokens) / pac.orcamento_tokens)}%` }} /></div>
          {pac.itens.map((i: any, k: number) => <div key={k} className="fonte-item"><span><Selo>{i.tipo}</Selo> {i.titulo}</span><span className="nota">{i.tokens} tk</span></div>)}
          {pac.omitidos.length > 0 && <details><summary>{pac.omitidos.length} omitido(s)</summary>
            {pac.omitidos.map((o: any, k: number) => <div key={k} className="fonte-item"><span>{o.titulo}</span><span className="nota">{o.motivo}</span></div>)}</details>}
          {snap && !previa && <div className="nota">snapshot {snap.id} · {snap.reproduzivel ? "reproduzível" : "divergente"} · digest {String(snap.digest).slice(0, 12)}…</div>}
        </div>
      )}
    </div>
  );
}

function linhasDiff(texto: string) {
  return texto.split("\n").map((l, i) => <div key={i} className={l.startsWith("+") ? "mais" : l.startsWith("-") ? "menos" : l.startsWith("@@") ? "cab" : ""}>{l}</div>);
}

function PainelDiff({ conv, recarregar }: { conv: any; recarregar: () => void }) {
  const [d, setD] = useState<any>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [msg, setMsg] = useState("");
  const carregar = useCallback(async () => { try { setD(await api.get(`/v1/conversas/${conv.id}/diff`)); } catch (e) { setErro((e as ErroApi).message); } }, [conv.id]);
  useEffect(() => { carregar(); }, [carregar, conv.atualizada]);
  const trecho = async (h: any, acao: string) => {
    setErro(null);
    try { setD(await api.post(`/v1/conversas/${conv.id}/diff/trecho`, { acao, arquivo: h.arquivo, indice: h.indice, command_id: novoId("tr") })); }
    catch (e) { setErro((e as ErroApi).message); }
  };
  const pedir = async (rota: string, corpo: any = {}) => {
    setErro(null);
    try { await api.post(`/v1/conversas/${conv.id}/diff/${rota}`, corpo); recarregar(); } catch (e) { setErro((e as ErroApi).message); }
  };
  if (conv.modo !== "worktree") return <div className="painel-corpo"><Faixa tipo="info">{conv.regime === "protegido" ? "Modo Protegido sem repositório git: o agente não escreve (worktree exige git)." : "As alterações vão direto na pasta: veja o diff e desfaça pelo cartão de cada turno. A worktree só existe no modo Protegido."}</Faixa></div>;
  if (!d) return <div className="painel-corpo"><Carregando /></div>;
  if (!d.worktree) return <div className="painel-corpo"><p className="nota">A worktree é criada no primeiro passo de escrita aprovado do agente.</p></div>;
  return (
    <div className="painel-corpo" data-testid="painel-diff">
      <div className="nota">ramo {d.ramo} · {d.commits.length} commit(s)</div>
      {d.trechos.length === 0 && d.preparados.length === 0 && <p className="nota">Sem alterações pendentes.</p>}
      {d.trechos.map((h: any, i: number) => (
        <div key={`n${i}`}><div className="acoes"><b className="nota">{h.arquivo} #{h.indice + 1}</b>
          <button className="sec pequeno" onClick={() => trecho(h, "preparar")}>preparar</button>
          <button className="sec pequeno" onClick={() => trecho(h, "reverter")}>reverter</button></div>
          <pre className="diff">{linhasDiff(h.texto)}</pre></div>))}
      {d.preparados.length > 0 && <h4>Preparados</h4>}
      {d.preparados.map((h: any, i: number) => (
        <div key={`p${i}`}><div className="acoes"><b className="nota">{h.arquivo} #{h.indice + 1}</b>
          <button className="sec pequeno" onClick={() => trecho(h, "despreparar")}>despreparar</button></div>
          <pre className="diff">{linhasDiff(h.texto)}</pre></div>))}
      <label>Mensagem do commit<input value={msg} onChange={(e) => setMsg(e.target.value)} /></label>
      <div className="acoes">
        <button className="pequeno" onClick={() => pedir("commit", { mensagem: msg })}>Commit (pede aprovação)</button>
        <button className="sec pequeno" onClick={() => pedir("aplicar")} disabled={!d.commits.length}>Aplicar no principal</button>
        <button className="sec pequeno" onClick={() => pedir("pr")} disabled={!d.commits.length}>PR (efeito externo)</button>
      </div>
      {d.commits.map((c: any) => <div key={c.hash} className="fonte-item"><code>{c.hash.slice(0, 8)}</code><span>{c.mensagem}</span></div>)}
      <Erro erro={erro} />
    </div>
  );
}

function PainelArquivos({ conv, ultimo }: { conv: any; ultimo: any }) {
  const [arts, setArts] = useState<any[]>([]);
  const [ver, setVer] = useState<any>(null);
  useEffect(() => { api.get(`/v1/conversas/${conv.id}/artefatos`).then((r) => setArts(r.data)).catch(() => setArts([])); }, [conv.id, conv.atualizada]);
  const lidos: string[] = ultimo?.trabalho?.arquivos_lidos ?? [];
  return (
    <div className="painel-corpo" data-testid="painel-arquivos">
      <h4 style={{ marginTop: 0 }}>Fontes do último turno</h4>
      {lidos.length ? lidos.map((a) => <div key={a} className="fonte-item"><span>{a}</span></div>) : <p className="nota">Nenhum arquivo entrou no último contexto.</p>}
      <h4>Artefatos (versionados com hash)</h4>
      {arts.length === 0 ? <p className="nota">Nenhum artefato.</p> : arts.map((a) => (
        <div key={a.id} className="fonte-item"><button className="link" onClick={async () => setVer(await api.get(`/v1/artefatos/${a.id}`))}>{a.nome}</button>
          <span className="nota">v{a.versao} · {a.tipo} · {String(a.hash).slice(0, 8)}</span></div>))}
      <Modal titulo={ver?.nome ?? ""} aberto={!!ver} fechar={() => setVer(null)}>
        {ver && <><p className="nota">sha256 {ver.hash} · {ver.tamanho} bytes</p>{ver.tipo === "diff" ? <pre className="diff">{linhasDiff(ver.conteudo)}</pre> : <pre className="json">{ver.conteudo}</pre>}</>}
      </Modal>
    </div>
  );
}

function PainelTerminal({ conv }: { conv: any }) {
  const [cmd, setCmd] = useState("");
  const [saidas, setSaidas] = useState<any[]>([]);
  const [erro, setErro] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const rodar = async () => {
    setErro(null); setOcupado(true);
    try { const r = await api.post(`/v1/conversas/${conv.id}/terminal`, { comando: cmd, command_id: novoId("term") }); setSaidas((s) => [...s, { cmd, ...r }]); setCmd(""); }
    catch (e) {
      const err = e as ErroApi;
      if (err.tipo === "confirmation_required" && window.confirm(`${err.message}\n\nRodar mesmo assim?`)) {
        try { const r = await api.post(`/v1/conversas/${conv.id}/terminal`, { comando: cmd, command_id: novoId("term"), confirmar: true }); setSaidas((s) => [...s, { cmd, ...r }]); setCmd(""); }
        catch (e2) { setErro((e2 as ErroApi).message); }
      } else setErro(err.message);
    } finally { setOcupado(false); }
  };
  return (
    <div className="painel-corpo" data-testid="painel-terminal">
      {conv.sandbox ? <p className="nota">Roda no sandbox (rede desligada, sem privilégio) com uma cópia da pasta{conv.worktree ? " (worktree)" : ""}. Nada roda no seu sistema.</p>
        : <p className="nota">Roda direto na pasta {conv.pasta_efetiva}. Comando destrutivo fora dela pede confirmação. Ligue o sandbox em Opções para isolar.</p>}
      {saidas.map((s, i) => <div key={i} className="terminal-saida">$ {s.cmd}{"\n"}{s.stdout}{s.stderr}{"\n"}[exit {s.exit_code}{s.timeout ? ", tempo esgotado" : ""}]</div>)}
      <div className="acoes"><input style={{ flex: 1 }} value={cmd} onChange={(e) => setCmd(e.target.value)} onKeyDown={(e) => e.key === "Enter" && cmd.trim() && rodar()} placeholder="python -m unittest" />
        <button className="pequeno" onClick={rodar} disabled={!cmd.trim() || ocupado}>Rodar</button></div>
      <Erro erro={erro} />
    </div>
  );
}

export default function Conversa() {
  const { params, config, eventos, aviso, recarregarLateral, projetos, irPara, opcoes, abrirOpcoes, provedores } = useAlfred();
  const cid = params.id as string;
  const [conv, setConv] = useState<any>(null);
  const [aprovs, setAprovs] = useState<any[]>([]);
  const [dicas, setDicas] = useState<any[]>([]);
  const [erro, setErro] = useState<string | null>(null);
  const [texto, setTexto] = useState("");
  const [anexos, setAnexos] = useState<string[]>([]);
  const [aba, setAba] = useState("contexto");
  const [detalhes, setDetalhes] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [handoff, setHandoff] = useState<string | null>(null);
  const [supervisionar, setSupervisionar] = useState(false);
  const fim = useRef<HTMLDivElement>(null);
  const fio = useRef<HTMLDivElement>(null);
  const noFim = useRef(true);  // 2.3.2: a rolagem só acompanha o texto novo se a pessoa está no fim da conversa
  const caixa = useRef<HTMLTextAreaElement>(null);
  const seq = useRef(0);
  const carregar = useCallback(async () => {
    const meu = ++seq.current;  // 2.3.1: resposta antiga que chega depois da nova não sobrescreve a tela
    try {
      const [c, a] = await Promise.all([api.get(`/v1/conversas/${cid}`), api.get(`/v1/conversas/${cid}/aprovacoes`)]);
      if (meu !== seq.current) return;
      setConv(c); setAprovs(a.data);
      api.get(`/v1/conversas/${cid}/dicas`).then((d) => setDicas(d.data ?? [])).catch(() => setDicas([]));
    } catch (e) { setErro((e as ErroApi).message); }
  }, [cid]);
  useEffect(() => { carregar(); }, [carregar]);
  useEffect(() => { carregar(); }, [eventos.at(-1)?.em, carregar]);
  useEffect(() => { caixa.current?.focus(); }, [cid]);
  const executando = conv?.turnos?.some((t: any) => t.estado === "executando");
  useEffect(() => { if (!executando) return; const t = setInterval(carregar, 1200); return () => clearInterval(t); }, [executando, carregar]);
  const ultimaResp = conv?.turnos?.at?.(-1)?.resposta?.length ?? 0;
  useEffect(() => { if (noFim.current) fim.current?.scrollIntoView({ block: "end" }); },
    [conv?.turnos?.length, conv?.turnos?.at?.(-1)?.estado, ultimaResp]);
  const modo = config?.modo ?? "normal";
  const destino = conv?.destino ?? "auto";
  const externo = modo === "normal" && destino !== "local";
  const enviar = async (txt?: string) => {
    const t = (txt ?? texto).trim();
    if (!t || enviando) return;
    setEnviando(true); setErro(null); noFim.current = true;
    try {
      await api.post(`/v1/conversas/${cid}/turnos`, { command_id: novoId("turno"), texto: t, anexos });
      setTexto(""); setAnexos([]); await carregar(); recarregarLateral();
    } catch (e) { setErro((e as ErroApi).message); } finally { setEnviando(false); caixa.current?.focus(); }
  };
  const anexar = async () => { const r = await ponte().escolher("arquivo"); if (r.ok) setAnexos((a) => [...new Set([...a, ...r.caminhos])].slice(0, 20)); };
  const salvarConversa = async (m: any) => { try { await api.put(`/v1/conversas/${cid}`, m); await carregar(); recarregarLateral(); } catch (e) { setErro((e as ErroApi).message); } };
  const trocarPasta = async () => {
    const r = await ponte().escolher("diretorio");
    if (!(r.ok && r.caminhos[0])) return false;
    await salvarConversa({ pasta: r.caminhos[0] });
    return true;
  };
  // 2.3.3: tarefa que parou num passo continua dele (não recomeça); com outro destino, pulando ou encerrando.
  const retomar = async (r: { plano_id: string; destino?: string; pular?: boolean; encerrar?: boolean; autorizar_ia?: boolean }) => {
    setErro(null); noFim.current = true;
    try {
      await api.post(`/v1/conversas/${cid}/planos/${r.plano_id}/retomar`, { command_id: novoId("retomar"), ...r });
      await carregar(); recarregarLateral();
    } catch (e) { setErro((e as ErroApi).message); }
  };
  const aplicarDica = (a: any) => {
    if (a.conversa) salvarConversa(a.conversa);
    else if (a.comando) enviar(a.comando);
    else if (a.tela) irPara(a.tela, conv?.projeto_id ? { projeto: conv.projeto_id } : {});
  };
  const ultimo = useMemo(() => [...(conv?.turnos ?? [])].reverse().find((t: any) => t.tipo !== "comando"), [conv]);
  if (!conv) return <div className="conversa"><div className="fio">{erro ? <Erro erro={erro} /> : <Carregando />}</div></div>;
  const proj = projetos.find((p) => p.id === conv.projeto_id);
  const aprovPorTurno = (tid: string) => aprovs.filter((a) => a.turno_id === tid && a.estado === "pendente");
  const soltas = aprovs.filter((a) => !a.turno_id && a.estado === "pendente");
  const vazia = conv.turnos.length === 0 && (conv.mensagens?.length ?? 0) === 0;
  const avisos = dicas.filter((d) => d.aviso);
  const sugestoes = dicas.filter((d) => !d.aviso);
  const pasta = conv.pasta_efetiva as string | null;
  const nomePasta = pasta ? (pasta.split("/").filter(Boolean).pop() ?? "/") : "sem pasta";
  return (
    <div className={`conversa-wrap ${detalhes ? "com-detalhes" : ""}`}>
      <div className="conversa" data-testid="conversa">
        <header className="conversa-topo">
          <h2 title={conv.titulo}>{vazia ? "Nova conversa" : conv.titulo}</h2>
          <button className="chip-pasta" onClick={trocarPasta} title={`Pasta de trabalho: ${pasta ?? "nenhuma"} — clique para trocar`} data-testid="topo-pasta">📁 {nomePasta}</button>
          {proj && <button className="fantasma pequeno" onClick={() => irPara("projeto", { id: proj.id })}>{proj.nome}</button>}
          <button className="chip-pasta" onClick={() => abrirOpcoes(true)} data-testid="topo-modelo" title="Destino e modelo — clique para trocar">
            {MODELOS[destino]}{conv.modelos?.[destino === "auto" ? (provedores?.cli_frontier ?? "claude") : destino] ? ` · ${conv.modelos[destino === "auto" ? (provedores?.cli_frontier ?? "claude") : destino]}` : ""}</button>
          <button className={`selo-modo modo-${conv.regime}`} onClick={() => abrirOpcoes(true)} title={REGIMES[conv.regime]?.desc} data-testid="topo-modo">{REGIMES[conv.regime]?.nome ?? conv.regime}</button>
          <button className="sec pequeno" onClick={() => setDetalhes((d) => !d)} aria-pressed={detalhes} data-testid="topo-detalhes">Detalhes</button>
          <button className="sec pequeno" onClick={() => abrirOpcoes(true)} data-testid="topo-opcoes">Opções</button>
        </header>
        <div className="fio" ref={fio} data-testid="fio" onScroll={(e) => {
          const el = e.currentTarget;
          noFim.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
        }}>
          <div className="fio-dentro">
            {avisos.length > 0 && <Dicas itens={avisos} cid={cid} recarregar={carregar} aplicar={aplicarDica} />}
            {vazia && (
              <div className="boas-vindas" data-testid="boas-vindas"><Logo tamanho={56} /><h1>O que vamos fazer?</h1>
                <span className="nota">Trabalhando em <b title={pasta ?? ""}>{pasta ?? "nenhuma pasta"}</b> · modo {REGIMES[conv.regime]?.nome} · modelo {MODELOS[destino]}</span>
                <div className="sugestoes">{SUGESTOES.map((x, i) => <button key={x} className="sugestao" onClick={() => { setTexto(x); caixa.current?.focus(); }} data-testid={`sugestao-${i}`}>{x}</button>)}</div>
              </div>
            )}
            {conv.turnos.length === 0 && (conv.mensagens ?? []).map((m: any, i: number) => m.papel === "user"
              ? <div key={i} className="msg-usuario">{m.conteudo}</div>
              : <div key={i} className="msg-alfred"><Logo tamanho={26} /><div className="corpo"><Markdown texto={String(m.conteudo ?? "")} /></div></div>)}
            {conv.turnos.map((t: any) => t.tipo === "comando" ? (
              <div key={t.id} className="turno-ajuste" data-testid={`turno-${t.n}`}>
                <div className="msg-usuario">{t.pedido}</div>
                <div className={`ajuste ${t.estado === "falhou" ? "erro" : ""}`} data-testid={`resposta-${t.n}`}>
                  {t.estado === "executando" ? "…" : t.estado === "falhou" ? t.erro : t.resposta}
                  {t.trabalho?.atalho && <span className="nota"> · {t.trabalho.atalho}</span>}</div>
              </div>
            ) : (
              <div key={t.id} style={{ display: "grid", gap: 10 }} data-testid={`turno-${t.n}`}>
                {t.pai ? <div className="filho-rotulo nota">↳ {t.tipo === "julgamento" ? `Julgamento por ${t.destino}/${t.trabalho?.julgamento?.modelo_real ?? t.modelo ?? "automático"} · resposta ${t.pai}` : t.trabalho?.origem_limite ? "continuação após remover o limite" : <>{t.trabalho?.origem_recusa?.acao === "reformular" ? "reformulado e reenviado" : `respondido por ${MODELOS[t.destino] ?? t.destino}`} depois da recusa no turno {t.trabalho?.origem_recusa?.turno}</>}</div>
                  : <div className="msg-usuario">{t.pedido}</div>}
                <div className="msg-alfred">
                  <Logo tamanho={26} />
                  <div className="corpo">
                    <Trabalho t={t} />
                    {t.estado === "executando" && !t.resposta && <span className="nota">…</span>}
                    {t.resposta && <Markdown texto={t.resposta} testid={`resposta-${t.n}`} />}
                    {t.trabalho?.investigacao?.fontes?.length > 0 && <div className="nota">Fontes verificadas: {t.trabalho.investigacao.fontes.join(" · ")}</div>}
                    {(t.trabalho?.investigacao?.avisos ?? []).map((a: string) => <div key={a} className="nota">{a}</div>)}
                    {t.resposta && t.trabalho?.aviso_saude && <span className="nota" data-testid={`aviso-saude-${t.n}`}>{t.trabalho.aviso_saude}</span>}
                    {t.resposta && t.estado !== "executando" && <CopiarResposta texto={t.resposta} n={t.n} />}
                    {t.tipo === "julgamento" && t.trabalho?.julgamento?.autoavaliacao && <Selo tipo="aviso">Mesmo modelo da resposta original</Selo>}
                    {t.resposta && t.estado === "concluido" && <JulgarResposta cid={cid} turno={t} conv={conv}
                      privado={conv.destino === "local" || (config?.modo ?? "normal") !== "normal"} mudou={carregar} />}
                    {t.estado === "falhou" && <AvisoFalha t={t} acao={async (sd) => {
                      if (sd.conversa) await salvarConversa(sd.conversa);
                      if (sd.id === "pasta" && !(await trocarPasta())) return;
                      if (sd.retomar) return retomar(sd.retomar);
                      if (sd.id === "continuar_limite") {
                        try { await api.post(`/v1/conversas/${cid}/turnos/${t.id}/continuar-limite`, { command_id: `limite-${t.id}` }); await carregar(); }
                        catch (e) { setErro((e as ErroApi).message); }
                        return;
                      }
                      if (sd.conversa || sd.id === "pasta") return;
                      if (sd.id === "opcoes") abrirOpcoes(true);
                      else if (sd.id === "tentar") enviar(t.pedido);
                    }} />}
                    {t.trabalho?.aviso_supervisao && <span className="nota" data-testid={`aviso-supervisao-${t.n}`}>{t.trabalho.aviso_supervisao}</span>}
                    {t.trabalho?.handoff_limite && <div className="linha"><span className="nota">Handoff salvo em {t.trabalho.handoff_limite.caminho}</span>
                      <button className="sec pequeno" onClick={async () => {
                        try { const a = await api.get(`/v1/artefatos/${t.trabalho.handoff_limite.artefato_id}`); await ponte().copiar(a.conteudo); aviso("Handoff copiado"); }
                        catch (e) { setErro((e as ErroApi).message); }
                      }}>Copiar handoff</button></div>}
                    {t.trabalho?.handoff_erro && <span className="nota">{t.trabalho.handoff_erro}</span>}
                    {t.trabalho?.oferta_delegar && t.estado === "concluido" && conv.supervisora?.ligada &&
                      <div className="linha"><span className="nota">Respondi direto. Quer que a supervisora trabalhe nisso com critérios?</span>
                        <button className="sec pequeno" data-testid={`delegar-${t.n}`} onClick={async () => {
                          try { await api.post(`/v1/conversas/${cid}/supervisao`, { command_id: `delegar-${t.id}`, objetivo: t.pedido, criterios_padrao: true }); await carregar(); }
                          catch (e) { setErro((e as ErroApi).message); }
                        }}>Delegar à supervisora</button></div>}
                    {t.estado === "cancelado" && <span className="nota">{t.erro}</span>}
                    {t.trabalho?.recusa && t.choice_id && <Recusa cid={cid} t={t} recarregar={carregar} regime={conv.regime} />}
                    {t.trabalho?.decisao_tomada && <span className="nota">Recusa {t.trabalho.decisao_tomada.recusa ?? ""}: você escolheu {t.trabalho.decisao_tomada.acao}.</span>}
                    {t.tipo === "supervisao" && t.trabalho?.supervisao_id && <Supervisao sid={t.trabalho.supervisao_id} recarregar={carregar} />}
                    {((t.trabalho?.diffs ?? []).length > 0 || (t.trabalho?.pontos ?? []).length > 0) && <Alteracoes cid={cid} t={t} recarregar={carregar} />}
                    {aprovPorTurno(t.id).map((a) => <Aprovacao key={a.id} ap={a} recarregar={carregar} abrirDiff={() => { setAba("diff"); setDetalhes(true); }} />)}
                  </div>
                </div>
              </div>
            ))}
            {soltas.map((a) => <Aprovacao key={a.id} ap={a} recarregar={carregar} abrirDiff={() => { setAba("diff"); setDetalhes(true); }} />)}
            {sugestoes.length > 0 && <Dicas itens={sugestoes} cid={cid} recarregar={carregar} aplicar={aplicarDica} />}
            <div ref={fim} />
          </div>
        </div>
        <div className="composer-area">
          <div className="composer" data-testid="composer">
            {anexos.length > 0 && <div className="chips">
              {anexos.map((a) => <span key={a} className="chip" title={a}>📎 {a.split("/").pop()} <button className="fantasma pequeno" onClick={() => setAnexos((x) => x.filter((y) => y !== a))}>×</button></span>)}
            </div>}
            {texto.startsWith("/") && <div className="comandos-barra">{COMANDOS.filter(([c]) => c.startsWith(texto.split(" ")[0])).map(([c, d]) => <span key={c} className="chip"><b>{c}</b> {d}</span>)}</div>}
            <textarea ref={caixa} rows={2} value={texto} onChange={(e) => setTexto(e.target.value)} placeholder="Peça algo — por exemplo: crie um script que… (/ para atalhos)" autoFocus
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); enviar(); } }} data-testid="composer-texto" aria-label="Mensagem" />
            <div className="composer-barra">
              <button className="fantasma pequeno" onClick={anexar} title="Anexar arquivo">Anexar</button>
              <select value={destino} onChange={(e) => salvarConversa({ destino: e.target.value })} aria-label="Modelo" data-testid="composer-destino">
                {Object.entries(MODELOS).map(([k, v]) => <option key={k} value={k} disabled={modo !== "normal" && (k === "claude" || k === "codex")}>{v}</option>)}
              </select>
              <SeletorModelo conv={conv} destino={destino} compacto mudou={carregar} />
              {externo ? <Selo tipo="aviso" titulo="Este turno pode enviar o pedido e o contexto para fora da máquina">↗ envio externo</Selo>
                : <Selo titulo="Nada sai da máquina">local</Selo>}
              <button className="enviar" onClick={() => enviar()} disabled={!texto.trim() || enviando} aria-label="Enviar" data-testid="composer-enviar">↑</button>
            </div>
          </div>
          <Erro erro={erro} />
        </div>
      </div>
      {detalhes && <aside className="painel-dir" aria-label="Detalhes da conversa" data-testid="painel-detalhes">
        <div className="abas" role="tablist">
          {[["contexto", "Contexto"], ["diff", "Diff"], ["arquivos", "Arquivos"], ["terminal", "Terminal"]].map(([k, v]) => (
            <button key={k} role="tab" aria-selected={aba === k} className={aba === k ? "ativo" : ""} onClick={() => setAba(k)} data-testid={`aba-${k}`}>{v}</button>))}
          <button className="fantasma pequeno" style={{ marginLeft: "auto" }} onClick={() => setDetalhes(false)} aria-label="Fechar detalhes">×</button>
        </div>
        {aba === "contexto" && <PainelContexto conv={conv} ultimo={ultimo} recarregar={carregar} textoAtual={texto} />}
        {aba === "diff" && <PainelDiff conv={conv} recarregar={carregar} />}
        {aba === "arquivos" && <PainelArquivos conv={conv} ultimo={ultimo} />}
        {aba === "terminal" && <PainelTerminal conv={conv} />}
        <div className="acoes painel-rodape">
          <button className="sec pequeno" onClick={() => setSupervisionar(true)} data-testid="topo-supervisionar">Supervisionar um trabalho</button>
          <button className="fantasma pequeno" onClick={async () => setHandoff((await api.get(`/v1/conversas/${cid}/handoff`)).markdown)}>Handoff</button>
        </div>
      </aside>}
      <Opcoes conv={conv} aberto={opcoes} fechar={() => abrirOpcoes(false)} mudou={(o) => { if (o === "detalhes") setDetalhes(true); carregar(); recarregarLateral(); }} />
      <NovaSupervisao cid={cid} aberto={supervisionar} fechar={() => setSupervisionar(false)} recarregar={carregar} />
      <Modal titulo="Handoff da conversa" aberto={handoff !== null} fechar={() => setHandoff(null)}
        rodape={<button className="sec" onClick={async () => { await ponte().copiar(handoff ?? ""); aviso("Handoff copiado"); }}>Copiar</button>}>
        <pre className="json">{handoff}</pre>
      </Modal>
      <span hidden>{provedores ? "" : ""}</span>
    </div>
  );
}
