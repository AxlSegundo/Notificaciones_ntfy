from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Any, Iterable, Optional

import requests

PRIORIDADES: dict[str, int] = {
    "min": 1,
    "low": 2,
    "default": 3,
    "high": 4,
    "max": 5,
    "urgent": 5,
    "baja": 2,
    "normal": 3,
    "alta": 4,
    "urgente": 5,
}


class NtfyError(Exception):
    def __init__(self, mensaje: str, status_code: Optional[int] = None) -> None:
        super().__init__(mensaje)
        self.status_code = status_code


class NtfyAuthError(NtfyError):
    pass


class NtfyRateLimitError(NtfyError):
    def __init__(
        self,
        mensaje: str,
        status_code: int = 429,
        retry_after: Optional[str] = None,
    ) -> None:
        super().__init__(mensaje, status_code=status_code)
        self.retry_after = retry_after


class NtfyConnectionError(NtfyError):
    pass


def _normalizar_prioridad(prioridad: int | str) -> int:
    if isinstance(prioridad, bool):
        raise ValueError("La prioridad debe ser un entero entre 1 y 5 o un nombre válido.")
    if isinstance(prioridad, int):
        if 1 <= prioridad <= 5:
            return prioridad
        raise ValueError(f"Prioridad fuera de rango (1-5): {prioridad}")
    clave = str(prioridad).strip().lower()
    if clave.isdigit():
        valor = int(clave)
        if 1 <= valor <= 5:
            return valor
    if clave in PRIORIDADES:
        return PRIORIDADES[clave]
    raise ValueError(
        f"Prioridad no válida: {prioridad!r}. Usa 1-5 o {', '.join(PRIORIDADES)}."
    )


