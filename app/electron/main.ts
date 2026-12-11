// Processo principal do Alfred: janela segura, sidecar supervisionado, proxy IPC
// com allowlist, SSE -> bandeja/notificações, backup/restauração e atualização.
import {
  app, BrowserWindow, clipboard, dialog, ipcMain, IpcMainInvokeEvent, Menu, nativeImage,
  Notification, protocol, safeStorage, session, shell, Tray,
} from "electron";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { autoUpdater } from "electron-updater";
import { LIMITE_CORPO, permitido } from "./allowlist";
import { Sidecar } from "./sidecar";
import { avisoSaida, HandoffsNavegador } from "./navegador-eventos";

const TESTE = process.env.ALFRED_APP_TESTE === "1";
const ESCONDIDO = TESTE || process.argv.includes("--hidden");
if (process.env.ALFRED_APP_USERDATA) app.setPath("userData", path.resolve(process.env.ALFRED_APP_USERDATA));
const DADOS = app.getPath("userData");
const ORIGEM = "app://alfred";
const CHAVES_API = ["ALFRED_ANTHROPIC_KEY", "ALFRED_OPENAI_KEY", "ALFRED_OPENROUTER_KEY", "HARNESS_BRIDGE_AUTH_SECRET"];
const TIPOS: Record<string, string> = {
  ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2", ".json": "application/json",
};
const RE_BACKUP = /^[A-Za-z0-9._-]{1,100}\.db$/;

protocol.registerSchemesAsPrivileged([
  { scheme: "app", privileges: { standard: true, secure: true, supportFetchAPI: false, corsEnabled: false } },
]);

if (!app.requestSingleInstanceLock()) {
  app.exit(0);
}
app.disableHardwareAcceleration();

let janela: BrowserWindow | null = null;
let bandeja: Tray | null = null;
let saindo = false;
let pararEventos: (() => void) | null = null;
let decisoesPendentes = 0;
let aprovacoesPendentes = 0;
const handoffsNavegador = new HandoffsNavegador();
const notificacoes: { tipo: string; titulo: string; em: number }[] = [];
let atualizacao: { estado: string; versao?: string; erro?: string; progresso?: number } = { estado: "desligada" };
let instalarAoSair: (() => void) | null = null;

// ---------------------------------------------------------------- cofre e chaves
const cofre = {
  disponivel: () => safeStorage.isEncryptionAvailable(),
  cifrar: (s: string) => safeStorage.encryptString(s),
  decifrar: (b: Buffer) => safeStorage.decryptString(b),
};

function lerChaves(): Record<string, string> {
  const arq = path.join(DADOS, "chaves.bin");
  if (!cofre.disponivel() || !fs.existsSync(arq)) return {};
  try {
    const d = JSON.parse(cofre.decifrar(fs.readFileSync(arq)));
    return Object.fromEntries(Object.entries(d).filter(([k, v]) => CHAVES_API.includes(k) && typeof v === "string")) as
      Record<string, string>;
  } catch {
    return {};
  }
}

function gravarChaves(c: Record<string, string>) {
  const arq = path.join(DADOS, "chaves.bin");
  fs.writeFileSync(arq + ".tmp", cofre.cifrar(JSON.stringify(c)), { mode: 0o600 });
  fs.renameSync(arq + ".tmp", arq);
}

// ---------------------------------------------------------------- sidecar
function comandoSidecar() {
  const exe = process.env.ALFRED_APP_SIDECAR;
  if (exe) return { exe, args: [], cwd: path.dirname(exe) };
  if (app.isPackaged) {
    const dir = path.join(process.resourcesPath, "sidecar", "alfred-sidecar");
    return { exe: path.join(dir, "alfred-sidecar"), args: [], cwd: dir };
  }
  const raiz = path.resolve(app.getAppPath(), "..");
  return { exe: process.env.ALFRED_APP_PYTHON || "python3", args: ["-u", path.join(raiz, "backend", "alfred.py")], cwd: raiz };
}

const sidecar = new Sidecar(DADOS, comandoSidecar, cofre, lerChaves, app.getVersion());

function enviar(canal: string, dados: unknown) {
  if (janela && !janela.isDestroyed()) janela.webContents.send(canal, dados);
}

