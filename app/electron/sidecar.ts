// Supervisor do sidecar alfred: porta efêmera em 127.0.0.1, token gerado aqui,
// guardado com safeStorage e nunca entregue ao renderer.
import { spawn, ChildProcess } from "node:child_process";
import { randomBytes } from "node:crypto";
import { EventEmitter } from "node:events";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import path from "node:path";

export type EstadoSidecar = {
  fase: "parado" | "subindo" | "rodando" | "reiniciando" | "falhou";
  porta: number | null;
  versao: string | null;
  erro: string | null;
  reinicios: number;
  desde: number | null;
  comando: string;
};

export type Cofre = {
  disponivel(): boolean;
  cifrar(s: string): Buffer;
  decifrar(b: Buffer): string;
};

const VARS_PROPRIAS = [
  "ALFRED_TOKEN", "ALFRED_ADDR", "ALFRED_CONFIG_DIR", "ALFRED_HARNESS_ESTADO", "ALFRED_DB",
  "ALFRED_MEDIAS", "ALFRED_TOKEN_ARQUIVO", "ALFRED_ORIGENS", "ALFRED_MODO", "ALFRED_APP_VERSAO",
];

function portaLivre(): Promise<number> {
  return new Promise((ok, falha) => {
    const s = net.createServer();
    s.unref();
    s.on("error", falha);
    s.listen(0, "127.0.0.1", () => {
      const p = (s.address() as net.AddressInfo).port;
      s.close(() => ok(p));
    });
  });
}

function gravar0600(arquivo: string, dados: Buffer | string) {
  const tmp = `${arquivo}.${process.pid}.tmp`;
  fs.writeFileSync(tmp, dados, { mode: 0o600 });
  fs.renameSync(tmp, arquivo);
  fs.chmodSync(arquivo, 0o600);
}

/** Remove o token de qualquer texto antes de mostrar ou registrar. */
export function semToken(texto: string, token: string | null): string {
  let t = texto;
  if (token) t = t.split(token).join("[token]");
  return t.replace(/(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}/g, "$1[token]")
    .replace(/(sk-[A-Za-z0-9_-]{4})[A-Za-z0-9_-]{8,}/g, "$1…");
}

export class Sidecar extends EventEmitter {
  estado: EstadoSidecar = { fase: "parado", porta: null, versao: null, erro: null, reinicios: 0, desde: null, comando: "" };
  private proc: ChildProcess | null = null;
  private token: string | null = null;
  private parando = false;
  private quedas: number[] = [];
  private log: string[] = [];
  private anunciou = false;

  constructor(
    private dados: string,
    private comando: () => { exe: string; args: string[]; cwd: string },
    private cofre: Cofre,
    private envExtra: () => Record<string, string>,
    private versaoApp: string = "",
  ) {
    super();
  }

  get pastas() {
    return {
      config: path.join(this.dados, "config"),
      harness: path.join(this.dados, "harness"),
      db: path.join(this.dados, "alfred.db"),
      backups: path.join(this.dados, "backups"),
    };
  }

  /** Token persistente cifrado com safeStorage; sem cofre, vale só nesta sessão. */
  private obterToken(): string {
    if (this.token) return this.token;
    const arq = path.join(this.dados, "token.bin");
    if (this.cofre.disponivel() && fs.existsSync(arq)) {
      try {
        const t = this.cofre.decifrar(fs.readFileSync(arq));
        if (/^[a-f0-9]{64}$/.test(t)) return (this.token = t);
      } catch {
        /* token ilegível: gera outro */
      }
    }
    const novo = randomBytes(32).toString("hex");
    if (this.cofre.disponivel()) gravar0600(arq, this.cofre.cifrar(novo));
    return (this.token = novo);
  }

  /** Só para o processo principal (proxy, SSE, copiar para a área de transferência). */
  tokenInterno(): string {
    return this.obterToken();
  }

  registro(): string[] {
    return this.log.slice(-200);
  }

  private anotar(linha: string) {
    const l = semToken(linha, this.token).slice(0, 2000);
    this.log.push(l);
    if (this.log.length > 500) this.log.splice(0, this.log.length - 500);
  }

  private mudar(p: Partial<EstadoSidecar>) {
    this.estado = { ...this.estado, ...p };
    this.emit("estado", this.estado);
  }

