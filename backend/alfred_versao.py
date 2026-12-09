# alfred_versao.py — fonte única da versão do serviço local (2.3.4).
#
# A versão do app vem do empacotamento (package.json → app.getVersion() no Electron), que a passa ao serviço
# pelo ambiente (ALFRED_APP_VERSAO). O serviço tem a própria versão: o mesmo "menor.correção" do app com o
# primeiro número + 1 (app 2.3.4 ↔ serviço 3.3.4) — tests/teste_acabamento.py confere contra app/package.json.
import os

VERSAO = "3.3.4"


def app_correspondente(servico=VERSAO):
    """Versão do app que acompanha este serviço (3.3.4 → 2.3.4)."""
    maior, _, resto = servico.partition(".")
    return f"{int(maior) - 1}.{resto}" if maior.isdigit() and resto else None


def versoes():
    """{"app", "servico", "app_esperado", "diverge"} para o registro do turno e para o Sobre."""
    app = os.environ.get("ALFRED_APP_VERSAO") or None
    esperado = app_correspondente()
    return {"app": app, "servico": VERSAO, "app_esperado": esperado, "diverge": bool(app and app != esperado)}
