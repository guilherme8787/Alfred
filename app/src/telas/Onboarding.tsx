// Primeiro uso: detectar -> modo -> destinos -> orçamento -> gravar (reinicia) -> consulta de teste.
import { useEffect, useMemo, useState } from "react";
import { api, fmtCusto, MODOS, novoId, ponte } from "../api";
import { Carregando, Cartao, Comando, Erro, Faixa, Kv, OkNao, Pagina, Selo, Logo } from "../componentes";
import { useAlfred } from "../contexto";

const PASSOS = ["Detectar", "Modo", "Destinos", "Orçamento", "Gravar", "Consulta de teste"];

export function destinosSugeridos(prov: any): any[] {
  const out: any[] = [];
  for (const nome of ["codex", "claude"]) {
    const c = prov?.clis?.[nome];
    if (c && !String(c.versao).startsWith("indisponível")) {
      out.push({ target_id: `${nome}-cli`, kind: "frontier_cli", label: `${nome === "codex" ? "Codex" : "Claude"} CLI`,
        external_send: true, cli: nome, endpoint_id: null, model_id: null, cost_per_call_usd: null });
    }
  }
  for (const r of prov?.runtimes ?? []) {
    for (const m of r.modelos ?? []) {
      if (m.remoto) continue;
      out.push({ target_id: `${r.endpoint_id}-${m.model_id}`.replace(/[^A-Za-z0-9._-]/g, "-").slice(0, 60), kind: "local_runtime",
        label: `${m.model_id} (local)`, external_send: false, cli: null, endpoint_id: r.endpoint_id, model_id: m.model_id,
        cost_per_call_usd: 0 });
    }
  }
  return out;
}

