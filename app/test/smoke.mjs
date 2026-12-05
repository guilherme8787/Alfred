// T10 — smoke do app Electron com fakes (nenhuma chamada real de IA):
// sobe o sidecar, onboarding grava configuração, home de Projetos com logo, projeto importado e
// indexado com consentimento, conversa com contexto usado e recusa inline, consulta direta validada,
// todas as telas, fechar minimiza mantendo o sidecar, "Sair" encerra.
import { execFileSync, spawn } from "node:child_process";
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
  await win.getByTestId("tela-projetos").waitFor();
  const cfgDir = path.join(tmp, "userdata", "config");
  const appJson = JSON.parse(fs.readFileSync(path.join(cfgDir, "app.json"), "utf8"));
  const harnessJson = JSON.parse(fs.readFileSync(path.join(cfgDir, "harness.json"), "utf8"));
  if (!appJson.onboarding_concluido || appJson.orcamento_diario_usd !== 5 || appJson.orcamento_diario_chamadas !== 50)
    throw new Error("app.json não reflete o onboarding: " + JSON.stringify(appJson));
  if (!harnessJson.choice_targets.some((t) => t.target_id === "codex-cli" && t.external_send))
    throw new Error("destinos não gravados");
  ok("onboarding gravou app.json e harness.json reais e a consulta de teste respondeu");

  // 3. home de Projetos com o logo preservado; projeto importado com consentimento de indexação
  const logoOk = await win.evaluate(() => [...document.querySelectorAll("img.logo")].some((i) => i.naturalWidth > 0));
  if (!logoOk) throw new Error("logo não carregou");
  const repo = path.join(tmp, "repo-exemplo");
  fs.mkdirSync(path.join(repo, "src"), { recursive: true });
  fs.writeFileSync(path.join(repo, "src", "juros.py"), "def juros_compostos(c, t, n):\n    return c * (1 + t) ** n\n");
  fs.writeFileSync(path.join(repo, ".env"), "API_KEY=nao-pode-entrar\n");
  fs.writeFileSync(path.join(repo, "AGENTS.md"), "# Instruções\n");
  for (const a of [["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-qm", "base"]])
    execFileSync("git", a, { cwd: repo });
  await win.getByTestId("novo-projeto").click();
  await win.getByTestId("proj-caminho").fill(repo);
  await win.getByTestId("proj-detectar").click();
  await win.getByTestId("proj-deteccao").waitFor({ timeout: 20000 });
  await win.getByTestId("idx-sim").check();
  await win.getByTestId("criar-projeto").click();
  await win.getByTestId("proj-conversas").waitFor({ timeout: 20000 });
  const proj = (await ponte("pedir", "GET", "/v1/projetos")).corpo.data[0];
  await esperar(async () => (await ponte("pedir", "GET", `/v1/projetos/${proj.id}/indice`)).corpo.raizes?.[0]?.arquivos >= 2, 20000);
  ok(`home de Projetos com logo; projeto "${proj.nome}" importado e indexado com consentimento (FTS5, .env fora)`);

  // 4. conversa no projeto: turno com contexto usado, recusa inline e selo de envio externo
  await win.getByTestId("proj-nova-conversa").click();
  await win.getByTestId("composer").waitFor();
  const externo = await win.getByTestId("composer").innerText();
  if (!externo.includes("envio externo")) throw new Error("selo de envio externo ausente no modo normal");
  fila([{ kind: "ok", text: "Usa juros compostos em src/juros.py.", cost: 0.002 }]);
  await win.getByTestId("composer-texto").fill("como calcula juros_compostos?");
  await win.getByTestId("composer-texto").press("Enter");
  await win.getByTestId("resposta-1").waitFor({ timeout: 30000 });
  await win.getByTestId("trabalho-1").locator("summary").click();
  await win.getByTestId("contexto-usado").waitFor({ timeout: 15000 });
  const ctxTxt = await win.getByTestId("contexto-usado").innerText();
  if (!ctxTxt.includes("juros.py")) throw new Error("contexto usado sem a fonte do diretório alvo: " + ctxTxt.slice(0, 300));
  fila([{ kind: "hard_refusal" }]);
  const antes = chamadasClaude();
  await win.getByTestId("composer-texto").fill("Pergunta que o provedor recusa");
  await win.getByTestId("composer-enviar").click();
  await win.getByTestId("decisao-inline").waitFor({ timeout: 30000 });
  await esperar(async () => (await ponte("estado")).notificacoes.some((n) => n.tipo === "decisao_nova"), 10000);
  await esperar(async () => !(await win.getByTestId("selo-decisoes").innerText()).includes(": 0"), 15000);
  await win.getByTestId("alvo-inline-codex-cli").check();
  if (!(await win.getByTestId("decidir-consultar").isDisabled())) throw new Error("envio externo sem confirmação");
  await win.getByTestId("decidir-encerrar").click();
  await win.getByTestId("decisao-inline").waitFor({ state: "detached", timeout: 15000 });
  if (chamadasClaude() !== antes + 1) throw new Error("houve chamada extra além da recusa");
  await win.getByTestId("composer-destino").selectOption("local");
  await esperar(async () => !(await win.getByTestId("composer").innerText()).includes("envio externo"), 5000);
  ok("conversa: turno com contexto usado (juros.py), recusa inline encerrada sem nova chamada, selo externo some com destino local");

  // 4b. supervisão pela conversa: trabalhador (claude falso) entrega, juiz (codex falso) aprova com critério registrado
  fs.writeFileSync(info.fila_codex, JSON.stringify([{ kind: "ok", text: JSON.stringify({ aprovado: true, feedback: "",
    criterios: [{ criterio: "tem a palavra soma", ok: true, motivo: "ok" }] }) }]));
  fila([{ kind: "ok", text: "def soma(a, b): return a + b", cost: 0.001 }]);
  await win.getByTestId("topo-supervisionar").click();
  await win.getByTestId("sv-objetivo").fill("Escreva uma função soma");
  await win.getByTestId("sv-criterios").fill("tem a palavra soma");
  await win.getByTestId("sv-criar").click();
  await win.getByTestId("supervisao").waitFor({ timeout: 20000 });
  await esperar(async () => (await win.getByTestId("supervisao").innerText()).includes("concluida"), 30000)
    .catch(async () => { throw new Error("supervisão não concluiu: " + await win.getByTestId("supervisao").innerText()); });
  const sup = await win.getByTestId("supervisao").innerText();
  if (!sup.includes("juiz codex") || !sup.includes("aprovado")) throw new Error("supervisão sem juiz/veredito: " + sup.slice(0, 300));
  ok("supervisão na conversa: trabalhador claude entregou, juiz codex (outro modelo) aprovou com critério registrado");

  // 5. consulta direta (harness) com preset JSON estrito, nas Ferramentas
  await win.locator(".ferramentas summary").click();
  fila([{ kind: "ok", text: '{"ok": true}', cost: 0.002 }]);
  await win.locator('[data-tela="nova"]').click();
  await win.getByTestId("tarefa").fill("Gere um JSON com ok=true");
  await win.getByTestId("preset").selectOption("json-estrito");
  await win.getByTestId("enviar").click();
  await win.getByTestId("saida").waitFor({ timeout: 30000 });
  const res = await win.getByTestId("resultado").innerText();
  if (!res.includes("validado") || !res.includes("syntax")) throw new Error("resultado não validado: " + res.slice(0, 300));
  ok("consulta direta (JSON estrito) voltou validada");

  // 6. todas as telas abrem contra o backend real sem erro de rota/allowlist
  const capturas = process.env.ALFRED_SMOKE_CAPTURAS;
  if (capturas) fs.mkdirSync(capturas, { recursive: true });
  const telas = await win.locator(".ferramentas [data-tela]").evaluateAll((els) => els.map((e) => e.getAttribute("data-tela")));
  const verificar = async (nome) => {
    await win.waitForTimeout(900);
    const txt = await win.locator(".moldura").innerText();
    if (/allowlist|remetente inválido|TypeError|undefined is not|rota .* não existe/.test(txt)) throw new Error(`tela ${nome} com erro: ${txt.slice(0, 400)}`);
    if (capturas) await win.screenshot({ path: path.join(capturas, `${nome}.png`) });
  };
  for (const t of telas) {
    await win.locator(`.ferramentas [data-tela="${t}"]`).click();
    await verificar(t);
  }
  await win.getByTestId("ir-projetos").click();
  await verificar("projetos");
  await win.getByTestId(`proj-${proj.id}`).click();
  await verificar("projeto");
  const conv = (await ponte("pedir", "GET", "/v1/conversas?projeto=*")).corpo.data[0];
  await win.getByTestId(`conv-${conv.id}`).click();
  for (const a of ["contexto", "diff", "arquivos", "terminal"]) { await win.getByTestId(`aba-${a}`).click(); await verificar(`conversa-${a}`); }
  ok(`${telas.length + 3} telas abriram sem erro (${telas.join(", ")}, projetos, projeto, conversa com 4 abas)`);

  // 7. fechar minimiza mantendo o sidecar
  const fechou = await ponte("esconder");
  if (fechou.visivel || saiu) throw new Error("janela não foi para a bandeja");
  const saude = await ponte("pedir", "GET", "/healthz");
  if (saude.status !== 200) throw new Error("sidecar caiu ao fechar a janela");
  ok("fechar a janela esconde e o sidecar continua respondendo");

  // 8. Sair encerra tudo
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
