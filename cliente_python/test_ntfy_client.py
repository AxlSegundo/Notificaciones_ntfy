import unittest
from unittest.mock import MagicMock

import requests

from cliente_python.ntfy_client import (
    NtfyAuthError,
    NtfyClient,
    NtfyConnectionError,
    NtfyRateLimitError,
    _normalizar_prioridad,
)


def _mock_response(status_code: int, json_data=None, text: str = "", headers=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    resp.headers = headers or {}
    if json_data is not None:
        resp.json.return_value = json_data
    else:
        resp.json.side_effect = ValueError("No JSON")
    return resp


class TestNtfyClient(unittest.TestCase):
    def test_normalizar_prioridad_valida(self):
        self.assertEqual(_normalizar_prioridad(1), 1)
        self.assertEqual(_normalizar_prioridad("5"), 5)
        self.assertEqual(_normalizar_prioridad("urgent"), 5)
        self.assertEqual(_normalizar_prioridad("alta"), 4)

    def test_normalizar_prioridad_invalida(self):
        with self.assertRaises(ValueError):
            _normalizar_prioridad(0)
        with self.assertRaises(ValueError):
            _normalizar_prioridad(6)
        with self.assertRaises(ValueError):
            _normalizar_prioridad("critica_desconocida")

    def test_enviar_alerta_con_bearer_y_utf8(self):
        session = MagicMock()
        session.post.return_value = _mock_response(200, {"id": "abc123", "topic": "pruebas"})

        cliente = NtfyClient(
            base_url="https://notificaciones.ejemplo.gob.mx/",
            token="tk_prueba",
            session=session,
        )
        res = cliente.enviar_alerta(
            tema="pruebas",
            mensaje="Respaldo completado con éxito",
            titulo="Oficialía Mayor — Aviso",
            prioridad="alta",
            etiquetas=["white_check_mark", "floppy_disk"],
        )

        self.assertEqual(res["id"], "abc123")
        _, kwargs = session.post.call_args
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer tk_prueba")
        self.assertIsNone(kwargs["auth"])
        self.assertEqual(kwargs["json"]["title"], "Oficialía Mayor — Aviso")
        self.assertEqual(kwargs["json"]["priority"], 4)
        self.assertEqual(kwargs["json"]["tags"], ["white_check_mark", "floppy_disk"])

    def test_enviar_alerta_basic_auth(self):
        session = MagicMock()
        session.post.return_value = _mock_response(200, {"id": "basic1"})

        cliente = NtfyClient(
            base_url="http://127.0.0.1:8080",
            usuario="emisor",
            contrasena="secreto",
            token="",
            session=session,
        )
        cliente.enviar_alerta(tema="pruebas", mensaje="Hola")
        _, kwargs = session.post.call_args
        self.assertEqual(kwargs["auth"], ("emisor", "secreto"))
        self.assertNotIn("Authorization", kwargs["headers"])

    def test_error_autenticacion_sin_reintentos(self):
        session = MagicMock()
        session.post.return_value = _mock_response(403, text="forbidden")

        cliente = NtfyClient(base_url="http://127.0.0.1:8080", reintentos=3, espera_base=0, session=session)
        with self.assertRaises(NtfyAuthError) as ctx:
            cliente.enviar_alerta(tema="pruebas", mensaje="Sin permiso")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(session.post.call_count, 1)

    def test_error_rate_limit(self):
        session = MagicMock()
        session.post.return_value = _mock_response(429, text="too many requests", headers={"Retry-After": "5"})

        cliente = NtfyClient(base_url="http://127.0.0.1:8080", session=session)
        with self.assertRaises(NtfyRateLimitError) as ctx:
            cliente.enviar_alerta(tema="pruebas", mensaje="Ráfaga")
        self.assertEqual(ctx.exception.retry_after, "5")

    def test_reintento_en_error_red_y_recuperacion(self):
        session = MagicMock()
        session.post.side_effect = [
            requests.ConnectionError("caída temporal"),
            _mock_response(503, text="unavailable"),
            _mock_response(200, {"id": "recuperado"}),
        ]

        cliente = NtfyClient(base_url="http://127.0.0.1:8080", reintentos=3, espera_base=0, session=session)
        res = cliente.enviar_alerta(tema="pruebas", mensaje="Prueba")
        self.assertEqual(res["id"], "recuperado")
        self.assertEqual(session.post.call_count, 3)

    def test_error_conexion_agota_reintentos(self):
        session = MagicMock()
        session.post.side_effect = requests.Timeout("timeout")

        cliente = NtfyClient(base_url="http://127.0.0.1:8080", reintentos=2, espera_base=0, session=session)
        with self.assertRaises(NtfyConnectionError):
            cliente.enviar_alerta(tema="pruebas", mensaje="Sin red")
        self.assertEqual(session.post.call_count, 2)

    def test_tema_vacio_falla(self):
        cliente = NtfyClient(base_url="http://127.0.0.1:8080", session=MagicMock())
        with self.assertRaises(ValueError):
            cliente.enviar_alerta(tema="   ", mensaje="Hola")


if __name__ == "__main__":
    unittest.main()
