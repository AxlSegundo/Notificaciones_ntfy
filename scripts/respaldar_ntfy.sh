#!/usr/bin/env bash
# Respaldo automático de user.db y cache.db desde el volumen Docker notificaciones_datos.
# Uso: ./scripts/respaldar_ntfy.sh
set -euo pipefail

PROYECTO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKUP_DIR="${BACKUP_DIR:-$PROYECTO_DIR/backups}"
VOLUMEN="${VOLUMEN:-notificaciones_datos}"
IMAGEN="${IMAGEN:-omayor:2.37.2}"
RETENCION_DIAS="${RETENCION_DIAS:-14}"
FECHA="$(date +%Y%m%d_%H%M%S)"
ARCHIVO="$BACKUP_DIR/ntfy_backup_${FECHA}.tar.gz"
TMP_DIR="$(mktemp -d)"

cleanup() {
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT

mkdir -p "$BACKUP_DIR"

echo "[$(date '+%F %T')] Iniciando respaldo del volumen '$VOLUMEN'..."

# Copiar bases de datos SQLite (incluyendo WAL/SHM si existen) desde el volumen Docker en modo solo lectura
docker run --rm \
  --entrypoint sh \
  -v "${VOLUMEN}:/datos:ro" \
  -v "${TMP_DIR}:/salida" \
  "$IMAGEN" \
  -c 'for f in user.db cache.db; do
        if [ -f "/datos/$f" ]; then
          cp -a "/datos/$f" "/salida/"
          [ -f "/datos/${f}-wal" ] && cp -a "/datos/${f}-wal" "/salida/" || true
          [ -f "/datos/${f}-shm" ] && cp -a "/datos/${f}-shm" "/salida/" || true
        fi
      done'

if [ ! -f "$TMP_DIR/user.db" ] || [ ! -f "$TMP_DIR/cache.db" ]; then
  echo "ERROR: No se encontraron user.db y cache.db en el volumen '$VOLUMEN'." >&2
  exit 1
fi

# Verificar integridad SQLite con Python (incluido en el sistema)
python3 - "$TMP_DIR" <<'PY'
import os, sqlite3, sys
d = sys.argv[1]
for name in ("user.db", "cache.db"):
    path = os.path.join(d, name)
    con = sqlite3.connect(path)
    try:
        res = con.execute("PRAGMA integrity_check;").fetchone()[0]
        if res != "ok":
            raise RuntimeError(f"Integridad fallida en {name}: {res}")
        print(f"Integridad SQLite OK: {name} ({os.path.getsize(path)} bytes)")
    finally:
        con.close()
PY

# Empaquetar y generar checksum SHA-256
tar -czf "$ARCHIVO" -C "$TMP_DIR" .
sha256sum "$ARCHIVO" > "${ARCHIVO}.sha256"
tar -tzf "$ARCHIVO" >/dev/null

echo "[$(date '+%F %T')] Respaldo creado: $ARCHIVO ($(du -h "$ARCHIVO" | cut -f1))"

# Rotación de respaldos antiguos
find "$BACKUP_DIR" -maxdepth 1 -type f \( -name 'ntfy_backup_*.tar.gz' -o -name 'ntfy_backup_*.tar.gz.sha256' \) \
  -mtime +"$RETENCION_DIAS" -delete

# Notificación opcional vía cliente_python si hay credenciales en el entorno
if [ -n "${NTFY_TOKEN:-}" ] || [ -n "${NTFY_USER:-}" ]; then
  PYTHONPATH="$PROYECTO_DIR" python3 -m cliente_python.ntfy_client \
    --tema "${NTFY_TOPIC:-pruebas}" \
    --titulo "Respaldo ntfy completado" \
    --prioridad 2 \
    --etiquetas "white_check_mark,floppy_disk" \
    --mensaje "Archivo: $(basename "$ARCHIVO") ($(du -h "$ARCHIVO" | cut -f1))" || true
fi
