#!/usr/bin/env bash
# T11: o mesmo smoke do T10 contra o conteúdo dos pacotes gerados (AppImage extraído com
# --appimage-extract e .deb extraído com dpkg-deb -x), com PATH vazio: prova que o sidecar
# empacotado não usa o Python do sistema. Nada é instalado no sistema.
# Uso: app/test/t11.sh [pasta release]   (padrão: app/release)
set -euo pipefail
APP="$(cd "$(dirname "$0")/.." && pwd)"
REL="$(realpath "${1:-$APP/release}")"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/alfred-t11-XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
AI="$(ls "$REL"/*.AppImage | head -1)"
DEB="$(ls "$REL"/*.deb | head -1)"
(cd "$TMP" && "$AI" --appimage-extract >/dev/null)
mkdir -p "$TMP/deb" && dpkg-deb -x "$DEB" "$TMP/deb"
EXE_AI="$TMP/squashfs-root/alfred"
EXE_DEB="$(find "$TMP/deb/opt" -maxdepth 2 -type f -name alfred | head -1)"
RODAR=(node "$APP/test/smoke.mjs")
if [ -z "${DISPLAY:-}" ] && command -v xvfb-run >/dev/null; then RODAR=(xvfb-run -a "${RODAR[@]}"); fi
for exe in "$EXE_AI" "$EXE_DEB"; do
  echo "== T11: $exe"
  ALFRED_SMOKE_EXE="$exe" ALFRED_SMOKE_SEM_PYTHON=1 "${RODAR[@]}"
done