function notificar(tipo: string, titulo: string, corpo: string, destino?: string) {
  notificacoes.push({ tipo, titulo, em: Date.now() });
  if (notificacoes.length > 50) notificacoes.shift();
  if (TESTE || !Notification.isSupported()) return;
  if (janela?.isVisible() && janela.isFocused()) return;
  const n = new Notification({ title: titulo, body: corpo, silent: false });
  n.on("click", () => mostrar(destino ?? (tipo === "decisao_nova" ? "decisoes" : tipo === "ticket_pronto" ? "jobs" : undefined)));
  n.show();
}

async function atualizarDecisoes() {
  try {
    const r = await sidecar.pedir("GET", "/v1/harness/decisoes", undefined, undefined, 5000);
    if (r.status === 200) decisoesPendentes = (r.corpo?.data ?? []).length;
    const a = await sidecar.pedir("GET", "/v1/aprovacoes", undefined, undefined, 5000);
    if (a.status === 200) aprovacoesPendentes = (a.corpo?.data ?? []).length;
  } catch {
    /* fora do ar */
  }
  montarBandeja();
}

function aoEvento(tipo: string, dados: any) {
  if (tipo === "navegador") {
    const evento = handoffsNavegador.atualizar(dados);
    if (!evento) return;
    enviar("app:evento", { tipo, dados });
    if (evento.novo) notificar(tipo, "Alfred: navegador precisa de atenção",
      "Abra a conversa para continuar.", `conversa:${evento.conversa}`);
    if (evento.alterado) montarBandeja();
    return;
  }
  enviar("app:evento", { tipo, dados });
  if (tipo === "decisao_nova") {
    notificar(tipo, "Alfred: decisão pendente", "Um provedor recusou. Escolha o que fazer na Caixa de decisões.");
    atualizarDecisoes();
  } else if (tipo === "aprovacao" && dados?.estado === "pendente") {
    notificar(tipo, "Alfred: aprovação pendente", "Uma ação do agente espera sua aprovação na conversa.",
      typeof dados?.conversa_id === "string" ? `conversa:${dados.conversa_id}` : undefined);
    atualizarDecisoes();
  } else if (tipo === "aprovacao") {
    atualizarDecisoes();
  } else if (tipo === "turno" && (dados?.estado === "concluido" || dados?.estado === "falhou")) {
    notificar(tipo, dados.estado === "concluido" ? "Alfred: turno concluído" : "Alfred: turno falhou",
      "Abra a conversa para ver o resultado.", typeof dados?.conversa_id === "string" ? `conversa:${dados.conversa_id}` : undefined);
  } else if (tipo === "ticket_pronto") {
    notificar(tipo, "Alfred: consulta pronta", dados?.ok ? "O trabalho terminou." : "O trabalho terminou com erro.");
  } else if (tipo === "orcamento_alerta") {
    const lim = Number(dados?.limiar ?? 0);
    notificar(tipo, `Alfred: orçamento diário em ${lim}%`,
      lim >= 100 ? "Novas chamadas estão bloqueadas até aumentar o teto." : "Perto do teto diário.");
  }
}

sidecar.on("estado", (e) => {
  enviar("app:sidecar", e);
  montarBandeja();
});
sidecar.on("reiniciado", (d) => {
  handoffsNavegador.limpar();
  montarBandeja();
  enviar("app:evento", { tipo: "sidecar_reiniciado", dados: d });
  if (d?.motivo === "queda") notificar("sidecar_reiniciado", "Alfred reiniciado", "O serviço local caiu e foi reiniciado.");
});

async function jobsAtivos(): Promise<number> {
  try {
    const r = await sidecar.pedir("GET", "/v1/jobs", undefined, undefined, 5000);
    const t = await sidecar.pedir("GET", "/v1/turnos?estado=executando", undefined, undefined, 5000);
    return (r.corpo?.data ?? []).filter((j: any) => j.status === "executando").length + (t.corpo?.data ?? []).length;
  } catch {
    return 0;
  }
}

