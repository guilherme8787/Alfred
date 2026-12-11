// 2.3.2: markdown nas mensagens da conversa (respostas do Alfred, entregas da supervisora e do agente).
//
// A resposta é conteúdo NÃO confiável (modelo local, skill, arquivo lido). Regras:
// * HTML embutido nunca vira HTML: sem rehype-raw o react-markdown não renderiza HTML bruto, e o plugin
//   `htmlComoTexto` transforma cada nó de HTML em texto comum — aparece escapado, como foi escrito, sem
//   executar nada (nada de <script>, onerror, iframe) e sem sumir com o conteúdo em volta.
// * Link só http, https e mailto; o clique pede ao processo principal (IPC app:abrirLink, que valida de
//   novo) para abrir no navegador do sistema — o renderer nunca navega.
// * Imagem remota não carrega sozinha (sem beacon ao abrir a conversa): aparece o texto alternativo e um
//   botão para abrir o endereço no navegador, por ação da pessoa.
// * Nada aqui fala com o backend: formatar não abre canal novo.
import { memo, useState, type ReactNode } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { ponte } from "./api";

export function urlSegura(url: unknown): string | null {
  if (typeof url !== "string" || url.length > 2048) return null;
  try {
    const u = new URL(url);
    if (!["http:", "https:", "mailto:"].includes(u.protocol) || u.username || u.password) return null;
    return u.toString();
  } catch {
    return null;
  }
}

function textoDe(n: ReactNode): string {
  if (n == null || typeof n === "boolean") return "";
  if (typeof n === "string" || typeof n === "number") return String(n);
  if (Array.isArray(n)) return n.map(textoDe).join("");
  if (typeof n === "object" && "props" in (n as any)) return textoDe((n as any).props?.children);
  return "";
}

// Tokens locais renderizados como nós React: nenhum HTML do modelo é interpretado.
const PALAVRAS: Record<string, string> = {
  python: "def|class|return|if|else|elif|for|while|in|import|from|as|try|except|finally|with|yield|async|await|raise|pass|True|False|None|and|or|not",
  javascript: "const|let|var|function|return|if|else|for|while|import|export|from|class|new|async|await|throw|try|catch|true|false|null|undefined",
  typescript: "const|let|var|function|return|if|else|for|while|import|export|from|class|new|async|await|throw|try|catch|true|false|null|undefined|type|interface|extends|implements",
  json: "true|false|null",
  bash: "if|then|else|elif|fi|for|in|do|done|while|function|case|esac|export|local|return",
  sql: "select|from|where|join|on|as|insert|into|values|update|set|delete|create|table|and|or|null|order|by|group|limit",
};
const ALIASES: Record<string, string> = { py: "python", js: "javascript", jsx: "javascript", ts: "typescript", tsx: "typescript", sh: "bash", shell: "bash" };

