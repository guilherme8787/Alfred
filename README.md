<p align="center">
  <img src="docs/logo.svg" alt="Alfred" width="160">
</p>

<h1 align="center">Alfred</h1>

<p align="center">
  <b>Um ambiente conversacional local para trabalhar com as suas IAs.</b><br>
  Projetos agrupam conversas, contexto, memória, esteiras e artefatos. O Alfred monta o
  contexto de cada conversa, guarda tudo na sua máquina e executa em modo agente usando
  as IAs que você já tem — Claude CLI, Codex e modelos locais.
</p>

---

## O que é

O Alfred é um app de desktop para Ubuntu. Cada pessoa tem a sua instalação e os seus dados
locais: não há servidor compartilhado, contas ou telemetria.

- **Projetos e conversas.** A tela inicial lista os projetos; conversas sem projeto ficam em
  "Avulsas".
- **Diretórios alvo.** Cada conversa diz quais pastas fazem parte do contexto dela (principal,
  leitura ou referência), com padrões de inclusão e indexação. Nada fora delas entra no
  contexto ou no sandbox.
- **Contexto à vista.** Cada turno mostra o "contexto usado": fontes, trechos, o que ficou de
  fora e o orçamento de tokens.
- **Seguro por padrão.** Leitura, análise e sandbox são automáticos; escrita em repositório só
  numa worktree e com diff aprovado na conversa; qualquer efeito externo pede aprovação.
- **Você escolhe após uma recusa.** Se uma IA recusa, o Alfred não troca de destino sozinho:
  a decisão aparece na conversa.

> As seções de cada recurso abaixo são completadas à medida que os blocos da fase atual
> são entregues; o escopo está em [`docs/brief-novo-projeto.md`](docs/brief-novo-projeto.md).

## Instalar

Baixe da [página de releases](https://github.com/guilherme8787/Alfred/releases/latest) e
confira o checksum:

```bash
sha256sum -c SHA256SUMS --ignore-missing
```

- **AppImage** (atualiza sozinho):
  ```bash
  chmod +x Alfred-*-x86_64.AppImage
  ./Alfred-*-x86_64.AppImage
  ```
  Sem `libfuse2` no sistema, rode com `--appimage-extract-and-run`.
- **.deb** (atualização manual, baixando o pacote novo):
  ```bash
  sudo apt install ./Alfred-*-amd64.deb
  alfred
  ```

O app traz o backend dentro (não precisa de Python no sistema) e não instala nada por conta
própria: CLIs (`claude`, `codex`), Ollama/LM Studio/vLLM, Docker/Podman e imagens de sandbox são
seus. O que faltar aparece como aviso claro, com o comando sugerido para copiar.

## Primeiro uso

O onboarding detecta CLIs (versão e login), runtimes locais, GPU e sandbox; pergunta o modo
(normal, privado, offline), os destinos permitidos para "Consultar outra IA" (com envio externo e
custo à vista) e o orçamento diário e por conversa — pular significa sem teto, com aviso
permanente na barra de status. Depois grava a configuração e faz uma consulta de teste.

## Segurança e privacidade

- Tudo fica em `~/.config/Alfred`: configuração, banco SQLite (0600), estado do harness e backups.
- O backend escuta só em `127.0.0.1`, numa porta efêmera, com token gerado por instalação e
  guardado cifrado pelo cofre do sistema. A interface nunca vê o token.
- Modo **privado** ou **offline**: só modelos locais respondem, em todas as rotas.
- Sandbox sempre com rede desligada, sem privilégio e sem socket do Docker; só a aprovação é
  configurável.
- Custo desconhecido aparece como desconhecido, nunca como zero.
- Segredos nunca entram em log, memória, snapshot de contexto ou índice de busca.

Detalhes em [`docs/arquitetura.md`](docs/arquitetura.md).

## Compilar

```bash
# backend e harness (só biblioteca padrão)
python3 -m unittest discover -s tests -p 'teste_*.py'
(cd harness && PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_*.py')

# app
cd app
npm ci
npm run typecheck && npm run build
npm run smoke       # T10: smoke do Electron com CLIs e Ollama falsos
npm run dist        # renderer + sidecar PyInstaller + AppImage e .deb em app/release/
```

Estrutura: `app/` (Electron), `backend/` (API local e esteiras), `harness/` (roteador, validadores,
sandbox, recusa → escolha), `tests/`, `docs/`.

Sem licença definida ainda (decisão pendente do operador).
