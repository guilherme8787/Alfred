#!/usr/bin/env bash
# Empacota o alfred (ponte + harness) num executável onedir com PyInstaller.
# O venv de build fica em app/.venv-build (ignorado pelo git); nada é instalado no sistema.
set -euo pipefail
cd "$(dirname "$0")/.."
RAIZ="$(cd .. && pwd)"
VENV=.venv-build
if [ ! -x "$VENV/bin/pyinstaller" ]; then
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install -q "pyinstaller==6.*"
fi
rm -rf sidecar-build
"$VENV/bin/pyinstaller" --noconfirm --clean --onedir --name alfred-sidecar \
  --distpath sidecar-build/dist --workpath sidecar-build/work --specpath sidecar-build \
  --paths "$RAIZ/backend" --paths "$RAIZ/harness/src" \
  --hidden-import alfred_navegador --hidden-import alfred_harness --hidden-import alfred_config --hidden-import alfred_eventos --hidden-import alfred_tarefa --hidden-import alfred_versao \
  --collect-submodules harness \
  --add-data "$RAIZ/backend/esteiras:esteiras" \
  --exclude-module tkinter --exclude-module readline \
  sidecar/alfred_sidecar.py
echo "sidecar: $(pwd)/sidecar-build/dist/alfred-sidecar"