// ---------------------------------------------------------------- janela e bandeja
// G39: ícones gerados de docs/logo.svg (build/icones.mjs), sem redesenho.
function pastaIcones() {
  return app.isPackaged ? path.join(process.resourcesPath, "icons") : path.join(app.getAppPath(), "build", "icons");
}
function icone() {
  const base = app.isPackaged ? process.resourcesPath : path.join(app.getAppPath(), "build");
  const p = path.join(base, "icon.png");
  return fs.existsSync(p) ? nativeImage.createFromPath(p) : nativeImage.createEmpty();
}
// 2.3.2: ícone da JANELA (barra de tarefas/dock no X11). O Chromium não publica _NET_WM_ICON acima de 128 px
// (com o icon.png de 512 a propriedade ficava vazia e o GNOME mostrava a engrenagem genérica).
function iconeJanela() {
  const p = path.join(pastaIcones(), "128x128.png");
  return fs.existsSync(p) ? nativeImage.createFromPath(p) : icone().resize({ width: 128, height: 128 });
}
function iconeBandeja() {
  // 2.2.0: silhueta branca do ícone (build/bandeja, gerada de docs/logo.svg); sem ela, cai no ícone colorido
  const pasta = app.isPackaged ? path.join(process.resourcesPath, "bandeja") : path.join(app.getAppPath(), "build", "bandeja");
  const i22 = path.join(pasta, "22x22.png");
  if (!fs.existsSync(i22)) return icone().resize({ width: 22, height: 22 });
  const img = nativeImage.createFromPath(i22);
  const i44 = path.join(pasta, "44x44.png");
  if (fs.existsSync(i44)) img.addRepresentation({ scaleFactor: 2, buffer: fs.readFileSync(i44) });
  return img;
}

function mostrar(tela?: string) {
  if (!janela) criarJanela();
  if (!TESTE) janela!.show();
  janela!.focus();
  if (tela) enviar("app:navegar", tela);
}

function montarBandeja() {
  if (!bandeja) return;
  const e = sidecar.estado;
  const status = e.fase === "rodando" ? "rodando" : e.fase;
  bandeja.setToolTip(`Alfred — ${status}${decisoesPendentes ? ` · ${decisoesPendentes} decisão(ões)` : ""}` +
    `${aprovacoesPendentes ? ` · ${aprovacoesPendentes} aprovação(ões)` : ""}` +
    `${handoffsNavegador.quantidade ? ` · ${handoffsNavegador.quantidade} navegador(es)` : ""}`);
  bandeja.setContextMenu(Menu.buildFromTemplate([
    { label: "Abrir Alfred", click: () => mostrar() },
    { label: `Decisões pendentes: ${decisoesPendentes}`, click: () => mostrar("decisoes") },
    { label: `Aprovações pendentes: ${aprovacoesPendentes}`, click: () => mostrar("decisoes") },
    { label: `Navegadores aguardando: ${handoffsNavegador.quantidade}`, enabled: handoffsNavegador.quantidade > 0,
      click: () => { const id = handoffsNavegador.primeira; if (id) mostrar(`conversa:${id}`); } },
    { label: `Serviço local: ${status}`, enabled: false },
    { type: "separator" },
    { label: "Sair", click: () => sairComAviso() },
  ]));
}

function criarJanela() {
  janela = new BrowserWindow({
    width: 1280, height: 820, minWidth: 960, minHeight: 600, show: false, title: "Alfred", icon: iconeJanela(),
    backgroundColor: "#0b0b0c",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true, sandbox: true, nodeIntegration: false, webSecurity: true,
      allowRunningInsecureContent: false, spellcheck: false, devTools: !app.isPackaged || TESTE,
    },
  });
  janela.removeMenu();
  janela.on("close", (ev) => {
    if (!saindo) {
      ev.preventDefault();
      janela?.hide();
    }
  });
  janela.once("ready-to-show", () => {
    if (!ESCONDIDO) janela?.show();
  });
  janela.loadURL(`${ORIGEM}/index.html`);
}

async function sair(forcar: boolean): Promise<{ ok: boolean; jobs?: number; handoffs?: number }> {
  const n = await jobsAtivos();
  const handoffs = handoffsNavegador.quantidade;
  if ((n > 0 || handoffs > 0) && !forcar) return { ok: false, jobs: n, handoffs };
  saindo = true;
  pararEventos?.();
  await sidecar.parar();
  bandeja?.destroy();
  if (instalarAoSair) instalarAoSair(); // atualização baixada e conferida: aplica ao sair
  else app.exit(0);
  return { ok: true };
}

