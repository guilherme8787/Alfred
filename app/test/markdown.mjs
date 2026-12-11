// 2.3.2: testes da renderização de markdown (src/Markdown.tsx), sem Electron: o componente é empacotado com o
// esbuild e renderizado com react-dom/server. Cobre o exemplo exato do operador, todos os elementos pedidos
// e o tratamento do conteúdo não confiável (HTML, script, onerror, iframe, javascript:, file:, imagem remota).
import { build } from "esbuild";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const APP = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "alfred-md-"));
const entrada = path.join(tmp, "entrada.tsx");
fs.writeFileSync(entrada, `
import { renderToStaticMarkup } from "react-dom/server";
import { Markdown, urlSegura } from ${JSON.stringify(path.join(APP, "src", "Markdown.tsx"))};
export const html = (t: string) => renderToStaticMarkup(<Markdown texto={t} />);
export { urlSegura };
`);
// a saída fica dentro de app/node_modules para o Node resolver react/react-dom (externos) normalmente
const pastaSaida = fs.mkdtempSync(path.join(APP, "node_modules", ".alfred-md-"));
const saida = path.join(pastaSaida, "md.mjs");
await build({ entryPoints: [entrada], bundle: true, platform: "node", format: "esm", outfile: saida, jsx: "automatic",
  external: ["react", "react-dom", "react/*", "react-dom/*"], logLevel: "error", nodePaths: [path.join(APP, "node_modules")], absWorkingDir: APP });
globalThis.window = { alfred: {} };
const { html, urlSegura } = await import(pathToFileURL(saida).href);

let falhas = 0, n = 0;
const ok = (cond, nome, extra = "") => { n++; if (cond) console.log(`ok - ${nome}`); else { falhas++; console.error(`FALHOU - ${nome} ${extra}`); } };
const conta = (s, re) => (s.match(re) || []).length;
const texto = (h) => h.replace(/<[^>]+>/g, "");

