"""Metrikák (Prometheus), strukturált JSON-naplók és kérésazonosító a webes felülethez.

A frontend a felhasználó által ténylegesen érzékelt kiszolgálást méri, ezért az
elérhetőségi és késleltetési SLO-k (docs/observability.md) ezekre a metrikákra épülnek.

A gunicorn több workerrel fut, ezért a metrikák a ``prometheus_client`` többfolyamatos
módjában (``PROMETHEUS_MULTIPROC_DIR``) gyűlnek, és a master folyamat szolgálja ki őket
külön porton (lásd ``gunicorn_conf.py``). A ``X-Request-ID`` a backend felé is továbbmegy.
"""

import json
import logging
import re
import secrets
import sys
import time
from datetime import UTC, datetime
from typing import Any, Final, override

from flask import Flask, g, has_request_context, request
from prometheus_client import CollectorRegistry, Counter, Histogram
from werkzeug.wrappers import Response

SERVICE: Final = "frontend"
REQUEST_ID_HEADER: Final = "X-Request-ID"
_REQUEST_ID_RE: Final = re.compile(r"[A-Za-z0-9._-]{1,64}")
_QUIET_PREFIXES: Final = ("/healthz", "/static/")

# saját registry: éles futásban a gunicorn master a workerek fájljaiból gyűjt (multiprocess),
# így ez csak a folyamaton belüli (teszt) olvasáshoz kell, és nem ütközik más csomagokkal
REGISTRY = CollectorRegistry()

HTTP_REQUESTS = Counter(
    "pixie_http_requests_total",
    "Feldolgozott HTTP-kérések száma.",
    ["service", "method", "route", "status"],
    registry=REGISTRY,
)
HTTP_DURATION = Histogram(
    "pixie_http_request_duration_seconds",
    "HTTP-kérések kiszolgálási ideje.",
    ["service", "method", "route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
    registry=REGISTRY,
)

log = logging.getLogger("pixie_web.access")


def current_request_id() -> str:
    return str(g.get("request_id", "-")) if has_request_context() else "-"


def install(app: Flask) -> None:
    """Kérésazonosító, metrikák és hozzáférési napló horgai.

    A többi ``before_request`` előtt kell regisztrálni: a belépés-ellenőrzés korai
    átirányítása is kapjon kérésazonosítót és kerüljön be a metrikákba.
    """

    @app.before_request
    def _start() -> None:
        incoming = request.headers.get(REQUEST_ID_HEADER, "")
        g.request_id = incoming if _REQUEST_ID_RE.fullmatch(incoming) else secrets.token_hex(8)
        g.request_start = time.perf_counter()

    @app.after_request
    def _finish(resp: Response) -> Response:
        resp.headers[REQUEST_ID_HEADER] = current_request_id()
        start: float | None = g.get("request_start")
        if start is None:
            return resp
        elapsed = time.perf_counter() - start
        route = request.url_rule.rule if request.url_rule is not None else "unmatched"
        # hibánál a tényleges kimenetel (pl. 503), akkor is, ha a válasz popupos átirányítás
        status: int = g.get("outcome_status") or resp.status_code
        HTTP_REQUESTS.labels(SERVICE, request.method, route, str(status)).inc()
        HTTP_DURATION.labels(SERVICE, request.method, route).observe(elapsed)
        if not request.path.startswith(_QUIET_PREFIXES):
            log.info(
                "%s %s %s",
                request.method,
                route,
                status,
                extra={
                    "http": {
                        "method": request.method,
                        "route": route,
                        "status": status,
                        "duration_ms": round(elapsed * 1000, 1),
                    }
                },
            )
        return resp


class JsonFormatter(logging.Formatter):
    """Egy naplósor = egy JSON-objektum (``docker compose logs`` + ``jq`` szűrhető)."""

    def __init__(self, service: str = SERVICE) -> None:
        super().__init__()
        self.service = service

    @override
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "service": self.service,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": current_request_id(),
        }
        http: Any = getattr(record, "http", None)
        if http is not None:
            entry["http"] = http
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def configure_logging(*, json_format: bool) -> None:
    handler = logging.StreamHandler(sys.stdout)
    if json_format:
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
