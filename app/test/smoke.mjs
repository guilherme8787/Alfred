// T10 — smoke do app Electron com fakes (nenhuma chamada real de IA):
// sobe o sidecar, onboarding completo grava configuração, consulta fake validada,
// recusa fake vira decisão e é resolvida, fechar minimiza mantendo o sidecar, "Sair" encerra.
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import readline from "node:readline";
import { fileURLToPath } from "node:url";
import { _electron as electron } from "playwright-core";

const AQUI = path.dirname(fileURLToPath(import.meta.url));
const APP = path.resolve(AQUI, "..");
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "alfred-smoke-"));
const passos = [];
const ok = (n) => { passos.push(n); console.log(`ok - ${n}`); };
const falha = (n, e) => { console.error(`FALHOU - ${n}: ${e?.stack || e}`); process.exitCode = 1; };

function esperar(cond, prazo = 20000, passo = 200) {
  return new Promise((res, rej) => {
    const fim = Date.now() + prazo;
    const t = async () => {
      try { const v = await cond(); if (v) return res(v); } catch { /* tenta de novo */ }
      if (Date.now() > fim) return rej(new Error("tempo esgotado"));
      setTimeout(t, passo);
    };
    t();
  });
}

const fakes = spawn("python3", [path.join(AQUI, "fixtures", "fakes.py"), path.join(tmp, "fakes")], { stdio: ["pipe", "pipe", "inherit"] });
const info = await new Promise((res) => readline.createInterface({ input: fakes.stdout }).once("line", (l) => res(JSON.parse(l))));
const fila = (itens) => fs.writeFileSync(info.fila_claude, JSON.stringify(itens));
const chamadasClaude = () => fs.existsSync(info.chamadas_claude) ? fs.readFileSync(info.chamadas_claude, "utf8").trim().split("\n").filter(Boolean).length : 0;

const env = { ...process.env, ...info.env, ALFRED_APP_TESTE: "1", ALFRED_APP_USERDATA: path.join(tmp, "userdata"), ALFRED_APP_SEM_ATUALIZACAO: "1" };
// T11: PATH sem python (diretório vazio) prova que o sidecar empacotado não usa o Python do sistema
if (process.env.ALFRED_SMOKE_SEM_PYTHON === "1") {
  const vazio = path.join(tmp, "path-vazio");
  fs.mkdirSync(vazio);
  env.PATH = vazio;
  delete env.PYTHONPATH;
  delete env.PYTHONHOME;
}
delete env.ALFRED_TOKEN;
delete env.ALFRED_MODO;
const exe = process.env.ALFRED_SMOKE_EXE;
const app = await electron.launch(exe ? { executablePath: exe, args: [], env } : { args: [APP], cwd: APP, env });
const win = await app.firstWindow();
const ponte = (f, ...a) => win.evaluate(([f, a]) => window.alfred[f](...a), [f, a]);
let saiu = false;
app.process().on("exit", () => { saiu = true; });

