// Sobre: logo preservado, versão, onde ficam os dados e o que nunca acontece.
import { useAlfred } from "../contexto";
import { Cartao, Faixa, Logo } from "../componentes";

// O serviço local acompanha o app: mesmo "menor.correção", primeiro número + 1 (app 2.3.4 ↔ serviço 3.3.4).
function servicoEsperado(app?: string): string | null {
  const m = /^(\d+)\.(.+)$/.exec(app ?? "");
  return m ? `${Number(m[1]) + 1}.${m[2]}` : null;
}

export function divergencia(app?: string, saude?: any): string | null {
  const esperado = servicoEsperado(app);
  const servico = saude?.versao;
  if (!app || !servico || !esperado || servico === esperado) return null;
  return `O serviço local (${servico}) não é o desta versão do app (${app}, que espera ${esperado}). Feche e abra o ` +
    "Alfred; se continuar, reinstale a versão mais recente.";
}

export function textoAtualizacao(a?: { estado: string; versao?: string; progresso?: number; erro?: string }): string {
  switch (a?.estado) {
    case "atual": return "Atualização: você está na versão mais recente.";
    case "verificando": return "Atualização: procurando versão nova…";
    case "baixando": return `Atualização: baixando a ${a.versao ?? "nova versão"}${a.progresso !== undefined ? ` (${a.progresso}%)` : ""}…`;
    case "pronta": return `Atualização: a ${a.versao} está pronta e entra quando o Alfred reiniciar.`;
    case "erro": return `Atualização: não deu para atualizar agora (${a.erro ?? "erro"}); o Alfred tenta de novo depois.`;
    default: return "Atualização automática desligada nesta instalação (pacote .deb, desenvolvimento ou teste).";
  }
}

export default function Sobre() {
  const { app, saude, definirTema, tema } = useAlfred();
  return (
    <div className="sobre" data-testid="tela-sobre">
      <Logo tamanho={120} />
      <h1>Alfred</h1>
      <p className="sub">Ambiente conversacional local para trabalhar com as suas IAs.</p>
      <p data-testid="sobre-versao-app"><b>Alfred {app?.versao}</b></p>
      <p className="nota" data-testid="sobre-versao-servico">serviço local {saude?.versao ?? "—"} · dados em {app?.dados}</p>
      {divergencia(app?.versao, saude) && <Faixa tipo="aviso"><span data-testid="sobre-divergencia">{divergencia(app?.versao, saude)}</span></Faixa>}
      <p className="nota" data-testid="sobre-atualizacao">{textoAtualizacao(app?.atualizacao)}</p>
      <Cartao>
        <ul className="lista" style={{ textAlign: "left" }}>
          <li>Tudo fica nesta máquina: sem servidor, sem conta, sem telemetria.</li>
          <li>Nada é instalado automaticamente; o que falta aparece como aviso.</li>
          <li>Quando usado, o sandbox nunca tem rede; no modo Protegido a escrita vai para uma worktree com diff aprovado.</li>
          <li>Custo desconhecido aparece como desconhecido, nunca como zero.</li>
          <li data-testid="sobre-licenca">Licença Apache-2.0 · Copyright 2026 Guilherme · componentes de terceiros em NOTICE.</li>
        </ul>
      </Cartao>
      <div className="acoes">
        <span className="nota">Tema:</span>
        <button className={tema === "claro" ? "pequeno" : "sec pequeno"} onClick={() => definirTema("claro")}>claro</button>
        <button className={tema === "escuro" ? "pequeno" : "sec pequeno"} onClick={() => definirTema("escuro")}>escuro</button>
        <button className="sec pequeno" onClick={() => definirTema("sistema")}>do sistema</button>
      </div>
    </div>
  );
}
