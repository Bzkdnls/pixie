"""Metrikák (Prometheus), strukturált JSON-naplók és kérésazonosító.

- Minden kérés kap egy ``X-Request-ID``-t (a frontendtől érkezőt átvesszük, különben újat
  generálunk); ez szerepel a válaszfejlécben és minden naplósorban, így egy felhasználói
  művelet a frontend és a backend naplóiban is összekapcsolható.
- A HTTP-metrikák ``route`` címkéje az útvonal-sablon (pl. ``/api/v1/posts/{post_id}``),
  nem a konkrét URL, így a címkék száma (kardinalitás) korlátos marad.
- A metrikák külön porton (``METRICS_PORT``) érhetők el, a belső token nélkül, csak a
  megfigyelési hálózatról; az API-portra érkező kérésekhez továbbra is kell a token.
"""

import contextvars
import json
import logging
import re
import secrets
import sys
import time
from datetime import UTC, datetime
from typing import Any, Final, override

from prometheus_client import Counter, Gauge, Histogram, start_http_server
from starlette.types import ASGIApp, Message, Receive, Scope, Send

SERVICE: Final = "backend"
REQUEST_ID_HEADER: Final = "x-request-id"
_REQUEST_ID_RE: Final = re.compile(r"[A-Za-z0-9._-]{1,64}")

request_id: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

HTTP_REQUESTS = Counter(
    "pixie_http_requests_total",
    "Feldolgozott HTTP-kérések száma.",
    ["service", "method", "route", "status"],
)
HTTP_DURATION = Histogram(
    "pixie_http_request_duration_seconds",
    "HTTP-kérések kiszolgálási ideje.",
    ["service", "method", "route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)
HTTP_IN_PROGRESS = Gauge(
    "pixie_http_requests_in_progress", "Folyamatban lévő HTTP-kérések.", ["service"]
)
CLIP_REQUESTS = Counter(
    "pixie_clip_requests_total",
    "A CLIP szolgáltatás felé indított kérések kimenetel szerint (ok/unavailable/rejected).",
    ["op", "outcome"],
)
CLIP_DURATION = Histogram(
    "pixie_clip_request_duration_seconds",
    "A CLIP szolgáltatás válaszideje.",
    ["op"],
    buckets=(0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)
EMBEDDING_PENDING = Gauge(
    "pixie_embedding_pending_images", "Beágyazásra váró (még nem kereshető) képek száma."
)
EMBEDDING_LAG = Histogram(
    "pixie_embedding_lag_seconds",
    "Idő a poszt feltöltésétől a kép beágyazásáig (az AI-keresésben való megjelenésig).",
    buckets=(1, 2, 5, 10, 30, 60, 120, 300, 900, 3600),
)
EMBEDDING_REJECTED = Counter(
    "pixie_embedding_rejected_total", "A CLIP által elutasított (nem beágyazható) képek."
)


def _route_of(scope: Scope) -> str:
    """Az útvonal-sablon; ismeretlen útvonalnál ``unmatched`` (korlátos kardinalitás).

    A beágyazott routerek (``include_router(prefix=...)``) útvonala a ``scope["route"]``-ban
    az előtag nélkül szerepel, ezért az előtagot a tényleges útvonalból állítjuk vissza.
    """
    route: Any = scope.get("route")
    if route is None:
        return "unmatched"
    template = str(getattr(route, "path", "unmatched"))
    path = str(scope.get("path", ""))
    params: dict[str, Any] = scope.get("path_params") or {}
    try:
        rendered = str(route.path_format).format(**params)
    except (AttributeError, KeyError, IndexError, ValueError):
        return template
    if rendered and path.endswith(rendered):
        return path[: len(path) - len(rendered)] + template
    return template


class ObservabilityMiddleware:
    """Tiszta ASGI middleware: kérésazonosító, metrikák és hozzáférési napló."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.log = logging.getLogger("pixie_api.access")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = dict(scope["headers"]).get(REQUEST_ID_HEADER.encode(), b"").decode("latin-1")
        rid = incoming if _REQUEST_ID_RE.fullmatch(incoming) else secrets.token_hex(8)
        token = request_id.set(rid)
        status = 500
        start = time.perf_counter()

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message["status"])
                headers = list(message.get("headers", []))
                headers.append((REQUEST_ID_HEADER.encode(), rid.encode()))
                message["headers"] = headers
            await send(message)

        HTTP_IN_PROGRESS.labels(SERVICE).inc()
        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            HTTP_IN_PROGRESS.labels(SERVICE).dec()
            elapsed = time.perf_counter() - start
            method, route = str(scope["method"]), _route_of(scope)
            HTTP_REQUESTS.labels(SERVICE, method, route, str(status)).inc()
            HTTP_DURATION.labels(SERVICE, method, route).observe(elapsed)
            if route != "/healthz":
                self.log.info(
                    "%s %s %s",
                    method,
                    route,
                    status,
                    extra={
                        "http": {
                            "method": method,
                            "route": route,
                            "status": status,
                            "duration_ms": round(elapsed * 1000, 1),
                        }
                    },
                )
            request_id.reset(token)


class JsonFormatter(logging.Formatter):
    """Egy naplósor = egy JSON-objektum (``docker compose logs`` + ``jq`` szűrhető)."""

    def __init__(self, service: str) -> None:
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
            "request_id": request_id.get(),
        }
        http: Any = getattr(record, "http", None)
        if http is not None:
            entry["http"] = http
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def configure_logging(*, json_format: bool) -> None:
    """A gyökér- és a uvicorn-naplózók egységes beállítása."""
    handler = logging.StreamHandler(sys.stdout)
    if json_format:
        handler.setFormatter(JsonFormatter(SERVICE))
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error"):
        lg = logging.getLogger(name)
        lg.handlers.clear()
        lg.propagate = True
    # a hozzáférési naplót az ObservabilityMiddleware írja (útvonal-sablonnal, request id-vel)
    logging.getLogger("uvicorn.access").disabled = True


def start_metrics_server(port: int) -> None:
    """Prometheus-végpont külön porton (0 = kikapcsolva, pl. tesztekben)."""
    if port:
        start_http_server(port)
