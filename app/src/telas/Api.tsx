import { useEffect, useState } from "react";
import { ponte } from "../api";
import { Cartao, Comando, Kv, OkNao, Pagina } from "../componentes";
import { useAlfred } from "../contexto";

export default function Api() {
  const { app, aviso } = useAlfred();
  const [end, setEnd] = useState<{ base: string | null }>({ base: null });
  useEffect(() => { ponte().endereco().then(setEnd); }, [app?.sidecar.porta]);
  const base = end.base ?? "http://127.0.0.1:PORTA";
  return (
    <Pagina titulo="API e bridge" sub="Integrar outros programas sem expor segredo. O token nunca aparece na tela.">
      <Cartao titulo="Endereço" id="api-endereco">
        <Kv itens={[["Base", <code>{base}</code>], ["Bind", "só loopback (127.0.0.1)"], ["Token", <OkNao ok={true} sim="configurado" />],
          ["Porta", "efêmera: muda a cada início do app"], ["Segredo HMAC da bridge", <OkNao ok={!!app?.chaves?.HARNESS_BRIDGE_AUTH_SECRET} sim="configurado" nao="ausente" />]]} />
        <button className="sec" onClick={async () => { const r = await ponte().copiarToken(); if (r.ok) aviso(`Token copiado; a área de transferência é limpa em ${r.limpaEm} s`); }}>Copiar token</button>
        <p className="nota">O token é guardado cifrado pelo cofre do sistema. Copiar pede confirmação e coloca na área de transferência por 30 s.</p>
      </Cartao>
      <Cartao titulo="Exemplos">
        <h4>Saúde (sem token: resposta mínima)</h4>
        <Comando texto={`curl -s ${base}/healthz`} />
        <h4>Consulta pelo harness</h4>
        <Comando texto={`curl -s ${base}/v1/harness/run -H "Authorization: Bearer $ALFRED_TOKEN" -H "Content-Type: application/json" -d '{"request_id":"meu-id-1","subtask":"Gere um JSON com ok=true","preset":"json-estrito"}'`} />
        <h4>Compatível com OpenAI</h4>
        <Comando texto={`curl -s ${base}/v1/chat/completions -H "Authorization: Bearer $ALFRED_TOKEN" -H "Content-Type: application/json" -d '{"model":"sonnet","messages":[{"role":"user","content":"oi"}]}'`} />
        <h4>Bridge (stdin/stdout, schema v2)</h4>
        <Comando texto={`PYTHONPATH=harness/src python3 -m harness.integration.bridge --state-dir "${app?.dados ?? "~/.config/Alfred"}/harness" < pedido.json`} />
        <p className="nota">A bridge usa por padrão o mesmo diretório de estado do app; assim decisões vindas dela aparecem na Caixa.</p>
      </Cartao>
    </Pagina>
  );
}
