"""A Flask frontend útvonalai hamis backenddel."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from flask import Flask
from flask.testing import FlaskClient

from pixie_web.blueprints.auth import safe_next
from pixie_web.text import NBSP, ago, count, rich_text
from tests.unit.frontend.conftest import FIXTURES, FakeBackend, csrf_token

HX = {"HX-Request": "true"}


def test_pages_require_login(client: FlaskClient) -> None:
    r = client.get("/u/alice_e2e")
    assert r.status_code == 302
    assert r.headers["Location"].startswith("/login?next=/u/alice_e2e")
    r = client.put("/p/1/like", headers=HX)
    assert r.headers.get("HX-Redirect", "").startswith("/login")


def test_healthz_and_security_headers(client: FlaskClient) -> None:
    r = client.get("/login")
    csp = r.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp
    assert "unsafe-inline" not in csp.split("script-src")[1].split(";")[0]
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert client.get("/healthz").json == {"status": "ok"}


def test_login_flow(client: FlaskClient, backend: FakeBackend) -> None:
    tok = csrf_token(client)
    r = client.post(
        "/login",
        data={"csrf_token": tok, "username": "bob.e2e", "password": "pw" * 6, "next": "/saved"},
    )
    assert r.status_code == 302
    assert r.headers["Location"] == "/saved"
    assert "HttpOnly" in r.headers["Set-Cookie"]
    assert "access-1" not in r.headers["Set-Cookie"]  # titkosított süti
    # a belépés utáni kérések már a tokennel mennek
    assert client.get("/").status_code == 200
    assert backend.sent("GET", "/feed")[0].headers["Authorization"] == "Bearer access-1"


def test_login_rejected(client: FlaskClient, backend: FakeBackend) -> None:
    backend.on("POST", "/auth/login", lambda _r: httpx.Response(401, json={"detail": "bad"}))
    tok = csrf_token(client)
    r = client.post("/login", data={"csrf_token": tok, "username": "bob", "password": "nope"})
    assert r.status_code == 401
    assert "Hibás felhasználónév vagy jelszó" in r.get_data(as_text=True)


def test_csrf_required(client: FlaskClient) -> None:
    r = client.post("/login", data={"username": "bob", "password": "x"})
    assert r.status_code == 400


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("/saved", "/saved"),
        ("//evil.com", "/"),
        ("https://evil.com/x", "/"),
        ("/\\evil.com", "/"),
        (None, "/"),
    ],
)
def test_safe_next(target: str | None, expected: str) -> None:
    assert safe_next(target) == expected


def test_feed_renders_posts(logged_in: FlaskClient) -> None:
    html = logged_in.get("/").get_data(as_text=True)
    assert 'id="post-2"' in html
    assert "/media/4/full" in html
    assert 'href="/tags/teszt"' in html


def test_post_page(logged_in: FlaskClient) -> None:
    html = logged_in.get("/p/1").get_data(as_text=True)
    assert 'data-count="3"' in html
    assert "Gyönyörű!" in html
    assert 'href="/u/bob.e2e"' in html  # @említés linkként


def test_missing_post_is_404(logged_in: FlaskClient) -> None:
    assert logged_in.get("/p/999").status_code == 404


def test_like_returns_oob_counter(logged_in: FlaskClient, backend: FakeBackend) -> None:
    post = {
        **FIXTURES["post"],
        "like_count": 5,
        "viewer": {**FIXTURES["post"]["viewer"], "liked": True},
    }
    backend.on(
        "PUT",
        "/posts/1/like",
        lambda _r: httpx.Response(200, json={"liked": True, "like_count": 5}),
    )
    backend.on("GET", "/posts/1", lambda _r: httpx.Response(200, json=post))
    r = logged_in.put("/p/1/like", headers=HX)
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert backend.sent("PUT", "/posts/1/like")
    assert "is-on" in html
    assert 'hx-swap-oob="true"' in html  # a számláló a poszton máshol is frissül
    assert "<strong>5</strong>" in html


def test_csrf_checked_for_logged_in_actions(logged_in: FlaskClient) -> None:
    del logged_in.environ_base["HTTP_X_CSRFTOKEN"]
    assert logged_in.put("/p/1/like", headers=HX).status_code == 400


def test_comment(logged_in: FlaskClient, backend: FakeBackend) -> None:
    created = {**FIXTURES_COMMENT, "body": "Új <b>komment</b> #jo"}
    backend.on("POST", "/posts/1/comments", lambda _r: httpx.Response(201, json=created))
    html = logged_in.post("/p/1/comments", data={"body": "Új komment"}, headers=HX).get_data(
        as_text=True
    )
    assert "&lt;b&gt;komment&lt;/b&gt;" in html  # escape-elve
    assert 'href="/tags/jo"' in html
    assert backend.sent("POST", "/posts/1/comments")


def test_search_modes(logged_in: FlaskClient) -> None:
    hx = {**HX, "HX-Target": "search-results"}
    assert "#teszt" in logged_in.get("/search?q=tes&type=hashtag", headers=hx).get_data(
        as_text=True
    )
    assert "alice_e2e" in logged_in.get("/search?q=ali&type=user", headers=hx).get_data(
        as_text=True
    )
    html = logged_in.get("/search?q=cat&type=image", headers=hx).get_data(as_text=True)
    assert "/media/10/thumb" in html
    assert "23%" in html


def test_image_search_when_clip_down(logged_in: FlaskClient, backend: FakeBackend) -> None:
    backend.on("GET", "/search", lambda _r: httpx.Response(503, json={"detail": "CLIP down"}))
    r = logged_in.get("/search?q=cat&type=image", headers={**HX, "HX-Target": "search-results"})
    assert r.status_code == 200
    assert "notice warn" in r.get_data(as_text=True)


def test_messages(logged_in: FlaskClient, backend: FakeBackend) -> None:
    html = logged_in.get("/messages/alice_e2e").get_data(as_text=True)
    assert "Szia Alice!" in html
    msg = {
        "id": 9,
        "body": "hello",
        "created_at": "2026-12-13T19:00:00Z",
        "from_me": True,
        "read": False,
    }
    backend.on("POST", "/messages/with/alice_e2e", lambda _r: httpx.Response(201, json=msg))
    r = logged_in.post("/messages/alice_e2e", data={"body": "hello"}, headers=HX)
    assert r.status_code == 204
    assert r.headers["HX-Trigger"] == "dm-sent"


def test_access_token_refresh(logged_in: FlaskClient, backend: FakeBackend) -> None:
    calls = {"n": 0}

    def feed(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(401, json={"detail": "expired"})
        assert req.headers["Authorization"] == "Bearer access-2"
        return httpx.Response(200, json={"items": [], "next_cursor": None})

    backend.on("GET", "/feed", feed)
    backend.on(
        "POST",
        "/auth/refresh",
        lambda _r: httpx.Response(
            200, json={"access_token": "access-2", "refresh_token": "r2", "token_type": "bearer"}
        ),
    )
    assert logged_in.get("/").status_code == 200
    assert calls["n"] == 2


def test_refresh_failure_logs_out(logged_in: FlaskClient, backend: FakeBackend) -> None:
    backend.on("GET", "/feed", lambda _r: httpx.Response(401, json={}))
    backend.on("POST", "/auth/refresh", lambda _r: httpx.Response(401, json={}))
    r = logged_in.get("/")
    assert r.status_code == 302
    assert r.headers["Location"].startswith("/login")


def test_create_requires_images(logged_in: FlaskClient) -> None:
    r = logged_in.post("/create", data={"caption": "x"})
    assert r.status_code == 422
    assert "legalább egy képet" in r.get_data(as_text=True)


def test_media_proxy_passes_etag(logged_in: FlaskClient, backend: FakeBackend) -> None:
    def image(req: httpx.Request) -> httpx.Response:
        if req.headers.get("If-None-Match") == '"abc"':
            return httpx.Response(304, headers={"ETag": '"abc"'})
        return httpx.Response(
            200, content=b"\xff\xd8jpeg", headers={"ETag": '"abc"', "content-type": "image/jpeg"}
        )

    backend.on("GET", "/images/4", image)
    r = logged_in.get("/media/4/thumb")
    assert r.data == b"\xff\xd8jpeg"
    assert r.headers["ETag"] == '"abc"'
    assert logged_in.get("/media/4/thumb", headers={"If-None-Match": '"abc"'}).status_code == 304
    assert backend.sent("GET", "/images/4")[0].url.params["size"] == "thumb"


# ---------------- szövegszűrők ----------------
def test_rich_text_escapes_and_links(app: Flask) -> None:
    with app.test_request_context():
        html = str(rich_text("<script>x</script> #Nyár @bob.e2e e@mail.hu site/#frag"))
    assert "<script>" not in html
    assert '<a class="tag" href="/tags/ny%C3%A1r">#Nyár</a>' in html
    assert '<a class="mention" href="/u/bob.e2e">@bob.e2e</a>' in html
    assert "e@mail.hu" in html
    assert "/tags/frag" not in html


def test_ago_and_count() -> None:
    now = datetime(2026, 6, 15, 12, tzinfo=UTC)
    assert ago(now - timedelta(seconds=10), now) == "most"
    assert ago(now - timedelta(minutes=5), now) == "5 perce"
    assert ago(now - timedelta(hours=3), now) == "3 órája"
    assert ago(now - timedelta(days=2), now) == "2 napja"
    assert ago(now - timedelta(days=15), now) == "2 hete"
    assert ago(datetime(2025, 3, 1, 12, tzinfo=UTC), now) == "2025. márc. 1."
    assert count(1234) == f"1{NBSP}234"
    assert count(12_345) == "12,3 E"
    assert count(2_000_000) == "2 M"


FIXTURES_COMMENT = {
    "id": 77,
    "author": {"username": "bob.e2e", "display_name": "", "avatar_version": None},
    "body": "",
    "created_at": "2026-12-13T19:00:00Z",
    "can_delete": True,
}


# ---------------- megfigyelhetőség ----------------
def _requests(route: str, status: str) -> float:
    from pixie_web.observability import REGISTRY  # noqa: PLC0415

    labels = {"service": "frontend", "method": "GET", "route": route, "status": status}
    return REGISTRY.get_sample_value("pixie_http_requests_total", labels) or 0.0


def test_metrics_use_route_template(logged_in: FlaskClient) -> None:
    before = _requests("/p/<int:post_id>", "200")
    missing = _requests("/p/<int:post_id>", "404")
    logged_in.get("/p/1")
    logged_in.get("/p/999")
    assert _requests("/p/<int:post_id>", "200") == before + 1
    assert _requests("/p/<int:post_id>", "404") == missing + 1


def test_early_redirect_is_measured(client: FlaskClient) -> None:
    before = _requests("/u/<username:username>", "302")
    client.get("/u/alice_e2e")
    assert _requests("/u/<username:username>", "302") == before + 1


def test_request_id_propagates_to_backend(logged_in: FlaskClient, backend: FakeBackend) -> None:
    r = logged_in.get("/", headers={"X-Request-ID": "trace-123"})
    assert r.headers["X-Request-ID"] == "trace-123"
    assert backend.sent("GET", "/feed")[-1].headers["X-Request-ID"] == "trace-123"
    # érvénytelen (pl. naplóinjekcióra alkalmas) azonosító helyett újat generál
    r = logged_in.get("/", headers={"X-Request-ID": "bad id!"})
    assert r.headers["X-Request-ID"] != "bad id!"
    assert len(r.headers["X-Request-ID"]) == 16


def test_json_log_line(app: Flask) -> None:
    import json  # noqa: PLC0415
    import logging  # noqa: PLC0415

    from flask import g  # noqa: PLC0415

    from pixie_web.observability import JsonFormatter  # noqa: PLC0415

    record = logging.LogRecord("pixie_web", logging.INFO, __file__, 1, "szia %s", ("x",), None)
    record.http = {"status": 200}
    with app.test_request_context("/"):
        g.request_id = "abc"
        line = json.loads(JsonFormatter().format(record))
    assert line["msg"] == "szia x"
    assert line["request_id"] == "abc"
    assert line["service"] == "frontend"
    assert line["http"] == {"status": 200}


def test_backend_outage_counts_as_error_despite_redirect(
    logged_in: FlaskClient, backend: FakeBackend
) -> None:
    """A teljes oldalas hiba popupos 303-at ad, de az elérhetőségi SLI-ben 503-ként számít."""

    def down(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=req)

    backend.on("GET", "/users/alice_e2e", down)
    before = _requests("/u/<username:username>", "503")
    r = logged_in.get("/u/alice_e2e", headers={"Referer": "http://localhost/"})
    assert r.status_code == 303
    assert _requests("/u/<username:username>", "503") == before + 1
