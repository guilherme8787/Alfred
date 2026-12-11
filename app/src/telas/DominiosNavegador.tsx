import { useEffect, useState } from "react";
import { api, ErroApi } from "../api";

type Props = { escopo: "conversa" | "projeto"; id: string };

/** Configura domínios sem iniciar o navegador. Cada lista pertence ao seu escopo. */
export function DominiosNavegador({ escopo, id }: Props) {
  const [texto, setTexto] = useState("");
  const [herdados, setHerdados] = useState<string[]>([]);
  const [carregado, setCarregado] = useState(false);
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [salvo, setSalvo] = useState(false);
  const base = `/v1/${escopo === "projeto" ? "projetos" : "conversas"}/${id}/navegador`;
  useEffect(() => {
    let ativo = true;
    setCarregado(false); setErro(null); setSalvo(false); setTexto(""); setHerdados([]);
    api.get(base).then((r) => {
      if (!ativo) return;
      const lista = escopo === "projeto" ? r.dominios : r.dominios.conversa;
      setTexto(lista.join("\n"));
      setHerdados(escopo === "conversa" ? r.dominios.projeto : []);
      setCarregado(true);
    }).catch((e) => { if (ativo) setErro((e as ErroApi).message); });
    return () => { ativo = false; };
  }, [base, escopo]);
  const salvar = async () => {
    setSalvando(true); setErro(null); setSalvo(false);
    try {
      const dominios = texto.split(/\r?\n/).map((x) => x.trim()).filter(Boolean);
      const r = escopo === "projeto" ? await api.put(base, { dominios })
        : await api.post(`${base}/dominio`, { dominios });
      setTexto(r.dominios.join("\n")); setSalvo(true);
    } catch (e) { setErro((e as ErroApi).message); }
    finally { setSalvando(false); }
  };
  return <div>
    <p className="nota">O navegador ainda não está disponível. Configure os domínios permitidos, um por linha.</p>
    <label>Domínios {escopo === "projeto" ? "deste projeto" : "desta conversa"}
      <textarea value={texto} onChange={(e) => { setTexto(e.target.value); setSalvo(false); }}
        disabled={!carregado || salvando} rows={3} data-testid={`navegador-dominios-${escopo}`} />
    </label>
    {herdados.length > 0 && <p className="nota">Herdados do projeto: {herdados.join(", ")}</p>}
    {erro && <div role="alert" className="erro">{erro}</div>}
    {salvo && <span className="nota">Domínios salvos.</span>}
    <div className="acoes"><button type="button" className="sec pequeno" onClick={salvar}
      disabled={!carregado || salvando} data-testid={`navegador-salvar-${escopo}`}>Salvar domínios</button></div>
  </div>;
}
