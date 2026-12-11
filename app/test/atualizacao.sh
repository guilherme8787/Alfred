#!/usr/bin/env bash
# Teste de auto-update (AppImage): a versão anterior encontra a nova num servidor local,
# baixa, confere o SHA-512 do latest-linux.yml e se substitui ao Sair.
# Um pacote adulterado (mesmo yml) tem de ser recusado e o AppImage antigo fica intacto.
# Uso: test/atualizacao.sh <AppImage anterior> release
set -euo pipefail
VELHO=$(realpath "$1"); NOVO_DIR=$(realpath "$2")
T=$(mktemp -d)
trap 'kill $(jobs -p) 2>/dev/null || true; rm -rf -- "$T"' EXIT
PORTA=$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')

mkdir -p "$T/bom" "$T/ruim" "$T/tmp"
for f in latest-linux.yml "$(basename "$NOVO_DIR"/*.AppImage)"; do ln -s "$NOVO_DIR/$f" "$T/bom/$f"; done
cp "$NOVO_DIR/latest-linux.yml" "$T/ruim/"
cp "$NOVO_DIR"/*.AppImage "$T/ruim/"
python3 - "$T/ruim"/*.AppImage <<'PY'
import sys
with open(sys.argv[1], "r+b") as f:
    f.seek(-4096, 2); b = f.read(1); f.seek(-4096, 2); f.write(bytes([b[0] ^ 0xFF]))
PY
(cd "$T" && python3 -m http.server "$PORTA" --bind 127.0.0.1 >/dev/null 2>&1) &
sleep 1

rodar() { # $1 = subpasta servida, $2 = rótulo
  local app="$T/$2/Alfred.AppImage" dados="$T/$2/dados"
  mkdir -p "$T/$2"; cp "$VELHO" "$app"; chmod +x "$app"
  TMPDIR="$T/tmp" APPIMAGE_EXTRACT_AND_RUN=1 ALFRED_APP_TESTE=1 ALFRED_APP_USERDATA="$dados" \
    ALFRED_APP_UPDATE_URL="http://127.0.0.1:$PORTA/$1/" "$app" >"$T/$2/saida.log" 2>&1 &
  local pid=$!
  for _ in $(seq 1 240); do
    grep -qE '"estado":"(pronta|erro)"' "$dados/atualizacao.log" 2>/dev/null && break
    sleep 1
  done
  echo "--- $2: registro de atualização"; cat "$dados/atualizacao.log" 2>/dev/null | cut -c1-220 || true
  local principal
  principal=$(ps -eo pid=,args= | awk -v prefix="$T/tmp/appimage_extracted_" 'index($0, prefix) && $0 ~ /\/alfred$/ {print $1; exit}')
  kill -TERM "${principal:-$pid}" 2>/dev/null || true
  for _ in $(seq 1 60); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
  sleep 3
}

ESPERADO=$(sha512sum "$NOVO_DIR"/*.AppImage | cut -d' ' -f1)
NOVA=$(sed -n 's/^version: *//p' "$NOVO_DIR/latest-linux.yml" | tr -d "'\"")
ANTIGO=$(sha512sum "$VELHO" | cut -d' ' -f1)

rodar ruim adulterado
grep -q '"estado":"erro"' "$T/adulterado/dados/atualizacao.log" || { echo "FALHOU: pacote adulterado não deu erro"; exit 1; }
grep -qi 'sha512' "$T/adulterado/dados/atualizacao.log" || { echo "FALHOU: erro não foi de checksum"; exit 1; }
[ "$(sha512sum "$T/adulterado/Alfred.AppImage" | cut -d' ' -f1)" = "$ANTIGO" ] || { echo "FALHOU: AppImage mudou com pacote adulterado"; exit 1; }
echo "ok - pacote adulterado recusado pelo SHA-512; AppImage anterior intacto"

rodar bom atualizado
grep -q "\"estado\":\"pronta\",\"versao\":\"$NOVA\"" "$T/atualizado/dados/atualizacao.log" || { echo "FALHOU: $NOVA não ficou pronta"; exit 1; }
[ "$(sha512sum "$T/atualizado/Alfred.AppImage" | cut -d' ' -f1)" = "$ESPERADO" ] || { echo "FALHOU: AppImage não foi substituído pela $NOVA"; exit 1; }
echo "ok - a versão anterior baixou a $NOVA, conferiu e se substituiu ao Sair (sha512 confere)"
echo "atualizacao: ok"
