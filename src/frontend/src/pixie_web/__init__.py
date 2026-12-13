"""Pixie webes felület (Flask + htmx), a backend REST API-ja fölött."""

import os
import secrets
from typing import Any

import httpx
from flask import Flask, g, redirect, request, session, url_for
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.exceptions import HTTPException
from werkzeug.routing import BaseConverter
from werkzeug.wrappers import Response

from pixie_web import observability, text
from pixie_web.api_client import ApiClient, ApiHTTPError, AuthRequiredError, TokenPairDTO
from pixie_web.auth import auth_required_response, is_htmx, is_logged_in
from pixie_web.config import Config
from pixie_web.notify import Alert, alert_for_status, error_page, error_response, pop_stashed

csrf = CSRFProtect()

# legfeljebb 10 kép, egyenként 8 MB + űrlapmezők; e fölött a Flask 413-at ad, mielőtt beolvasná
MAX_REQUEST_BYTES = 10 * 8 * 1024 * 1024 + 1024 * 1024
PUBLIC_ENDPOINTS = frozenset({"auth.login", "auth.register", "static", "healthz"})


class UsernameConverter(BaseConverter):
    """Felhasználónév az URL-ben (ugyanaz a szabály, mint a backendben)."""

    regex = r"[A-Za-z0-9_][A-Za-z0-9._]{1,28}[A-Za-z0-9_]"


def get_api() -> ApiClient:
    """Kérésenként egy kliens; a tokenfrissítés visszaíródik a sessionbe."""
    if "api" not in g:
        cfg: Config = g.cfg

        def on_tokens(pair: TokenPairDTO | None) -> None:
            if pair is None:
                session.clear()
            else:
                session["access"], session["refresh"] = pair.access_token, pair.refresh_token

        ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[0]
        g.api = ApiClient(
            cfg.backend_url,
            cfg.internal_token,
            session.get("access"),
            session.get("refresh"),
            on_tokens,
            ip.strip() or None,
            g.get("transport"),
            request_id=observability.current_request_id(),
        )
    return g.api


def create_app(config: Config | None = None, transport: Any = None) -> Flask:  # noqa: ANN401
    if config is None:  # éles indulás; a tesztek a saját naplóbeállításukat használják
        observability.configure_logging(json_format=os.environ.get("LOG_FORMAT") == "json")
    cfg = config or Config.from_env()
    app = Flask(__name__)
    app.config["SECRET_KEY"] = cfg.secret_key
    app.config["MAX_CONTENT_LENGTH"] = MAX_REQUEST_BYTES
    app.config["WTF_CSRF_TIME_LIMIT"] = None  # a token a (titkosított) sessionhöz kötött
    # a CSRF-ellenőrzést a _setup hívja a belépés-ellenőrzés után: lejárt munkamenetnél
    # a felhasználó a belépéshez kerül, nem "érvénytelen CSRF" hibát kap
    app.config["WTF_CSRF_CHECK_DEFAULT"] = False
    from pixie_web.auth import FernetSessionInterface  # noqa: PLC0415

    app.session_interface = FernetSessionInterface(cfg.secret_key, secure=cfg.secure_cookies)
    csrf.init_app(app)
    app.url_map.converters["username"] = UsernameConverter

    from pixie_web.blueprints import auth, feed, messages, posts, search, users  # noqa: PLC0415

    for mod in (auth, feed, posts, users, search, messages):
        app.register_blueprint(mod.bp)

    app.add_template_filter(text.rich_text, "rich")
    app.add_template_filter(text.ago, "ago")
    app.add_template_filter(text.full_date, "full_date")
    app.add_template_filter(text.count, "count")

    observability.install(app)  # a többi horog előtt: a korai átirányítás is mérve van
    _register_hooks(app, cfg, transport)
    _register_error_handlers(app)

    @app.context_processor
    def _ctx() -> dict[str, Any]:
        return {
            "nonce": g.get("nonce", ""),
            "logged_in": is_logged_in(),
            "me": session.get("username"),
            # lusta: csak a teljes oldal (base.html) veszi ki, a partialok nem nyelik el
            "flash_alerts": pop_stashed,
        }

    return app


def _register_hooks(app: Flask, cfg: Config, transport: Any) -> None:  # noqa: ANN401
    """Egészségjelző végpont, kérés eleji / végi horgok, biztonsági fejlécek."""

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.before_request
    def _setup() -> Response | None:
        g.cfg = cfg
        g.transport = transport
        g.nonce = secrets.token_urlsafe(16)
        if request.endpoint not in PUBLIC_ENDPOINTS and not is_logged_in():
            if is_htmx():
                return auth_required_response()
            target = request.full_path.rstrip("?")
            return redirect(url_for("auth.login", next=None if target == "/" else target))
        csrf.protect()  # csak a nem biztonságos metódusokat ellenőrzi (POST/PUT/PATCH/DELETE)
        return None

    @app.teardown_request
    def _close_api(_exc: BaseException | None) -> None:
        api: ApiClient | None = g.pop("api", None)
        if api is not None:
            api.close()

    @app.after_request
    def _headers(resp: Response) -> Response:
        nonce = g.get("nonce", "")
        resp.headers["Content-Security-Policy"] = (
            f"default-src 'self'; script-src 'self' 'nonce-{nonce}'; style-src 'self'; "
            "img-src 'self' data: blob:; frame-ancestors 'none'; base-uri 'none'; "
            "form-action 'self'; object-src 'none'"
        )
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        if cfg.secure_cookies:
            resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return resp


def _register_error_handlers(app: Flask) -> None:
    """Minden hiba felugró értesítésként jelenik meg (lásd notify.py)."""

    @app.errorhandler(AuthRequiredError)
    def _auth_required(_e: AuthRequiredError) -> Response:
        session.clear()
        if is_htmx():
            return auth_required_response()
        return redirect(url_for("auth.login"))

    @app.errorhandler(ApiHTTPError)
    def _api_error(e: ApiHTTPError) -> Response:
        return error_response(alert_for_status(e.status), e.status)

    @app.errorhandler(httpx.HTTPError)
    def _backend_down(e: httpx.HTTPError) -> Response:
        app.logger.warning("backend nem elérhető: %s", e)
        return error_response(alert_for_status(503), 503)

    @app.errorhandler(CSRFError)
    def _csrf(_e: CSRFError) -> Response:
        alert = Alert("A munkamenet lejárt", "Frissítsd az oldalt, majd próbáld újra.")
        if is_htmx():
            return error_response(alert, 400)
        return error_page(alert, 400)

    @app.errorhandler(HTTPException)
    def _http_error(e: HTTPException) -> Response:
        status = e.code or 500
        return error_response(alert_for_status(status), status)

    @app.errorhandler(Exception)
    def _unexpected(e: Exception) -> Response:
        app.logger.error("kezeletlen hiba", exc_info=e)
        return error_response(alert_for_status(500), 500)
