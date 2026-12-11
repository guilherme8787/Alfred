import { DominiosNavegador } from "./DominiosNavegador";
// Opções (Fase S, A2): toda a suíte num menu, já nos padrões liberados, com controles de verdade.
// Cada mudança vale na hora e fica registrada na conversa (o backend grava o ajuste com origem "opcoes").
// As telas completas de antes continuam aqui, em "Pastas e projetos" — nada foi removido.
import { type ReactNode, useEffect, useRef, useState } from "react";
import { api, ErroApi, fmtCusto, novoId, ponte } from "../api";
import { Erro, Faixa, Selo } from "../componentes";
import { estadoLocal, useAlfred } from "../contexto";
import { Catalogo } from "./Skills";

export const REGIMES: Record<string, { nome: string; desc: string }> = {
  livre: { nome: "Livre", desc: "Executa direto na pasta: lê, escreve, roda comandos e testes, sem pedir aprovação. Guarda um ponto de retorno antes de editar." },
  equilibrado: { nome: "Equilibrado", desc: "Pergunta antes de escrever arquivos e antes de efeitos externos; leitura e comandos de consulta são automáticos." },
  protegido: { nome: "Protegido", desc: "Sandbox isolado, escrita só numa worktree com diff aprovado e aprovações inline." },
};
export const MODELOS: Record<string, string> = { auto: "Automático", claude: "Claude", codex: "Codex", local: "Só local" };

/** 2.3.0: modelo do destino escolhido — lista do CLI/runtime (ou curada), padrão e "outro…" com campo livre. */
export function SeletorModelo({ conv, destino, mudou, compacto }: { conv: any; destino: string; mudou?: () => void; compacto?: boolean }) {
  const { provedores } = useAlfred();
  const [op, setOp] = useState<any>(null);
  const [livre, setLivre] = useState<string | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  useEffect(() => { api.get("/v1/modelos").then(setOp).catch(() => setOp(null)); }, [conv?.id, destino]);
  const prov = destino === "auto" ? (provedores?.cli_frontier ?? "claude") : destino;
  const d = op?.destinos?.[prov];
  if (!d) return null;
  const atual = conv?.modelos?.[prov] ?? "";
  const opcoes: string[] = d.opcoes ?? [];
  const salvar = async (v: string | null) => {
    setErro(null);
    try { await api.put(`/v1/conversas/${conv.id}`, { modelos: { [prov]: v || null } }); setLivre(null); mudou?.(); }
    catch (e) { setErro((e as ErroApi).message); }
  };
  const valor = livre !== null ? "__outro" : (atual && !opcoes.includes(atual) ? "__atual" : atual);
  return (
    <span className={compacto ? "seletor-modelo compacto" : "seletor-modelo"}>
      <select value={valor} aria-label="Modelo do destino" data-testid={compacto ? "composer-modelo" : "op-modelo"}
        title={`${destino === "auto" ? "Preferência do roteador no Automático — " : ""}${d.origem}`}
        onChange={(e) => { const v = e.target.value; if (v === "__outro") setLivre(atual || ""); else if (v !== "__atual") salvar(v); }}>
        <option value="">{destino === "auto" ? `${prov}: ${d.padrao_rotulo}` : d.padrao_rotulo}</option>
        {opcoes.map((m) => <option key={m} value={m}>{destino === "auto" ? `${prov}: ${m}` : m}</option>)}
        {atual && !opcoes.includes(atual) && <option value="__atual">{atual}</option>}
        {d.livre && <option value="__outro">outro…</option>}
      </select>
      {livre !== null && <input value={livre} onChange={(e) => setLivre(e.target.value)} placeholder="nome do modelo"
        onKeyDown={(e) => e.key === "Enter" && salvar(livre.trim())} onBlur={() => livre.trim() && salvar(livre.trim())}
        data-testid={compacto ? "composer-modelo-livre" : "op-modelo-livre"} aria-label="Nome do modelo" />}
      {!compacto && !opcoes.length && prov === "local" && <span className="nota">{d.origem}: nenhum modelo local de geração</span>}
      {erro && <span className="nota" style={{ color: "var(--erro)" }}>{erro}</span>}
    </span>
  );
}

