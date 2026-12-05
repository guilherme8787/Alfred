import { MODOS } from "../api";
import { Cartao, Faixa, Kv, Pagina, Selo, Vazio } from "../componentes";
import { useAlfred } from "../contexto";

export default function Privacidade() {
  const { config, provedores, irPara } = useAlfred();
  const h = config?.harness;
  const destinos: any[] = h?.choice_targets ?? [];
  const externos = destinos.filter((d) => d.external_send);
  const modo = config?.modo ?? "normal";
  return (
    <Pagina titulo="Contexto e privacidade" sub="O que pode sair da máquina, e quando.">
      <Cartao titulo="Modo" id="priv-modo">
        <p><Selo tipo={modo === "normal" ? "info" : "ok"}>{modo}</Selo> {MODOS[modo]}</p>
        <button className="link" onClick={() => irPara("config")}>trocar modo</button>
      </Cartao>
      <Cartao titulo="Destinos de 'Consultar outra IA'" id="priv-destinos">
        {modo === "normal" && externos.length > 0 && <Faixa>Estes destinos enviam dados para fora — sempre só com sua escolha explícita após uma recusa.</Faixa>}
        {!destinos.length ? <Vazio>Nenhum destino configurado.</Vazio> : (
          <table className="tabela"><thead><tr><th>Destino</th><th>Tipo</th><th>Envio</th><th>Custo por chamada</th></tr></thead>
            <tbody>{destinos.map((d) => <tr key={d.target_id}><td>{d.label}</td><td>{d.kind}</td>
              <td>{d.external_send ? <Selo tipo="aviso">envia para fora{modo !== "normal" ? " (bloqueado neste modo)" : ""}</Selo> : <Selo tipo="ok">local</Selo>}</td>
              <td>{d.cost_per_call_usd === null || d.cost_per_call_usd === undefined ? "desconhecido" : `US$ ${d.cost_per_call_usd}`}</td></tr>)}</tbody></table>
        )}
      </Cartao>
      <Cartao titulo="Restrições e permissões" id="priv-permissoes">
        <Kv itens={[["CLI frontier", modo === "normal" ? `${provedores?.cli_frontier ?? h?.cli} (envia para fora)` : "desligado neste modo"],
          ["Ferramentas", h?.permissions?.tools ? "permitidas" : "desligadas"], ["Execução de código", h?.permissions?.code_execution ? "permitida" : "desligada (só no sandbox isolado)"],
          ["Rede do modelo", h?.permissions?.network ? "permitida" : "desligada"],
          ["Redação de segredos", "sempre ligada (chaves e tokens são removidos de logs e erros)"],
          ["Classificador de recusa", provedores?.classificador?.configurado ? `local: ${provedores.classificador.model_id}` : "não configurado"]]} />
        <h4>Restrições sempre enviadas</h4>
        {(h?.constraints ?? []).length ? <ul>{h.constraints.map((c: string) => <li key={c}>{c}</li>)}</ul> : <p className="nota">Nenhuma.</p>}
        <p className="nota">Na adaptação de contexto, restrições, permissões e proveniência nunca são removidas.</p>
      </Cartao>
    </Pagina>
  );
}
