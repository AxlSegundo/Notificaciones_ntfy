# notificaciones

Servidor de notificaciones push ([ntfy](https://github.com/binwiederhier/ntfy)) de la Oficina de IA, Oficialía Mayor de Gobierno del Estado de Tlaxcala. Compilado desde su código fuente y publicado en internet mediante Cloudflare Tunnel.

Estancia Profesional de Jesús Alejandro Guzmán Cordero (Ing. en Inteligencia Artificial, IPN UPIIT Tlaxcala), con el Dr. Pedro Aarón Hernández Avalos. ntfy es de Philipp Heckel, con licencia Apache 2.0 / GPLv2.

## Qué hay aquí

| Archivo | Descripción |
|---|---|
| `ntfy/` | Código fuente original de ntfy v2.37.2 sin cambios. |
| `docker-compose.yml` | Levanta `servidor` (ntfy con healthcheck, rotación de logs y puerto `8080` restringido a `127.0.0.1`) y `tunel` (`cloudflare/cloudflared:2026.11.2`). |
| `docker-compose.tunnel.yml` | Override para producción con túnel fijo de Cloudflare Zero Trust mediante token en `.env`. |
| `server.yml` | Configuración endurecida: caché de `72h`, `upstream-base-url` para iOS, `behind-proxy: true`, `keepalive-interval: 45s` y acceso `deny-all`. |
| `.env.example` | Plantilla de variables de entorno para el túnel fijo y URL institucional (`NTFY_BASE_URL`). |
| `cliente_python/` | Módulo reutilizable en Python (`requests`), pruebas unitarias y monitor de servicios/tareas. |
| `scripts/` | Respaldo automático y restauración de SQLite (`user.db`, `cache.db`), recuperador de URL del túnel, instalador de `cron` y pruebas de resiliencia. |
| `docs/` | Guía general de operación y referencia completa de comandos ([GUIA_ADMINISTRACION.md](docs/GUIA_ADMINISTRACION.md)). |
| `capturas/` | Capturas locales de evidencia (ignorada en Git). |

## Arquitectura del sistema

```text
[ Android / iOS / Navegador ]          [ Scripts / Servicios internos ]
             │                                        │
        HTTPS (TLS)                          HTTP 127.0.0.1:8080
             ▼                                        │
┌───────────────────────────┐                         │
│   Cloudflare Edge / Zero  │                         │
│    Trust (Túnel HTTPS)    │                         │
└─────────────┬─────────────┘                         │
              │                                       │
              ▼                                       ▼
┌───────────────────────────┐       HTTP :80    ┌───────────────────────────┐
│  Contenedor: tunel        │──────────────────▶│  Contenedor: servidor     │
│  cloudflared:2026.11.2    │                   │  omayor:2.37.2 (ntfy)     │
│  logs: 10m x 3            │                   │  healthcheck: /v1/health  │
└───────────────────────────┘                   │  behind-proxy: true       │
                                                │  cache-duration: 72h      │
                                                │  upstream: ntfy.sh (iOS)  │
                                                └─────────────┬─────────────┘
                                                              │
                                                              ▼
                                                ┌───────────────────────────┐
                                                │ Volumen Docker:           │
                                                │ notificaciones_datos      │
                                                │  • user.db (auth/ACL)     │
                                                │  • cache.db (mensajes)    │
                                                └─────────────┬─────────────┘
                                                              │ cron (02:00)
                                                              ▼
                                                ┌───────────────────────────┐
                                                │ scripts/respaldar_ntfy.sh │
                                                │ backups/*.tar.gz + sha256 │
                                                └───────────────────────────┘
```

### Componentes auxiliares organizados

- **`cliente_python/`**: módulo reutilizable (`ntfy_client.py`), monitor de servicios/supervisor de tareas (`monitor_servicios.py`) y pruebas unitarias (`test_ntfy_client.py`).
- **`scripts/`**: recuperación inmediata de URL del túnel (`obtener_url_tunel.sh`), respaldo automático (`respaldar_ntfy.sh`), restauración verificada (`restaurar_ntfy.sh`), instalador de `cron` (`instalar_cron.sh`) y batería de resiliencia (`pruebas_resiliencia.py`).

## Evaluación: imagen oficial vs. build local

| Criterio | Build local (`omayor:2.37.2` desde `./ntfy`) | Imagen oficial (`binwiederhier/ntfy:v2.37.2`) |
|---|---|---|
| Auditoría y control | Código fuente inspeccionable localmente; sin dependencia de terceros en compilación. | Binario precompilado por el autor (requiere confiar en Docker Hub/GHCR). |
| Tiempo de despliegue | Compilación inicial de varios minutos (Go + Web). | Arranque instantáneo (~30 MB). |
| Personalización | Permite aplicar cambios o marca institucional en el futuro. | Sin personalización de código fuente. |
| Mantenimiento | Actualizar implica reemplazar `./ntfy` y recompilar. | Basta cambiar la etiqueta de versión. |

**Decisión:** Se mantiene el **build local (`omayor:2.37.2`)** como configuración activa por trazabilidad institucional y porque la imagen ya está compilada localmente. En `docker-compose.yml` se deja documentada la línea exacta (`binwiederhier/ntfy:v2.37.2`) por si se desea cambiar a despliegues instantáneos sin compilación.

## Evaluación de adjuntos y Web Push

- **Adjuntos (`attachment-cache-dir`):** Deshabilitados por defecto para proteger el almacenamiento del servidor y evitar enlaces temporales rotos mientras no exista dominio fijo. El bloque listo para producción (`1G` total, `15M` por archivo, expiración `24h`) queda comentado en `server.yml`.
- **Web Push (`web-push-*`):** Permite notificaciones en navegadores de escritorio con la pestaña cerrada, pero requiere `NTFY_BASE_URL` HTTPS permanente y claves VAPID (`docker exec servidor ntfy webpush keys`). Queda documentado en `server.yml` y `.env.example` para activarse en cuanto se asigne el dominio institucional.

## Cómo se prende

### Modo pruebas (túnel rápido temporal)

```bash
docker compose up -d
```

- **Localhost (solo administración local):** `http://127.0.0.1:8080` (restringido a `127.0.0.1` porque `behind-proxy: true` está activo).
- **Internet (HTTPS):** obtener la dirección actual (si el equipo se reinició o hubo apagón, levanta Docker automáticamente y guarda la última URL en `backups/ultima_url_tunel.txt`):

  ```bash
  ./scripts/obtener_url_tunel.sh
  ```

### Modo producción (túnel fijo con Cloudflare Zero Trust)

1. En **Cloudflare Zero Trust → Networks → Tunnels**, crear un túnel *Cloudflared*, copiar el token y configurar un **Public Hostname** apuntando a `HTTP` → `servidor:80`.
2. Copiar la plantilla de entorno y completar los valores reales:

   ```bash
   cp .env.example .env
   # Editar NTFY_BASE_URL y CLOUDFLARE_TUNNEL_TOKEN
   ```

3. Levantar con el override de túnel fijo:

   ```bash
   docker compose -f docker-compose.yml -f docker-compose.tunnel.yml up -d
   ```

## Usuarios

Sin usuario no se puede leer ni publicar nada (`deny-all`). Los usuarios se crean una sola vez y persisten en el volumen `notificaciones_datos`:

```bash
docker exec -it servidor ntfy user add --role=admin alex
docker exec -it servidor ntfy user add lector
docker exec servidor ntfy access lector pruebas ro
```

## Validación multiplataforma, límites y reconexión

### Resultados verificados en servidor y escritorio

- **Healthcheck y rotación de logs:** `servidor` reporta estado `(healthy)` contra `/v1/health`; `tunel` inicia solo cuando `servidor` está saludable; ambos contenedores rotan logs con `json-file` (`max-size=10m`, `max-file=3`).
- **Seguridad `behind-proxy: true` y Rate Limits:** Se enviaron 65 peticiones rápidas desde una IP simulada (`X-Forwarded-For: 198.51.100.42`): las primeras 60 respondieron `403` (sin credenciales) y las 5 restantes `429 Too Many Requests`. Una segunda IP (`198.51.100.99`) respondió `403` sin verse afectada, confirmando aislamiento por cliente.
- **Reconexión automática y caché de `72h`:** Tras publicar un mensaje por HTTPS, reiniciar `servidor` (`docker compose restart servidor`) y publicar un segundo mensaje, el cliente reconectó con `since=<ultimo_id>` y recuperó únicamente el mensaje perdido sin duplicados.
- **Navegador de escritorio:** Interfaz web verificada en Chrome a través del túnel HTTPS de Cloudflare con `enable-login: true` activo.

### Lista de verificación para dispositivos móviles físicos

- **Android (app ntfy):**
  1. *Ajustes → Avanzado → Protocolo de conexión* → **WebSockets** (compatible con `keepalive-interval: 45s`, menor al timeout de 77s).
  2. Desactivar optimización de batería para `ntfy` y suscribirse al tema `pruebas` usando la URL HTTPS del túnel y credenciales.
  3. Bloquear la pantalla / poner la app en segundo plano y enviar un aviso de prueba; verificar recepción inmediata y reconexión al alternar Wi-Fi / datos móviles.
- **iOS (app ntfy):**
  1. Requiere `NTFY_BASE_URL` configurado con la URL HTTPS pública del túnel junto con `upstream-base-url: "https://ntfy.sh"` (ya activo en `server.yml`).
  2. Suscribirse al servidor institucional y al tema `pruebas`, cerrar la app a segundo plano y verificar la llegada de notificaciones instantáneas vía `poll_request`.

## Cliente en Python y caso de uso real

El paquete `cliente_python/` usa `requests` (ver `cliente_python/requirements.txt`) para publicar alertas autenticadas vía el endpoint JSON de `ntfy` (`POST /`), lo que preserva acentos y caracteres UTF-8 en título y cuerpo.

### Variables de entorno y autenticación (`cliente_python/ntfy_client.py`)

- `NTFY_URL` o `NTFY_BASE_URL`: URL base del servidor (por defecto `http://127.0.0.1:8080`).
- `NTFY_TOKEN`: token Bearer (`tk_...`). Tiene prioridad sobre Basic Auth.
- `NTFY_USER` y `NTFY_PASSWORD`: credenciales Basic Auth alternativas.
- `NTFY_TOPIC`: tema por defecto usado por `monitor_servicios.py` (`pruebas` si no se define).

### API y manejo de errores

- `NtfyClient(base_url, token, usuario, contrasena, timeout=10.0, reintentos=3, espera_base=1.0, verificar_ssl=True)`:
  - `enviar_alerta(tema, mensaje, titulo=None, prioridad=3, etiquetas=None, click=None, acciones=None)`: acepta prioridad `1`-`5` o nombres (`min`, `low`/`baja`, `default`/`normal`, `high`/`alta`, `max`/`urgent`/`urgente`). Reintenta con espera exponencial en errores de red o HTTP `5xx`.
  - `verificar_salud()`: consulta `GET /v1/health`.
- Excepciones exportadas: `NtfyError` (base), `NtfyAuthError` (HTTP `401`/`403`, sin reintentos), `NtfyRateLimitError` (HTTP `429`, expone `retry_after`) y `NtfyConnectionError` (timeouts/red).

```python
from cliente_python import NtfyClient

cliente = NtfyClient(base_url="http://127.0.0.1:8080", token="tk_tu_token")
cliente.enviar_alerta(
    tema="pruebas",
    titulo="Oficialía Mayor — Aviso",
    mensaje="Proceso nocturno finalizado correctamente.",
    prioridad="alta",
    etiquetas=["white_check_mark", "gear"],
)
```

Uso interactivo (sin escribir banderas largas; muestra una guía breve, lista automáticamente los canales con permiso de envío para cada usuario desde `ntfy` o desde `cliente_python/canales.json`, y reutiliza la sesión para enviar varios avisos):

```bash
python3 -m cliente_python.enviar_interactivo
```

Uso desde línea de comandos (automatización / una sola línea):

```bash
NTFY_TOKEN="tk_tu_token" python3 -m cliente_python.ntfy_client \
  -t pruebas --titulo "Aviso" -m "Mensaje de prueba" --prioridad alta --etiquetas white_check_mark
```

Pruebas unitarias (`cliente_python/test_ntfy_client.py`):

```bash
python3 -m unittest discover -s cliente_python -v
```

### Monitor de servicios y supervisor de scripts (`cliente_python/monitor_servicios.py`)

- **Modo `salud`** (verifica disco `/`, RAM en `/proc/meminfo`, contenedores Docker y endpoints HTTP; envía prioridad `5` ante fallos o `2` con `--notificar-ok`):
  - Opciones: `--tema`, `--umbral-disco` (`85.0`), `--umbral-ram` (`85.0`), `--contenedores` (`servidor tunel`), `--endpoints` (`http://127.0.0.1:8080/v1/health`), `--notificar-ok`, `--dry-run`.
  ```bash
  NTFY_TOKEN="tk_tu_token" python3 -m cliente_python.monitor_servicios salud --tema pruebas --notificar-ok
  ```
- **Modo `ejecutar`** (ejecuta cualquier script o comando institucional y notifica código de salida, duración y las últimas 8 líneas de salida; prioridad `5` si falla, `3` si termina en `0`):
  - Opciones: `--tema`, `--nombre`, `--dry-run`, seguido de `-- <comando>`.
  ```bash
  NTFY_TOKEN="tk_tu_token" python3 -m cliente_python.monitor_servicios ejecutar --tema pruebas --nombre "Respaldo diario" -- ./scripts/respaldar_ntfy.sh
  ```

## Respaldos automáticos (`cron`) y restauración

Los scripts en `scripts/` respaldan `user.db` y `cache.db` desde el volumen Docker `notificaciones_datos` con validación `PRAGMA integrity_check`, empaquetado `.tar.gz`, suma `SHA-256` y retención de 14 días en `backups/` (ignorado por Git):

```bash
./scripts/respaldar_ntfy.sh                          # respaldo manual inmediato
./scripts/instalar_cron.sh                           # programa respaldo diario a las 02:00 AM
./scripts/restaurar_ntfy.sh backups/ntfy_backup_*.tar.gz  # restauración segura con verificación SHA-256
```

**Prueba real de restauración verificada:** se generó un respaldo verificado (`user.db` + `cache.db`), se creó un usuario temporal de prueba (`prueba_restore`), se ejecutó `./scripts/restaurar_ntfy.sh` y se confirmó que `servidor` volvió a estado `(healthy)` en el primer intento con `axel`, `emisor` y `lector` intactos y sin el usuario temporal.

## Pruebas de resiliencia (`scripts/pruebas_resiliencia.py`)

Ejecutar la batería automatizada:

```bash
python3 scripts/pruebas_resiliencia.py
```

Resultados verificados:
- **Reinicio completo del stack (`down` + `up -d`):** `servidor` recuperó estado `healthy`, `tunel` restableció conectividad HTTPS y el mensaje marcador previo al reinicio permaneció en `cache.db`.
- **Caída temporal de internet/túnel (`stop` + `start tunel`):** durante el corte, `servidor` siguió operando localmente (`healthy`); al volver `tunel`, se registró automáticamente en Cloudflare y reanudó publicaciones HTTPS.
- **Saturación controlada (90 peticiones en 0.15 s):** el servidor aplicó rate limiting exacto (`60 × HTTP 403`, `30 × HTTP 429`), mantuvo `/v1/health` en `healthy` y aceptó envíos autenticados inmediatamente después.

## Clonar en Windows

```powershell
git clone --config core.autocrlf=false https://github.com/AlejandroGuzzman/notificaciones.git
```

Sin `core.autocrlf=false`, Git convierte los saltos de línea del código y la compilación falla.
