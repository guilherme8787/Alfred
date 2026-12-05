// Esteiras (controlador de backlog): iniciar, pausar, retomar e concluir (só com revisão humana).
import { useState } from "react";
import { api } from "../api";
import { Carregando, Cartao, Erro, Faixa, Modal, Pagina, Vazio } from "../componentes";
import { useAlfred } from "../contexto";

export default function Esteiras({ repoFixo, embutida }: { repoFixo?: string; embutida?: boolean } = {}) {
  const { config, aviso, irPara } = useAlfred();
  const repos: string[] = repoFixo ? [repoFixo] : config?.app?.esteiras ?? [];
  const [repo, setRepo] = useState<string>(repos[0] ?? "");
  const [status, setStatus] = useState<any>(null);
  const [saida, setSaida] = useState<string>("");
  const [erro, setErro] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [pausa, setPausa] = useState(false);
  const [motivo, setMotivo] = useState("");
  const [concluir, setConcluir] = useState(false);
  const [revisado, setRevisado] = useState("");

  async function carregar() {
    if (!repo) return;
    setOcupado(true);
    setErro(null);
    try {
      const r = await api.get(`/v1/backlog/status?repo=${encodeURIComponent(repo)}`);
      setStatus(r.status);
      setSaida(r.saida ?? "");
    } catch (e) {
      setErro((e as Error).message);
    } finally {
      setOcupado(false);
    }
  }

  async function acao(nome: string, corpo: any = {}) {
    setOcupado(true);
    setErro(null);
    try {
      const r = await api.post(`/v1/backlog/${nome}`, { repo, ...corpo });
      setSaida(r.saida ?? "");
      aviso(`Esteira: ${nome} ok`);
      await carregar();
    } catch (e: any) {
      setErro(e.message);
      setSaida(e.corpo?.saida ?? "");
    } finally {
      setOcupado(false);
    }
  }

  const ativa = status?.active ?? status?.ativa ?? null;
  return (
    <Pagina titulo={embutida ? "" : "Esteiras"} sub={embutida ? undefined : "Execuções do controlador de backlog. Só repositórios listados nas Configurações; também aparecem dentro do projeto."}>
      {!repos.length ? (
        <Cartao><Vazio>Nenhum repositório de esteira configurado. <button className="link" onClick={() => irPara("config")}>Adicionar em Configurações</button></Vazio></Cartao>
      ) : (
        <Cartao titulo="Repositório" id="esteira-repo" acoes={<button className="sec pequeno" onClick={carregar} disabled={ocupado}>Ver estado</button>}>
          <select value={repo} onChange={(e) => { setRepo(e.target.value); setStatus(null); }}>{repos.map((r) => <option key={r}>{r}</option>)}</select>
          <Faixa tipo="info">Precisa do python3 do sistema (o controlador de esteiras vem junto com o app). Concluir roda os gates reais e exige revisão humana dos critérios.</Faixa>
          <div className="rodape-passo">
            <button onClick={() => acao("iniciar")} disabled={ocupado}>Iniciar</button>
            <button className="sec" onClick={() => setPausa(true)} disabled={ocupado || !ativa}>Pausar</button>
            <button className="sec" onClick={() => acao("retomar")} disabled={ocupado}>Retomar</button>
            <button className="sec" onClick={() => setConcluir(true)} disabled={ocupado || !ativa}>Concluir tarefa ativa</button>
          </div>
        </Cartao>
      )}
      <Erro erro={erro} />
      {ocupado && <Carregando texto="Executando o controlador…" />}
      {status && <Cartao titulo="Estado"><pre className="json">{JSON.stringify(status, null, 2)}</pre></Cartao>}
      {saida && <Cartao titulo="Saída do controlador"><pre className="json">{saida}</pre></Cartao>}
      <Modal titulo="Pausar com checkpoint" aberto={pausa} fechar={() => setPausa(false)}
        rodape={<><button className="sec" onClick={() => setPausa(false)}>Cancelar</button><button disabled={!motivo.trim()} onClick={() => { setPausa(false); acao("pausar", { id: ativa, motivo }); }}>Pausar</button></>}>
        <label>Condição concreta para retomar<input value={motivo} onChange={(e) => setMotivo(e.target.value)} /></label>
      </Modal>
      <Modal titulo={`Concluir ${ativa ?? ""}`} aberto={concluir} fechar={() => setConcluir(false)}
        rodape={<><button className="sec" onClick={() => setConcluir(false)}>Cancelar</button><button disabled={revisado !== "REVISADO"} onClick={() => { setConcluir(false); acao("concluir", { id: ativa, confirmacao: "REVISADO" }); }}>Concluir</button></>}>
        <p>Testes verdes não provam a entrega inteira. Revise os critérios semânticos da tarefa antes. O controlador roda os gates de novo e recusa se algo falhar.</p>
        <label>Digite REVISADO para confirmar a revisão humana<input value={revisado} onChange={(e) => setRevisado(e.target.value)} /></label>
      </Modal>
    </Pagina>
  );
}