function Secao({ titulo, children, id }: { titulo: string; children: ReactNode; id?: string }) {
  return <section className="opcoes-secao" data-testid={id ? "sec-" + id.replace(/^op-/, "") : undefined}><h4>{titulo}</h4>{children}</section>;
}

export function Interruptor({ ligado, mudar, rotulo, desabilitado, testid }: { ligado: boolean; mudar: (v: boolean) => void; rotulo: string; desabilitado?: boolean; testid?: string }) {
  // Botão com role=switch (não checkbox escondido): um clique = uma mudança, sem estado do DOM fora de sincronia.
  return (
    <div className={`interruptor ${desabilitado ? "desab" : ""}`}>
      <button type="button" role="switch" aria-checked={ligado} aria-label={rotulo} disabled={desabilitado}
        className={`trilho ${ligado ? "ligado" : ""}`} onClick={() => mudar(!ligado)} data-testid={testid}><span className="botao" /></button>
      <span>{rotulo}</span>
    </div>
  );
}

function ConsentimentoWeb({ conv, mudou, falha }: { conv: any; mudou?: () => void; falha: (msg: string | null) => void }) {
  const [permitido, setPermitido] = useState(!!conv.permitir_web_externa);
  const [pendente, setPendente] = useState(false);
  const [carregado, setCarregado] = useState(false);
  const [incerto, setIncerto] = useState(false);
  const emCurso = useRef(false);
  const geracaoConsulta = useRef(0);
  useEffect(() => {
    if (pendente || incerto) return;
    let ativo = true;
    setCarregado(false);
    const consultar = () => {
      const numero = ++geracaoConsulta.current;
      api.get(`/v1/conversas/${conv.id}`).then((atual) => {
        if (!ativo || numero !== geracaoConsulta.current || emCurso.current) return;
        if (typeof atual.permitir_web_externa !== "boolean") throw new Error("resposta incompleta");
        setPermitido(atual.permitir_web_externa); setCarregado(true);
      }).catch(() => {
        if (ativo && numero === geracaoConsulta.current && !emCurso.current) {
          setIncerto(true); falha("Não foi possível conferir a permissão web. Feche e reabra as opções.");
        }
      });
    };
    consultar();
    const timer = setInterval(consultar, 3000);
    return () => { ativo = false; geracaoConsulta.current++; clearInterval(timer); };
  }, [conv.id, conv.permitir_web_externa, pendente, incerto]);
  const alterar = async (valor: boolean) => {
    if (emCurso.current) return;
    emCurso.current = true; geracaoConsulta.current++; setCarregado(false); setPendente(true); falha(null);
    try {
      const atual = await api.put(`/v1/conversas/${conv.id}`, { permitir_web_externa: valor });
      if (typeof atual.permitir_web_externa !== "boolean") throw new Error("resposta incompleta");
      setPermitido(atual.permitir_web_externa);
      mudou?.();
    } catch {
      setIncerto(true);
      falha("Não foi possível confirmar a permissão web. Feche e reabra as opções para conferir.");
    }
    finally { emCurso.current = false; setPendente(false); }
  };
  return <Interruptor ligado={permitido} mudar={alterar} desabilitado={!carregado || pendente || incerto}
    rotulo="Permitir acesso à web externa nesta conversa" testid="op-web-externa" />;
}

