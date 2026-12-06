// G39 — ícones a partir de docs/logo.svg, sem redesenho: o próprio Chromium do Electron
// rasteriza o SVG original (mesma geometria, mesmas cores) em cada tamanho, com fundo
// transparente. Uso: npx electron build/icones.mjs  (gera build/icons/*.png, build/icon.png,
// public/logo.svg e build/icons/manifesto.json com o SHA-256 do SVG de origem).
import { app, BrowserWindow } from "electron";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const AQUI = path.dirname(fileURLToPath(import.meta.url));
const APP = path.resolve(AQUI, "..");
const SVG = path.resolve(APP, "..", "docs", "logo.svg");
const SAIDA = path.join(AQUI, "icons");
const TAMANHOS = [16, 22, 24, 32, 44, 48, 64, 128, 256, 512, 1024];

app.disableHardwareAcceleration();
app.on("window-all-closed", () => { /* gera um tamanho por vez; não encerrar entre janelas */ });
app.whenReady().then(async () => {
  const svg = fs.readFileSync(SVG);
  const hash = crypto.createHash("sha256").update(svg).digest("hex");
  fs.mkdirSync(SAIDA, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(app.getPath("temp"), "alfred-icones-"));
  fs.copyFileSync(SVG, path.join(tmp, "logo.svg"));
  const gerados = [];
  for (const n of TAMANHOS) {
    const w = new BrowserWindow({ width: n, height: n, show: false, transparent: true, frame: false,
      backgroundColor: "#00000000", useContentSize: true, webPreferences: { offscreen: true } });
    const pagina = path.join(tmp, `p${n}.html`);
    fs.writeFileSync(pagina, `<html><body style="margin:0;background:transparent;overflow:hidden">` +
      `<img src="logo.svg" width="${n}" height="${n}" style="display:block"></body></html>`);
    await w.loadFile(pagina);
    await new Promise((r) => setTimeout(r, 150));
    const img = await w.webContents.capturePage({ x: 0, y: 0, width: n, height: n });
    const png = img.resize({ width: n, height: n, quality: "best" }).toPNG();
    fs.writeFileSync(path.join(SAIDA, `${n}x${n}.png`), png);
    gerados.push({ tamanho: n, arquivo: `${n}x${n}.png`, sha256: crypto.createHash("sha256").update(png).digest("hex") });
    w.destroy();
  }
  fs.copyFileSync(path.join(SAIDA, "512x512.png"), path.join(AQUI, "icon.png"));
  fs.mkdirSync(path.join(APP, "public"), { recursive: true });
  fs.copyFileSync(SVG, path.join(APP, "public", "logo.svg"));
  fs.writeFileSync(path.join(SAIDA, "manifesto.json"), JSON.stringify({
    origem: "docs/logo.svg", sha256_origem: hash, viewBox: "0 0 512 512",
    nota: "rasterizado do SVG original pelo Chromium do Electron; nenhum redesenho, recorte ou troca de cor",
    icones: gerados,
  }, null, 2) + "\n");
  // Bandeja (2.2.0, pedido do operador): só a silhueta branca do ícone atual — o desenho do logo (cúpula, bandeja e
  // gravata) em branco, sem o fundo escuro, com o prompt >_ vazado. Derivado do SVG original por transformação
  // (mesma geometria), não redesenhado; recortado ao desenho para ficar legível em 22 px.
  const silhueta = silhuetaBranca(svg.toString("utf8"));
  const BANDEJA = path.join(AQUI, "bandeja");
  fs.mkdirSync(BANDEJA, { recursive: true });
  fs.writeFileSync(path.join(BANDEJA, "bandeja.svg"), silhueta);
  fs.writeFileSync(path.join(tmp, "bandeja.svg"), silhueta);
  const daBandeja = [];
  for (const n of [16, 22, 24, 32, 44, 48]) {
    const w = new BrowserWindow({ width: n, height: n, show: false, transparent: true, frame: false,
      backgroundColor: "#00000000", useContentSize: true, webPreferences: { offscreen: true } });
    const pagina = path.join(tmp, `b${n}.html`);
    fs.writeFileSync(pagina, `<html><body style="margin:0;background:transparent;overflow:hidden">` +
      `<img src="bandeja.svg" width="${n}" height="${n}" style="display:block"></body></html>`);
    await w.loadFile(pagina);
    await new Promise((r) => setTimeout(r, 150));
    const png = (await w.webContents.capturePage({ x: 0, y: 0, width: n, height: n })).resize({ width: n, height: n, quality: "best" }).toPNG();
    fs.writeFileSync(path.join(BANDEJA, `${n}x${n}.png`), png);
    daBandeja.push({ tamanho: n, arquivo: `${n}x${n}.png`, sha256: crypto.createHash("sha256").update(png).digest("hex") });
    w.destroy();
  }
  fs.writeFileSync(path.join(BANDEJA, "manifesto.json"), JSON.stringify({
    origem: "docs/logo.svg", sha256_origem: hash,
    nota: "silhueta branca derivada do SVG original: fundo removido, preenchimentos em branco, prompt >_ vazado",
    icones: daBandeja,
  }, null, 2) + "\n");
  fs.rmSync(tmp, { recursive: true, force: true });
  console.log(`ícones: ${gerados.length} tamanhos + ${daBandeja.length} da bandeja (silhueta) a partir de ${hash.slice(0, 12)}…`);
  app.quit();
});

function silhuetaBranca(svg) {
  const corpo = svg.slice(svg.indexOf("</defs>") + "</defs>".length, svg.lastIndexOf("</svg>"));
  const elementos = corpo.replace(/<!--[\s\S]*?-->/g, "").match(/<(rect|circle|path)\b[\s\S]*?\/>/g) ?? [];
  const desenho = [], vazado = [];
  for (const el of elementos) {
    if (/fill="url\(#fundo\)"/.test(el)) continue;                      // o fundo escuro sai
    if (/stroke="#FFFFFF"/.test(el)) continue;                           // o brilho some no branco
    if (/#1B2A4A/.test(el)) { vazado.push(el.replace(/#1B2A4A/g, "#000")); continue; }   // o prompt >_ fica vazado
    desenho.push(el.replace(/fill="[^"]*"/, 'fill="#FFFFFF"').replace(/\s(stroke|stroke-width)="[^"]*"/g, ""));
  }
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="66 76 380 380" width="380" height="380">
  <defs><mask id="recorte"><rect x="0" y="0" width="512" height="512" fill="#FFF"/>${vazado.join("")}</mask></defs>
  <g mask="url(#recorte)">${desenho.join("")}</g>
</svg>
`;
}
