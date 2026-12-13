"""Minimális HTTP API a CLIP modell elé (csak standard könyvtár, nincs web-keretrendszer).

Végpontok:
- ``GET  /healthz``     → ``{"status": "ok", "model": ..., "dim": 512}``
- ``POST /embed/text``  → törzs: ``{"text": "..."}``; válasz: ``{"embedding": [512 float]}``
- ``POST /embed/image`` → törzs: a kép nyers bájtjai; válasz: ``{"embedding": [512 float]}``

A szolgáltatás csak a backend belső hálózatán érhető el; port nincs publikálva.
"""

import json
import logging
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Final, cast, override

from pixie_clip.model import ClipModel, InvalidInputError, Vector

MAX_IMAGE_BYTES: Final = 10 * 1024 * 1024
MAX_JSON_BYTES: Final = 16 * 1024

log = logging.getLogger("pixie_clip")


class _HttpError(Exception):
    def __init__(self, status: HTTPStatus, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


class ClipServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], model: ClipModel, concurrency: int) -> None:
        super().__init__(address, ClipHandler)
        self.model = model
        # egyszerre legfeljebb ennyi inferencia (a CPU-szálak túlfoglalása ellen)
        self.slots = threading.BoundedSemaphore(concurrency)


class ClipHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "pixie-clip/1"
    sys_version = ""

    @property
    def app(self) -> ClipServer:
        return cast("ClipServer", self.server)

    @override
    def log_message(self, format: str, *args: Any) -> None:
        if self.path != "/healthz":
            log.info("%s %s", self.address_string(), format % args)

    def _send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self, limit: int) -> bytes:
        if self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            raise _HttpError(HTTPStatus.LENGTH_REQUIRED, "chunked body not supported")
        raw_len = self.headers.get("Content-Length")
        if raw_len is None or not raw_len.isdigit():
            self.close_connection = True
            raise _HttpError(HTTPStatus.LENGTH_REQUIRED, "Content-Length required")
        length = int(raw_len)
        if length > limit:
            # a törzset nem olvassuk be → a kapcsolat nem használható tovább
            self.close_connection = True
            raise _HttpError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, f"body exceeds {limit} bytes")
        if length == 0:
            raise _HttpError(HTTPStatus.BAD_REQUEST, "empty body")
        return self.rfile.read(length)

    def _embedding(self, vec: Vector) -> dict[str, Any]:
        return {"embedding": [round(float(x), 7) for x in vec], "dim": len(vec)}

    def do_GET(self) -> None:
        if self.path == "/healthz":
            info = self.app.model.info
            self._send_json(HTTPStatus.OK, {"status": "ok", "model": info.name, "dim": info.dim})
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"detail": "not found"})

    def do_POST(self) -> None:
        handlers = {"/embed/text": self._embed_text, "/embed/image": self._embed_image}
        handler = handlers.get(self.path)
        if handler is None:
            self.close_connection = True  # a törzset nem olvastuk be
            self._send_json(HTTPStatus.NOT_FOUND, {"detail": "not found"})
            return
        try:
            payload = handler()
        except _HttpError as e:
            self._send_json(e.status, {"detail": e.detail})
        except InvalidInputError as e:
            self._send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"detail": str(e)})
        except Exception:
            log.exception("inferencia hiba")
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"detail": "internal error"})
        else:
            self._send_json(HTTPStatus.OK, payload)

    def _embed_text(self) -> dict[str, Any]:
        raw = self._read_body(MAX_JSON_BYTES)
        try:
            data: Any = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise _HttpError(HTTPStatus.BAD_REQUEST, "invalid JSON") from None
        text: Any = cast("dict[str, Any]", data).get("text") if isinstance(data, dict) else None
        if not isinstance(text, str):
            raise _HttpError(HTTPStatus.BAD_REQUEST, "'text' (string) is required")
        with self.app.slots:
            return self._embedding(self.app.model.embed_text(text))

    def _embed_image(self) -> dict[str, Any]:
        raw = self._read_body(MAX_IMAGE_BYTES)
        with self.app.slots:
            return self._embedding(self.app.model.embed_image(raw))