export default function Opcoes({ conv, aberto, fechar, mudou }: { conv?: any; aberto: boolean; fechar: () => void; mudou?: (o?: string) => void }) {
  const { config, diario, provedores, irPara, recarregar, aviso, projetos } = useAlfred();
  const [erro, setErro] = useState<string | null>(null);
  const [prefs, setPrefs] = useState<any>(null);
  const [tetoDia, setTetoDia] = useState("");
  const [tetoConv, setTetoConv] = useState("");
  const [limites, setLimites] = useState({ chamadas: "", tempo: "", gasto: "" });
  const [limitesCarregados, setLimitesCarregados] = useState(false);
  const [limitesPendentes, setLimitesPendentes] = useState(false);
  const [rag, setRag] = useState<any>(null);
  const [modelosJuiz, setModelosJuiz] = useState<string[]>([]);
  const proj = conv ? projetos.find((p) => p.id === conv.projeto_id) : null;
  const local = estadoLocal(provedores);
  const privado = (config?.modo ?? "normal") !== "normal";

  useEffect(() => {
    if (!aberto) return;
    recarregar();  // N5: abrir as Opções redetecta o modelo local (e o classificador) sem reiniciar
    api.get("/v1/preferencias").then(setPrefs).catch(() => null);
    api.get("/v1/modelos").then((r) => setModelosJuiz(r.destinos?.local?.opcoes ?? [])).catch(() => setModelosJuiz([]));
    setTetoDia(config?.app?.orcamento_diario_usd ?? "");
    setTetoConv(conv?.teto_usd ?? "");
    if (conv?.projeto_id) api.get(`/v1/projetos/${conv.projeto_id}/indice`).then(setRag).catch(() => setRag(null));
  }, [aberto, conv?.id, conv?.projeto_id, conv?.teto_usd, config?.app?.orcamento_diario_usd]);

  useEffect(() => {
    if (!aberto) return;
    let ativo = true;
    setLimitesCarregados(false);
    api.get("/v1/config").then((c) => {
      if (!ativo) return;
      const h = c.limites_harness_gravados ?? c.harness ?? {};
      setLimites({ chamadas: String(h.max_calls ?? ""), tempo: String(h.total_budget_s ?? ""), gasto: String(h.max_cost_usd ?? "") });
      setLimitesPendentes(["max_calls", "total_budget_s", "max_cost_usd"].some((k) => (h[k] ?? null) !== (c.harness?.[k] ?? null)));
      setLimitesCarregados(true);
    }).catch((e) => { if (ativo) setErro((e as ErroApi).message); });
    return () => { ativo = false; };
  }, [aberto, conv?.id]);

  const conversa = async (m: any) => {
    setErro(null);
    try { await api.put(`/v1/conversas/${conv.id}`, m); mudou?.(); } catch (e) { setErro((e as ErroApi).message); }
  };
  const turno = async (texto: string) => {
    setErro(null);
    try { await api.post(`/v1/conversas/${conv.id}/turnos`, { command_id: novoId("op"), texto }); mudou?.(); } catch (e) { setErro((e as ErroApi).message); }
  };
  const app = async (m: any) => {
    setErro(null);
    try { await api.put("/v1/config", { app: m }); await recarregar(); aviso("Salvo"); } catch (e) { setErro((e as ErroApi).message); }
  };
  const salvarTeto = (valor: string, diario: boolean) => {
    const numero = valor.trim() === "" ? null : Number(valor.replace(",", "."));
    if (numero !== null && (!Number.isFinite(numero) || numero <= 0)) {
      setErro("Informe um teto de gasto maior que zero ou deixe o campo vazio para remover o teto.");
      return;
    }
    if (diario) void app({ orcamento_diario_usd: numero });
    else void conversa({ teto_usd: numero });
  };
  const trocarPasta = async () => {
    const r = await ponte().escolher("diretorio");
    if (r.ok && r.caminhos[0]) conversa({ pasta: r.caminhos[0] });
  };
  const salvarLimites = async () => {
    setErro(null);
    const numero = (s: string) => s.trim() === "" ? null : Number(s.replace(",", "."));
    try {
      const chamadas = numero(limites.chamadas), tempo = numero(limites.tempo), gasto = numero(limites.gasto);
      if ((chamadas !== null && (!Number.isSafeInteger(chamadas) || chamadas < 1)) ||
          (tempo !== null && (!Number.isFinite(tempo) || tempo < 1)) ||
          (gasto !== null && (!Number.isFinite(gasto) || gasto < 0))) {
        throw new Error("Informe chamadas inteiras a partir de 1, tempo a partir de 1 segundo e gasto não negativo.");
      }
      await api.put("/v1/config", { limites_harness: { max_calls: chamadas, total_budget_s: tempo, max_cost_usd: gasto } });
      setLimitesPendentes(true);
      aviso("Limites gravados");
    } catch (e) { setErro((e as ErroApi).message); }
  };
  const ir = (t: string, p: Record<string, any> = {}) => { fechar(); irPara(t, p); };
  if (!aberto) return null;
  const sv = conv?.supervisora ?? { ligada: false, juiz: "auto" };
  return (
    <div className="gaveta-fundo" onClick={fechar}>
      <aside className="gaveta" role="dialog" aria-label="Opções" onClick={(e) => e.stopPropagation()} data-testid="opcoes">
        <header><h3>Opções</h3><button className="fantasma" onClick={fechar} aria-label="Fechar" data-testid="opcoes-fechar">×</button></header>
        <div className="gaveta-corpo">
          {conv && <>
            <Secao titulo="Modelo" id="op-modelo">
              <div className="acoes">
                <select value={conv.destino ?? "auto"} onChange={(e) => conversa({ destino: e.target.value })} data-testid="op-destino" aria-label="Destino">
                  {Object.entries(MODELOS).map(([k, v]) => <option key={k} value={k} disabled={privado && (k === "claude" || k === "codex")}>{v}</option>)}
                </select>
                <SeletorModelo conv={conv} destino={conv.destino ?? "auto"} mudou={() => mudou?.()} />
              </div>
              <div className="nota">O destino vale nesta conversa a partir do próximo turno; conversas novas começam em Automático. O modelo escolhido fica como padrão para esse destino.</div>
              <div className="nota" data-testid="op-local">Modelo local: {local.disponivel ? <>disponível ({local.modelos.slice(0, 3).join(", ")})</> : <>indisponível — {local.motivo}</>}</div>
              {privado && <div className="nota">Modo privado ligado nas configurações: só modelos locais.</div>}
            </Secao>
            <Secao titulo="Classificador de recusa" id="op-classificador">
              {(() => {
                const cl = provedores?.classificador;
                if (!cl) return <div className="nota">verificando…</div>;
                return <>
                  <div className="nota" data-testid="op-classificador-estado">{cl.configurado
                    ? <>Ligado com o modelo local <b>{cl.model_id}</b>{cl.escopo === "suspicious_only" ? " (só nas respostas suspeitas)" : ""}: resposta evasiva confirmada vira recusa, com as saídas na conversa.</>
                    : <>Desligado: {cl.motivo}.</>}</div>
                  <label>Modelo do classificador
                    <select data-testid="op-classificador-modelo" aria-label="Modelo do classificador de recusa"
                      value={cl.escolha ?? (cl.origem === "harness.json" ? "__harness" : "auto")}
                      onChange={(e) => app({ classificador_modelo: e.target.value === "__harness" ? null : e.target.value })}>
                      {cl.origem === "harness.json" && <option value="__harness">manter o do harness.json{cl.model_id ? ` (${cl.model_id})` : ""}</option>}
                      <option value="auto">automático{cl.opcoes?.length ? ` (${cl.opcoes[0]})` : ""}</option>
                      {(cl.opcoes ?? []).map((m: string) => <option key={m} value={m}>{m}</option>)}
                      <option value="desligado">desligado</option>
                    </select></label>
                  <div className="nota">Origem: {cl.origem === "tela" ? "escolhido aqui" : cl.origem === "harness.json" ? "harness.json (até você escolher aqui)" : "padrão de fábrica"}
                    {!(cl.opcoes ?? []).length && " · sem modelo local detectado: resposta evasiva aparece como incerta, com as saídas"}</div>
                </>;
              })()}
            </Secao>
            <Secao titulo="Modo" id="op-modo">
              <div className="segmentos" role="radiogroup" aria-label="Modo">
                {Object.entries(REGIMES).map(([k, r]) => (
                  <label key={k} className={`segmento ${conv.regime === k ? "ativo" : ""}`}>
                    <input type="radio" name="regime" value={k} checked={conv.regime === k} onChange={() => conversa({ regime: k })} data-testid={`op-regime-${k}`} />{r.nome}
                  </label>))}
              </div>
              <div className="nota">{REGIMES[conv.regime]?.desc}</div>
            </Secao>
            <Secao titulo="Sandbox" id="op-sandbox">
              <Interruptor ligado={!!conv.sandbox} desabilitado={conv.regime === "protegido"} mudar={(v) => conversa({ sandbox: v })}
                rotulo={conv.sandbox ? "Comandos rodam isolados (sem rede, sem tocar o sistema)" : "Comandos rodam direto na pasta"} testid="op-sandbox" />
              {conv.regime === "protegido" && <div className="nota">Obrigatório no modo Protegido.</div>}
            </Secao>
            <Secao titulo="Navegador" id="op-navegador">
              <ConsentimentoWeb key={conv.id} conv={conv} mudou={() => mudou?.()} falha={setErro} />
              <p className="nota">O acesso depende do modo de privacidade e dos domínios permitidos.</p>
              <DominiosNavegador key={conv.id} escopo="conversa" id={conv.id} />
            </Secao>
            <Secao titulo="Pasta" id="op-pasta">
              <div className="caminho-pasta" title={conv.pasta_efetiva}>{conv.pasta_efetiva ?? "(nenhuma)"}</div>
              <div className="acoes">
                <button className="sec pequeno" onClick={trocarPasta} data-testid="op-trocar-pasta">Trocar pasta</button>
                {!conv.projeto_id && <button className="sec pequeno" onClick={() => turno("/projeto")} data-testid="op-virar-projeto">Transformar em projeto</button>}
                {proj && <button className="link" onClick={() => ir("projeto", { id: proj.id })}>Projeto {proj.nome}</button>}
              </div>
            </Secao>
          </>}
          <Secao titulo="Custo" id="op-custo">
            <div data-testid="op-gasto">Hoje: <b>{diario ? fmtCusto(diario.custo_usd, diario.custo_usd_conhecido, diario.chamadas_sem_custo) : "—"}</b>
              {diario ? ` em ${diario.chamadas} chamada(s)` : ""}{conv ? ` · esta conversa: ${conv.turnos_sem_custo ? (conv.gasto_usd_conhecido > 0 ? `${fmtCusto(conv.gasto_usd_conhecido)} + custo desconhecido` : "custo desconhecido") : fmtCusto(conv.gasto_usd)}` : ""}</div>
            <div className="grade2">
              <label>Teto diário (US$, vazio = nenhum)
                <input value={tetoDia} onChange={(e) => setTetoDia(e.target.value)} onBlur={() => salvarTeto(String(tetoDia), true)} inputMode="decimal" data-testid="op-teto-dia" /></label>
              {conv && <label>Teto desta conversa (US$, vazio = nenhum)
                <input value={tetoConv} onChange={(e) => setTetoConv(e.target.value)} onBlur={() => salvarTeto(String(tetoConv), false)} inputMode="decimal" data-testid="op-teto-conversa" /></label>}
            </div>
            <div className="nota">Nada bloqueia por padrão; o teto só vale se você definir.</div>
            <div className="limites-orcamento" data-testid="op-limites">
              <label>Chamadas por conversa<input type="number" min={1} disabled={!limitesCarregados} value={limites.chamadas} placeholder="sem limite" onChange={(e) => setLimites({ ...limites, chamadas: e.target.value })} data-testid="op-limite-chamadas" /></label>
              <label>Tempo por conversa (segundos)<input type="number" min={1} disabled={!limitesCarregados} value={limites.tempo} placeholder="sem limite" onChange={(e) => setLimites({ ...limites, tempo: e.target.value })} data-testid="op-limite-tempo" /></label>
              <label>Gasto por conversa (US$)<input inputMode="decimal" disabled={!limitesCarregados} value={limites.gasto} placeholder="sem limite" onChange={(e) => setLimites({ ...limites, gasto: e.target.value })} data-testid="op-limite-gasto" /></label>
            </div>
            <button className="sec pequeno" disabled={!limitesCarregados} onClick={salvarLimites}>Gravar limites</button>
            {limitesPendentes && <div className="nota">Limites gravados. Reinicie o serviço local em Configurações para aplicá-los.</div>}
          </Secao>
          {conv && <>
            <Secao titulo="Memória global" id="op-memoria-global">
              <Interruptor ligado={!!conv.usar_global} mudar={(v) => conversa({ usar_global: v })} rotulo="Usar memória global nesta conversa" testid="op-memoria-global" />
              <div className="nota">Somente fatos registrados no escopo global são compartilhados.</div>
            </Secao>
            <Secao titulo="Skills e agentes" id="op-skills">
              <Interruptor ligado={conv.skills_ligadas !== false} mudar={(v) => conversa({ skills_ligadas: v })} rotulo="Usar skills nesta conversa" testid="op-skills-ligadas" />
              <Catalogo projeto={conv.projeto_id ?? undefined} conversa={conv.projeto_id ? undefined : conv.id} />
            </Secao>
            <Secao titulo="RAG (busca por significado)" id="op-rag">
              {conv.projeto_id ? <>
                <Interruptor ligado={!!proj?.embeddings} mudar={(v) => turno(`/rag ${v ? "on" : "off"}`)} rotulo="Buscar no projeto com embeddings locais, com citações" testid="op-rag" />
                {rag?.rag?.motivo && <div className="nota">{rag.rag.motivo}</div>}
              </> : <div className="nota">O RAG é por projeto. <button className="link" onClick={() => turno("/projeto")}>Transformar esta conversa em projeto</button></div>}
            </Secao>
            <Secao titulo="IA supervisora" id="op-supervisora">
              <Interruptor ligado={!!sv.ligada} mudar={(v) => conversa({ supervisora: { ...sv, ligada: v } })} rotulo="Delegar e conferir tarefas (produzir, corrigir, revisar) com um juiz" testid="op-supervisora" />
              <div className="nota">Perguntas e conversa comum são respondidas direto, mesmo com a supervisora ligada.{conv.destino === "local" ? " Em Só local, trabalhador e juiz são locais." : ""}</div>
              <label>Juiz
                <select value={sv.juiz ?? "auto"} onChange={(e) => conversa({ supervisora: { ...sv, juiz: e.target.value } })} data-testid="op-juiz">
                  {Object.entries(MODELOS).map(([k, v]) => <option key={k} value={k} disabled={(privado || conv.destino === "local") && (k === "claude" || k === "codex")}>{v}</option>)}
                </select></label>
              {(conv.destino === "local" || privado || sv.juiz === "local") && <label>Modelo local do juiz
                <select value={sv.modelo_juiz_local ?? ""} onChange={(e) => conversa({ supervisora: { ...sv, modelo_juiz_local: e.target.value || null } })} data-testid="op-juiz-local">
                  <option value="">Automático (outro modelo quando disponível)</option>
                  {modelosJuiz.map((m) => <option key={m} value={m}>{m}</option>)}
                </select></label>}
              <label>Perfil do juiz
                <select value={sv.perfil ?? "padrao"} onChange={(e) => conversa({ supervisora: { ...sv, perfil: e.target.value } })} data-testid="op-perfil-juiz">
                  <option value="padrao">Padrão</option><option value="revisor_tecnico">Revisor técnico</option>
                  <option value="auditor_financeiro">Auditor financeiro</option><option value="critico_premissas">Crítico de premissas</option>
                </select></label>
            </Secao>
          </>}
          <Secao titulo="Conversas novas" id="op-padrao">
            <label>Modo padrão
              <select value={prefs?.regime_padrao ?? "livre"} onChange={async (e) => { setPrefs(await api.put("/v1/preferencias", { regime_padrao: e.target.value })); }} data-testid="op-regime-padrao">
                {Object.entries(REGIMES).map(([k, r]) => <option key={k} value={k}>{r.nome}</option>)}
              </select></label>
          </Secao>
          <Secao titulo="Pastas e projetos" id="op-telas">
            <div className="lista-telas">
              {conv && <button className="item" onClick={() => { fechar(); mudou?.("detalhes"); }} data-testid="op-detalhes">Diretórios alvo, contexto, diff, arquivos e terminal</button>}
              {[["projetos", "Projetos"], ["memoria", "Memória"], ["skills", "Skills e agentes"], ["esteiras", "Esteiras"], ["decisoes", "Decisões"], ["historico", "Histórico e busca"],
                ["jobs", "Jobs"], ["visao", "Visão geral"], ["nova", "Consulta direta"], ["modelos", "Modelos e hardware"], ["validadores", "Validadores e sandbox"],
                ["privacidade", "Modos e privacidade"], ["custos", "Custos e telemetria"], ["api", "API e bridge"], ["diagnostico", "Diagnóstico"], ["config", "Configurações"],
                ["onboarding", "Assistente de configuração"], ["sobre", "Sobre"]].map(([t, n]) =>
                <button key={t} className="item" onClick={() => ir(t)} data-tela={t}>{n}</button>)}
            </div>
          </Secao>
          {!local.disponivel && conv?.destino === "local" && <Faixa tipo="aviso">"Só local" escolhido, mas {local.motivo}.</Faixa>}
          <Erro erro={erro} />
          <div className="nota">Atalhos no chat: /pasta /modelo /modo /sandbox /skills /rag /supervisora /projeto /custo /desfazer /fato /esquecer {conv && <Selo>{REGIMES[conv.regime]?.nome}</Selo>}</div>
        </div>
      </aside>
    </div>
  );
}
