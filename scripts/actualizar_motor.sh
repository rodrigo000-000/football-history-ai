#!/usr/bin/env bash
# Copia el motor (app/) desde un clon LOCAL del repositorio del canal 1, en la versión indicada.
# Solo lee ese clon: no hace commit, push ni cambios en él.
# Uso: scripts/actualizar_motor.sh /ruta/al/clon/history-crime-ai 87149aa
set -euo pipefail
SRC="$1"; REV="$2"
DEST="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d)"
git -C "$SRC" archive "$REV" app | tar -x -C "$TMP"
rm -rf "$DEST/app"
cp -r "$TMP/app" "$DEST/app"
rm -rf "$TMP"
echo "Motor copiado desde $REV. Ahora: actualiza la versión en MOTOR.md, ejecuta"
echo "python -m fha.cli huella-motor, copia la huella a MOTOR.md y ejecuta python -m pytest -q"