async function sairComAviso() {
  const n = await jobsAtivos();
  const aviso = avisoSaida(n, handoffsNavegador.quantidade);
  if (aviso) {
    const r = await dialog.showMessageBox({
      type: "warning", buttons: ["Cancelar", "Sair mesmo assim"], defaultId: 0, cancelId: 0,
      ...aviso,
    });
    if (r.response !== 1) return;
  }
  await sair(true);
}

// ---------------------------------------------------------------- autostart
const ARQ_AUTOSTART = path.join(process.env.XDG_CONFIG_HOME || path.join(os.homedir(), ".config"), "autostart",
  "alfred.desktop");

function autostart(ligar?: boolean): boolean {
  if (typeof ligar === "boolean") {
    if (ligar) {
      const exe = process.env.APPIMAGE || process.execPath;
      fs.mkdirSync(path.dirname(ARQ_AUTOSTART), { recursive: true });
      fs.writeFileSync(ARQ_AUTOSTART, ["[Desktop Entry]", "Type=Application", "Name=Alfred",
        `Exec="${exe.replace(/"/g, "")}" --hidden`, "X-GNOME-Autostart-enabled=true", "Terminal=false", ""].join("\n"),
        { mode: 0o644 });
    } else if (fs.existsSync(ARQ_AUTOSTART)) {
      fs.unlinkSync(ARQ_AUTOSTART);
    }
  }
  return fs.existsSync(ARQ_AUTOSTART);
}

// ---------------------------------------------------------------- backup e restauração
async function restaurar(arquivo: string, forcar: boolean) {
  if (!RE_BACKUP.test(arquivo)) throw new Error("nome de backup inválido");
  const origem = path.join(sidecar.pastas.backups, arquivo);
  if (path.dirname(origem) !== sidecar.pastas.backups || !fs.existsSync(origem)) throw new Error("backup não existe");
  if (fs.readFileSync(origem).subarray(0, 16).toString("latin1") !== "SQLite format 3\u0000") {
    throw new Error("o arquivo não é um banco SQLite");
  }
  const n = await jobsAtivos();
  if (n > 0 && !forcar) return { ok: false, jobs: n };
  await sidecar.parar();
  const db = sidecar.pastas.db;
  const carimbo = new Date().toISOString().replace(/[:.]/g, "").slice(0, 15);
  let seguranca: string | null = null;
  if (fs.existsSync(db)) {
    seguranca = path.join(sidecar.pastas.backups, `antes-de-restaurar-${carimbo}.db`);
    fs.copyFileSync(db, seguranca);
    fs.chmodSync(seguranca, 0o600);
  }
  for (const suf of ["-wal", "-shm"]) if (fs.existsSync(db + suf)) fs.unlinkSync(db + suf);
  fs.copyFileSync(origem, db);
  fs.chmodSync(db, 0o600);
  await sidecar.iniciar();
  return { ok: true, seguranca: seguranca ? path.basename(seguranca) : null };
}

async function importarBackup() {
  const r = await dialog.showOpenDialog({ title: "Importar backup do Alfred", properties: ["openFile"],
    filters: [{ name: "SQLite", extensions: ["db", "sqlite", "sqlite3"] }] });
  if (r.canceled || !r.filePaths[0]) return { ok: false };
  const f = r.filePaths[0];
  const cab = Buffer.alloc(16);
  const fd = fs.openSync(f, "r");
  fs.readSync(fd, cab, 0, 16, 0);
  fs.closeSync(fd);
  if (cab.toString("latin1") !== "SQLite format 3\u0000") throw new Error("o arquivo não é um banco SQLite");
  const nome = `importado-${new Date().toISOString().replace(/[:.]/g, "").slice(0, 15)}.db`;
  const destino = path.join(sidecar.pastas.backups, nome);
  fs.copyFileSync(f, destino);
  fs.chmodSync(destino, 0o600);
  return { ok: true, arquivo: nome };
}

