"""A backend metrikái, kérésazonosítója és JSON-naplója (adatbázis nélkül)."""

import json
import logging

import httpx
import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

from pixie_api.config import Settings
from pixie_api.main import create_app
from pixie_api.observability import JsonFormatter, request_id
from pixie_api.services.clip import DIM, ClipUnavailableError, HttpClipClient

TOKEN = "unit-token"


@pytest.fixture
def client() -> TestClient:
    settings = Settings(
        database_url="postgresql+asyncpg://x:y@127.0.0.1:1/none",
        internal_token=TOKEN,
        jwt_secret="unit-jwt-secret-unit-jwt-secret-32",
        run_background=False,
    )
    # lifespan nélkül: a /healthz és a token-ellenőrzés nem nyúl az adatbázishoz
    return TestClient(create_app(settings))


def _count(route: str, status: str, method: str = "GET") -> float:
    labels = {"service": "backend", "method": method, "route": route, "status": status}
    return REGISTRY.get_sample_value("pixie_http_requests_total", labels) or 0.0


def test_route_template_label_and_request_id(client: TestClient) -> None:
    before = _count("/api/v1/posts/{post_id}", "403")
    r = client.get("/api/v1/posts/123", headers={"X-Request-ID": "from-frontend"})
    assert r.status_code == 403
    assert r.headers["X-Request-ID"] == "from-frontend"
    assert _count("/api/v1/posts/{post_id}", "403") == before + 1


def test_unknown_paths_share_one_label(client: TestClient) -> None:
    before = _count("unmatched", "404")
    client.get("/does/not/exist/1")
    client.get("/does/not/exist/2")
    assert _count("unmatched", "404") == before + 2


def test_route_label_with_string_param(client: TestClient) -> None:
    before = _count("/api/v1/users/{username}/followers", "403")
    client.get("/api/v1/users/alice/followers")
    assert _count("/api/v1/users/{username}/followers", "403") == before + 1


def test_generates_request_id_when_missing_or_invalid(client: TestClient) -> None:
    headers = {"X-Internal-Token": TOKEN}
    rid = client.get("/healthz", headers=headers).headers["X-Request-ID"]
    assert len(rid) == 16
    bad = client.get("/healthz", headers={**headers, "X-Request-ID": "x" * 200})
    assert bad.headers["X-Request-ID"] != "x" * 200


def test_json_formatter_includes_request_id() -> None:
    token = request_id.set("rid-1")
    try:
        record = logging.LogRecord("pixie_api", logging.WARNING, __file__, 1, "hiba", None, None)
        line = json.loads(JsonFormatter("backend").format(record))
    finally:
        request_id.reset(token)
    assert line == line | {"level": "warning", "msg": "hiba", "request_id": "rid-1"}
    assert line["service"] == "backend"


def _clip_count(op: str, outcome: str) -> float:
    labels = {"op": op, "outcome": outcome}
    return REGISTRY.get_sample_value("pixie_clip_requests_total", labels) or 0.0


async def test_clip_outcomes_are_counted() -> None:
    ok = httpx.MockTransport(lambda _r: httpx.Response(200, json={"embedding": [0.1] * DIM}))
    down = httpx.MockTransport(lambda _r: httpx.Response(503))
    before_ok, before_down = _clip_count("text", "ok"), _clip_count("text", "unavailable")
    await HttpClipClient("http://clip", transport=ok).embed_text("a")
    with pytest.raises(ClipUnavailableError):
        await HttpClipClient("http://clip", transport=down).embed_text("a")
    assert _clip_count("text", "ok") == before_ok + 1
    assert _clip_count("text", "unavailable") == before_down + 1
