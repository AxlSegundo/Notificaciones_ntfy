# Guía General de Operación y Administración — `ntfy`

**Oficina de IA — Oficialía Mayor de Gobierno del Estado de Tlaxcala**

Referencia rápida de todos los comandos operativos del proyecto. Todos los comandos se ejecutan desde la raíz del repositorio (`notificaciones/`).

---

## 1. Docker y túnel de Cloudflare

### Levantar y verificar el servicio
```bash
# Modo normal (túnel rápido de Cloudflare)
docker compose up -d

# Modo producción (túnel fijo Cloudflare Zero Trust; requiere .env)
docker compose -f docker-compose.yml -f docker-compose.tunnel.yml up -d

# Ver estado de contenedores, healthcheck y puertos
docker compose ps

# Comprobar salud local de ntfy (respuesta esperada: {"healthy":true,"role":"active"})
curl -s http://127.0.0.1:8080/v1/health
```

### Recuperar la URL pública HTTPS (tras reinicio o apagón)
```bash
# Levanta Docker si estaba apagado, obtiene la URL activa, la guarda en backups/ultima_url_tunel.txt y valida HTTPS
./scripts/obtener_url_tunel.sh
```

### Reiniciar o detener contenedores
```bash
# Reiniciar solo ntfy (conserva usuarios y mensajes en cache.db)
docker compose restart servidor

# Reiniciar solo el túnel (asigna una nueva URL temporal en modo rápido)
docker compose restart tunel

# Detener y eliminar contenedores (el volumen notificaciones_datos no se borra)
docker compose down
```

---

## 2. Gestión de usuarios, permisos y tópicos (canales)

El servidor usa `auth-default-access: "deny-all"`: ningún usuario anónimo puede leer ni enviar mensajes. Los tópicos en `ntfy` se crean al vuelo al asignar permisos o publicar en ellos.

### Consultar usuarios, roles y tópicos actuales
```bash
docker exec servidor ntfy user list
```

### Agregar usuarios
```bash
# Usuario estándar (para lector o escritor; nace sin permisos en ningún tópico)
docker exec -it servidor ntfy user add <usuario>

# Usuario administrador (lectura y escritura en todos los tópicos)
docker exec -it servidor ntfy user add --role=admin <usuario_admin>
```

### Editar usuario (contraseña o rol)
```bash
# Cambiar contraseña
docker exec -it servidor ntfy user change-pass <usuario>

# Cambiar rol (admin o user)
docker exec servidor ntfy user change-role <usuario> admin
docker exec servidor ntfy user change-role <usuario> user
```

### Eliminar usuario
```bash
docker exec servidor ntfy user del <usuario>
```

### Agregar, editar o revocar permisos por tópico (canal)
Permisos disponibles: `ro` (solo lectura / lector), `wo` (solo escritura / escritor), `rw` (lectura y escritura).

```bash
# Asignar o actualizar permiso de un usuario en un tópico
docker exec servidor ntfy access <usuario> <topico> ro
docker exec servidor ntfy access <usuario> <topico> wo
docker exec servidor ntfy access <usuario> <topico> rw

# Ejemplos:
docker exec servidor ntfy access lector avisos_oficina ro
docker exec servidor ntfy access emisor avisos_oficina wo

# Quitar permiso de un usuario en un tópico específico
docker exec servidor ntfy access --reset <usuario> <topico>

# Quitar todos los permisos de un usuario en todos los tópicos
docker exec servidor ntfy access --reset <usuario>
```

### Tokens de acceso (recomendado para scripts)
```bash
# Crear token (opcional: --expires=90d)
docker exec servidor ntfy token add --label="scripts-oficina" <usuario>

# Listar tokens de un usuario
docker exec servidor ntfy token list <usuario>

# Revocar un token
docker exec servidor ntfy token remove <usuario> <tk_token>
```

---

## 3. Ejecución de scripts de Python (`cliente_python/`)

### Envío interactivo con menú de canales permitidos (recomendado para uso manual)
```bash
python3 -m cliente_python.enviar_interactivo
```
Muestra una guía rápida, detecta automáticamente los canales con permiso de envío para el usuario (desde `ntfy` o `cliente_python/canales.json`) y permite enviar varios avisos sin volver a iniciar sesión.