  async iniciar(): Promise<void> {
    if (this.proc) return;
    this.parando = false;
    for (const d of [this.dados, this.pastas.config, this.pastas.harness, this.pastas.backups]) {
      fs.mkdirSync(d, { recursive: true, mode: 0o700 });
      fs.chmodSync(d, 0o700);
    }
    const porta = await portaLivre();
    const { exe, args, cwd } = this.comando();
    this.mudar({ fase: "subindo", porta, erro: null, comando: [exe, ...args].join(" ") });
    const env: Record<string, string> = {};
    for (const [k, v] of Object.entries(process.env)) {
      if (v !== undefined && !VARS_PROPRIAS.includes(k) && !k.startsWith("ELECTRON_")) env[k] = v;
    }
    Object.assign(env, this.envExtra(), {
      ALFRED_TOKEN: this.obterToken(),
      ALFRED_ADDR: `127.0.0.1:${porta}`,
      ALFRED_CONFIG_DIR: this.pastas.config,
      ALFRED_HARNESS_ESTADO: this.pastas.harness,
      ALFRED_DB: this.pastas.db,
      ALFRED_MEDIAS: path.join(this.dados, "progresso.json"),
      ALFRED_TOKEN_ARQUIVO: path.join(this.pastas.config, "token"),
      PYTHONDONTWRITEBYTECODE: "1",
      PYTHONUNBUFFERED: "1",
      ALFRED_SAIR_SEM_STDIN: "1",
      // 2.3.4: a versão do app (fonte única: package.json) chega ao serviço, que a grava em cada turno
      ALFRED_APP_VERSAO: this.versaoApp,
    });
    const p = spawn(exe, args, { cwd, env, stdio: ["pipe", "pipe", "pipe"], detached: false });
    this.proc = p;
    p.stdin?.on("error", () => null);
    // O token só é enviado depois que o PRÓPRIO filho anunciar que abriu a porta:
    // outro processo local que disputasse a porta efêmera nunca recebe o token.
    this.anunciou = false;
    const linha = (l: string) => {
      this.anotar(l);
      if (this.proc !== p) return;
      if (l.includes(`no ar em http://127.0.0.1:${porta} `) || l.endsWith(`no ar em http://127.0.0.1:${porta}`)) this.anunciou = true;
      else if (l.includes(`127.0.0.1:${porta} já está em uso`) || l.includes(`127.0.0.1:${porta} indisponível`)) p.kill("SIGTERM");
    };
    p.stdout?.on("data", (b) => String(b).split("\n").filter(Boolean).forEach(linha));
    p.stderr?.on("data", (b) => String(b).split("\n").filter(Boolean).forEach(linha));
    p.on("error", (e) => {
      this.anotar(`falha ao iniciar: ${e.message}`);
      this.mudar({ fase: "falhou", erro: `não foi possível iniciar o alfred: ${e.message}` });
    });
    p.on("exit", (code, sinal) => {
      this.proc = null;
      this.anotar(`alfred saiu (código ${code}, sinal ${sinal})`);
      if (this.parando) {
        this.mudar({ fase: "parado", porta: null, desde: null });
        return;
      }
      const agora = Date.now();
      this.quedas = this.quedas.filter((t) => agora - t < 60_000);
      this.quedas.push(agora);
      if (this.quedas.length > 4) {
        this.mudar({ fase: "falhou", porta: null, erro: "o alfred caiu 5 vezes em 1 minuto; veja o Diagnóstico" });
        return;
      }
      this.mudar({ fase: "reiniciando", porta: null, reinicios: this.estado.reinicios + 1 });
      this.emit("reiniciado", { motivo: "queda" });
      setTimeout(() => this.iniciar().catch((e) => this.mudar({ fase: "falhou", erro: String(e) })), 1000 * this.quedas.length);
    });
    try {
      const saude = await this.esperarSaude(porta, 30_000);
      this.mudar({ fase: "rodando", versao: saude.versao ?? null, desde: Date.now() });
    } catch (e) {
      if (this.proc === p) {
        this.mudar({ fase: "falhou", erro: `o alfred não respondeu: ${(e as Error).message}` });
      }
    }
  }

  private async esperarSaude(porta: number, prazo: number): Promise<any> {
    const fim = Date.now() + prazo;
    while (Date.now() < fim) {
      if (!this.proc) throw new Error("processo terminou");
      if (!this.anunciou) {
        await new Promise((ok) => setTimeout(ok, 100));
        continue;
      }
      try {
        const r = await this.pedir("GET", "/healthz", undefined, porta, 2000);
        if (r.status === 200 && r.corpo?.ok) return r.corpo;
      } catch {
        /* ainda subindo */
      }
      await new Promise((ok) => setTimeout(ok, 250));
    }
    throw new Error("tempo esgotado");
  }

