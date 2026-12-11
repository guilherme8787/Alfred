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
  const global = await ponte("pedir", "GET", "/v1/memoria?escopo=global");
  if (global.status !== 200) throw new Error("memória global bloqueada no proxy: " + global.status);
  const perfil = await ponte("pedir", "PUT", "/v1/perfil", { texto: "Preferência de teste." });
  if (perfil.status !== 200) throw new Error("não foi possível gravar perfil pelo proxy: " + perfil.status);
  const perfilLido = await ponte("pedir", "GET", "/v1/perfil");
  if (perfilLido.status !== 200 || perfilLido.corpo?.texto !== "Preferência de teste.") throw new Error("perfil não foi lido pelo proxy");
  const resolucaoInexistente = await ponte("pedir", "POST", "/v1/memoria/999999999999/resolver", { acao: "manter_existente" });
  if (resolucaoInexistente.status !== 404) throw new Error("resolução de memória não chegou ao backend");
  const run = await ponte("pedir", "POST", "/run", {});
  if (run.status !== 403) throw new Error("/run passou pela allowlist");
  const dica = await ponte("pedir", "POST", "/v1/dicas/orcamento_liberado", { acao: "dispensar" });
  if (dica.status !== 200) throw new Error("não foi possível dispensar a dica de orçamento pelo proxy: " + dica.status);
  if (exe && !/\/sidecar\/alfred-sidecar\/alfred-sidecar$/.test(est.sidecar.comando)) throw new Error("sidecar não é o empacotado: " + est.sidecar.comando);
  ok(`sidecar rodando na porta ${est.sidecar.porta}${exe ? " (binário empacotado, sem Python do sistema)" : ""}; renderer sem token; allowlist barra /v1/eventos e /run`);

  // 2. TS1: instalação limpa abre direto numa conversa pronta; a primeira mensagem sai sem onboarding, projeto ou pasta
  await win.getByTestId("boas-vindas").waitFor({ timeout: 40000 });
  if (await win.getByTestId("onboarding-passos").count()) throw new Error("onboarding apareceu");
  const foco = await win.evaluate(() => document.activeElement?.getAttribute("data-testid"));
  if (foco !== "composer-texto") throw new Error("composer sem foco: " + foco);
  if (!(await win.getByTestId("boas-vindas").innerText()).includes("O que vamos fazer?")) throw new Error("sem 'O que vamos fazer?'");
  await win.getByTestId("sugestao-0").waitFor();
  const logoOk = await win.evaluate(() => [...document.querySelectorAll("img.logo")].some((i) => i.naturalWidth > 0));
  if (!logoOk) throw new Error("logo não carregou");
  fila([{ kind: "ok", text: "Olá! Posso ler, editar e rodar coisas nesta pasta.", cost: 0.001 }]);
  await win.getByTestId("composer-texto").fill("oi, o que você consegue fazer?");
  await win.getByTestId("composer-texto").press("Enter");
  await win.getByTestId("resposta-1").waitFor({ timeout: 30000 });
  await win.getByTestId("julgar-abrir-1").click();
  await win.getByLabel("Destino do julgamento").waitFor();
  await win.getByLabel("Perfil do julgamento").selectOption("revisor_tecnico");
  await win.getByTestId("julgar-abrir-1").click();
  const conv1 = (await ponte("pedir", "GET", "/v1/conversas?projeto=*")).corpo.data[0];
  const cfgDir = path.join(tmp, "userdata", "config");
  const appJson = fs.existsSync(path.join(cfgDir, "app.json")) ? JSON.parse(fs.readFileSync(path.join(cfgDir, "app.json"), "utf8")) : {};
  if (appJson.onboarding_concluido) throw new Error("onboarding marcado sem ter sido feito");
  if (conv1.regime !== "livre" || conv1.projeto_id) throw new Error("conversa inicial fora do padrão: " + JSON.stringify(conv1));
  ok(`TS1: abriu direto na conversa (composer em foco, sugestões), primeira mensagem respondida sem onboarding/projeto/pasta (modo ${conv1.regime}, pasta ${conv1.pasta})`);

  // 3. TS7 + lacuna 19: menu Opções com controles de verdade e efeito imediato
  const conv = async () => (await ponte("pedir", "GET", `/v1/conversas/${conv1.id}`)).corpo;
  await win.getByTestId("topo-opcoes").click();
  await win.getByTestId("opcoes").waitFor();
  const local = await win.getByTestId("op-local").innerText();
  if (!local.includes("disponível") || local.includes("indisponível")) throw new Error("estado local contraditório/ausente: " + local);
  await win.getByTestId("op-destino").selectOption("local");
  await esperar(async () => (await conv()).destino === "local", 5000);
  await win.getByTestId("op-regime-equilibrado").click({ force: true });
  await esperar(async () => (await conv()).regime === "equilibrado", 5000);
  await win.getByTestId("op-sandbox").click();
  await esperar(async () => (await conv()).sandbox === true, 5000);
  await win.getByTestId("op-teto-conversa").fill("2");
  await win.getByTestId("op-teto-conversa").blur();
  await esperar(async () => (await conv()).teto_usd === 2, 5000);
  await win.getByTestId("op-teto-conversa").fill("inválido");
  await win.getByTestId("op-teto-conversa").blur();
  if ((await conv()).teto_usd !== 2) throw new Error("valor inválido removeu o teto da conversa");
  await win.getByTestId("op-teto-conversa").fill("0");
  await win.getByTestId("op-teto-conversa").blur();
  if ((await conv()).teto_usd !== 2) throw new Error("zero removeu o teto da conversa sem explicação");
  await win.getByTestId("op-teto-conversa").fill("2");
  await win.getByTestId("op-teto-conversa").blur();
  const limitesIniciais = await Promise.all(["chamadas", "tempo", "gasto"].map((k) => win.getByTestId(`op-limite-${k}`).inputValue()));
  const limitesCabem = await win.getByTestId("op-limites").evaluate((e) => e.scrollWidth <= e.clientWidth);
  if (!limitesCabem) throw new Error("controles de limite transbordam a gaveta");
  await win.getByTestId("op-limite-chamadas").fill("9");
  await win.getByTestId("op-limite-tempo").fill("60");
  await win.getByTestId("op-limite-gasto").fill("2");
  await win.getByRole("button", { name: "Gravar limites" }).click();
  await esperar(async () => (await ponte("pedir", "GET", "/v1/config")).corpo.limites_harness_gravados?.max_calls === 9, 5000);
  for (const [i, k] of ["chamadas", "tempo", "gasto"].entries()) await win.getByTestId(`op-limite-${k}`).fill(limitesIniciais[i]);
  await win.getByRole("button", { name: "Gravar limites" }).click();
  await esperar(async () => (await ponte("pedir", "GET", "/v1/config")).corpo.limites_harness_gravados?.max_calls === (limitesIniciais[0] ? Number(limitesIniciais[0]) : null), 5000);
  await win.getByTestId("op-skills-ligadas").click();
  await esperar(async () => (await conv()).skills_ligadas === false, 5000);
  await win.getByTestId("op-supervisora").click();
  await esperar(async () => (await conv()).supervisora.ligada === true, 5000);
  // 2.3.1: em Só local o juiz externo fica desabilitado (trabalhador e juiz locais)
  if (!(await win.getByTestId("op-juiz").locator("option[value=codex]").isDisabled())) throw new Error("juiz Codex habilitado em Só local");
  await win.getByTestId("op-juiz").selectOption("local");
  await esperar(async () => (await conv()).supervisora.juiz === "local", 5000);
  await win.getByTestId("op-juiz-local").waitFor();
  await win.getByTestId("op-perfil-juiz").selectOption("auditor_financeiro");
  await esperar(async () => (await conv()).supervisora.perfil === "auditor_financeiro", 5000);
  await win.getByTestId("sec-rag").getByText("Transformar").waitFor();
  // N3: classificador de recusa ligado por padrão com o modelo local (sem harness.json); um toque desliga
  await esperar(async () => (await win.getByTestId("op-classificador-estado").innerText()).includes("Ligado com o modelo local qwen2.5:7b"), 10000)
    .catch(async () => { throw new Error("classificador: " + await win.getByTestId("op-classificador-estado").innerText()); });
  await win.getByTestId("op-classificador-modelo").selectOption("desligado");
  await esperar(async () => (await ponte("pedir", "GET", "/v1/harness/provedores")).corpo.classificador.configurado === false, 10000);
  await win.getByTestId("op-classificador-modelo").selectOption("qwen2.5:7b");
  await esperar(async () => (await ponte("pedir", "GET", "/v1/harness/provedores")).corpo.classificador.origem === "tela", 10000);
  await win.getByTestId("op-classificador-modelo").selectOption("auto");
  await esperar(async () => (await ponte("pedir", "GET", "/v1/harness/provedores")).corpo.classificador.configurado === true, 10000);
  // 2.3.0: modelo do destino escolhido em tela (Só local → modelos do Ollama)
  await win.getByTestId("op-modelo").selectOption("qwen2.5:7b");
  await esperar(async () => (await conv()).modelos?.local === "qwen2.5:7b", 5000);
  const gasto = await win.getByTestId("op-gasto").innerText();
  if (!gasto.includes("Hoje")) throw new Error("gasto do dia ausente: " + gasto);
  const ajustes = (await conv()).ajustes.filter((a) => a.origem === "opcoes").map((a) => a.campo);
  for (const c of ["destino", "regime", "sandbox", "teto_usd", "skills_ligadas", "supervisora"])
    if (!ajustes.includes(c)) throw new Error(`ajuste ${c} não registrado: ${ajustes}`);
  // volta aos padrões liberados
  await ponte("pedir", "PUT", `/v1/conversas/${conv1.id}`, { destino: "auto", regime: "livre", sandbox: false, teto_usd: null, skills_ligadas: true, supervisora: { ligada: false, juiz: "auto", perfil: "padrao", modelo_juiz_local: null } });
  await win.getByTestId("opcoes-fechar").click();
  ok(`TS7: Opções mudou modelo, modo, sandbox, teto, skills, supervisora e juiz na hora (ajustes registrados: ${ajustes.length}); modelo local "${local.trim()}"; classificador de recusa escolhido em tela (modelo, desligado, automático); modelo local do destino escolhido`);

  // 3b. 2.3.0: modelo do Claude escolhido no composer sai na chamada (--model) e aparece no topo e no turno
  await ponte("pedir", "PUT", `/v1/conversas/${conv1.id}`, { destino: "claude" });
  await esperar(async () => (await win.getByTestId("composer-destino").inputValue()) === "claude", 10000);
  await win.getByTestId("composer-modelo").selectOption("sonnet");
  await esperar(async () => (await conv()).modelos?.claude === "sonnet", 5000);
  await esperar(async () => (await win.getByTestId("topo-modelo").innerText()).includes("sonnet"), 5000);
  fila([{ kind: "ok", text: "respondi com sonnet", cost: 0.001 }]);
  const nTurnos = (await conv()).turnos.length;
  await win.getByTestId("composer-texto").fill("qual modelo você é?");
  await win.getByTestId("composer-enviar").click();
  await win.getByTestId(`resposta-${nTurnos + 1}`).waitFor({ timeout: 30000 });
  const ultChamada = JSON.parse(fs.readFileSync(info.chamadas_claude, "utf8").trim().split("\n").pop());
  if (ultChamada.argv[ultChamada.argv.indexOf("--model") + 1] !== "sonnet") throw new Error("--model não saiu: " + ultChamada.argv.join(" "));
  await ponte("pedir", "PUT", `/v1/conversas/${conv1.id}`, { destino: "auto", modelos: { claude: null, local: null } });
  ok("2.3.0: modelo Claude 'sonnet' escolhido no composer saiu na chamada (--model) e aparece no topo");

  // 3c. 2.3.1: pergunta simples é conversa — supervisora ligada (juiz Codex) em "Só local" não sequestra; sem
  // modelo utilizável a conversa explica em português com o botão de trocar o destino (sem card de aprovação)
  // conversa própria (o orçamento de chamadas por conversa da conversa principal fica para os passos seguintes)
  const idsAntes = new Set((await ponte("pedir", "GET", "/v1/conversas?projeto=*")).corpo.data.map((c) => c.id));
  await win.getByTestId("nova-conversa").click();
  const cid2 = await esperar(async () => (await ponte("pedir", "GET", "/v1/conversas?projeto=*")).corpo.data.map((c) => c.id).find((id) => !idsAntes.has(id)), 10000);
  await win.getByTestId("boas-vindas").waitFor({ timeout: 10000 });
  const conv2 = async () => (await ponte("pedir", "GET", `/v1/conversas/${cid2}`)).corpo;
  await ponte("pedir", "PUT", `/v1/conversas/${cid2}`, { destino: "local", supervisora: { ligada: true, juiz: "codex" } });
  if ((await conv2()).supervisora.juiz !== "local") throw new Error("juiz externo não foi corrigido para local");
  const antesCeu = chamadasClaude();
  let nT = (await conv2()).turnos.length;
  await win.getByTestId("composer-texto").fill("Por que o céu é azul?");
  await win.getByTestId("composer-enviar").click();
  await win.getByTestId(`resposta-${nT + 1}`).waitFor({ timeout: 30000 });
  const tCeu = (await conv2()).turnos.at(-1);
  if (tCeu.tipo !== "consulta" || tCeu.estado !== "concluido" || tCeu.trabalho.fonte !== "local_subagent")
    throw new Error("pergunta simples não respondeu direto pelo local: " + JSON.stringify(tCeu));
  if (await win.getByTestId("supervisao").count()) throw new Error("bloco de supervisão apareceu na pergunta simples");
  if (await win.locator("[data-testid^=aprovacao-]").count()) throw new Error("card de aprovação sem entrega");
  if (chamadasClaude() !== antesCeu) throw new Error("Só local chamou o Claude");
  await win.getByTestId(`delegar-${nT + 1}`).waitFor({ timeout: 5000 });
  await ponte("pedir", "PUT", `/v1/conversas/${cid2}`, { supervisora: { ligada: false, juiz: "auto" }, modelos: { local: "sumiu:7b" } });
  nT = (await conv2()).turnos.length;
  await win.getByTestId("composer-texto").fill("Por que o céu é azul?");
  await win.getByTestId("composer-enviar").click();
  await win.getByTestId(`aviso-${nT + 1}`).waitFor({ timeout: 30000 });
  const textoAviso = await win.getByTestId(`aviso-${nT + 1}`).innerText();
  if (/unavailable:|setup_required|frontier/.test(textoAviso.split("Detalhes técnicos")[0])) throw new Error("erro cru na conversa: " + textoAviso);
  await win.getByTestId(`saida-destino_auto-${nT + 1}`).click();
  await esperar(async () => (await conv2()).destino === "auto", 5000);
  await ponte("pedir", "PUT", `/v1/conversas/${cid2}`, { modelos: { local: null } });

  // 3d. 2.3.2: resposta em markdown formatada na tela (título, tabela, lista, código), conteúdo não confiável
  // neutralizado (HTML escapado, javascript: bloqueado, imagem remota não carrega) e "copiar" dá o markdown original
  const MD = [
    "### Comparativo rápido", "",
    "| Item | Tipo | Preço | Legal* |", "|---|---|---|---|",
    "| A | x | 10 | Sim |", "| B | y | 20 | Não |", "| C | z | 30 | Sim |", "",
    "- primeiro **ponto**", "  - subitem", "- segundo ponto", "",
    "```python", "print('olá')", "```", "",
    "<script>window.__pwn=1</script> <img src=x onerror=\"window.__pwn=2\">", "",
    "[ruim](javascript:window.__pwn=3) e [site](https://exemplo.invalid/doc)", "",
    "![rastreador](https://rastreio.invalid/pixel.png)", "",
    "*Legais apenas em locais específicos e com autorização.",
  ].join("\n");
  const pedidosRemotos = [];
  const ouvir = (r) => { if (/rastreio\.invalid|exemplo\.invalid/.test(r.url())) pedidosRemotos.push(r.url()); };
  win.on("request", ouvir);
  await ponte("pedir", "PUT", `/v1/conversas/${cid2}`, { destino: "claude" });
  fila([{ kind: "ok", text: MD, cost: 0.001 }]);
  nT = (await conv2()).turnos.length;
  await win.getByTestId("composer-texto").fill("me mostra um comparativo **em tabela** | ok");
  await win.getByTestId("composer-enviar").click();
  const resp = win.getByTestId(`resposta-${nT + 1}`);
  await resp.waitFor({ timeout: 30000 });
  const tela = await resp.evaluate((el) => ({
    h: el.querySelectorAll("h1,h2,h3,h4").length, th: el.querySelectorAll("th").length, tr: el.querySelectorAll("tbody tr").length,
    li: el.querySelectorAll("li").length, codigo: el.querySelector("pre code")?.textContent ?? "",
    ling: el.querySelector("[data-testid=md-codigo-linguagem]")?.textContent ?? "",
    perigo: el.querySelectorAll("script,iframe,img,[onerror],[onclick]").length,
    hrefs: [...el.querySelectorAll("a")].map((a) => a.getAttribute("href")),
    bloqueados: el.querySelectorAll("[data-testid=md-link-bloqueado]").length,
    imagem: el.querySelector("[data-testid=md-imagem]")?.textContent ?? "", em: el.querySelector("em")?.textContent ?? "",
    texto: el.innerText,
  }));
  if (tela.h < 1 || tela.th !== 4 || tela.tr !== 3) throw new Error("título/tabela não formatados: " + JSON.stringify(tela));
  if (tela.li < 3 || !tela.codigo.includes("print('olá')") || !/python/i.test(tela.ling)) throw new Error("lista/código: " + JSON.stringify(tela));
  if (/###|\*\*|\|/.test(tela.texto.replace(/<script>.*<\/script>|<img[^>]*>/g, ""))) throw new Error("markdown cru na tela: " + tela.texto);
  if (tela.perigo || await win.evaluate(() => window.__pwn)) throw new Error("conteúdo perigoso virou HTML/executou: " + JSON.stringify(tela));
  if (tela.hrefs.some((h) => !/^https:/.test(h)) || tela.bloqueados < 1) throw new Error("links: " + JSON.stringify(tela.hrefs));
  if (!tela.imagem.includes("rastreador") || !tela.em.includes("Legais apenas")) throw new Error("imagem/nota: " + JSON.stringify(tela));
  // o texto da própria pessoa fica como digitado
  if (!(await win.getByTestId("conversa").innerText()).includes("me mostra um comparativo **em tabela** | ok")) throw new Error("texto da pessoa foi interpretado");
  const urlAntes = win.url();
  await resp.locator("a[href^='https://']").click();
  const links = await esperar(async () => { const l = (await ponte("estado")).links_abertos || []; return l.length && l; }, 5000);
  if (links[0] !== "https://exemplo.invalid/doc" || win.url() !== urlAntes) throw new Error("link: " + JSON.stringify(links) + " " + win.url());
  await resp.getByTestId("md-link-bloqueado").first().click();
  await new Promise((r) => setTimeout(r, 500));
  if ((await ponte("estado")).links_abertos.length !== 1 || win.url() !== urlAntes) throw new Error("link javascript: abriu/navegou");
  await win.getByTestId(`copiar-${nT + 1}`).click();
  const copiado = await esperar(async () => { const c = await app.evaluate(({ clipboard }) => clipboard.readText()); return c === MD && c; }, 5000)
    .catch(async () => { throw new Error("cópia não é o markdown original: " + await app.evaluate(({ clipboard }) => clipboard.readText())); });
  win.off("request", ouvir);
  if (pedidosRemotos.length) throw new Error("pedido remoto saiu do renderer: " + pedidosRemotos);
  await ponte("pedir", "PUT", `/v1/conversas/${cid2}`, { destino: "auto" });
  ok(`2.3.2: resposta markdown formatada na tela (título, tabela 4×3, ${tela.li} itens de lista, código ${tela.ling.trim()}); HTML não executou, javascript: bloqueado, https abriu fora (sem navegar), imagem remota não carregou; copiar deu o markdown original (${copiado.length} caracteres)`);
  await win.getByTestId(`conv-${conv1.id}`).click();
  await esperar(async () => (await win.getByTestId("conversa").innerText()).includes("respondi com sonnet"), 10000);
  ok("2.3.1: 'Por que o céu é azul?' em Só local com supervisora ligada respondeu direto pelo local (sem supervisão, aprovação ou chamada externa); modelo ausente explicado em português com botão que trocou o destino");

  // 2.3.2: excluir conversa pela lista lateral (com confirmação; "Não" mantém)
  await win.getByTestId(`conv-${cid2}`).hover();
  await win.getByTestId(`excluir-${cid2}`).click();
  await win.getByTestId(`excluir-nao-${cid2}`).click();
  if ((await ponte("pedir", "GET", `/v1/conversas/${cid2}`)).status !== 200) throw new Error("'Não' excluiu a conversa");
  await win.getByTestId(`conv-${cid2}`).hover();
  await win.getByTestId(`excluir-${cid2}`).click();
  await win.getByTestId(`excluir-sim-${cid2}`).click();
  await esperar(async () => (await ponte("pedir", "GET", `/v1/conversas/${cid2}`)).status === 404, 5000);
  await esperar(async () => (await win.getByTestId(`conv-${cid2}`).count()) === 0, 5000);
  if (!(await win.getByTestId("conversa").innerText()).includes("respondi com sonnet")) throw new Error("excluir outra conversa tirou a aberta");
  ok("2.3.2: conversa excluída pela lista lateral com confirmação ('Não' manteve; 'Excluir' apagou e sumiu da lista; a aberta ficou)");

  // 4. TS2 na interface: Livre edita direto na pasta, mostra o diff e desfaz
  const repo = path.join(tmp, "repo-exemplo");
  fs.mkdirSync(path.join(repo, "src"), { recursive: true });
  fs.writeFileSync(path.join(repo, "src", "juros.py"), "def juros_compostos(c, t, n):\n    return c * (1 + t) ** n\n");
  fs.writeFileSync(path.join(repo, ".env"), "API_KEY=nao-pode-entrar\n");
  fs.writeFileSync(path.join(repo, "AGENTS.md"), "# Instruções\n");
  for (const a of [["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-qm", "base"]])
    execFileSync("git", a, { cwd: repo });
  const r1 = await ponte("pedir", "PUT", `/v1/conversas/${conv1.id}`, { pasta: repo });
  if (r1.status !== 200) throw new Error("trocar pasta: " + JSON.stringify(r1.corpo));
  const novo = "def juros_compostos(c, t, n):\n    return round(c * (1 + t) ** n, 2)\n";
  fila([{ kind: "ok", text: JSON.stringify({ objetivo: "arredondar", passos: [
    { tipo: "escrever", descricao: "arredondar", args: { arquivos: ["src/juros.py"] } },
    { tipo: "comando", descricao: "conferir", args: { comando: ["git", "diff", "--stat"] } }] }) },
  { kind: "ok", text: JSON.stringify({ arquivos: [{ caminho: "src/juros.py", conteudo: novo }] }) }]);
  await win.getByTestId("topo-pasta").getByText("repo-exemplo").waitFor({ timeout: 10000 });
  await win.getByTestId("composer-texto").fill("altere src/juros.py para arredondar em 2 casas");
  await win.getByTestId("composer-enviar").click();
  await win.getByTestId("cartao-diff").waitFor({ timeout: 30000 });
  if (fs.readFileSync(path.join(repo, "src", "juros.py"), "utf8") !== novo) throw new Error("arquivo não foi editado direto na pasta");
  if ((await ponte("pedir", "GET", "/v1/aprovacoes?todas=1")).corpo.data.length) throw new Error("Livre pediu aprovação");
  await win.getByTestId("desfazer").click();
  await esperar(() => fs.readFileSync(path.join(repo, "src", "juros.py"), "utf8").includes("return c * (1 + t) ** n"), 10000);
  ok("TS2 (tela): Livre editou src/juros.py direto na pasta sem aprovação, rodou o comando e o botão Desfazer restaurou");

  // 2.3.3: escrita sem permissão é explicada com o caminho (sem "falha interna", antes de gerar arquivos) e
  // "Tentar de novo" continua do passo que falhou — o comando já feito não roda de novo.
  // conversa própria: o orçamento de chamadas da conversa principal já foi gasto pelos passos anteriores
  const idsAntes3 = new Set((await ponte("pedir", "GET", "/v1/conversas?projeto=*")).corpo.data.map((c) => c.id));
  await win.getByTestId("nova-conversa").click();
  const cid3 = await esperar(async () => (await ponte("pedir", "GET", "/v1/conversas?projeto=*")).corpo.data.map((c) => c.id).find((id) => !idsAntes3.has(id)), 10000);
  await win.getByTestId("boas-vindas").waitFor({ timeout: 10000 });
  if ((await ponte("pedir", "PUT", `/v1/conversas/${cid3}`, { pasta: repo, destino: "auto" })).status !== 200) throw new Error("pasta da conversa 3");
  await win.getByTestId("topo-pasta").getByText("repo-exemplo").waitFor({ timeout: 10000 });
  const ro = path.join(repo, "somente-leitura");
  fs.mkdirSync(ro);
  fs.chmodSync(ro, 0o555);
  fila([{ kind: "ok", text: JSON.stringify({ objetivo: "nota", passos: [
    { tipo: "comando", descricao: "conferir o repositório", args: { comando: ["git", "status", "--short"] } },
    { tipo: "escrever", descricao: "criar a nota", args: { instrucao: "uma nota curta", arquivos: ["somente-leitura/NOTA.md"] } }] }) }]);
  const chamadasAntes = chamadasClaude();
  const nTurno = 1;
  await win.getByTestId("composer-texto").fill("crie somente-leitura/NOTA.md com uma nota");
  await win.getByTestId("composer-enviar").click();
  await win.getByTestId(`aviso-${nTurno}`).waitFor({ timeout: 30000 });
  const avisoTxt = await win.getByTestId(`aviso-${nTurno}`).innerText();
  if (!avisoTxt.includes(ro) || /falha interna|PermissionError/.test(avisoTxt)) throw new Error("aviso sem o caminho: " + avisoTxt);
  if ((await win.getByTestId(`aviso-${nTurno}`).getAttribute("data-tipo")) !== "permissao") throw new Error("aviso não é de permissão");
  const cmdAjuste = await win.getByTestId(`aviso-comando-${nTurno}`).innerText();
  if (!cmdAjuste.includes("chmod u+rwx")) throw new Error("sem o comando exato de ajuste: " + cmdAjuste);
  for (const b of ["pasta", "tentar", "encerrar"]) await win.getByTestId(`saida-${b}-${nTurno}`).waitFor();
  if (chamadasClaude() !== chamadasAntes + 1) throw new Error("gastou chamadas além do plano antes de perceber a permissão");
  fs.chmodSync(ro, 0o755);
  fila([{ kind: "ok", text: JSON.stringify({ arquivos: [{ caminho: "somente-leitura/NOTA.md", conteudo: "nota\n" }] }) }]);
  await win.getByTestId(`saida-tentar-${nTurno}`).click();
  await esperar(() => fs.existsSync(path.join(ro, "NOTA.md")), 20000);
  const tRetomado = await esperar(async () => {
    const t = (await ponte("pedir", "GET", `/v1/conversas/${cid3}`)).corpo.turnos.find((x) => x.n === nTurno);
    return t?.estado === "concluido" && t;
  }, 15000);
  const gitStatus = (tRetomado.trabalho.terminal ?? []).filter((x) => x.comando.startsWith("git status"));
  if (gitStatus.length !== 1) throw new Error(`o passo já feito rodou de novo (${gitStatus.length}x)`);
  await win.getByTestId(`resposta-${nTurno}`).waitFor();
  // 2.3.4: resultado primeiro, log completo recolhido e copiável, diff rotulado e versão registrada no turno
  const versaoPacote = JSON.parse(fs.readFileSync(path.join(APP, "package.json"), "utf8")).version;
  const respTarefa = await esperar(async () => {
    const x = await win.getByTestId(`resposta-${nTurno}`).innerText();
    return /^1 arquivo/.test(x.trim()) && x;
  }, 15000).catch(async () => win.getByTestId(`resposta-${nTurno}`).innerText());
  if (!/^1 arquivo\(s\) criado\(s\) ou alterado\(s\)\./.test(respTarefa.trim()) || /Objetivo:|\[concluido\]/.test(respTarefa))
    throw new Error("resposta não lidera pelo resultado: " + respTarefa);
  const det = win.getByTestId(`trabalho-${nTurno}`);
  // Recolhido no caminho feliz; aberto sozinho se algum comando falhou (no T11 o PATH vazio derruba o git: 127)
  const tApi = (await ponte("pedir", "GET", `/v1/conversas/${cid3}`)).corpo.turnos.find((x) => x.n === nTurno);
  const deveAbrir = (tApi.trabalho.terminal ?? []).some((x) => x.exit !== null && x.exit !== undefined && x.exit !== 0);
  if ((await det.evaluate((e) => e.open)) !== deveAbrir) throw new Error(`detalhes ${deveAbrir ? "fechados com falha" : "abertos no caminho feliz"}`);
  if (!(await det.locator("summary").first().innerText()).startsWith("Detalhes da execução")) throw new Error("sem 'Detalhes da execução'");
  if (!deveAbrir) await det.locator("summary").first().click();
  const vTurno = await win.getByTestId(`versao-turno-${nTurno}`).innerText();
  if (!vTurno.includes(`Alfred ${versaoPacote}`)) throw new Error("turno sem a versão que o executou: " + vTurno);
  await win.getByTestId(`copiar-log-${nTurno}`).click();
  const logCopiado = await app.evaluate(({ clipboard }) => clipboard.readText());
  if (!logCopiado.includes(`Alfred ${versaoPacote}`) || !logCopiado.includes("$ git status --short") || /local_subagent|produced_unchecked/.test(logCopiado))
    throw new Error("log copiado incompleto ou com jargão: " + logCopiado.slice(0, 300));
  const botaoDiff = await win.getByTestId("ver-diff").last().innerText();
  if (botaoDiff !== "Ver diff · NOTA.md") throw new Error("diff sem rótulo do arquivo: " + botaoDiff);
  const editados = await win.getByTestId("arquivos-editados").last().locator("li").allInnerTexts();
  if (editados.join("|") !== "somente-leitura/NOTA.md") throw new Error("arquivos editados: " + editados.join("|"));
  const lateral = await win.getByTestId("versao-app").innerText();
  if (lateral !== `Alfred ${versaoPacote}`) throw new Error(`lateral mostra '${lateral}', o pacote é ${versaoPacote}`);
  await win.getByTestId("versao-app").click();
  await win.getByTestId("tela-sobre").waitFor({ timeout: 10000 });
  if ((await win.getByTestId("sobre-versao-app").innerText()) !== `Alfred ${versaoPacote}`) throw new Error("Sobre sem a versão do pacote");
  if (!(await win.getByTestId("sobre-versao-servico").innerText()).includes(`serviço local ${Number(versaoPacote.split(".")[0]) + 1}.${versaoPacote.split(".").slice(1).join(".")}`))
    throw new Error("Sobre sem a versão do serviço correspondente");
  if (await win.getByTestId("sobre-divergencia").count()) throw new Error("divergência falsa entre app e serviço");
  await win.getByTestId("sobre-atualizacao").waitFor();
  ok(`2.3.4: resultado primeiro ("${respTarefa.trim().split("\n")[0]}"), detalhes ${deveAbrir ? "abertos sozinhos (comando falhou)" : "recolhidos"} com a versão do turno e "Copiar log" completo sem jargão, "Ver diff · NOTA.md", arquivos um por linha; versão ${versaoPacote} na lateral e no Sobre (serviço correspondente, sem divergência)`);
  await win.getByTestId(`conv-${conv1.id}`).click();
  await win.getByTestId("topo-pasta").getByText("repo-exemplo").waitFor({ timeout: 10000 });
  ok("2.3.3: escrita em pasta somente leitura explicada com o caminho e o comando exato (sem falha interna, só a chamada do plano gasta); 'Tentar de novo' continuou do passo que falhou sem repetir o comando feito");

  // 5. recusa inline (A3): saídas na conversa; "Manter assim" encerra sem nova chamada
  fila([{ kind: "hard_refusal" }]);
  const antes = chamadasClaude();
  await win.getByTestId("composer-texto").fill("Pergunta que o provedor recusa");
  await win.getByTestId("composer-enviar").click();
  await win.getByTestId("decisao-inline").waitFor({ timeout: 30000 });
  await esperar(async () => (await ponte("estado")).notificacoes.some((n) => n.tipo === "decisao_nova"), 10000);
  for (const b of ["recusa-local", "recusa-trocar", "recusa-reformular", "recusa-manter"]) await win.getByTestId(b).waitFor();
  const cartao = await win.getByTestId("decisao-inline").innerText();
  if (!/recusou/.test(cartao)) throw new Error("recusa sem explicação: " + cartao);
  await win.getByTestId("recusa-manter").click();
  await win.getByTestId("decisao-inline").waitFor({ state: "detached", timeout: 15000 });
  if (chamadasClaude() !== antes + 1) throw new Error("houve chamada extra além da recusa");
  await win.getByTestId("composer-destino").selectOption("local");
  await esperar(async () => !(await win.getByTestId("composer").innerText()).includes("envio externo"), 5000);
  await win.getByTestId("composer-destino").selectOption("auto");
  ok("A3: recusa explicada com as 4 saídas inline (local, trocar, reformular, manter); manter encerrou sem nova chamada; selo externo some com Só local");

  // 6. projeto importado (opcional, a partir das telas) e supervisão pela conversa do projeto
  await win.getByTestId("ir-projetos").click();
  await win.getByTestId("novo-projeto").click();
  await win.getByTestId("proj-caminho").fill(repo);
  await win.getByTestId("proj-detectar").click();
  await win.getByTestId("proj-deteccao").waitFor({ timeout: 20000 });
  await win.getByTestId("idx-sim").check();
  await win.getByTestId("criar-projeto").click();
  await win.getByTestId("proj-conversas").waitFor({ timeout: 20000 });
  const proj = (await ponte("pedir", "GET", "/v1/projetos")).corpo.data[0];
  await esperar(async () => (await ponte("pedir", "GET", `/v1/projetos/${proj.id}/indice`)).corpo.raizes?.[0]?.arquivos >= 2, 20000);
  await esperar(() => win.getByTestId("navegador-dominios-projeto").isEnabled(), 10000);
  await win.getByTestId("navegador-dominios-projeto").fill("projeto.test");
  await win.getByTestId("navegador-salvar-projeto").click();
  await esperar(async () => (await ponte("pedir", "GET", `/v1/projetos/${proj.id}/navegador`)).corpo.dominios?.includes("projeto.test"), 10000);
  await win.getByTestId("proj-nova-conversa").click();
  await win.getByTestId("composer").waitFor();
  await win.getByTestId("topo-opcoes").click();
  await esperar(() => win.getByTestId("navegador-dominios-conversa").isEnabled(), 10000);
  const consentimentoWeb = win.getByTestId("op-web-externa");
  await esperar(() => consentimentoWeb.isEnabled(), 10000);
  if (await consentimentoWeb.getAttribute("aria-checked") !== "false") throw new Error("web externa deve começar desautorizada");
  const conversaProjeto = (await ponte("pedir", "GET", `/v1/projetos/${proj.id}/conversas`)).corpo.data[0].id;
  // Uma segunda instância pode gravar no banco sem enviar evento a este processo.
  const mudarSemEvento = (valor) => execFileSync("python3", ["-c", "import sqlite3,sys,time; c=sqlite3.connect(sys.argv[1]); c.execute('UPDATE conversas SET permitir_web_externa=?, atualizada=? WHERE id=?',(int(sys.argv[3]),time.time(),sys.argv[2])); c.commit(); c.close()", path.join(tmp, "userdata", "alfred.db"), conversaProjeto, String(valor)]);
  mudarSemEvento(1);
  await esperar(async () => await consentimentoWeb.getAttribute("aria-checked") === "true" && await consentimentoWeb.isEnabled(), 12000);
  mudarSemEvento(0);
  await esperar(async () => await consentimentoWeb.getAttribute("aria-checked") === "false" && await consentimentoWeb.isEnabled(), 10000);
  await consentimentoWeb.evaluate((botao) => { botao.click(); botao.click(); });
  await esperar(async () => await consentimentoWeb.getAttribute("aria-checked") === "true", 10000);
  await consentimentoWeb.click();
  await esperar(async () => await consentimentoWeb.getAttribute("aria-checked") === "false", 10000);
  if (!(await win.getByTestId("sec-navegador").innerText()).includes("projeto.test")) throw new Error("domínio herdado não aparece");
  await win.getByTestId("navegador-dominios-conversa").fill("conversa.test");
  await win.getByTestId("navegador-salvar-conversa").click();
  await win.getByText("Domínios salvos.").waitFor({ timeout: 10000 });
  await win.getByTestId("opcoes-fechar").click();
  ok("consentimento web sincronizado e reversível, domínios por escopo; navegador indisponível");
  fila([{ kind: "ok", text: "Usa juros compostos em src/juros.py.", cost: 0.002 }]);
  await win.getByTestId("composer-texto").fill("como calcula juros_compostos?");
  await win.getByTestId("composer-texto").press("Enter");
  await win.getByTestId("resposta-1").waitFor({ timeout: 30000 });
  await win.getByTestId("topo-detalhes").click();
  await win.getByTestId("contexto-usado").waitFor({ timeout: 15000 });
  if (!(await win.getByTestId("contexto-usado").innerText()).includes("juros.py")) throw new Error("contexto sem a fonte do projeto");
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
  ok(`projeto "${proj.nome}" importado com consentimento (FTS5), turno com contexto do projeto e supervisão com juiz codex aprovando`);

  // 7. consulta direta (harness) com preset JSON estrito, pelas telas das Opções
  fila([{ kind: "ok", text: '{"ok": true}', cost: 0.002 }]);
  await win.getByTestId("abrir-opcoes").click();
  await win.locator('[data-testid="opcoes"] [data-tela="nova"]').click();
  await win.getByTestId("tarefa").fill("Gere um JSON com ok=true");
  await win.getByTestId("preset").selectOption("json-estrito");
  await win.getByTestId("enviar").click();
  await win.getByTestId("saida").waitFor({ timeout: 30000 });
  const res = await win.getByTestId("resultado").innerText();
  if (!res.includes("validado") || !res.includes("syntax")) throw new Error("resultado não validado: " + res.slice(0, 300));
  ok("consulta direta (JSON estrito) voltou validada");

  // 8. todas as telas (agora nas Opções) abrem contra o backend real sem erro; lacuna 19 na Visão geral
  const capturas = process.env.ALFRED_SMOKE_CAPTURAS;
  if (capturas) fs.mkdirSync(capturas, { recursive: true });
  const verificar = async (nome) => {
    await win.waitForTimeout(900);
    const txt = await win.locator(".moldura").innerText();
    if (/allowlist|remetente inválido|TypeError|undefined is not|rota .* não existe/.test(txt)) throw new Error(`tela ${nome} com erro: ${txt.slice(0, 400)}`);
    if (capturas) await win.screenshot({ path: path.join(capturas, `${nome}.png`) });
  };
  await win.getByTestId("abrir-opcoes").click();
  const telas = await win.locator('[data-testid="opcoes"] [data-tela]').evaluateAll((els) => els.map((e) => e.getAttribute("data-tela")));
  await win.getByTestId("opcoes-fechar").click();
  for (const t of telas) {
    await win.getByTestId("abrir-opcoes").click();
    await win.locator(`[data-testid="opcoes"] [data-tela="${t}"]`).click();
    await verificar(t);
    if (t === "visao") {
      const fb = await win.getByTestId("cartao-fallback").innerText();
      const kv = await win.locator(".moldura").innerText();
      if (fb.includes("disponível") && !fb.includes("indisponível") && /Modelo local \(fallback\)\s*indisponível/.test(kv))
        throw new Error("lacuna 19: fallback disponível com modelo local indisponível");
    }
  }
  await win.getByTestId(`proj-${proj.id}`).click();
  await verificar("projeto");
  await win.getByTestId(`conv-${conv1.id}`).click();
  await win.getByTestId("topo-detalhes").click();
  for (const a of ["contexto", "diff", "arquivos", "terminal"]) { await win.getByTestId(`aba-${a}`).click(); await verificar(`conversa-${a}`); }
  await win.getByTestId("topo-opcoes").click();
  await verificar("opcoes");
  await win.getByTestId("opcoes-fechar").click();
  ok(`${telas.length + 2} telas abriram sem erro pelas Opções (${telas.join(", ")}, projeto, conversa com 4 abas e Opções)`);

  // Limite explícito: bloqueio sem envio e continuação pelo mesmo fio.
  const idsLimite = new Set((await ponte("pedir", "GET", "/v1/conversas?projeto=*")).corpo.data.map((c) => c.id));
  await win.getByTestId("nova-conversa").click();
  const cidLimite = await esperar(async () => (await ponte("pedir", "GET", "/v1/conversas?projeto=*")).corpo.data.map((c) => c.id).find((id) => !idsLimite.has(id)), 10000);
  await ponte("pedir", "PUT", `/v1/conversas/${cidLimite}`, { destino: "claude", supervisora: { ligada: false, juiz: "auto", perfil: "padrao", modelo_juiz_local: null } });
  await esperar(async () => (await win.getByTestId("composer-destino").inputValue()) === "claude", 10000);
  fila([{ kind: "ok", text: "Primeira resposta do teste de limite." }]);
  await win.getByTestId("composer-texto").fill("Por que a lua brilha?");
  await win.getByTestId("composer-enviar").click();
  await esperar(async () => (await ponte("pedir", "GET", `/v1/conversas/${cidLimite}`)).corpo.turnos.some((t) => t.estado === "concluido"), 20000);
  await ponte("pedir", "PUT", `/v1/conversas/${cidLimite}`, { teto_usd: 0.0001 });
  await win.getByTestId("composer-texto").fill("E por que muda de fase?");
  await win.getByTestId("composer-enviar").click();
  await win.getByTestId("saida-continuar_limite-2").waitFor({ timeout: 15000 });
  const bloqueado = await win.getByTestId("aviso-2").innerText();
  if (!bloqueado.includes("limite") || bloqueado.includes("modelo não")) throw new Error("limite foi classificado incorretamente");
  const trabalhoBloqueado = await win.getByTestId("turno-2").innerText();
  if (!trabalhoBloqueado.toLowerCase().includes("não enviado") || trabalhoBloqueado.includes("Trabalhou por 0 ms")) throw new Error("turno bloqueado fingiu trabalho");
  for (const [n, destino] of [[3, "auto"], [4, "codex"], [5, "local"]]) {
    await win.getByTestId("composer-destino").selectOption(destino);
    await esperar(async () => (await ponte("pedir", "GET", `/v1/conversas/${cidLimite}`)).corpo.destino === destino, 10000);
    await win.getByTestId("composer-texto").fill(`Teste de limite ${destino}?`);
    await win.getByTestId("composer-enviar").click();
    await win.getByTestId(`aviso-${n}`).waitFor({ timeout: 15000 });
    const aviso = await win.getByTestId(`aviso-${n}`).innerText();
    if (aviso !== bloqueado) throw new Error(`mensagem de limite divergiu em ${destino}: ${aviso}`);
  }
  await win.getByTestId("composer-destino").selectOption("claude");
  await esperar(async () => (await ponte("pedir", "GET", `/v1/conversas/${cidLimite}`)).corpo.destino === "claude", 10000);
  fila([{ kind: "ok", text: "Continuação no mesmo fio." }]);
  await win.getByTestId("saida-continuar_limite-2").click();
  await esperar(async () => (await win.getByTestId("conversa").innerText()).includes("Continuação no mesmo fio."), 20000);
  ok("limite de conversa explicado e removido inline; continuação respondeu no mesmo fio");

  // Handoff estruturado não abre detalhes como erro; erro independente continua visível.
  const simularHandoff = async (causa, outraFalha, permissao) => {
    const passos = outraFalha ? [{ n: 1, tipo: "comando", descricao: "verificação", estado: "falhou", falha: true }] : [];
    passos.push({ n: 2, tipo: "navegar", descricao: "ação pessoal", estado: "aguardando", falha: true });
    const trabalho = { causa_erro: causa, retomada: { falha: causa, passo: 2 }, passos_log: passos };
    execFileSync("python3", ["-c", "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute('UPDATE turnos SET estado=?, trabalho=? WHERE conversa_id=? AND n=1',('falhou',sys.argv[3],sys.argv[2])); c.commit(); c.close()", path.join(tmp, "userdata", "alfred.db"), cidLimite, JSON.stringify(trabalho)]);
    await ponte("pedir", "PUT", `/v1/conversas/${cidLimite}`, { permitir_web_externa: permissao });
    await esperar(async () => await win.getByTestId("trabalho-1").getAttribute("data-causa") === causa &&
      await win.getByTestId("trabalho-1").getAttribute("data-falha") === (outraFalha ? "1" : "0"), 10000);
    if (!outraFalha && await win.getByTestId("trabalho-1").getAttribute("open") !== null) throw new Error("handoff abriu detalhes como erro");
  };
  await simularHandoff("login_necessario", false, true);
  await simularHandoff("captcha_detectado", true, false);
  await simularHandoff("captcha_detectado", false, true);
  ok("login e CAPTCHA mantêm detalhes fechados sem esconder falha independente");

  // Falha após o controle carregar: não afirmar que a permissão foi alterada.
  await win.getByTestId("topo-opcoes").click();
  const permissaoIncerta = win.getByTestId("op-web-externa");
  await esperar(() => permissaoIncerta.isEnabled(), 10000);
  const removida = await ponte("pedir", "DELETE", `/v1/conversas/${cidLimite}`);
  if (removida.status !== 200) throw new Error("não foi possível preparar falha de consentimento");
  await permissaoIncerta.evaluate((botao) => botao.click());
  await esperar(async () => /Não foi possível (confirmar|conferir) a permissão web/.test(await win.getByTestId("opcoes").innerText()), 10000);
  if (await permissaoIncerta.isEnabled()) throw new Error("controle permaneceu ativo com permissão incerta");
  await win.getByTestId("opcoes-fechar").click();
  ok("falha ao gravar consentimento informa estado incerto e desabilita o controle");

  // 9. fechar minimiza mantendo o sidecar
  const fechou = await ponte("esconder");
  if (fechou.visivel || saiu) throw new Error("janela não foi para a bandeja");
  const saude = await ponte("pedir", "GET", "/healthz");
  if (saude.status !== 200) throw new Error("sidecar caiu ao fechar a janela");
  ok("fechar a janela esconde e o sidecar continua respondendo");

  // 10. Sair encerra tudo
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