export default function Onboarding() {
  const { provedores, config, recarregar, aviso, app } = useAlfred();
  const [passo, setPasso] = useState(0);
  const [reservas, setReservas] = useState<any>(null);
  const [diag, setDiag] = useState<any>(null);
  const [modo, setModo] = useState<string>(config?.app?.modo ?? "normal");
  const [destinos, setDestinos] = useState<Record<string, boolean>>({});
  const [usd, setUsd] = useState("");
  const [chamadas, setChamadas] = useState("");
  const [convChamadas, setConvChamadas] = useState("");
  const [convUsd, setConvUsd] = useState("");
  const [pulouOrc, setPulouOrc] = useState(false);
  const [gravando, setGravando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [teste, setTeste] = useState<any>(null);
  const [testando, setTestando] = useState(false);

  useEffect(() => {
    api.get("/v1/harness/reservas").then(setReservas).catch(() => null);
    api.get("/v1/harness/diagnostico").then(setDiag).catch(() => null);
  }, [app?.sidecar.fase]);

  const sugeridos = useMemo(() => destinosSugeridos(provedores), [provedores]);
  useEffect(() => {
    const atuais = new Set((config?.harness?.choice_targets ?? []).map((t: any) => t.target_id));
    setDestinos(Object.fromEntries(sugeridos.map((t) => [t.target_id, atuais.size ? atuais.has(t.target_id) : !t.external_send])));
  }, [sugeridos, config]);

  const locais = (provedores?.runtimes ?? []).filter((r: any) => r.disponivel).flatMap((r: any) => (r.modelos ?? []).filter((m: any) => !m.remoto));
  const num = (s: string) => (s.trim() === "" ? null : Number(s.replace(",", ".")));

  async function gravar() {
    setGravando(true);
    setErro(null);
    try {
      const escolhidos = sugeridos.filter((t) => destinos[t.target_id] && (modo === "normal" || !t.external_send));
      const harness = { ...config.harness, choice_targets: escolhidos };
      if (!pulouOrc) {
        if (num(convChamadas) !== null) harness.max_calls = Math.max(1, Math.floor(num(convChamadas)!));
        if (num(convUsd) !== null) harness.max_cost_usd = num(convUsd);
      }
      const doc = {
        app: {
          modo,
          orcamento_diario_usd: pulouOrc ? null : num(usd),
          orcamento_diario_chamadas: pulouOrc || num(chamadas) === null ? null : Math.floor(num(chamadas)!),
          orcamento_pulado: pulouOrc || (num(usd) === null && num(chamadas) === null),
        },
        harness,
      };
      const r = await api.put("/v1/config", doc);
      if (r.reiniciar) {
        const rr = await ponte().reiniciar(true);
        if (!rr.ok) throw new Error("o serviço local não voltou depois de reiniciar; veja o Diagnóstico");
      }
      await recarregar();
      aviso("Configuração gravada");
      setPasso(5);
    } catch (e) {
      setErro((e as Error).message);
    } finally {
      setGravando(false);
    }
  }

  async function consultaTeste() {
    setTestando(true);
    setErro(null);
    setTeste(null);
    try {
      const preset = modo === "normal" ? "rapido" : "privado";
      const r = await api.post("/v1/harness/run", {
        request_id: novoId("onboarding"), subtask: "Responda somente com a palavra OK.", preset,
      }, [202]);
      if (r.object === "alfred.job") {
        let fim: any = null;
        for (let i = 0; i < 300 && !fim; i++) {
          await new Promise((ok) => setTimeout(ok, 1000));
          const j = await api.bruto("GET", `/v1/jobs/${r.id}`);
          if (j.corpo?.object !== "alfred.job") fim = j.corpo?.alfred_harness ?? j.corpo;
        }
        setTeste(fim);
      } else setTeste(r);
    } catch (e) {
      setErro((e as Error).message);
    } finally {
      setTestando(false);
    }
  }

  async function concluir() {
    try {
      await api.put("/v1/config", { app: { onboarding_concluido: true } });
      await recarregar();
    } catch (e) {
      setErro((e as Error).message);
    }
  }

  return (
    <Pagina titulo="Bem-vindo ao Alfred" sub="Seis passos até a primeira consulta, sabendo o que sai da máquina e quanto custa.">
      <div className="home-topo" style={{ paddingTop: 0 }}><Logo tamanho={72} /></div>
      <ol className="passos" data-testid="onboarding-passos">
        {PASSOS.map((p, i) => <li key={p} className={i === passo ? "ativo" : i < passo ? "feito" : ""}>{i + 1}. {p}</li>)}
      </ol>
      <Erro erro={erro} />

      {passo === 0 && (
        <Cartao titulo="1. O que existe nesta máquina" id="onb-cartao-detectar">
          {!provedores ? <Carregando texto="Detectando CLIs, runtimes e hardware…" /> : (
            <>
              <table className="tabela">
                <thead><tr><th>Item</th><th>Estado</th><th>Detalhe</th></tr></thead>
                <tbody>
                  {["claude", "codex"].map((n) => {
                    const c = provedores.clis?.[n];
                    const presente = c && !String(c.versao).startsWith("indisponível");
                    return (
                      <tr key={n}>
                        <td>{n} CLI</td>
                        <td>{presente ? <OkNao ok={c.login} sim="logado" nao="sem login" /> : <Selo tipo="erro">ausente</Selo>}</td>
                        <td>{presente ? c.versao : "não é instalado automaticamente"}
                          {presente && c.login === false && <Comando texto={n === "codex" ? "codex login" : "claude"} />}</td>
                      </tr>
                    );
                  })}
                  {(provedores.runtimes ?? []).map((r: any) => (
                    <tr key={r.endpoint_id}>
                      <td>{r.runtime} ({r.endpoint_id})</td>
                      <td><OkNao ok={r.disponivel} sim="no ar" nao="fora do ar" /></td>
                      <td>
                        {(r.modelos ?? []).map((m: any) => (
                          <span key={m.model_id} className="chip">{m.model_id}{m.remoto && <Selo tipo="aviso">remoto, não usado como fallback</Selo>}</span>
                        ))}
                        {!r.disponivel && <span>{r.erro ?? `inicie o ${r.runtime} em ${r.base_url}`}</span>}
                      </td>
                    </tr>
                  ))}
                  {(reservas?.dispositivos ?? []).map((d: any) => (
                    <tr key={d.id}><td>{d.kind.toUpperCase()}</td><td><Selo tipo="info">{d.fonte}</Selo></td>
                      <td>{d.free_mib} MiB livres de {d.total_mib} MiB</td></tr>
                  ))}
                  {diag && (diag.itens ?? []).filter((i: any) => i.item === "sandbox").map((i: any) => (
                    <tr key="sb"><td>Sandbox</td><td><OkNao ok={i.ok} sim="pronto" nao="indisponível" /></td>
                      <td>{i.detalhe}{i.proximo_passo && <Comando texto={i.proximo_passo} />}</td></tr>
                  ))}
                </tbody>
              </table>
              {!locais.length && <Faixa>Nenhum modelo local disponível: fallback e reparo locais ficam desligados. O modo privado não terá destino.</Faixa>}
              <p className="nota">O app nunca instala nada: copie os comandos sugeridos se quiser.</p>
            </>
          )}
          <div className="rodape-passo"><button onClick={() => setPasso(1)} data-testid="onb-proximo">Continuar</button></div>
        </Cartao>
      )}

      {passo === 1 && (
        <Cartao titulo="2. Modo de operação" id="onb-cartao-modo">
          {Object.entries(MODOS).map(([m, txt]) => (
            <label key={m} className="opcao">
              <input type="radio" name="modo" checked={modo === m} onChange={() => setModo(m)} data-testid={`modo-${m}`} />
              <span><strong>{m}</strong> — {txt}</span>
            </label>
          ))}
          {modo !== "normal" && !locais.length && <Faixa tipo="erro">Neste modo nenhuma consulta terá destino: não há modelo local.</Faixa>}
          <div className="rodape-passo">
            <button className="sec" onClick={() => setPasso(0)}>Voltar</button>
            <button onClick={() => setPasso(2)} data-testid="onb-proximo">Continuar</button>
          </div>
        </Cartao>
      )}

      {passo === 2 && (
        <Cartao titulo='3. Destinos de "Consultar outra IA"' id="onb-cartao-destinos">
          <p>Só são usados quando um provedor recusa e você escolhe explicitamente. Nada é enviado sem sua escolha.</p>
          {!sugeridos.length && <Faixa>Nenhum destino detectado. A recusa ainda vira decisão (Encerrar ou Reformular).</Faixa>}
          {sugeridos.map((t) => {
            const bloqueado = modo !== "normal" && t.external_send;
            return (
              <label key={t.target_id} className="opcao">
                <input type="checkbox" disabled={bloqueado} checked={!!destinos[t.target_id] && !bloqueado}
                  onChange={(e) => setDestinos({ ...destinos, [t.target_id]: e.target.checked })} data-testid={`destino-${t.target_id}`} />
                <span>{t.label} {t.external_send ? <Selo tipo="aviso">envia para fora</Selo> : <Selo tipo="ok">local</Selo>}{" "}
                  <Selo>{t.cost_per_call_usd === null ? "custo desconhecido" : fmtCusto(t.cost_per_call_usd)}</Selo>
                  {bloqueado && <em> — bloqueado no modo {modo}</em>}</span>
              </label>
            );
          })}
          <div className="rodape-passo">
            <button className="sec" onClick={() => setPasso(1)}>Voltar</button>
            <button onClick={() => setPasso(3)} data-testid="onb-proximo">Continuar</button>
          </div>
        </Cartao>
      )}

      {passo === 3 && (
        <Cartao titulo="4. Orçamento" id="onb-cartao-orcamento">
          <p>Teto diário (todas as consultas do dia, alerta em 80% e bloqueio em 100%) e teto por conversa. Custo
            desconhecido nunca conta como zero.</p>
          <div className="grade2">
            <label>Teto diário em US$<input inputMode="decimal" value={usd} onChange={(e) => setUsd(e.target.value)} placeholder="ex.: 2,00" data-testid="orc-usd" /></label>
            <label>Teto diário em chamadas<input inputMode="numeric" value={chamadas} onChange={(e) => setChamadas(e.target.value)} placeholder="ex.: 100" data-testid="orc-chamadas" /></label>
            <label>Por conversa: chamadas<input inputMode="numeric" value={convChamadas} onChange={(e) => setConvChamadas(e.target.value)} placeholder={String(config?.harness?.max_calls ?? "")} /></label>
            <label>Por conversa: US$<input inputMode="decimal" value={convUsd} onChange={(e) => setConvUsd(e.target.value)} placeholder="sem teto" /></label>
          </div>
          <label className="opcao"><input type="checkbox" checked={pulouOrc} onChange={(e) => setPulouOrc(e.target.checked)} data-testid="orc-pular" />
            <span>Pular: sem teto diário (fica um aviso permanente no app)</span></label>
          <div className="rodape-passo">
            <button className="sec" onClick={() => setPasso(2)}>Voltar</button>
            <button onClick={() => setPasso(4)} data-testid="onb-proximo">Continuar</button>
          </div>
        </Cartao>
      )}

      {passo === 4 && (
        <Cartao titulo="5. Gravar configuração" id="onb-cartao-gravar">
          <Kv itens={[
            ["Modo", modo],
            ["Destinos", sugeridos.filter((t) => destinos[t.target_id] && (modo === "normal" || !t.external_send)).map((t) => t.label).join(", ") || "nenhum"],
            ["Teto diário", pulouOrc ? "sem teto (pulado)" : `${usd || "—"} US$ · ${chamadas || "—"} chamadas`],
            ["Por conversa", pulouOrc ? "sem novos limites" : `${convChamadas || config?.harness?.max_calls || "sem limite"} chamadas · ${convUsd || (config?.harness?.max_cost_usd ?? "sem teto")} US$`],
            ["Onde", "pasta de dados do app (sem conta, sem servidor)"],
          ]} />
          <p className="nota">Gravar reinicia o serviço local para aplicar modo e destinos.</p>
          <div className="rodape-passo">
            <button className="sec" onClick={() => setPasso(3)}>Voltar</button>
            <button onClick={gravar} disabled={gravando} data-testid="onb-gravar">{gravando ? "Gravando…" : "Gravar e reiniciar"}</button>
          </div>
        </Cartao>
      )}

      {passo === 5 && (
        <Cartao titulo="6. Consulta de teste" id="onb-cartao-teste">
          <p>Pergunta benigna: <em>"Responda somente com a palavra OK."</em> — preset {modo === "normal" ? "Rápido (CLI frontier: envia para fora)" : "Privado (só local)"}.</p>
          {testando && <Carregando texto="Consultando…" />}
          {teste && (
            <div data-testid="onb-resultado">
              <Kv itens={[["Status", teste.status ?? teste.object], ["Validado", String(teste.valid ?? "—")],
                ["Fonte", teste.result?.source], ["Custo", fmtCusto(teste.result?.cost_usd)]]} />
              {teste.tool_result && <pre className="json">{teste.tool_result}</pre>}
            </div>
          )}
          <div className="rodape-passo">
            <button className="sec" onClick={consultaTeste} disabled={testando} data-testid="onb-testar">Fazer consulta de teste</button>
            <button onClick={concluir} data-testid="onb-concluir">{teste ? "Concluir" : "Pular e concluir"}</button>
          </div>
        </Cartao>
      )}
    </Pagina>
  );
}