  async parar(prazo = 6000): Promise<void> {
    const p = this.proc;
    this.parando = true;
    if (!p) {
      this.mudar({ fase: "parado", porta: null });
      return;
    }
    await new Promise<void>((ok) => {
      const t = setTimeout(() => {
        try {
          p.kill("SIGKILL");
        } catch {
          /* já saiu */
        }
      }, prazo);
      p.once("exit", () => {
        clearTimeout(t);
        ok();
      });
      p.kill("SIGTERM");
    });
  }

  async reiniciar(): Promise<void> {
    await this.parar();
    this.emit("reiniciado", { motivo: "pedido" });
    await this.iniciar();
  }

  rodando() {
    return this.estado.fase === "rodando" && this.estado.porta !== null;
  }

  pedir(metodo: string, rota: string, corpo?: unknown, porta?: number, prazo = 0):
    Promise<{ status: number; corpo: any }> {
    const p = porta ?? this.estado.porta;
    if (!p) return Promise.reject(new Error("alfred fora do ar"));
    const dados = corpo === undefined ? undefined : Buffer.from(JSON.stringify(corpo));
    return new Promise((ok, falha) => {
      const req = http.request({
        host: "127.0.0.1", port: p, path: rota, method: metodo,
        headers: {
          Host: `127.0.0.1:${p}`,
          Authorization: `Bearer ${this.obterToken()}`,
          ...(dados ? { "Content-Type": "application/json", "Content-Length": dados.length } : {}),
        },
      }, (res) => {
        const partes: Buffer[] = [];
        let total = 0;
        res.on("data", (b: Buffer) => {
          total += b.length;
          if (total > 32 * 1024 * 1024) req.destroy(new Error("resposta grande demais"));
          else partes.push(b);
        });
        res.on("end", () => {
          const txt = Buffer.concat(partes).toString("utf8");
          let j: any = null;
          try {
            j = txt ? JSON.parse(txt) : null;
          } catch {
            j = { error: { message: semToken(txt.slice(0, 500), this.token), type: "resposta_invalida" } };
          }
          ok({ status: res.statusCode ?? 0, corpo: j });
        });
      });
      req.on("error", (e) => falha(new Error(semToken(e.message, this.token))));
      if (prazo) req.setTimeout(prazo, () => req.destroy(new Error("tempo esgotado")));
      if (dados) req.write(dados);
      req.end();
    });
  }

  /** SSE: devolve função para encerrar. Reconecta sozinho. */
  assinarEventos(aoEvento: (tipo: string, dados: any) => void): () => void {
    let ativo = true;
    let req: http.ClientRequest | null = null;
    const conectar = () => {
      if (!ativo) return;
      if (!this.rodando()) {
        setTimeout(conectar, 1000);
        return;
      }
      const porta = this.estado.porta!;
      req = http.get({
        host: "127.0.0.1", port: porta, path: "/v1/eventos",
        headers: { Host: `127.0.0.1:${porta}`, Authorization: `Bearer ${this.obterToken()}`, Accept: "text/event-stream" },
      }, (res) => {
        if (res.statusCode !== 200) {
          res.resume();
          setTimeout(conectar, 2000);
          return;
        }
        let buf = "";
        res.setEncoding("utf8");
        res.on("data", (c: string) => {
          buf += c;
          let i: number;
          while ((i = buf.indexOf("\n\n")) >= 0) {
            const bloco = buf.slice(0, i);
            buf = buf.slice(i + 2);
            let tipo = "";
            let dados = "";
            for (const l of bloco.split("\n")) {
              if (l.startsWith("event: ")) tipo = l.slice(7);
              else if (l.startsWith("data: ")) dados += l.slice(6);
            }
            if (tipo) {
              try {
                aoEvento(tipo, JSON.parse(dados || "null"));
              } catch {
                /* evento malformado: ignora */
              }
            }
          }
        });
        res.on("end", () => setTimeout(conectar, 1000));
        res.on("error", () => setTimeout(conectar, 1000));
      });
      req.on("error", () => setTimeout(conectar, 2000));
    };
    conectar();
    return () => {
      ativo = false;
      req?.destroy();
    };
  }
}