// ---------------------------------------------------------------- atualização
async function configurarAtualizacao() {
  if (!app.isPackaged || process.env.ALFRED_APP_SEM_ATUALIZACAO === "1") return;
  if (!process.env.APPIMAGE) {
    atualizacao = { estado: "manual", erro: "instalação .deb: atualize baixando o pacote novo da página de releases" };
    return;
  }
  autoUpdater.autoDownload = true;
  autoUpdater.autoInstallOnAppQuit = true;
  autoUpdater.allowDowngrade = false;
  autoUpdater.allowPrerelease = false;
  // Feed alternativo só para teste; fora do loopback, só HTTPS. O padrão é a release do GitHub (HTTPS).
  const feed = process.env.ALFRED_APP_UPDATE_URL;
  if (feed && TESTE) {
    const u = new URL(feed);
    const loopback = ["127.0.0.1", "localhost", "[::1]"].includes(u.hostname);
    if (u.protocol !== "https:" && !(u.protocol === "http:" && loopback)) throw new Error("feed de atualização precisa ser HTTPS");
    autoUpdater.setFeedURL({ provider: "generic", url: feed });
  }
  const registro = path.join(DADOS, "atualizacao.log");
  const mudar = (a: typeof atualizacao) => {
    atualizacao = a;
    enviar("app:atualizacao", a);
    try {
      fs.appendFileSync(registro, `${new Date().toISOString()} ${app.getVersion()} ${JSON.stringify(a)}\n`, { mode: 0o600 });
    } catch {
      /* registro é só diagnóstico */
    }
  };
  autoUpdater.on("checking-for-update", () => mudar({ estado: "verificando" }));
  autoUpdater.on("update-not-available", () => mudar({ estado: "atual" }));
  autoUpdater.on("update-available", (i) => mudar({ estado: "baixando", versao: i.version }));
  autoUpdater.on("download-progress", (p) => mudar({ ...atualizacao, estado: "baixando", progresso: Math.round(p.percent) }));
  autoUpdater.on("update-downloaded", (i) => {
    instalarAoSair = () => autoUpdater.quitAndInstall(true, false);
    mudar({ estado: "pronta", versao: i.version });
    notificar("atualizacao", "Alfred: atualização pronta", `Versão ${i.version} será aplicada ao reiniciar.`);
  });
  autoUpdater.on("error", (e) => mudar({ estado: "erro", erro: String(e?.message || e).slice(0, 300) }));
  ipcMain.removeHandler("app:atualizacao:instalar");
  ipcMain.handle("app:atualizacao:instalar", async (e) => {
    if (!remetenteValido(e)) throw new Error("remetente inválido");
    if (atualizacao.estado !== "pronta") return { ok: false };
    saindo = true;
    pararEventos?.();
    await sidecar.parar();
    autoUpdater.quitAndInstall(true, true);
    return { ok: true };
  });
  ipcMain.removeHandler("app:atualizacao:verificar");
  ipcMain.handle("app:atualizacao:verificar", async (e) => {
    if (!remetenteValido(e)) throw new Error("remetente inválido");
    await autoUpdater.checkForUpdates().catch(() => null);
    return atualizacao;
  });
  setTimeout(() => autoUpdater.checkForUpdates().catch(() => null), 5000);
}

// ---------------------------------------------------------------- IPC
const linksAbertos: string[] = [];  // modo de teste: o smoke confere o que teria aberto no navegador
function linkSeguro(url: unknown): string | null {
  if (typeof url !== "string" || url.length > 2048) return null;
  try {
    const u = new URL(url);
    if (!["http:", "https:", "mailto:"].includes(u.protocol)) return null;
    if (u.username || u.password) return null;
    return u.toString();
  } catch {
    return null;
  }
}

function remetenteValido(e: IpcMainInvokeEvent): boolean {
  const url = e.senderFrame?.url ?? "";
  return !!janela && e.sender === janela.webContents && e.senderFrame === janela.webContents.mainFrame &&
    url.startsWith(`${ORIGEM}/`);
}

function tratar(canal: string, f: (...a: any[]) => any) {
  ipcMain.handle(canal, async (e, ...a) => {
    if (!remetenteValido(e)) throw new Error("remetente inválido");
    return f(...a);
  });
}

