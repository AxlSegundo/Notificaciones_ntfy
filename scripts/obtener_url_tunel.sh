#!/usr/bin/env bash
# Recupera al momento la URL pública HTTPS asignada por el túnel de Cloudflare.
# Si los contenedores están apagados (tras reinicio o apagón), los levanta automáticamente.
# Uso: ./scripts/obtener_url_tunel.sh
set -euo pipefail

PROYECTO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REGISTRO="$PROYECTO_DIR/backups/ultima_url_tunel.txt"

cd "$PROYECTO_DIR"

if ! docker inspect -f '{{.State.Running}}' tunel 2>/dev/null | grep -q '^true$'; then
  echo "Los contenedores no estaban activos. Levantando stack..."
  docker compose up -d >/dev/null
fi

URL=""
for _ in $(seq 1 30); do
  LOGS="$(docker logs tunel 2>&1 || true)"
  CANDIDATA="$(printf '%s\n' "$LOGS" | grep -oE 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' | tail -n 1 || true)"
  if [ -n "$CANDIDATA" ] && printf '%s\n' "$LOGS" | grep -q 'Registered tunnel connection'; then
    URL="$CANDIDATA"
    break
  fi
  sleep 1
done

if [ -z "$URL" ]; then
  echo "ERROR: No se encontró una URL activa en los logs de 'tunel'." >&2
  exit 1
fi

mkdir -p "$PROYECTO_DIR/backups"
printf '%s  %s\n' "$(date '+%F %T')" "$URL" > "$REGISTRO"

echo "URL activa del túnel: $URL"

if curl -fsS --max-time 5 "${URL}/v1/health" >/dev/null 2>&1; then
  echo "Estado HTTPS: OK (accesible desde internet)"
else
  echo "Estado HTTPS: DNS aún propagando o trycloudflare.com lento (intenta en unos segundos)."
fi
