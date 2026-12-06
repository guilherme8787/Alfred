// Opções (Fase S, A2): toda a suíte num menu, já nos padrões liberados, com controles de verdade.
// Cada mudança vale na hora e fica registrada na conversa (o backend grava o ajuste com origem "opcoes").
// As telas completas de antes continuam aqui, em "Pastas e projetos" — nada foi removido.
import { type ReactNode, useEffect, useState } from "react";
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

export default function Opcoes({ conv, aberto, fechar, mudou }: { conv?: any; aberto: boolean; fechar: () => void; mudou?: (o?: string) => void }) {
  const { config, diario, provedores, irPara, recarregar, aviso, projetos } = useAlfred();
  const [erro, setErro] = useState<string | null>(null);
  const [prefs, setPrefs] = useState<any>(null);
  const [tetoDia, setTetoDia] = useState("");
  const [tetoConv, setTetoConv] = useState("");
  const [rag, setRag] = useState<any>(null);
  const proj = conv ? projetos.find((p) => p.id === conv.projeto_id) : null;
  const local = estadoLocal(provedores);
  const privado = (config?.modo ?? "normal") !== "normal";

  useEffect(() => {
    if (!aberto) return;
    recarregar();  // N5: abrir as Opções redetecta o modelo local (e o classificador) sem reiniciar
    api.get("/v1/preferencias").then(setPrefs).catch(() => null);
    setTetoDia(config?.app?.orcamento_diario_usd ?? "");
    setTetoConv(conv?.teto_usd ?? "");
    if (conv?.projeto_id) api.get(`/v1/projetos/${conv.projeto_id}/indice`).then(setRag).catch(() => setRag(null));
  }, [aberto, conv?.id, conv?.projeto_id, conv?.teto_usd, config?.app?.orcamento_diario_usd]);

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
  const trocarPasta = async () => {
    const r = await ponte().escolher("diretorio");
    if (r.ok && r.caminhos[0]) conversa({ pasta: r.caminhos[0] });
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
              <select value={conv.destino ?? "auto"} onChange={(e) => conversa({ destino: e.target.value })} data-testid="op-destino" aria-label="Modelo">
                {Object.entries(MODELOS).map(([k, v]) => <option key={k} value={k} disabled={privado && (k === "claude" || k === "codex")}>{v}</option>)}
              </select>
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
                  {cl.padrao && <Interruptor ligado={!!cl.interruptor} mudar={(v) => app({ classificador_recusa: v })}
                    rotulo={cl.interruptor ? "Classificar respostas evasivas com o modelo local" : "Classificador desligado"} testid="op-classificador" />}
                  {!cl.padrao && <div className="nota">Definido no harness.json (Configurações) — vale o que está lá.</div>}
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
              {diario ? ` em ${diario.chamadas} chamada(s)` : ""}{conv ? ` · esta conversa: ${fmtCusto(conv.gasto_usd ?? 0)}` : ""}</div>
            <div className="grade2">
              <label>Teto diário (US$, vazio = nenhum)
                <input value={tetoDia} onChange={(e) => setTetoDia(e.target.value)} onBlur={() => app({ orcamento_diario_usd: tetoDia === "" ? null : Number(String(tetoDia).replace(",", ".")) })} inputMode="decimal" data-testid="op-teto-dia" /></label>
              {conv && <label>Teto desta conversa (US$, vazio = nenhum)
                <input value={tetoConv} onChange={(e) => setTetoConv(e.target.value)} onBlur={() => conversa({ teto_usd: tetoConv === "" ? null : Number(String(tetoConv).replace(",", ".")) })} inputMode="decimal" data-testid="op-teto-conversa" /></label>}
            </div>
            <div className="nota">Nada bloqueia por padrão; o teto só vale se você definir.</div>
          </Secao>
          {conv && <>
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
              <Interruptor ligado={!!sv.ligada} mudar={(v) => conversa({ supervisora: { ...sv, ligada: v } })} rotulo="Delegar e conferir cada pedido com um juiz" testid="op-supervisora" />
              <label>Juiz
                <select value={sv.juiz ?? "auto"} onChange={(e) => conversa({ supervisora: { ...sv, juiz: e.target.value } })} data-testid="op-juiz">
                  {Object.entries(MODELOS).map(([k, v]) => <option key={k} value={k} disabled={privado && (k === "claude" || k === "codex")}>{v}</option>)}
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
          <div className="nota">Atalhos no chat: /pasta /modelo /modo /sandbox /skills /rag /supervisora /projeto /custo /desfazer {conv && <Selo>{REGIMES[conv.regime]?.nome}</Selo>}</div>
        </div>
      </aside>
    </div>
  );
}
