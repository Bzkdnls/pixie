import contextlib
from urllib.parse import urlparse

from flask import Blueprint, make_response, redirect, render_template, request, session
from werkzeug.wrappers import Response

from pixie_web import get_api
from pixie_web.api_client import ApiClient, ApiHTTPError, AuthRequiredError, TokenPairDTO
from pixie_web.auth import is_htmx, is_logged_in
from pixie_web.notify import Alert, htmx_alert

bp = Blueprint("auth", __name__)


def safe_next(target: str | None) -> str:
    """Csak saját, relatív útvonalra irányítunk vissza (open redirect ellen)."""
    if (
        target
        and target.startswith("/")
        and not target.startswith("//")
        and "\\" not in target
        and not urlparse(target).netloc
    ):
        return target
    return "/"


def _start_session(api: ApiClient, pair: TokenPairDTO) -> None:
    session.clear()
    session["access"], session["refresh"] = pair.access_token, pair.refresh_token
    api.access, api.refresh = pair.access_token, pair.refresh_token
    session["username"] = api.me().username


def _form_error(template: str, alert: Alert, status: int, **ctx: object) -> Response:
    """htmx: csak a popup jön vissza (a kitöltött űrlap marad); különben az oldal + popup."""
    if is_htmx():
        return htmx_alert(alert, status)
    return make_response(render_template(template, alerts=[alert], shake=True, **ctx), status)


def _go(target: str) -> Response:
    """Sikeres belépés után teljes oldalbetöltés (a navigáció is frissüljön)."""
    if is_htmx():
        resp = Response(status=204)
        resp.headers["HX-Redirect"] = target
        return resp
    return redirect(target)


TOO_MANY = Alert("Túl sok próbálkozás", "Várj egy kicsit, mielőtt újra próbálkozol.", "warning")
LOGIN_ALERTS = {
    401: Alert("Sikertelen belépés", "Hibás felhasználónév vagy jelszó."),
    429: TOO_MANY,
}
REGISTER_ALERTS = {
    409: Alert("A név már foglalt", "Válassz másik felhasználónevet vagy e-mail-címet."),
    429: TOO_MANY,
}
INVALID = Alert(
    "Érvénytelen adatok",
    "A felhasználónév 3-30 karakter (betű, szám, '_' vagy '.'), a jelszó legalább 10 karakter.",
)


@bp.route("/login", methods=["GET", "POST"])
def login() -> str | Response:
    if request.method == "GET":
        if is_logged_in():
            return redirect("/")
        return render_template("pages/login.html", next=request.args.get("next"))
    api = get_api()
    username = request.form.get("username", "").strip()
    nxt = request.form.get("next")
    try:
        _start_session(api, api.login(username, request.form.get("password", "")))
    except AuthRequiredError:  # a backend 401-et ad hibás jelszóra
        session.clear()
        return _form_error("pages/login.html", LOGIN_ALERTS[401], 401, next=nxt, username=username)
    except ApiHTTPError as e:
        return _form_error(
            "pages/login.html",
            LOGIN_ALERTS.get(e.status, INVALID),
            e.status,
            next=nxt,
            username=username,
        )
    return _go(safe_next(nxt))


@bp.route("/register", methods=["GET", "POST"])
def register() -> str | Response:
    if request.method == "GET":
        if is_logged_in():
            return redirect("/")
        return render_template("pages/register.html")
    api = get_api()
    username = request.form.get("username", "").strip()
    email = request.form.get("email", "").strip() or None
    try:
        pair = api.register(username, request.form.get("password", ""), email)
    except ApiHTTPError as e:
        return _form_error(
            "pages/register.html",
            REGISTER_ALERTS.get(e.status, INVALID),
            e.status,
            username=username,
            email=email,
        )
    _start_session(api, pair)
    return _go("/")


@bp.post("/logout")
def logout() -> Response:
    if refresh := session.get("refresh"):
        with contextlib.suppress(ApiHTTPError, AuthRequiredError):
            get_api().logout(refresh)
    session.clear()
    return redirect("/login")
