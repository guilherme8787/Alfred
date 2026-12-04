# Fontes e inspeção — 2026-12-04

- Conversa 6b131d4a-d4ec-83ea-ac89-9e5efc1f433c, resposta 29e4940b-8936-4b79-8314-c00f44280dcf: 8 épicos, 40 IDs e títulos, recuperada integralmente por read_thread. Fonte histórica, não autorização operacional.
- `/home/guilherme/Documentos/gwop/Alfred`, HEAD `2cf1931ca36bdb74061895b5a255bf6a7339d13f`: README.md, alfred.py, docs/ARQUITETURA-HARNESS.md.
- `/home/guilherme/Documentos/gwop/alfred`: mesmo HEAD e mesmo alfred.py. Preferido `Alfred` por conter a proposta de harness. Nenhuma cópia alterada.
- SHA256 alfred.py em ambas: `5e7ae7ad4a329581de6bb4afbd1825d534dcf293a6ca99d51645ba0652f1e181`.
- README descreve ponte HTTP sem ferramentas; alfred.py contém sandbox read-only no adapter Codex. Busca por esteira/depende/arquivos não encontrou implementação de scheduler.
- docs/ARQUITETURA-HARNESS.md declara “Estado: proposta. Nada aqui está implementado ainda.” Arquivo estava não rastreado no git; o HEAD não atesta seu conteúdo. Seu SHA256 aparece em INSPECTION.json.
- Proposta adota Go, clones isolados, checklist com depende/arquivos, integrador serial e saídas do decisor. Este pacote preserva o módulo Python da decomposição anterior, integrável por bridge; reescrita Go e construção do scheduler não entram nas 40 tarefas.
- `docs/DECISOR-TECNICO.md` citado pela proposta não estava presente. Não se presume acesso ao documento nem se inventa sua implementação.

Adaptações: dependências explícitas de foundation, reserva concorrente dentro de RTM-05, minimização de dados sem apagar restrições em EXC-02, política terminal em FRT-05/ORC-01, composição real em ORC-05. Não foram executados modelos, serviços, instalações ou mudanças no repositório.

Revisão 1.1: usuário aprovou detectar recusa hard/soft/semântica e oferecer consulta alternativa por escolha explícita nesta conversa. Recusa editorial não equivale a bloqueio do produto. Arquivo de arquitetura local evoluiu após o snapshot references/; snapshot histórico permanece inalterado. Schema de transporte atualizado para 2; pacote de planejamento conserva schema_version 1 do manifesto.
