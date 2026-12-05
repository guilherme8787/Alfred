import { useEffect, useMemo, useRef, useState } from "react";
import { api, ErroApi, fmtCusto, fmtDur, novoId, resultadoDe } from "../api";
import { Carregando, Cartao, Copiar, Faixa, Kv, Pagina, Selo } from "../componentes";
import { useAlfred, useRota } from "../contexto";
import Resultado from "./Resultado";

type Teste = { nome: string; conteudo: string };

export default function NovaConsulta() {
  const { config, provedores, diario, params, irPara, eventos, aviso, recarregar } = useAlfred();
  const presets = useRota<any>("/v1/harness/presets");
  const conversas = useRota<any>("/v1/conversas");
  const [tarefa, setTarefa] = useState<string>(params.pergunta ?? "");
  const [contexto, setContexto] = useState("");
  const [conversa, setConversa] = useState<string>(params.conversa ?? "");
  const [preset, setPreset] = useState<string>(params.preset ?? "");
  const [testes, setTestes] = useState<Teste[]>([]);
  const [rid, setRid] = useState(novoId());
  const [enviado, setEnviado] = useState<string | null>(null);
  const [ticket, setTicket] = useState<any>(null);
  const [resultado, setResultado] = useState<any>(null);
  const [erro, setErro] = useState<ErroApi | null>(null);
  const [enviando, setEnviando] = useState(false);
  const espera = useRef<number | null>(null);

  useEffect(() => () => { if (espera.current) clearInterval(espera.current); }, []);
  useEffect(() => {
    if (params.pergunta) setTarefa(params.pergunta);
  }, [params.pergunta]);

  // texto mudou depois do envio -> id novo (evita 409 de idempotência)
  useEffect(() => {
    if (enviado !== null && enviado !== tarefa + "\u0000" + contexto + "\u0000" + preset) setRid(novoId());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tarefa, contexto, preset]);

  const lista: any[] = presets.dados?.data ?? [];
  const p = lista.find((x) => x.id === preset);
  const modo = config?.modo ?? "normal";
  const frontier = modo === "normal" && p?.frontier !== false;
  const cli = provedores?.cli_frontier ?? config?.harness?.cli;
  const locais = (provedores?.runtimes ?? []).filter((r: any) => r.disponivel).flatMap((r: any) => (r.modelos ?? []).filter((m: any) => !m.remoto));
  const semDestino = !frontier && !locais.length;
  const fase = useMemo(() => {
    const ev = [...eventos].reverse().find((e) => e.tipo === "fase" && e.dados?.request_id === rid);
    return ev?.dados ?? (ticket?.fase ? { fase: ticket.fase, tentativas: ticket.tentativas } : null);
  }, [eventos, rid, ticket]);

  async function acompanhar(id: string, requestId: string) {
    if (espera.current) clearInterval(espera.current);
    espera.current = window.setInterval(async () => {
      try {
        const r = await api.bruto("GET", `/v1/jobs/${id}`);
        if (r.corpo?.object === "alfred.job") {
          setTicket(r.corpo);
          return;
        }
        clearInterval(espera.current!);
        espera.current = null;
        setTicket(null);
        if (r.status === 404) {
          try {
            setResultado(await resultadoDe(requestId));
          } catch (e) {
            setErro(e as ErroApi);
          }
        } else if (r.status >= 200 && r.status < 300) {
          setResultado(r.corpo);
        } else {
          const er = r.corpo?.error ?? {};
          setResultado(r.corpo?.alfred_harness ?? null);
          setErro(new ErroApi(r.status, er.type ?? "", er.message ?? `erro ${r.status}`, er.code, r.corpo));
        }
        recarregar();
      } catch {
        /* sidecar reiniciando: tenta de novo */
      }
    }, 1000);
  }

  async function enviar() {
    if (!tarefa.trim() || enviando) return;
    setEnviando(true);
    setErro(null);
    setResultado(null);
    setTicket(null);
    const corpo: any = { request_id: rid, subtask: tarefa, agendar: true };
    if (contexto.trim()) corpo.contexto = contexto;
    if (conversa.trim()) corpo.conversa_id = conversa.trim();
    if (preset) corpo.preset = preset;
    if (testes.length) corpo.testes = testes.filter((t) => t.nome && t.conteudo);
    try {
      const r = await api.bruto("POST", "/v1/harness/run", corpo);
      setEnviado(tarefa + "\u0000" + contexto + "\u0000" + preset);
      if (r.corpo?.object === "alfred.job") {
        setTicket(r.corpo);
        acompanhar(r.corpo.id, rid);
      } else if (r.status >= 200 && r.status < 300) {
        setResultado(r.corpo);
      } else {
        const er = r.corpo?.error ?? {};
        if (r.corpo?.alfred_harness) setResultado(r.corpo.alfred_harness);
        setErro(new ErroApi(r.status, er.type ?? "", er.message ?? `erro ${r.status}`, er.code, r.corpo));
      }
      recarregar();
    } finally {
      setEnviando(false);
    }
  }

  async function cancelar() {
    if (!ticket) return;
    try {
      await api.del(`/v1/jobs/${ticket.id}`);
      aviso("Cancelado: o processo do CLI foi encerrado");
    } catch (e) {
      aviso((e as Error).message, "erro");
    }
  }

  const curl = `curl -s http://127.0.0.1:PORTA/v1/harness/run -H "Authorization: Bearer $ALFRED_TOKEN" -H "Content-Type: application/json" -d '${JSON.stringify({ request_id: rid, subtask: tarefa, ...(preset ? { preset } : {}), agendar: true }).replace(/'/g, "'\\''")}'`;
  const explicacaoErro = erro && (erro.codigo === "idempotency_conflict" || erro.tipo === "idempotency_conflict")
    ? <>Isto já foi enviado com outro texto. <button className="link" onClick={() => { setRid(novoId()); setErro(null); }}>gerar id novo</button></>
    : erro ? erro.message : null;

  return (
    <Pagina titulo="Nova consulta" sub="Uma subtarefa; o resultado volta validado ou com o motivo. Ctrl+Enter envia.">
      <div className="grade-consulta">
        <Cartao titulo="Pedido" id="form-consulta">
          <label>Tarefa
            <textarea rows={6} value={tarefa} onChange={(e) => setTarefa(e.target.value)} data-testid="tarefa"
              onKeyDown={(e) => { if (e.ctrlKey && e.key === "Enter") { e.preventDefault(); enviar(); } }}
              placeholder="Ex.: Gere um JSON com os campos nome e idade para três pessoas fictícias." />
          </label>
          <label>Contexto (opcional — vai junto para o destino)
            <textarea rows={3} value={contexto} onChange={(e) => setContexto(e.target.value)} />
          </label>
          <div className="grade2">
            <label>Preset
              <select value={preset} onChange={(e) => setPreset(e.target.value)} data-testid="preset">
                <option value="">(configuração atual)</option>
                {lista.map((x) => <option key={x.id} value={x.id}>{x.nome}</option>)}
              </select>
            </label>
            <label>Conversa (orçamento por conversa)
              <input list="conversas" value={conversa} onChange={(e) => setConversa(e.target.value)} placeholder="nova (vazio)" />
              <datalist id="conversas">{(conversas.dados?.data ?? []).map((c: any) => <option key={c.id ?? c.conversa_id} value={c.id ?? c.conversa_id} />)}</datalist>
            </label>
          </div>
          {p && <p className="nota">{p.descricao}</p>}
          {p?.aviso && <Faixa>{p.aviso}</Faixa>}
          {p?.depende_reparo_local && !p?.reparo_local_disponivel && !p?.aviso && (
            <Faixa>Este preset depende de reparo local e não há modelo local: se o frontier errar, não haverá reparo.</Faixa>
          )}
          {(preset === "gerar-provar" || testes.length > 0) && (
            <div className="testes">
              <h4>Testes para o sandbox (rede desligada)</h4>
              {testes.map((t, i) => (
                <div key={i} className="teste">
                  <input value={t.nome} onChange={(e) => setTestes(testes.map((x, j) => j === i ? { ...x, nome: e.target.value } : x))} placeholder="test_artefato.py" />
                  <textarea rows={4} value={t.conteudo} onChange={(e) => setTestes(testes.map((x, j) => j === i ? { ...x, conteudo: e.target.value } : x))} />
                  <button className="sec pequeno" onClick={() => setTestes(testes.filter((_, j) => j !== i))}>remover</button>
                </div>
              ))}
              <button className="sec pequeno" onClick={() => setTestes([...testes, { nome: `test_${testes.length + 1}.py`, conteudo: "import unittest\nimport artefato\n" }])}>+ teste</button>
            </div>
          )}
          <div className="rodape-passo">
            <span className="nota">request_id <code data-testid="rid">{rid}</code> <button className="link" onClick={() => setRid(novoId())}>novo</button></span>
            <Copiar texto={curl} rotulo="Copiar como curl" />
            <button onClick={enviar} disabled={enviando || !tarefa.trim() || !!ticket || semDestino} data-testid="enviar">{enviando ? "Enviando…" : "Enviar"}</button>
          </div>
        </Cartao>

        <Cartao titulo="Antes de enviar" id="resumo-envio">
          <Kv itens={[
            ["Destino inicial", frontier ? <>{cli} CLI <Selo tipo="aviso">envia para fora</Selo></> : <>modelo local <Selo tipo="ok">não sai da máquina</Selo></>],
            ["Reparo/fallback", locais.length ? `local (${locais.map((m: any) => m.model_id).join(", ")})` : "indisponível (sem modelo local)"],
            ["Custo", frontier ? "informado depois pelo CLI (desconhecido conta como desconhecido, nunca zero)" : "local: US$ 0,00"],
            ["Modo", modo],
            ["Hoje", diario ? `${diario.chamadas} chamada(s) · ${fmtCusto(diario.custo_usd, diario.custo_usd_conhecido, diario.chamadas_sem_custo)}${diario.sem_teto ? " · sem teto" : ` · ${diario.percentual}% do teto`}` : "—"],
          ]} />
          {semDestino && <Faixa tipo="erro">Nenhum destino disponível neste modo: não há modelo local.</Faixa>}
          {diario?.bloqueado && <Faixa tipo="erro">Teto diário atingido: aumente pela Caixa de decisões. <button className="link" onClick={() => irPara("decisoes")}>abrir</button></Faixa>}
        </Cartao>
      </div>

      {ticket && (
        <Cartao titulo="Executando" id="executando">
          <Carregando texto={`${fase?.fase ? `fase: ${fase.fase}` : "executando"}${fase?.tentativas ? ` · tentativa ${fase.tentativas}` : ""} · ${fmtDur(ticket.decorrido_ms)}`} />
          <p className="nota">Pode trocar de tela ou fechar a janela: o trabalho continua (aparece em Jobs).</p>
          <button className="perigo" onClick={cancelar} data-testid="cancelar">Cancelar</button>
        </Cartao>
      )}
      {erro && <Faixa tipo="erro"><span data-testid="erro-consulta">{explicacaoErro}</span></Faixa>}
      {resultado && <Resultado doc={resultado} />}
      {!ticket && !resultado && !erro && enviando && <Carregando />}
    </Pagina>
  );
}