try {
  // 1. sidecar sobe e o renderer não vê token
  const est = await esperar(async () => { const e = await ponte("estado"); return e.sidecar.fase === "rodando" && e; }, 40000);
  const pid = app.process().pid;
  const temToken = await win.evaluate(() => JSON.stringify(Object.keys(window.alfred)) + document.documentElement.outerHTML);
  if (/[a-f0-9]{64}/.test(temToken)) throw new Error("token visível no renderer");
  const fora = await ponte("pedir", "GET", "/v1/eventos");
  if (fora.status !== 403) throw new Error("rota fora da allowlist passou");
  const run = await ponte("pedir", "POST", "/run", {});
  if (run.status !== 403) throw new Error("/run passou pela allowlist");
  if (exe && !/\/sidecar\/alfred-sidecar\/alfred-sidecar$/.test(est.sidecar.comando)) throw new Error("sidecar não é o empacotado: " + est.sidecar.comando);
  ok(`sidecar rodando na porta ${est.sidecar.porta}${exe ? " (binário empacotado, sem Python do sistema)" : ""}; renderer sem token; allowlist barra /v1/eventos e /run`);

  // 2. onboarding completo com gravação real
  await win.getByTestId("onboarding-passos").waitFor();
  await win.getByTestId("onb-cartao-detectar").getByText("ollama").first().waitFor();
  await win.getByTestId("onb-proximo").click();
  await win.getByTestId("modo-normal").check();
  await win.getByTestId("onb-proximo").click();
  await win.getByTestId("destino-codex-cli").check();
  await win.getByTestId("onb-proximo").click();
  await win.getByTestId("orc-usd").fill("5");
  await win.getByTestId("orc-chamadas").fill("50");
  await win.getByTestId("onb-proximo").click();
  await win.getByTestId("onb-gravar").click();
  await win.getByTestId("onb-cartao-teste").waitFor({ timeout: 40000 });
  fila([{ kind: "ok", text: "OK", cost: 0.001 }]);
  await win.getByTestId("onb-testar").click();
  await win.getByTestId("onb-resultado").waitFor({ timeout: 30000 });
  await win.getByTestId("onb-concluir").click();
  await win.getByTestId("atalho-nova").waitFor();
  const cfgDir = path.join(tmp, "userdata", "config");
  const appJson = JSON.parse(fs.readFileSync(path.join(cfgDir, "app.json"), "utf8"));
  const harnessJson = JSON.parse(fs.readFileSync(path.join(cfgDir, "harness.json"), "utf8"));
  if (!appJson.onboarding_concluido || appJson.orcamento_diario_usd !== 5 || appJson.orcamento_diario_chamadas !== 50)
    throw new Error("app.json não reflete o onboarding: " + JSON.stringify(appJson));
  if (!harnessJson.choice_targets.some((t) => t.target_id === "codex-cli" && t.external_send))
    throw new Error("destinos não gravados");
  ok("onboarding gravou app.json e harness.json reais e a consulta de teste respondeu");

  // 3. consulta fake validada (preset JSON estrito)
  fila([{ kind: "ok", text: '{"ok": true}', cost: 0.002 }]);
  await win.keyboard.press("Control+n");
  await win.getByTestId("tarefa").fill("Gere um JSON com ok=true");
  await win.getByTestId("preset").selectOption("json-estrito");
  await win.getByTestId("enviar").click();
  await win.getByTestId("saida").waitFor({ timeout: 30000 });
  const res = await win.getByTestId("resultado").innerText();
  if (!res.includes("validado") || !res.includes("syntax")) throw new Error("resultado não validado: " + res.slice(0, 300));
  ok("consulta fake (JSON estrito) voltou validada");

  // 4. recusa fake vira decisão e é resolvida (Encerrar)
  fila([{ kind: "hard_refusal" }]);
  const antes = chamadasClaude();
  await win.getByTestId("tarefa").fill("Pergunta que o provedor recusa");
  await win.getByTestId("preset").selectOption("");
  await win.getByTestId("enviar").click();
  await win.getByTestId("ir-decidir").click({ timeout: 30000 });
  await win.getByTestId("decisao-aberta").waitFor();
  await esperar(async () => (await ponte("estado")).notificacoes.some((n) => n.tipo === "decisao_nova"), 10000);
  await esperar(async () => (await win.getByTestId("selo-decisoes").innerText()).includes("1"), 15000)
    .catch(async () => { throw new Error("selo de decisões não mostrou 1: " + await win.getByTestId("selo-decisoes").innerText()); });
  await win.getByTestId("alvo-codex-cli").check();
  if (!(await win.getByTestId("consultar-outra").isDisabled())) throw new Error("envio externo sem confirmação");
  await win.getByTestId("encerrar").click();
  await esperar(async () => (await win.getByTestId("selo-decisoes").innerText()).includes("0"), 15000);
  if (chamadasClaude() !== antes + 1) throw new Error("houve chamada extra além da recusa");
  ok("recusa virou decisão (SSE → notificação), externo exige confirmação, Encerrar resolveu sem nova chamada");

  // 5. todas as telas abrem contra o backend real sem erro de rota/allowlist
  const capturas = process.env.ALFRED_SMOKE_CAPTURAS;
  if (capturas) fs.mkdirSync(capturas, { recursive: true });
  const telas = await win.locator("nav.lateral [data-tela]").evaluateAll((els) => els.map((e) => e.getAttribute("data-tela")));
  for (const t of telas) {
    await win.locator(`nav.lateral [data-tela="${t}"]`).click();
    await win.waitForTimeout(1200);
    const txt = await win.locator("main.conteudo").innerText();
    if (/allowlist|remetente inválido|TypeError|undefined is not/.test(txt)) throw new Error(`tela ${t} com erro: ${txt.slice(0, 300)}`);
    if (capturas) await win.screenshot({ path: path.join(capturas, `${t}.png`) });
  }
  ok(`${telas.length} telas abriram sem erro (${telas.join(", ")})`);

  // 6. fechar minimiza mantendo o sidecar
  const fechou = await ponte("esconder");
  if (fechou.visivel || saiu) throw new Error("janela não foi para a bandeja");
  const saude = await ponte("pedir", "GET", "/healthz");
  if (saude.status !== 200) throw new Error("sidecar caiu ao fechar a janela");
  ok("fechar a janela esconde e o sidecar continua respondendo");

  // 7. Sair encerra tudo
  const porta = (await ponte("estado")).sidecar.porta;
  await ponte("sair", true).catch(() => null);
  await esperar(() => saiu, 15000);
  const vivo = await fetch(`http://127.0.0.1:${porta}/healthz`).then(() => true).catch(() => false);
  if (vivo) throw new Error("sidecar continua de pé depois de Sair");
  ok(`Sair encerrou o app (pid ${pid}) e o sidecar`);
} catch (e) {
  falha("smoke", e);
  try { await win.screenshot({ path: path.join(tmp, "falha.png") }); console.error("captura:", path.join(tmp, "falha.png")); } catch { /* */ }
  try { console.error((await ponte("registro")).slice(-30).join("\n")); } catch { /* */ }
} finally {
  if (!saiu) {
    app.process().kill("SIGTERM");
    await esperar(() => saiu, 10000).catch(() => app.process().kill("SIGKILL"));
  }
  fakes.stdin.end();
  if (!process.exitCode) fs.rmSync(tmp, { recursive: true, force: true });
}
const rotulo = exe ? "T11" : "T10";
console.log(process.exitCode ? `${rotulo}: FALHOU` : `${rotulo}: ${passos.length} passos ok`);
process.exit(process.exitCode ?? 0);