### Envío directo en una sola línea (CLI)
```bash
# Con usuario y contraseña
python3 -m cliente_python.ntfy_client \
  -u http://127.0.0.1:8080 -t pruebas \
  --usuario emisor --contrasena "<contraseña>" \
  --titulo "Aviso interno" -m "Texto del mensaje" \
  --prioridad alta --etiquetas white_check_mark

# Con token en variable de entorno
NTFY_TOKEN="tk_tu_token" python3 -m cliente_python.ntfy_client \
  -t avisos_oficina --titulo "Aviso" -m "Texto del mensaje" --prioridad 4
```

### Monitor de servicios y supervisor de tareas (`monitor_servicios.py`)
```bash
# Revisar disco, RAM, contenedores Docker y /v1/health (avisa solo si hay fallo; usar --notificar-ok para aviso siempre)
python3 -m cliente_python.monitor_servicios \
  --usuario emisor --contrasena "<contraseña>" \
  salud --tema pruebas --notificar-ok

# Ejecutar un comando/script y notificar duración, código de salida y últimas líneas
NTFY_TOKEN="tk_tu_token" python3 -m cliente_python.monitor_servicios \
  ejecutar --tema pruebas --nombre "Respaldo diario" -- ./scripts/respaldar_ntfy.sh
```

### Pruebas unitarias del módulo Python
```bash
python3 -m unittest discover -s cliente_python -v
```

---

## 4. Scripts Bash, respaldos (`cron`) y resiliencia (`scripts/`)

### Respaldos automáticos y manuales (`user.db` y `cache.db`)
```bash
# Respaldo manual inmediato (valida integridad SQLite, crea .tar.gz + .sha256 y rota > 14 días)
./scripts/respaldar_ntfy.sh

# Listar respaldos generados en backups/
ls -lh backups/

# Instalar o verificar tarea cron diaria (02:00 AM)
./scripts/instalar_cron.sh
crontab -l | grep ntfy-respaldo-automatico
```

### Restauración desde respaldo
```bash
# Verifica SHA-256, detiene servidor, restaura user.db y cache.db, reinicia y valida estado healthy
./scripts/restaurar_ntfy.sh backups/ntfy_backup_YYYYMMDD_HHMMSS.tar.gz
```

### Batería de pruebas de resiliencia
```bash
# Simula reinicio completo del stack, corte temporal del túnel y ráfaga de 90 peticiones (HTTP 429)
# Nota: al reiniciar contenedores genera una nueva URL temporal en modo túnel rápido
python3 scripts/pruebas_resiliencia.py
```

---

## 5. Revisión de logs y solución rápida de incidencias

Los contenedores rotan logs automáticamente (`json-file`, máximo `10 MB × 3` archivos).

```bash
# Ver logs en tiempo real del servidor
docker compose logs -f --tail=100 servidor

# Ver logs del túnel
docker compose logs -f --tail=50 tunel

# Buscar errores o bloqueos recientes (403 / 429)
docker compose logs --since=24h servidor | grep -E "WARN|ERROR|429|403"
```

| Síntoma | Causa probable | Acción |
|---|---|---|
| `servidor` en estado `unhealthy` | Error en `server.yml` o falta `NTFY_BASE_URL` | Revisar `docker logs --tail=50 servidor` |
| `HTTP 403 Forbidden` | Usuario sin permiso en ese tópico o credenciales incorrectas | Verificar con `docker exec servidor ntfy user list` |
| `HTTP 429 Too Many Requests` | Exceso de peticiones por ráfaga desde una IP | Esperar unos segundos (reposición cada 5 s) |
| La URL `trycloudflare.com` no resuelve | Propagación DNS o falla temporal del servicio gratuito | Esperar 1 min o ejecutar `docker compose restart tunel && ./scripts/obtener_url_tunel.sh` |
| Celulares dejaron de recibir tras reinicio | Cambió la URL temporal del túnel rápido | Ejecutar `./scripts/obtener_url_tunel.sh` y actualizar la URL en los dispositivos |
