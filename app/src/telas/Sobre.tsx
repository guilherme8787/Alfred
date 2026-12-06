// Sobre: logo preservado, versão, onde ficam os dados e o que nunca acontece.
import { useAlfred } from "../contexto";
import { Cartao, Logo } from "../componentes";

export default function Sobre() {
  const { app, saude, definirTema, tema } = useAlfred();
  return (
    <div className="sobre" data-testid="tela-sobre">
      <Logo tamanho={120} />
      <h1>Alfred</h1>
      <p className="sub">Ambiente conversacional local para trabalhar com as suas IAs.</p>
      <p className="nota">app {app?.versao} · serviço local {saude?.versao ?? "—"} · dados em {app?.dados}</p>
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
