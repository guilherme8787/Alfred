// Empacota main e preload (CommonJS, sem minificar para facilitar auditoria).
import { build } from "esbuild";

const comum = { bundle: true, platform: "node", target: "node22", format: "cjs", sourcemap: false, logLevel: "info",
  external: ["electron", "electron-updater"] };
await build({ ...comum, entryPoints: ["electron/main.ts"], outfile: "dist-electron/main.js" });
await build({ ...comum, entryPoints: ["electron/preload.ts"], outfile: "dist-electron/preload.js" });
