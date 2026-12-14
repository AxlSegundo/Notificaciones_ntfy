from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import requests

PROYECTO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROYECTO_DIR)

from cliente_python.ntfy_client import NtfyClient


def _run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=PROYECTO_DIR, capture_output=True, text=True, check=check)


def _esperar_salud(url: str = "http://127.0.0.1:8080/v1/health", intentos: int = 30) -> float:
    inicio = time.monotonic()
    for _ in range(intentos):
        try:
            r = requests.get(url, timeout=2)
            if r.status_code == 200 and r.json().get("healthy") is True:
                return round(time.monotonic() - inicio, 2)
        except requests.RequestException:
            pass
        time.sleep(1)
    raise RuntimeError("El servidor ntfy no alcanzó estado healthy a tiempo.")


def _esperar_url_tunel(intentos: int = 35, excluir: str | None = None) -> str:
    patron = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
    for _ in range(intentos):
        out = _run(["docker", "logs", "tunel"], check=False)
        texto = (out.stdout or "") + "\n" + (out.stderr or "")
        hallazgos = patron.findall(texto)
        candidatos = [u for u in hallazgos if u != excluir]
        if candidatos:
            url = candidatos[-1]
            pos = texto.rfind(url)
            if "Registered tunnel connection" in texto[pos:]:
                return url
        time.sleep(1)
    raise RuntimeError("No se obtuvo nueva URL pública registrada del túnel tras reiniciar.")


def _crear_token_temporal() -> str:
    out = _run(["docker", "exec", "servidor", "ntfy", "token", "add", "--expires=30m", "--label=resiliencia-tmp", "axel"])
    for palabra in out.stdout.split():
        if palabra.startswith("tk_"):
            return palabra
    raise RuntimeError(f"No se pudo extraer token temporal: {out.stdout}")


def _revocar_token_temporal(token: str) -> None:
    _run(["docker", "exec", "servidor", "ntfy", "token", "remove", "axel", token], check=False)


def main() -> int:
    token = _crear_token_temporal()
    try:
        cliente_local = NtfyClient(base_url="http://127.0.0.1:8080", token=token)

        print("=== ESCENARIO 1: SIMULACIÓN DE REINICIO DEL EQUIPO / STACK ===")
        previo = cliente_local.enviar_alerta(
            tema="pruebas",
            titulo="Resiliencia — Antes de reinicio",
            mensaje="Marcador de persistencia previo al reinicio completo del stack.",
            prioridad=2,
            etiquetas=["floppy_disk"],
        )
        marcador_id = previo["id"]
        print(f"Mensaje marcador publicado antes del reinicio: id={marcador_id}")

        _run(["docker", "compose", "down"])
        _run(["docker", "compose", "up", "-d"])
        seg_salud = _esperar_salud()
        url_tunel_1 = _esperar_url_tunel()
        print(f"Stack recuperado: servidor healthy en {seg_salud}s | túnel activo: {url_tunel_1}")

        resp_cache = requests.get(
            "http://127.0.0.1:8080/pruebas/json?poll=1&since=all",
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
        )
        ids = [json.loads(l)["id"] for l in resp_cache.text.splitlines() if l.strip() and json.loads(l).get("event") == "message"]
        assert marcador_id in ids, f"No se encontró el mensaje marcador {marcador_id} en caché tras reinicio"
        print(f"Persistencia confirmada tras reinicio: {marcador_id} presente en cache.db (total caché={len(ids)}).")

        print("\n=== ESCENARIO 2: SIMULACIÓN DE CAÍDA TEMPORAL DE INTERNET (TÚNEL) ===")
        _run(["docker", "compose", "stop", "tunel"])
        salud_durante_corte = cliente_local.verificar_salud()
        msg_offline = cliente_local.enviar_alerta(
            tema="pruebas",
            titulo="Resiliencia — Durante corte de túnel",
            mensaje="Servicio local operativo mientras el túnel está desconectado.",
            prioridad=3,
            etiquetas=["warning"],
        )
        print(f"Durante corte de túnel: salud={salud_durante_corte} | envío local OK (id={msg_offline['id']}).")
        time.sleep(3)

        _run(["docker", "compose", "start", "tunel"])
        url_tunel_2 = _esperar_url_tunel(excluir=url_tunel_1)
        print(f"Túnel reconectado automáticamente: {url_tunel_2}")
        time.sleep(6)
        seg_dns = _esperar_salud(f"{url_tunel_2}/v1/health", intentos=25)
        print(f"Endpoint HTTPS público accesible tras propagación DNS ({seg_dns}s).")

        cliente_https = NtfyClient(base_url=url_tunel_2, token=token, reintentos=4, espera_base=1.5)
        msg_online = cliente_https.enviar_alerta(
            tema="pruebas",
            titulo="Resiliencia — Túnel restablecido",
            mensaje="Publicación HTTPS verificada tras recuperar la conectividad.",
            prioridad=2,
            etiquetas=["white_check_mark"],
        )
        print(f"Publicación externa por HTTPS recuperada: id={msg_online['id']}.")

        print("\n=== ESCENARIO 3: SATURACIÓN CONTROLADA DE MENSAJES ===")
        def _enviar_uno(_: int) -> int:
            r = requests.post(
                "http://127.0.0.1:8080/pruebas",
                data="saturacion controlada",
                headers={"X-Forwarded-For": "198.51.100.77"},
                timeout=5,
            )
            return r.status_code

        inicio_sat = time.monotonic()
        with ThreadPoolExecutor(max_workers=12) as pool:
            codigos = list(pool.map(_enviar_uno, range(90)))
        duracion_sat = round(time.monotonic() - inicio_sat, 2)
        conteo: dict[int, int] = {}
        for c in codigos:
            conteo[c] = conteo.get(c, 0) + 1

        salud_post = cliente_local.verificar_salud()
        msg_post = cliente_local.enviar_alerta(
            tema="pruebas",
            titulo="Resiliencia — Post saturación",
            mensaje=f"Ráfaga de 90 peticiones en {duracion_sat}s absorbida correctamente ({conteo}).",
            prioridad=2,
            etiquetas=["shield"],
        )
        print(f"Resultados de ráfaga (90 peticiones en {duracion_sat}s): {conteo}")
        print(f"Salud post-saturación: {salud_post} | Envío normal OK (id={msg_post['id']}).")
        assert 429 in conteo, "Se esperaba activación de HTTP 429 ante la ráfaga."
        assert salud_post.get("healthy") is True, "El servidor no permaneció healthy tras la saturación."
        print("\nTODAS LAS PRUEBAS DE RESILIENCIA SUPERADAS CON ÉXITO.")
        return 0
    finally:
        _revocar_token_temporal(token)


if __name__ == "__main__":
    raise SystemExit(main())
