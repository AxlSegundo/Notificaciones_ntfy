from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import time
from datetime import datetime
from typing import Optional

import requests

from cliente_python.ntfy_client import NtfyClient, NtfyError


def _uso_disco_pct(ruta: str = "/") -> float:
    total, usado, _ = shutil.disk_usage(ruta)
    return round((usado / total) * 100.0, 1)


def _uso_ram_pct() -> Optional[float]:
    try:
        datos: dict[str, int] = {}
        with open("/proc/meminfo", encoding="utf-8") as fh:
            for linea in fh:
                clave, valor = linea.split(":", 1)
                datos[clave.strip()] = int(valor.strip().split()[0])
        total = datos.get("MemTotal", 0)
        disponible = datos.get("MemAvailable", 0)
        if total <= 0:
            return None
        return round(((total - disponible) / total) * 100.0, 1)
    except OSError:
        return None


def _verificar_contenedores(nombres: list[str]) -> list[tuple[str, bool, str]]:
    resultados: list[tuple[str, bool, str]] = []
    for nombre in nombres:
        try:
            proc = subprocess.run(
                [
                    "docker",
                    "inspect",
                    "--format",
                    "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}",
                    nombre,
                ],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if proc.returncode != 0:
                detalle = proc.stderr.strip() or "no encontrado"
                resultados.append((f"Contenedor {nombre}", False, detalle))
                continue
            estado, salud = proc.stdout.strip().split("|", 1)
            ok = estado == "running" and salud in ("healthy", "none")
            detalle = f"{estado} ({salud})" if salud != "none" else estado
            resultados.append((f"Contenedor {nombre}", ok, detalle))
        except Exception as exc:
            resultados.append((f"Contenedor {nombre}", False, str(exc)))
    return resultados


def _verificar_endpoints(urls: list[str], timeout: float = 5.0) -> list[tuple[str, bool, str]]:
    resultados: list[tuple[str, bool, str]] = []
    for url in urls:
        inicio = time.monotonic()
        try:
            resp = requests.get(url, timeout=timeout)
            ms = int((time.monotonic() - inicio) * 1000)
            ok = 200 <= resp.status_code < 400
            resultados.append((f"HTTP {url}", ok, f"HTTP {resp.status_code} ({ms} ms)"))
        except requests.RequestException as exc:
            resultados.append((f"HTTP {url}", False, str(exc)))
    return resultados


def ejecutar_monitoreo(args: argparse.Namespace, cliente: NtfyClient) -> int:
    hallazgos: list[tuple[str, bool, str]] = []

    disco = _uso_disco_pct("/")
    hallazgos.append(("Disco /", disco < args.umbral_disco, f"{disco}% usado (umbral {args.umbral_disco}%)"))

    ram = _uso_ram_pct()
    if ram is not None:
        hallazgos.append(("Memoria RAM", ram < args.umbral_ram, f"{ram}% usada (umbral {args.umbral_ram}%)"))

    if args.contenedores:
        hallazgos.extend(_verificar_contenedores(args.contenedores))

    if args.endpoints:
        hallazgos.extend(_verificar_endpoints(args.endpoints))

    fallos = [h for h in hallazgos if not h[1]]
    host = socket.gethostname()
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lineas = [
        f"Equipo: {host} | Fecha: {ahora}",
        *[f"{'OK' if ok else 'FALLO'} - {nombre}: {detalle}" for nombre, ok, detalle in hallazgos],
    ]
    cuerpo = "\n".join(lineas)
    print(cuerpo)

    if fallos:
        titulo = f"[ALERTA] {len(fallos)} fallo(s) detectado(s) en {host}"
        prioridad = 5
        etiquetas = ["rotating_light", "warning"]
    elif args.notificar_ok:
        titulo = f"[OK] Servicios saludables en {host}"
        prioridad = 2
        etiquetas = ["white_check_mark", "desktop_computer"]
    else:
        return 0

    if args.dry_run:
        print(f"[dry-run] Título: {titulo} | Prioridad: {prioridad} | Etiquetas: {etiquetas}")
        return 1 if fallos else 0

    try:
        resp = cliente.enviar_alerta(
            tema=args.tema,
            mensaje=cuerpo,
            titulo=titulo,
            prioridad=prioridad,
            etiquetas=etiquetas,
        )
        print(f"Notificación enviada: id={resp.get('id')}")
    except NtfyError as exc:
        print(f"No se pudo enviar la notificación: {exc}", file=sys.stderr)
        return 2

    return 1 if fallos else 0


def ejecutar_tarea(args: argparse.Namespace, cliente: NtfyClient) -> int:
    comando = args.comando
    if comando and comando[0] == "--":
        comando = comando[1:]
    if not comando:
        print("Debes indicar un comando después de '--'.", file=sys.stderr)
        return 2

    nombre = args.nombre or " ".join(comando[:2])
    host = socket.gethostname()
    inicio = time.monotonic()
    proc = subprocess.run(comando, capture_output=True, text=True, check=False)
    duracion = round(time.monotonic() - inicio, 2)

    salida = (proc.stderr or proc.stdout or "").strip()
    extracto = "\n".join(salida.splitlines()[-8:]) if salida else "(sin salida)"
    exito = proc.returncode == 0

    titulo = f"[{'OK' if exito else 'ERROR'}] Tarea: {nombre}"
    prioridad = 3 if exito else 5
    etiquetas = ["white_check_mark", "gear"] if exito else ["rotating_light", "x"]
    cuerpo = (
        f"Equipo: {host}\n"
        f"Comando: {' '.join(comando)}\n"
        f"Código de salida: {proc.returncode} | Duración: {duracion}s\n"
        f"Últimas líneas:\n{extracto}"
    )
    print(cuerpo)

    if not args.dry_run:
        try:
            resp = cliente.enviar_alerta(
                tema=args.tema,
                mensaje=cuerpo,
                titulo=titulo,
                prioridad=prioridad,
                etiquetas=etiquetas,
            )
            print(f"Notificación enviada: id={resp.get('id')}")
        except NtfyError as exc:
            print(f"No se pudo enviar la notificación: {exc}", file=sys.stderr)

    return proc.returncode


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Monitor de servicios y supervisor de tareas con ntfy.")
    parser.add_argument("--url", help="URL de ntfy (o NTFY_URL)")
    parser.add_argument("--token", help="Token Bearer (o NTFY_TOKEN)")
    parser.add_argument("--usuario", help="Usuario Basic Auth (o NTFY_USER)")
    parser.add_argument("--contrasena", help="Contraseña Basic Auth (o NTFY_PASSWORD)")

    sub = parser.add_subparsers(dest="modo", required=True)

    p_salud = sub.add_parser("salud", help="Verifica recursos, contenedores Docker y endpoints HTTP.")
    p_salud.add_argument("--tema", default=os.getenv("NTFY_TOPIC", "pruebas"))
    p_salud.add_argument("--umbral-disco", type=float, default=85.0)
    p_salud.add_argument("--umbral-ram", type=float, default=85.0)
    p_salud.add_argument("--contenedores", nargs="*", default=["servidor", "tunel"])
    p_salud.add_argument("--endpoints", nargs="*", default=["http://127.0.0.1:8080/v1/health"])
    p_salud.add_argument("--notificar-ok", action="store_true", help="Enviar aviso aunque todo esté OK")
    p_salud.add_argument("--dry-run", action="store_true", help="Solo imprimir sin publicar en ntfy")

    p_exec = sub.add_parser("ejecutar", help="Ejecuta un comando y notifica su resultado.")
    p_exec.add_argument("--tema", default=os.getenv("NTFY_TOPIC", "pruebas"))
    p_exec.add_argument("--nombre", help="Nombre descriptivo de la tarea")
    p_exec.add_argument("--dry-run", action="store_true")
    p_exec.add_argument("comando", nargs=argparse.REMAINDER)

    args = parser.parse_args(argv)
    cliente = NtfyClient(
        base_url=args.url,
        token=args.token,
        usuario=args.usuario,
        contrasena=args.contrasena,
    )
    if args.modo == "salud":
        return ejecutar_monitoreo(args, cliente)
    return ejecutar_tarea(args, cliente)


if __name__ == "__main__":
    raise SystemExit(main())