// 1. exemplo exato do operador
const OPERADOR = `### **Resumo de Ações Prioritárias**
| Ação                          | Impacto Ambiental | Legalidade | Dificuldade |
|--------------------------------|-------------------|------------|-------------|
| Entrega a serviço especializado | Baixo             | Legal      | Baixa       |
| Doação para pesquisa          | Neutro            | Legal      | Média       |
| Enterro profundo              | Moderado          | Legal*     | Alta        |
| Diluição/riscos ambientais    | Alto              | Ilegal     | -           |

*Legais apenas em locais específicos e com autorização.`;
const h1 = html(OPERADOR);
ok(/<h3><strong>Resumo de Ações Prioritárias<\/strong><\/h3>/.test(h1), "operador: título h3 com negrito");
ok(conta(h1, /<table>/g) === 1 && conta(h1, /<th>/g) === 4, "operador: tabela com 4 colunas", h1);
ok(conta(h1, /<tbody>[\s\S]*<\/tbody>/g) === 1 && conta(h1.split("<tbody>")[1], /<tr>/g) === 4, "operador: 4 linhas");
ok(/<em>\*Legais apenas em locais específicos e com autorização\.<\/em>/.test(h1), "operador: nota em itálico (o asterisco que remete a 'Legal*' fica)", h1.slice(-200));
ok(!/###|\*\*|\|/.test(texto(h1)), "operador: nenhum ###, ** ou | literal no texto visível", texto(h1));
ok(!/<em>/.test(html("Preço *promocional* hoje *e amanhã").replace("<em>promocional</em>", "")), "ênfase normal não é afetada pela regra da nota");
ok(/Legal\*/.test(texto(h1)), "operador: 'Legal*' da célula continua (asterisco solto não vira marcação)");
ok(/class="md-tabela"/.test(h1), "tabela dentro do contêiner com rolagem horizontal");

// 2. todos os elementos
const TUDO = `# Título 1
## Título 2
Texto com **negrito**, *itálico*, ~~riscado~~ e \`código inline\`.

- item a
  - item a.1
    - item a.1.1
- item b

1. primeiro
2. segundo
   1. segundo.1

- [x] feito
- [ ] por fazer

> uma citação

---

[site](https://exemplo.org/a?b=1) e <https://exemplo.org/auto> e [email](mailto:x@exemplo.org)

\`\`\`python
def soma(a, b):
    return a + b
\`\`\`

\`\`\`
sem linguagem
\`\`\``;
const h2 = html(TUDO);
ok(/<h1>Título 1<\/h1>/.test(h2) && /<h2>Título 2<\/h2>/.test(h2), "títulos h1/h2");
ok(/<strong>negrito<\/strong>/.test(h2) && /<em>itálico<\/em>/.test(h2) && /<del>riscado<\/del>/.test(h2), "negrito, itálico, riscado");
ok(/<code>código inline<\/code>/.test(h2), "código inline");
ok(conta(h2, /<ul>/g) >= 3 && /<li>item a<ul>/.test(h2.replace(/\n/g, "")), "lista não ordenada com aninhamento (3 níveis)");
ok(/<ol>/.test(h2) && /<li>segundo<ol>/.test(h2.replace(/\n/g, "")), "lista ordenada com aninhamento");
ok(conta(h2, /type="checkbox"/g) === 2 && /checked=""/.test(h2) && conta(h2, /disabled=""/g) === 2, "lista de tarefas (marcada e desmarcada, só leitura)");
ok(/<blockquote>[\s\S]*uma citação[\s\S]*<\/blockquote>/.test(h2), "citação");
ok(/<hr\/>/.test(h2), "linha horizontal");
ok(/<a href="https:\/\/exemplo.org\/a\?b=1"[^>]*rel="noreferrer noopener"/.test(h2), "link https com rel seguro");
ok(/<a href="https:\/\/exemplo.org\/auto"/.test(h2) && /<a href="mailto:x@exemplo.org"/.test(h2), "autolink e mailto");
ok(/data-testid="md-codigo-linguagem">python<\/span>/.test(h2) && /class="language-python"/.test(h2), "bloco de código com a linguagem identificada");
ok(conta(h2, /data-testid="md-codigo-copiar"/g) === 2, "botão de copiar em cada bloco de código");
ok(/def soma\(a, b\):\n    return a \+ b/.test(texto(h2)), "código preserva quebras e indentação");
ok(/>texto<\/span>/.test(h2), "bloco sem linguagem rotulado como texto");

// 3. conteúdo não confiável
const MAU = `Olá <script>window.__pwn=1</script> mundo

<img src="x" onerror="window.__pwn=2">

<iframe src="https://mal.exemplo"></iframe>

<a href="javascript:alert(1)">html link</a>

[clique](javascript:alert(1)) [arquivo](file:///etc/passwd) [dados](data:text/html,x) [vb](vbscript:x)

![rastreador](https://rastreio.exemplo/pixel.png?id=123)

<div onclick="x()">div</div>`;
const h3 = html(MAU);
ok(!/<script/i.test(h3), "sem <script>", h3);
ok(!/<[a-z]+[^>]*\son(error|click|load)=/i.test(h3), "sem atributo de evento em elemento");
ok(!/<iframe/i.test(h3), "sem iframe");
ok(/&lt;script&gt;window.__pwn=1&lt;\/script&gt;/.test(h3) && /&lt;img src=&quot;x&quot; onerror=/.test(h3),
  "HTML da resposta aparece escapado, como texto (nada some, nada executa)");
ok(!/<img/i.test(h3), "imagem remota não vira <img> (nada carrega sozinho)");
ok(/data-testid="md-imagem"/.test(h3) && /rastreador/.test(h3), "imagem mostra o texto alternativo");
ok(!/href="(javascript|file|data|vbscript):/i.test(h3), "nenhum href com esquema perigoso");
ok(conta(h3, /data-testid="md-link-bloqueado"/g) === 4, "links javascript:, file:, data: e vbscript: aparecem como texto bloqueado", h3);
ok(!/<div onclick/.test(h3) && !/<a href="javascript/.test(h3), "HTML embutido não renderiza");
ok(urlSegura("https://a.b/c") && urlSegura("mailto:a@b.c") && !urlSegura("javascript:alert(1)") && !urlSegura("file:///etc/passwd")
  && !urlSegura("https://user:senha@a.b/") && !urlSegura("JaVaScRiPt:alert(1)") && !urlSegura(" javascript:alert(1)".trim() + "x"),
  "urlSegura aceita só http, https e mailto (sem credenciais)");

// 4. markdown parcial (durante a geração) não quebra
const parcial = ["| a | b |\n|---|", "```python\ndef f(", "**negrito sem fim", "- [ ", "| a | b |\n|---|---|\n| 1 |"];
let quebrou = null;
for (const p of parcial) { try { html(p); } catch (e) { quebrou = `${p}: ${e}`; } }
ok(quebrou === null, "markdown parcial (tabela, código, negrito, tarefa incompletos) renderiza sem erro", quebrou ?? "");
const blocoAberto = html("```python\ndef f(");
ok(/<pre><code class="language-python">/.test(blocoAberto) && texto(blocoAberto).includes("def f("), "bloco de código aberto já aparece como código");

const destacado = html("```python\ndef f():\n    return 42 # comentário\n```");
ok(/md-sintaxe-palavra/.test(destacado) && /md-sintaxe-numero/.test(destacado) && /md-sintaxe-comentario/.test(destacado), "realce local de palavras, números e comentários");
ok(!/<script>/.test(html("```javascript\nconst x = '<script>';\n```")), "realce mantém código HTML escapado");
ok(!/md-sintaxe-/.test(html("```desconhecida\ndef teste\n```")), "linguagem desconhecida mantém texto simples");
ok(!/md-sintaxe-/.test(html("```python\n" + "def x\n".repeat(18000) + "```")), "bloco acima de 100 KiB não é realçado");

fs.rmSync(tmp, { recursive: true, force: true });
fs.rmSync(pastaSaida, { recursive: true, force: true });
console.log(falhas ? `markdown: ${falhas} de ${n} FALHARAM` : `markdown: ${n} verificações ok`);
process.exitCode = falhas ? 1 : 0;
