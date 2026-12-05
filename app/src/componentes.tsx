import { ReactNode, useEffect } from "react";
import { ponte } from "./api";
import { useAlfred } from "./contexto";

export function Cartao({ titulo, children, acoes, id, classe }: { titulo?: ReactNode; children: ReactNode; acoes?: ReactNode; id?: string; classe?: string }) {
  return (
    <section className={`cartao ${classe ?? ""}`} data-testid={id}>
      {(titulo || acoes) && (
        <header className="cartao-cab">
          {titulo && <h3>{titulo}</h3>}
          {acoes && <div className="acoes">{acoes}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

export function Selo({ tipo = "neutro", children, titulo }: { tipo?: "ok" | "erro" | "aviso" | "neutro" | "info"; children: ReactNode; titulo?: string }) {
  return <span className={`selo selo-${tipo}`} title={titulo}>{children}</span>;
}

export function Faixa({ tipo = "aviso", children }: { tipo?: "aviso" | "erro" | "info" | "ok"; children: ReactNode }) {
  return <div className={`faixa faixa-${tipo}`} role={tipo === "erro" ? "alert" : "status"}>{children}</div>;
}

export function Vazio({ children }: { children: ReactNode }) {
  return <div className="vazio">{children}</div>;
}

export function Carregando({ texto = "Carregando…" }: { texto?: string }) {
  return <div className="carregando" aria-busy="true"><span className="girando" /> {texto}</div>;
}

export function Erro({ erro, tentar }: { erro: string | null; tentar?: () => void }) {
  if (!erro) return null;
  return (
    <Faixa tipo="erro">
      {erro} {tentar && <button className="link" onClick={tentar}>tentar de novo</button>}
    </Faixa>
  );
}

export function Pagina({ titulo, sub, acoes, children }: { titulo: string; sub?: ReactNode; acoes?: ReactNode; children: ReactNode }) {
  return (
    <div className="pagina">
      <header className="pagina-cab" style={titulo ? undefined : { display: "none" }}>
        <div>
          <h1>{titulo}</h1>
          {sub && <p className="sub">{sub}</p>}
        </div>
        {acoes && <div className="acoes">{acoes}</div>}
      </header>
      {children}
    </div>
  );
}

export function Modal({ titulo, aberto, fechar, children, rodape }: { titulo: string; aberto: boolean; fechar: () => void; children: ReactNode; rodape?: ReactNode }) {
  useEffect(() => {
    if (!aberto) return;
    const f = (e: KeyboardEvent) => e.key === "Escape" && fechar();
    window.addEventListener("keydown", f);
    return () => window.removeEventListener("keydown", f);
  }, [aberto, fechar]);
  if (!aberto) return null;
  return (
    <div className="modal-fundo" onMouseDown={(e) => e.target === e.currentTarget && fechar()}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={titulo}>
        <header><h2>{titulo}</h2><button className="fechar" onClick={fechar} aria-label="Fechar">×</button></header>
        <div className="modal-corpo">{children}</div>
        {rodape && <footer>{rodape}</footer>}
      </div>
    </div>
  );
}

export function Copiar({ texto, rotulo = "Copiar" }: { texto: string; rotulo?: string }) {
  const { aviso } = useAlfred();
  return (
    <button className="sec pequeno" onClick={async () => {
      await ponte().copiar(texto);
      aviso("Copiado para a área de transferência");
    }}>{rotulo}</button>
  );
}

export function Comando({ texto }: { texto: string }) {
  return (
    <div className="comando">
      <code>{texto}</code>
      <Copiar texto={texto} />
    </div>
  );
}

export function Kv({ itens }: { itens: [ReactNode, ReactNode][] }) {
  return (
    <dl className="kv">
      {itens.map(([k, v], i) => (
        <div key={i}><dt>{k}</dt><dd>{v ?? "—"}</dd></div>
      ))}
    </dl>
  );
}

export function Json({ valor }: { valor: unknown }) {
  return <pre className="json">{typeof valor === "string" ? valor : JSON.stringify(valor, null, 2)}</pre>;
}

export function OkNao({ ok, sim = "ok", nao = "falta" }: { ok: boolean | null | undefined; sim?: string; nao?: string }) {
  if (ok === null || ok === undefined) return <Selo tipo="neutro">desconhecido</Selo>;
  return ok ? <Selo tipo="ok">{sim}</Selo> : <Selo tipo="erro">{nao}</Selo>;
}

/** Logo do Alfred (docs/logo.svg preservado, copiado para public/ pelo build/icones.mjs). */
export function Logo({ tamanho = 28, rotulo = "Alfred" }: { tamanho?: number; rotulo?: string }) {
  return <img className="logo" src="/logo.svg" width={tamanho} height={tamanho} alt={rotulo} data-testid="logo" />;
}

/** Bolinha de estado da conversa: rodando, aguardando decisão/aprovação, concluída. */
export function Estado({ estado }: { estado?: string }) {
  const rot: Record<string, string> = { rodando: "rodando", aguardando: "aguardando decisão", concluida: "concluída", ociosa: "sem turnos" };
  return <span className={`estado estado-${estado ?? "ociosa"}`} title={rot[estado ?? "ociosa"] ?? estado} aria-label={rot[estado ?? "ociosa"] ?? estado} />;
}