class NtfyClient:
    def __init__(
        self,
        base_url: Optional[str] = None,
        token: Optional[str] = None,
        usuario: Optional[str] = None,
        contrasena: Optional[str] = None,
        timeout: float = 10.0,
        reintentos: int = 3,
        espera_base: float = 1.0,
        verificar_ssl: bool = True,
        session: Optional[requests.Session] = None,
    ) -> None:
        url = (base_url or os.getenv("NTFY_URL") or os.getenv("NTFY_BASE_URL") or "http://127.0.0.1:8080").strip()
        self.base_url = url.rstrip("/")
        self.token = token if token is not None else os.getenv("NTFY_TOKEN")
        self.usuario = usuario if usuario is not None else os.getenv("NTFY_USER")
        self.contrasena = contrasena if contrasena is not None else os.getenv("NTFY_PASSWORD")
        self.timeout = timeout
        self.reintentos = max(1, reintentos)
        self.espera_base = espera_base
        self.verificar_ssl = verificar_ssl
        self._session = session or requests.Session()

    def _construir_auth(self) -> tuple[dict[str, str], Optional[tuple[str, str]]]:
        headers: dict[str, str] = {"Content-Type": "application/json; charset=utf-8"}
        auth: Optional[tuple[str, str]] = None
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        elif self.usuario and self.contrasena is not None:
            auth = (self.usuario, self.contrasena)
        return headers, auth

    def verificar_salud(self) -> dict[str, Any]:
        url = f"{self.base_url}/v1/health"
        try:
            resp = self._session.get(url, timeout=self.timeout, verify=self.verificar_ssl)
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as exc:
            raise NtfyConnectionError(f"No se pudo verificar salud en {url}: {exc}") from exc

    def enviar_alerta(
        self,
        tema: str,
        mensaje: str,
        titulo: Optional[str] = None,
        prioridad: int | str = 3,
        etiquetas: Optional[Iterable[str]] = None,
        click: Optional[str] = None,
        acciones: Optional[list[dict[str, Any]]] = None,
    ) -> dict[str, Any]:
        tema_limpio = tema.strip().strip("/")
        if not tema_limpio:
            raise ValueError("El tema (topic) no puede estar vacío.")

        payload: dict[str, Any] = {
            "topic": tema_limpio,
            "message": mensaje,
            "priority": _normalizar_prioridad(prioridad),
        }
        if titulo:
            payload["title"] = titulo
        if etiquetas:
            lista_etiquetas = [str(e).strip() for e in etiquetas if str(e).strip()]
            if lista_etiquetas:
                payload["tags"] = lista_etiquetas
        if click:
            payload["click"] = click
        if acciones:
            payload["actions"] = acciones

        headers, auth = self._construir_auth()
        ultimo_error: Optional[Exception] = None

        for intento in range(1, self.reintentos + 1):
            try:
                resp = self._session.post(
                    self.base_url,
                    json=payload,
                    headers=headers,
                    auth=auth,
                    timeout=self.timeout,
                    verify=self.verificar_ssl,
                )
            except requests.RequestException as exc:
                ultimo_error = NtfyConnectionError(
                    f"Error de conexión hacia {self.base_url} (intento {intento}/{self.reintentos}): {exc}"
                )
                if intento < self.reintentos:
                    time.sleep(self.espera_base * (2 ** (intento - 1)))
                    continue
                raise ultimo_error from exc

            if resp.status_code in (200, 201):
                try:
                    return resp.json()
                except ValueError:
                    return {"status": resp.status_code, "raw": resp.text}

            if resp.status_code in (401, 403):
                raise NtfyAuthError(
                    f"Acceso denegado (HTTP {resp.status_code}) en tema '{tema_limpio}': {resp.text.strip()}",
                    status_code=resp.status_code,
                )

            if resp.status_code == 429:
                retry_after = resp.headers.get("Retry-After")
                raise NtfyRateLimitError(
                    f"Límite de peticiones excedido (HTTP 429) en '{tema_limpio}'.",
                    status_code=429,
                    retry_after=retry_after,
                )

            if resp.status_code >= 500:
                ultimo_error = NtfyError(
                    f"Error del servidor ntfy (HTTP {resp.status_code}): {resp.text.strip()}",
                    status_code=resp.status_code,
                )
                if intento < self.reintentos:
                    time.sleep(self.espera_base * (2 ** (intento - 1)))
                    continue
                raise ultimo_error

            raise NtfyError(
                f"Respuesta inesperada de ntfy (HTTP {resp.status_code}): {resp.text.strip()}",
                status_code=resp.status_code,
            )

        assert ultimo_error is not None
        raise ultimo_error


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Envía una alerta autenticada al servidor ntfy de la Oficialía Mayor."
    )
    parser.add_argument("-u", "--url", help="URL base de ntfy (o variable NTFY_URL)")
    parser.add_argument("-t", "--tema", required=True, help="Tema destino (ej. pruebas)")
    parser.add_argument("-m", "--mensaje", required=True, help="Cuerpo del mensaje")
    parser.add_argument("--titulo", help="Título de la notificación")
    parser.add_argument("--prioridad", default="3", help="Prioridad 1-5 o min/low/default/high/urgent")
    parser.add_argument("--etiquetas", help="Etiquetas separadas por coma (ej. warning,server)")
    parser.add_argument("--click", help="URL a abrir al tocar la notificación")
    parser.add_argument("--token", help="Token Bearer (o variable NTFY_TOKEN)")
    parser.add_argument("--usuario", help="Usuario Basic Auth (o variable NTFY_USER)")
    parser.add_argument("--contrasena", help="Contraseña Basic Auth (o variable NTFY_PASSWORD)")
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = _parse_args(argv)
    etiquetas = args.etiquetas.split(",") if args.etiquetas else None
    cliente = NtfyClient(
        base_url=args.url,
        token=args.token,
        usuario=args.usuario,
        contrasena=args.contrasena,
    )
    try:
        resultado = cliente.enviar_alerta(
            tema=args.tema,
            mensaje=args.mensaje,
            titulo=args.titulo,
            prioridad=args.prioridad,
            etiquetas=etiquetas,
            click=args.click,
        )
        print(json.dumps(resultado, ensure_ascii=False))
        return 0
    except NtfyError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