function registrarIpc() {
  tratar("alfred:pedir", async (metodo: unknown, rota: unknown, corpo: unknown) => {
    const alvo = permitido(metodo, rota);
    if (!alvo) return { status: 403, corpo: { error: { message: "rota fora da allowlist do app", type: "permission_error" } } };
    if (corpo !== undefined && corpo !== null) {
      const tam = Buffer.byteLength(JSON.stringify(corpo));
      if (tam > LIMITE_CORPO) return { status: 413, corpo: { error: { message: "pedido grande demais", type: "invalid_request_error" } } };
    }
    if (!sidecar.rodando()) {
      return { status: 0, corpo: { error: { message: sidecar.estado.erro || "o serviço local não está rodando", type: "conexao" } } };
    }
    try {
      return await sidecar.pedir(metodo as string, alvo, corpo ?? undefined);
    } catch (err) {
      return { status: 0, corpo: { error: { message: (err as Error).message, type: "conexao" } } };
    }
  });
  tratar("app:estado", async () => {
    const chaves = lerChaves();
    return {
      sidecar: sidecar.estado,
      versao: app.getVersion(),
      dados: DADOS,
      empacotado: app.isPackaged,
      teste: TESTE,
      ...(TESTE ? { links_abertos: [...linksAbertos] } : {}),
      cofre: cofre.disponivel(),
      chaves: Object.fromEntries(CHAVES_API.map((k) => [k, !!chaves[k]])),
      autostart: autostart(),
      atualizacao,
      decisoes: decisoesPendentes,
      notificacoes: TESTE ? notificacoes : [],
    };
  });
  tratar("app:reiniciar", async (forcar: unknown) => {
    const n = await jobsAtivos();
    if (n > 0 && forcar !== true) return { ok: false, jobs: n };
    await sidecar.reiniciar();
    return { ok: sidecar.rodando() };
  });
  tratar("app:sair", async (forcar: unknown) => sair(forcar === true));
  tratar("app:esconder", async () => {
    janela?.close();
    return { ok: true, visivel: !!janela?.isVisible(), sidecar: sidecar.estado.fase };
  });
  tratar("app:token:copiar", async () => {
    // Confirmação nativa do processo principal: o renderer sozinho não consegue copiar o token.
    const r = await dialog.showMessageBox(janela!, {
      type: "warning", buttons: ["Cancelar", "Copiar token"], defaultId: 0, cancelId: 0,
      message: "Copiar o token do Alfred para a área de transferência?",
      detail: "Qualquer programa seu poderá ler a área de transferência nos próximos 30 segundos. Use só para configurar outro programa.",
    });
    if (r.response !== 1) return { ok: false, limpaEm: 0 };
    const t = sidecar.tokenInterno();
    clipboard.writeText(t);
    setTimeout(() => {
      if (clipboard.readText() === t) clipboard.clear();
    }, 30_000);
    return { ok: true, limpaEm: 30 };
  });
  tratar("app:endereco", async () => ({ porta: sidecar.estado.porta, base: sidecar.estado.porta ? `http://127.0.0.1:${sidecar.estado.porta}` : null }));
  tratar("app:chaves:definir", async (nome: unknown, valor: unknown) => {
    if (typeof nome !== "string" || !CHAVES_API.includes(nome)) throw new Error("chave desconhecida");
    if (typeof valor !== "string" || valor.length > 4096 || /[\r\n\0]/.test(valor)) throw new Error("valor inválido");
    if (!cofre.disponivel()) throw new Error("cofre do sistema indisponível: a chave não pode ser guardada com segurança");
    const c = lerChaves();
    if (valor) c[nome] = valor;
    else delete c[nome];
    gravarChaves(c);
    return { ok: true, reiniciar: true };
  });
  tratar("app:autostart", async (ligar: unknown) => ({ ligado: autostart(ligar === true) }));
  tratar("app:backup:restaurar", async (arquivo: unknown, forcar: unknown) => restaurar(String(arquivo), forcar === true));
  tratar("app:backup:importar", async () => importarBackup());
  tratar("app:backup:pasta", async () => {
    await shell.openPath(sidecar.pastas.backups);
    return { ok: true };
  });
  tratar("app:registro", async () => sidecar.registro());
  // Seletor nativo (anexar arquivo, definir diretórios): devolve só caminhos; o backend valida o resto.
  tratar("app:escolher", async (tipo: unknown) => {
    const dir = tipo === "diretorio";
    if (TESTE && process.env.ALFRED_APP_ESCOLHA_TESTE) return { ok: true, caminhos: [process.env.ALFRED_APP_ESCOLHA_TESTE] };
    if (!janela) return { ok: false, caminhos: [] };
    const r = await dialog.showOpenDialog(janela, {
      title: dir ? "Escolher diretório alvo" : "Anexar arquivo",
      properties: dir ? ["openDirectory"] : ["openFile", "multiSelections"],
    });
    return { ok: !r.canceled, caminhos: r.canceled ? [] : r.filePaths.slice(0, 20) };
  });
  tratar("app:copiar", async (texto: unknown) => {
    if (typeof texto !== "string" || texto.length > 200_000) throw new Error("texto inválido");
    clipboard.writeText(texto);
    return { ok: true };
  });
  // 2.3.2: link de uma resposta (conteúdo não confiável) abre no navegador do sistema; só http, https e mailto.
  // O renderer nunca navega (will-navigate barra) e nenhum esquema local (file:, javascript:...) é executado.
  tratar("app:abrirLink", async (url: unknown) => {
    const u = linkSeguro(url);
    if (!u) return { ok: false, erro: "link bloqueado: só http, https e mailto" };
    if (TESTE) linksAbertos.push(u);
    else await shell.openExternal(u);
    return { ok: true };
  });
  tratar("app:atualizacao:verificar", async () => atualizacao);
  tratar("app:atualizacao:instalar", async () => ({ ok: false }));
}

