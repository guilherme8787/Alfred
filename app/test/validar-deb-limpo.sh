#!/usr/bin/env bash
# Validação sem download: usa uma imagem Ubuntu já presente e não instala dependências.
set -euo pipefail
if [ "$#" -ne 1 ] || [ ! -f "$1" ]; then
  echo "Uso: $0 /caminho/para/Alfred.deb" >&2
  exit 2
fi
pacote="$(realpath "$1")"
imagem="${ALFRED_UBUNTU_IMAGEM:-ubuntu:24.04}"
if ! docker image inspect "$imagem" >/dev/null 2>&1; then
  echo "Imagem $imagem não está disponível localmente; nenhuma imagem foi baixada." >&2
  exit 1
fi
docker run --rm --pull=never --network none --cap-drop ALL --security-opt no-new-privileges --tmpfs /opt:rw,size=2g \
  --mount "type=bind,src=$pacote,dst=/tmp/alfred.deb,readonly" "$imagem" \
  sh -ec 'nome=$(dpkg-deb -f /tmp/alfred.deb Package); dpkg-deb --info /tmp/alfred.deb; dpkg --unpack /tmp/alfred.deb; dpkg --configure "$nome"; dpkg-query -W "$nome"'
