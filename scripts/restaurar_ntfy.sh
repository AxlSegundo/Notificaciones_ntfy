#!/usr/bin/env bash
# Restauración controlada de user.db y cache.db al volumen Docker notificaciones_datos.
# Uso: ./scripts/restaurar_ntfy.sh backups/ntfy_backup_YYYYMMDD_HHMMSS.tar.gz
set -euo pipefail

if [ $# -lt 1 ]; then
  echo "Uso: $0 <ruta-al-respaldo.tar.gz>" >&2
  exit 1
fi

ARCHIVO="$1"
if [ ! -f "$ARCHIVO" ]; then
  echo "ERROR: No existe el archivo de respaldo: $ARCHIVO" >&2
  exit 1
fi

PROYECTO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VOLUMEN="${VOLUMEN:-notificaciones_datos}"
IMAGEN="${IMAGEN:-omayor:2.37.2}"
TMP_DIR="$(mktemp -d)"

cleanup() {
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT

if [ -f "${ARCHIVO}.sha256" ]; then
  echo "Verificando checksum SHA-256..."
  sha256sum -c "${ARCHIVO}.sha256"
fi

tar -xzf "$ARCHIVO" -C "$TMP_DIR"
if [ ! -f "$TMP_DIR/user.db" ] || [ ! -f "$TMP_DIR/cache.db" ]; then
  echo "ERROR: El respaldo no contiene user.db y cache.db." >&2
  exit 1
fi

echo "Deteniendo contenedor 'servidor' para restauración segura..."
(cd "$PROYECTO_DIR" && docker compose stop servidor)

echo "Restaurando bases de datos en volumen '$VOLUMEN'..."
docker run --rm \
  --entrypoint sh \
  -v "${VOLUMEN}:/datos" \
  -v "${TMP_DIR}:/entrada:ro" \
  "$IMAGEN" \
  -c 'rm -f /datos/user.db* /datos/cache.db* && cp -a /entrada/user.db* /entrada/cache.db* /datos/'

echo "Reiniciando contenedor 'servidor'..."
(cd "$PROYECTO_DIR" && docker compose start servidor)

echo "Esperando a que 'servidor' reporte estado healthy..."
for i in $(seq 1 30); do
  if docker exec servidor wget -q --tries=1 -O - http://localhost:80/v1/health 2>/dev/null | grep -q '"healthy":true'; then
    echo "Servidor saludable tras restauración (intento $i)."
    break
  fi
  sleep 1
done

echo "Usuarios restaurados:"
docker exec servidor ntfy user list
