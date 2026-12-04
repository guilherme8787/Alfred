# Ferramentas do pacote

verify_package.py: integridade SHA256, schema básico, 40 tarefas/8 épicos, IDs, arquivos, referências, DAG sem ciclos, alcance do gate final e projeção TASKS.md.
backlog.py: ready, claim, prompt, complete, retry. Controlador serial para agente externo autorizado. Não chama Alfred/modelos, não instala dependências, não edita implementação e não falsifica aprovação de runtime real.

Verificação do ZIP: `unzip -t harness-implementation.zip`; confira hash externo com `sha256sum -c harness-implementation.zip.sha256`, extraia e rode verify_package.py. Checksums detectam alterações acidentais; não são assinatura criptográfica de autoria.

`python3 tools/test_tools.py`: repete testes positivos/negativos do verificador e do controlador em diretórios temporários. Exige git e Python 3.10+.


Revisão vigente: REFUSAL_USER_CHOICE.md, contrato 1.1. Recusa do provedor pode abrir escolha explícita para nova consulta; bloqueio aplicável do produto continua distinto e não é removido por consentimento.
