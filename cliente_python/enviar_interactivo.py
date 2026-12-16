from __future__ import annotations

import getpass
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Optional

from cliente_python.ntfy_client import NtfyClient, NtfyError

RUTA_CANALES = Path(__file__).with_name("canales.json")


def _pedir(etiqueta: str, defecto: str = "", obligatorio: bool = False) -> str:
    sufijo = f" [{defecto}]" if defecto else ""
    while True:
        valor = input(f"{etiqueta}{sufijo}: ").strip()
        if not valor:
            valor = defecto
        if valor or not obligatorio:
            return valor
        print("Este campo es obligatorio.")


def _canales_desde_docker(usuario: str) -> Optional[tuple[bool, list[str]]]:
    try:
        proc = subprocess.run(
            ["docker", "exec", "servidor", "ntfy", "user", "list"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None

    usuario_actual: Optional[str] = None
    es_admin = False
    canales_usuario: list[str] = []
    todos_canales: list[str] = []

    for linea in proc.stdout.splitlines():
        m_user = re.match(r"^user\s+(\S+)\s+\(role:\s+(\S+),", linea.strip())
        if m_user:
            usuario_actual = m_user.group(1)
            if usuario_actual == usuario and m_user.group(2) == "admin":
                es_admin = True
            continue
        m_topic = re.search(r"(read-write|write-only|read-only)\s+access\s+to\s+topic\s+(\S+)", linea)
        if m_topic:
            permiso, tema = m_topic.group(1), m_topic.group(2)
            if tema not in todos_canales:
                todos_canales.append(tema)
            if usuario_actual == usuario and permiso in ("write-only", "read-write") and tema not in canales_usuario:
                canales_usuario.append(tema)

    if es_admin:
        return True, todos_canales
    return False, canales_usuario


def _canales_desde_archivo(usuario: Optional[str]) -> list[tuple[str, str]]:
    if not RUTA_CANALES.exists():
        return []
    try:
        datos = json.loads(RUTA_CANALES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    entradas = datos.get(usuario) if usuario and usuario in datos else datos.get("*", [])
    resultado: list[tuple[str, str]] = []
    for item in entradas:
        if isinstance(item, str):
            resultado.append((item, ""))
        elif isinstance(item, dict) and item.get("tema"):
            resultado.append((str(item["tema"]), str(item.get("descripcion", ""))))
    return resultado


def _obtener_canales_permitidos(usuario: Optional[str]) -> tuple[bool, list[tuple[str, str]]]:
    descripciones = {tema: desc for tema, desc in _canales_desde_archivo(usuario)}
    if usuario:
        info_docker = _canales_desde_docker(usuario)
        if info_docker is not None:
            es_admin, temas = info_docker
            lista = [(t, descripciones.get(t, "")) for t in temas]
            return es_admin, lista
    return False, _canales_desde_archivo(usuario)


def _seleccionar_tema(usuario: Optional[str], ultimo: str) -> str:
    es_admin, canales = _obtener_canales_permitidos(usuario)
    if canales:
        encabezado = (
            f"Canales disponibles (rol admin — puedes escribir a cualquiera):"
            if es_admin
            else f"Canales con permiso de envío para '{usuario}':"
        )
        print(encabezado)
        for idx, (tema, desc) in enumerate(canales, start=1):
            sufijo = f" — {desc}" if desc else ""
            print(f"  {idx}. {tema}{sufijo}")
        opcion_manual = len(canales) + 1
        print(f"  {opcion_manual}. Otro (escribir manualmente)")
        eleccion = _pedir("Elige un canal", "1")
        if eleccion.isdigit():
            num = int(eleccion)
            if 1 <= num <= len(canales):
                return canales[num - 1][0]
        elif eleccion:
            return eleccion
    elif usuario:
        print(f"Aviso: no se encontraron canales con permiso de envío registrados para '{usuario}'.")
    return _pedir("Tema destino", ultimo, obligatorio=True)


def _configurar_cliente() -> tuple[NtfyClient, Optional[str]]:
    url_defecto = os.getenv("NTFY_URL") or os.getenv("NTFY_BASE_URL") or "http://127.0.0.1:8080"
    url = _pedir("URL del servidor", url_defecto, obligatorio=True)

    token_env = os.getenv("NTFY_TOKEN", "").strip()
    usuario_env = os.getenv("NTFY_USER", "").strip()
    pass_env = os.getenv("NTFY_PASSWORD")

    if token_env:
        print("Usando NTFY_TOKEN del entorno.")
        return NtfyClient(base_url=url, token=token_env), usuario_env or None

    if usuario_env and pass_env is not None:
        print(f"Usando credenciales del entorno ({usuario_env}).")
        return NtfyClient(base_url=url, usuario=usuario_env, contrasena=pass_env), usuario_env

    modo = _pedir("Autenticación (1=Usuario/Contraseña, 2=Token)", "1")
    if modo == "2":
        token = ""
        while not token:
            token = getpass.getpass("Token Bearer (tk_...): ").strip()
        return NtfyClient(base_url=url, token=token), None

    usuario = _pedir("Usuario", "emisor", obligatorio=True)
    contrasena = getpass.getpass("Contraseña: ")
    return NtfyClient(base_url=url, usuario=usuario, contrasena=contrasena), usuario


def main() -> int:
    print("=== Envío interactivo de notificaciones (ntfy) ===")
    try:
        cliente, usuario = _configurar_cliente()
        tema_ultimo = os.getenv("NTFY_TOPIC", "pruebas")

        while True:
            print(
                "\nGuía rápida:\n"
                "  - Tema destino: canal o grupo donde llegará el aviso (ej. pruebas, avisos_oficina).\n"
                "  - Prioridad: urgencia del aviso en el celular (1=mínima a 5=urgente; 3 es normal).\n"
                "  - Etiquetas: emojis opcionales en el título (ej. white_check_mark=✅, warning=⚠️, rotating_light=🚨).\n"
            )
            tema = _seleccionar_tema(usuario, tema_ultimo)
            tema_ultimo = tema
            titulo = _pedir("Título (opcional)")
            mensaje = _pedir("Mensaje", obligatorio=True)
            prioridad = _pedir("Prioridad (1=min, 2=baja, 3=normal, 4=alta, 5=urgente)", "3")
            etiquetas_raw = _pedir("Etiquetas separadas por coma (opcional, ej. white_check_mark,warning)")
            etiquetas = [e.strip() for e in etiquetas_raw.split(",") if e.strip()] or None

            try:
                res = cliente.enviar_alerta(
                    tema=tema,
                    mensaje=mensaje,
                    titulo=titulo or None,
                    prioridad=prioridad,
                    etiquetas=etiquetas,
                )
                print(f"Notificación enviada correctamente (ID: {res.get('id', 'ok')}).")
            except (NtfyError, ValueError) as exc:
                print(f"ERROR: {exc}", file=sys.stderr)

            otra = _pedir("¿Enviar otra notificación? (s/N)", "n").lower()
            if otra not in ("s", "si", "sí", "y", "yes"):
                break
        return 0
    except (KeyboardInterrupt, EOFError):
        print("\nCancelado.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
