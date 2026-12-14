#!/usr/bin/env bash
# Instala (de forma idempotente) la tarea cron diaria para respaldar ntfy a las 02:00 AM.
# Uso: ./scripts/instalar_cron.sh ["0 2 * * *"]
set -euo pipefail

PROYECTO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HORARIO="${1:-0 2 * * *}"
MARCADOR="# ntfy-respaldo-automatico"
LINEA="${HORARIO} ${PROYECTO_DIR}/scripts/respaldar_ntfy.sh >> ${PROYECTO_DIR}/backups/cron_respaldo.log 2>&1 ${MARCADOR}"

mkdir -p "${PROYECTO_DIR}/backups"

ACTUAL="$(crontab -l 2>/dev/null || true)"
FILTRADO="$(printf '%s\n' "$ACTUAL" | grep -v "$MARCADOR" || true)"

if [ -n "$FILTRADO" ]; then
  printf '%s\n%s\n' "$FILTRADO" "$LINEA" | crontab -
else
  printf '%s\n' "$LINEA" | crontab -
fi

echo "Tarea cron instalada correctamente:"
crontab -l | grep "$MARCADOR"
