"""Fernet-titkosított session + login_required."""

import json
from collections.abc import Callable
from functools import wraps
from typing import Any, override

from cryptography.fernet import Fernet, InvalidToken
from flask import Flask, Request, Response, redirect, request, session, url_for
from flask.sessions import SessionInterface, SessionMixin
from werkzeug.datastructures import CallbackDict

COOKIE = "pl_session"
MAX_AGE = 30 * 24 * 3600


# a werkzeug és a typeshed update() szignatúrája eltér; futásidőben kompatibilis
class FernetSession(CallbackDict[str, Any], SessionMixin):  # pyright: ignore[reportIncompatibleMethodOverride]
    def __init__(self, data: dict[str, Any] | None = None) -> None:
        super().__init__(data or {}, on_update=lambda _s: setattr(self, "modified", True))
        self.modified = False


class FernetSessionInterface(SessionInterface):
    def __init__(self, key: str, *, secure: bool = True) -> None:
        self._fernet = Fernet(key.encode())
        self._secure = secure

    @override
    def open_session(self, app: Flask, request: Request) -> FernetSession:
        raw = request.cookies.get(COOKIE)
        if raw:
            try:
                data = json.loads(self._fernet.decrypt(raw.encode(), ttl=MAX_AGE))
                return FernetSession(data)
            except (InvalidToken, ValueError):
                pass
        return FernetSession()

    @override
    def save_session(self, app: Flask, session: SessionMixin, response: Response) -> None:
        if not isinstance(session, FernetSession):
            return
        if not session:
            if session.modified:
                response.delete_cookie(COOKIE)
            return
        if session.modified:
            token = self._fernet.encrypt(json.dumps(dict(session)).encode()).decode()
            response.set_cookie(
                COOKIE, token, max_age=MAX_AGE, httponly=True, secure=self._secure, samesite="Lax"
            )


def is_logged_in() -> bool:
    return bool(session.get("access"))


def is_htmx() -> bool:
    return request.headers.get("HX-Request") == "true"


def auth_required_response() -> Response:
    """htmx-kérésre: teljes oldalas átirányítás a belépéshez (a session lejárt)."""
    resp = Response(status=204)
    resp.headers["HX-Redirect"] = url_for("auth.login")
    return resp


def login_required[F: Callable[..., Any]](view: F) -> F:
    @wraps(view)
    def wrapper(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        if not is_logged_in():
            if is_htmx():
                return auth_required_response()
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)

    return wrapper  # type: ignore[return-value]
