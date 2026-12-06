// Gera build/licencas/THIRD_PARTY_LICENSES.txt com o texto da licença de cada componente de terceiros que vai
// dentro dos pacotes: dependências de produção (electron-updater e árvore), o que o Vite embute no renderer
// (react, react-dom, scheduler, react-markdown, remark-gfm e a árvore deles) e o runtime CPython do sidecar (PSF). Electron e Chromium já levam os próprios
// arquivos (LICENSE.electron.txt, LICENSES.chromium.html) gerados pelo electron-builder.
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const APP = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const SAIDA = path.join(APP, "build", "licencas");
const dirs = new Map();  // nome@versão → diretório real (a cópia que vai no pacote, não a do topo)
const arvore = execFileSync("npm", ["ls", "--omit=dev", "--all", "--parseable"], { cwd: APP, encoding: "utf8" })
  .trim().split("\n").slice(1);
// 2.3.2: react-markdown e remark-gfm (e a árvore unified/micromark inteira) também são embutidos pelo Vite no
// renderer: fechamento transitivo das dependências, resolvidas como o Node resolve (node_modules aninhado → topo).
function resolver(de, nome) {
  for (let d = de; d.startsWith(APP); d = path.dirname(d)) {
    const c = path.join(d, "node_modules", nome);
    if (fs.existsSync(path.join(c, "package.json"))) return c;
  }
  return null;
}
const markdown = [];
const fila = ["react-markdown", "remark-gfm"].map((n) => path.join(APP, "node_modules", n));
const vistos = new Set();
while (fila.length) {
  const d = fila.shift();
  if (vistos.has(d)) continue;
  vistos.add(d);
  markdown.push(d);
  const pkg = JSON.parse(fs.readFileSync(path.join(d, "package.json"), "utf8"));
  for (const n of Object.keys(pkg.dependencies || {})) {
    if (n === "react" || n.startsWith("@types/")) continue;  // react já entra; tipos não vão no pacote
    const r = resolver(d, n);
    if (r) fila.push(r);
  }
}
for (const d of [...arvore, ...markdown, ...["react", "react-dom", "scheduler"].map((n) => path.join(APP, "node_modules", n))]) {
  const pkg = JSON.parse(fs.readFileSync(path.join(d, "package.json"), "utf8"));
  dirs.set(`${pkg.name}@${pkg.version}`, d);
}
const partes = ["Licenças de terceiros incluídos no Alfred (o Alfred é Apache-2.0; ver LICENSE e NOTICE).", ""];
for (const chave of [...dirs.keys()].sort()) {
  const dir = dirs.get(chave);
  const pkg = JSON.parse(fs.readFileSync(path.join(dir, "package.json"), "utf8"));
  const arq = fs.readdirSync(dir).find((f) => /^(licen[sc]e|copying)(\.(md|txt))?$/i.test(f));
  partes.push("=".repeat(78), `${chave} — ${typeof pkg.license === "string" ? pkg.license : "ver texto"}`, "=".repeat(78),
    arq ? fs.readFileSync(path.join(dir, arq), "utf8").trim() : `(sem arquivo de licença no pacote; licença declarada: ${pkg.license})`, "");
}
const py = process.env.ALFRED_PYTHON || path.join(APP, ".venv-build", "bin", "python");
const pyBin = fs.existsSync(py) ? py : "python3";
const licPy = execFileSync(pyBin, ["-c", "import os,sys; print(os.path.join(sys.base_prefix,'lib','python%d.%d'%sys.version_info[:2],'LICENSE.txt'))"], { encoding: "utf8" }).trim();
const versaoPy = execFileSync(pyBin, ["-c", "import sys; print(sys.version.split()[0])"], { encoding: "utf8" }).trim();
partes.push("=".repeat(78), `CPython ${versaoPy} (runtime do sidecar) — PSF-2.0`, "=".repeat(78),
  fs.existsSync(licPy) ? fs.readFileSync(licPy, "utf8").trim() : "Python Software Foundation License Version 2 — https://docs.python.org/3/license.html", "");
fs.mkdirSync(SAIDA, { recursive: true });
fs.writeFileSync(path.join(SAIDA, "THIRD_PARTY_LICENSES.txt"), partes.join("\n") + "\n");
console.log(`licenças: ${dirs.size} pacotes npm + CPython ${versaoPy} → build/licencas/THIRD_PARTY_LICENSES.txt`);