// ---------------------------------------------------------------- ciclo de vida
app.on("second-instance", () => mostrar());
app.on("window-all-closed", () => {
  /* fica na bandeja */
});
app.on("before-quit", () => {
  saindo = true;
});
app.on("web-contents-created", (_e, wc) => {
  wc.on("will-navigate", (ev, url) => {
    if (!url.startsWith(`${ORIGEM}/`)) ev.preventDefault();
  });
  wc.on("will-attach-webview", (ev) => ev.preventDefault());
  wc.setWindowOpenHandler(() => ({ action: "deny" }));
});

app.whenReady().then(async () => {
  Menu.setApplicationMenu(null);
  const raiz = path.join(__dirname, "..", "dist");
  protocol.handle("app", (req) => {
    const u = new URL(req.url);
    if (u.host !== "alfred") return new Response("não encontrado", { status: 404 });
    const rel = decodeURIComponent(u.pathname).replace(/^\/+/, "") || "index.html";
    const alvo = path.resolve(raiz, rel);
    if (!alvo.startsWith(raiz + path.sep) || !fs.existsSync(alvo)) return new Response("não encontrado", { status: 404 });
    const tipo = TIPOS[path.extname(alvo)] ?? "application/octet-stream";
    return new Response(fs.readFileSync(alvo), { status: 200, headers: { "Content-Type": tipo } });
  });
  session.defaultSession.setPermissionRequestHandler((_wc, _p, cb) => cb(false));
  session.defaultSession.setPermissionCheckHandler(() => false);
  session.defaultSession.webRequest.onBeforeRequest((det, cb) => {
    const ok = det.url.startsWith(`${ORIGEM}/`) || det.url.startsWith("devtools://") || det.url.startsWith("data:");
    cb({ cancel: !ok });
  });
  session.defaultSession.webRequest.onHeadersReceived((det, cb) => {
    cb({
      responseHeaders: {
        ...det.responseHeaders,
        "Content-Security-Policy": ["default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; " +
          "font-src 'self'; connect-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"],
        "X-Content-Type-Options": ["nosniff"],
      },
    });
  });
  registrarIpc();
  bandeja = new Tray(iconeBandeja());
  bandeja.on("click", () => mostrar());
  montarBandeja();
  criarJanela();
  await sidecar.iniciar().catch(() => null);
  pararEventos = sidecar.assinarEventos(aoEvento);
  sidecar.on("estado", (e) => {
    if (e.fase === "rodando") atualizarDecisoes();
  });
  atualizarDecisoes();
  configurarAtualizacao().catch((e) => {
    atualizacao = { estado: "erro", erro: String(e?.message || e).slice(0, 300) };
  });
});

process.on("SIGTERM", () => {
  sair(true).catch(() => app.exit(0));
});