function realcar(codigo: string, linguagem?: string): ReactNode {
  const nome = (linguagem ?? "").toLowerCase();
  const tipo = ALIASES[nome] ?? nome;
  if (!PALAVRAS[tipo] || codigo.length > 100 * 1024 || new TextEncoder().encode(codigo).length > 100 * 1024) return codigo;
  const comentario = tipo === "python" || tipo === "bash" ? "#[^\\n]*" : tipo === "sql" ? "--[^\\n]*" : "//[^\\n]*";
  const re = new RegExp(`${comentario}|"(?:\\\\.|[^"\\\\\\n])*"|'(?:\\\\.|[^'\\\\\\n])*'|\\b(?:${PALAVRAS[tipo]})\\b|\\b\\d+(?:\\.\\d+)?\\b`, "gi");
  const partes: ReactNode[] = [];
  let anterior = 0;
  for (const m of codigo.matchAll(re)) {
    const i = m.index;
    if (i > anterior) partes.push(codigo.slice(anterior, i));
    const valor = m[0];
    const classe = /^(#|\/\/|\/\*|--)/.test(valor) ? "comentario" : /^["']/.test(valor) ? "texto" : /^\d/.test(valor) ? "numero" : "palavra";
    partes.push(<span className={`md-sintaxe-${classe}`} key={i}>{valor}</span>);
    anterior = i + valor.length;
  }
  if (anterior < codigo.length) partes.push(codigo.slice(anterior));
  return partes;
}

function BlocoCodigo({ children }: { children?: ReactNode }) {
  const filho: any = Array.isArray(children) ? children[0] : children;
  const classe: string = filho?.props?.className ?? "";
  const linguagem = /language-([\w+#.-]+)/.exec(classe)?.[1];
  const codigo = textoDe(filho?.props?.children).replace(/\n$/, "");
  const [copiado, setCopiado] = useState(false);
  return (
    <div className="md-codigo" data-testid="md-codigo">
      <div className="md-codigo-topo">
        <span data-testid="md-codigo-linguagem">{linguagem ?? "texto"}</span>
        <button className="fantasma pequeno" onClick={async () => { await ponte().copiar(codigo); setCopiado(true); setTimeout(() => setCopiado(false), 1500); }}
          data-testid="md-codigo-copiar">{copiado ? "Copiado" : "Copiar"}</button>
      </div>
      <pre><code className={classe || undefined}>{realcar(codigo, linguagem)}</code></pre>
    </div>
  );
}

function Imagem({ src, alt }: { src?: string; alt?: string }) {
  const ok = urlSegura(src);
  return (
    <span className="md-imagem" data-testid="md-imagem" title="Imagem externa: não carregada automaticamente (privacidade)">
      🖼 {alt || "imagem"}
      {ok && <button className="link" onClick={() => ponte().abrirLink(ok)} data-testid="md-imagem-abrir">abrir no navegador</button>}
    </span>
  );
}

// Nós mdast mínimos (sem depender dos tipos do unified)
type No = { type: string; value?: string; children?: No[] };

function htmlComoTexto() {
  const andar = (n: No) => {
    if (n.type === "html") { n.type = "text"; return; }
    n.children?.forEach(andar);
  };
  return (arvore: No) => andar(arvore);
}

// Nota de rodapé no estilo "*Legais apenas em…" (um asterisco que remete a "Legal*" da tabela, sem fechar):
// em markdown puro sairia com o asterisco literal e sem ênfase; vira nota em itálico, mantendo o asterisco.
function notaComAsterisco() {
  return (arvore: No) => {
    for (const p of arvore.children ?? []) {
      if (p.type !== "paragraph" || !p.children?.length) continue;
      const t = p.children[0];
      const todo = p.children.every((c) => c.type === "text");
      if (todo && t.type === "text" && /^\*[^\s*]/.test(t.value ?? "") && !(t.value ?? "").slice(1).includes("*")) {
        p.children = [{ type: "emphasis", children: p.children }];
      }
    }
  };
}

const COMPONENTES: Components = {
  a: ({ href, children }) => {
    const ok = urlSegura(href);
    if (!ok) return <span className="md-link-bloqueado" title="link bloqueado: só http, https e mailto" data-testid="md-link-bloqueado">{children}</span>;
    return <a href={ok} title={ok} rel="noreferrer noopener" onClick={(e) => { e.preventDefault(); ponte().abrirLink(ok); }}>{children}</a>;
  },
  img: ({ src, alt }) => <Imagem src={typeof src === "string" ? src : undefined} alt={alt} />,
  pre: ({ children }) => <BlocoCodigo>{children}</BlocoCodigo>,
  table: ({ children }) => <div className="md-tabela"><table>{children}</table></div>,
};

// Esquemas fora da lista nunca chegam ao DOM (o componente `a` confere de novo).
const transformar = (url: string) => urlSegura(url) ?? (url.startsWith("#") ? url : "");

export const Markdown = memo(function Markdown({ texto, testid }: { texto: string; testid?: string }) {
  return (
    <div className="md" data-testid={testid}>
      <ReactMarkdown remarkPlugins={[remarkGfm, htmlComoTexto, notaComAsterisco]} components={COMPONENTES} urlTransform={transformar}>
        {texto}
      </ReactMarkdown>
    </div>
  );
});
