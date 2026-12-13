"""Flask-alkalmazás hamis backenddel (httpx.MockTransport).

A válaszok valódi API-válaszokból rögzítve: tests/fixtures/api/responses.json.
"""

import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.fernet import Fernet
from flask import Flask
from flask.testing import FlaskClient

from pixie_web import create_app
from pixie_web.config import Config

FIXTURES: dict[str, Any] = json.loads(
    (Path(__file__).parents[2] / "fixtures" / "api" / "responses.json").read_text(encoding="utf-8")
)
TOKEN = "internal-test-token"

ROUTES: dict[tuple[str, str], str] = {
    ("POST", "/auth/login"): "login",
    ("POST", "/auth/register"): "login",
    ("POST", "/auth/refresh"): "login",
    ("GET", "/me"): "me",
    ("GET", "/feed"): "feed",
    ("GET", "/suggestions"): "suggestions",
    ("GET", "/posts/1"): "post",
    ("GET", "/posts/1/comments"): "comments",
    ("GET", "/posts/1/likes"): "likers",
    ("GET", "/users/alice_e2e"): "profile",
    ("GET", "/users/alice_e2e/posts"): "user_posts",
    ("GET", "/me/saved"): "saved",
    ("GET", "/tags/teszt/posts"): "tag",
    ("GET", "/messages"): "conversations",
    ("GET", "/messages/unread"): "unread",
    ("GET", "/messages/with/alice_e2e"): "thread",
}

Handler = Callable[[httpx.Request], httpx.Response]


@dataclass
class FakeBackend:
    requests: list[httpx.Request] = field(default_factory=list[httpx.Request])
    overrides: dict[tuple[str, str], Handler] = field(
        default_factory=dict[tuple[str, str], Handler]
    )

    def on(self, method: str, path: str, handler: Handler) -> None:
        self.overrides[method, path] = handler

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        assert req.headers["X-Internal-Token"] == TOKEN
        path = req.url.path.removeprefix("/api/v1")
        if handler := self.overrides.get((req.method, path)):
            return handler(req)
        if path == "/search":
            return httpx.Response(
                200,
                json=FIXTURES[
                    {"hashtag": "search_tag"}.get(
                        req.url.params["type"], "search_" + req.url.params["type"]
                    )
                ],
            )
        if key := ROUTES.get((req.method, path)):
            return httpx.Response(200, json=FIXTURES[key])
        return httpx.Response(
            404, json={"title": "Not found", "detail": "nincs ilyen", "status": 404}
        )

    def sent(self, method: str, path: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == method and r.url.path == "/api/v1" + path]


@pytest.fixture
def backend() -> FakeBackend:
    return FakeBackend()


@pytest.fixture
def app(backend: FakeBackend) -> Flask:
    cfg = Config("http://backend", TOKEN, Fernet.generate_key().decode(), secure_cookies=False)
    app = create_app(cfg, transport=httpx.MockTransport(backend))
    app.testing = True
    return app


@pytest.fixture
def client(app: Flask) -> Iterator[FlaskClient]:
    with app.test_client() as c:
        yield c


def csrf_token(client: FlaskClient, path: str = "/login") -> str:
    html = client.get(path).get_data(as_text=True)
    m = re.search(r'name="csrf_token" value="([^"]+)"', html) or re.search(
        r'"X-CSRFToken": "([^"]+)"', html
    )
    assert m, "nincs CSRF token az oldalon"
    return m.group(1)


@pytest.fixture
def logged_in(client: FlaskClient) -> FlaskClient:
    tok = csrf_token(client)
    r = client.post("/login", data={"csrf_token": tok, "username": "bob.e2e", "password": "x" * 12})
    assert r.status_code == 302
    client.environ_base["HTTP_X_CSRFTOKEN"] = csrf_token(client, "/")
    return client
