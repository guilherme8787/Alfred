import { useState } from "react";
import { api } from "../api";
import { Cartao, Comando, Erro, Faixa, Kv, OkNao, Pagina, Selo } from "../componentes";
import { useAlfred } from "../contexto";

const POLITICAS: Record<string, string> = {
  manual: "Manual: cada execução no sandbox pede sua aprovação.",
  automatica: "Automática: roda os testes e o artefato sem perguntar.",
  testes_verdes: "Automática só com testes verdes: o artefato só executa se os testes passarem.",
};

export default function Validadores() {
  const { validadores: v, recarregar, aviso } = useAlfred();
  const [erro, setErro] = useState<string | null>(null);
  if (!v) return <Pagina titulo="Validadores e sandbox"><Erro erro="sem dados (serviço local fora do ar?)" /></Pagina>;
  const sb = v.sandbox;
  async function politica(p: string) {
    setErro(null);
    try {
      await api.put("/v1/config", { app: { sandbox: { politica: p } } });
      aviso("Política do sandbox gravada");
      recarregar();
    } catch (e) {
      setErro((e as Error).message);
    }
  }
  return (
    <Pagina titulo="Validadores e sandbox" sub="O que valida cada saída e se o sandbox pode provar código.">
      <Cartao titulo="Validadores" id="validadores">
        <Kv itens={[["Modo padrão", v.modo_padrao], ["Decisor (LLM)", v.decisor_configurado ? "configurado" : "não configurado"]]} />
        <table className="tabela"><tbody>{Object.entries(v.validadores).map(([k, ok]) => (
          <tr key={k}><td>{k}</td><td><OkNao ok={ok as boolean} sim="disponível" nao="indisponível" /></td></tr>
        ))}</tbody></table>
        <p className="nota">Reparo: quando a validação reprova a saída do frontier, o erro vira feedback para o modelo local tentar de novo (até max_retries). Sem modelo local, não há reparo.</p>
      </Cartao>
      <Cartao titulo="Sandbox" id="sandbox">
        {!sb.disponivel && <Faixa>Validação funcional indisponível: saídas ficam sem prova (produced_unchecked).{sb.sugestao && <Comando texto={sb.sugestao} />}</Faixa>}
        <Kv itens={[["Engine", sb.engine ?? "nenhuma"], ["Imagem", <>{sb.imagem} <OkNao ok={sb.imagem_presente} sim="presente" nao="ausente" /></>],
          ["Rede", <Selo tipo="ok">{sb.rede}</Selo>], ["Privilegiado", <Selo tipo="ok">não (travado)</Selo>], ["Socket do Docker", <Selo tipo="ok">não montado (travado)</Selo>],
          ["Limites", `${sb.limites.memoria_mib} MiB · ${sb.limites.timeout_s} s · ${sb.limites.pids} processos · ${sb.limites.cpus} CPU`]]} />
        <h4>Política de execução</h4>
        {sb.politicas.map((p: string) => (
          <label key={p} className="opcao"><input type="radio" name="politica" checked={sb.politica === p} onChange={() => politica(p)} data-testid={`politica-${p}`} /><span>{POLITICAS[p] ?? p}</span></label>
        ))}
        <p className="nota">O isolamento (rede desligada, sem privilégio, sem socket) não é configurável.</p>
        <Erro erro={erro} />
      </Cartao>
    </Pagina>
  );
}
