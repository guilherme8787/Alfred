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
  fs.rmSync(tmp, { recursive: true, force: true });
  console.log(`ícones: ${gerados.length} tamanhos a partir de ${hash.slice(0, 12)}…`);
  app.quit();
});
