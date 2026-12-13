"""Felugró értesítések (alert popup): htmx-kérésre és teljes oldalbetöltésre is.

htmx-kérésnél a választ az ``#alerts`` konténerbe irányítjuk át (HX-Retarget), így az
oldal a helyén marad. Teljes oldalbetöltésnél az értesítést a sessionbe tesszük, és
visszairányítunk az előző oldalra (vagy a főoldalra), ahol felugró ablakként jelenik meg.
"""

from dataclasses import asdict, dataclass
from typing import Literal
from urllib.parse import urlparse

from flask import g, make_response, redirect, render_template, request, session
from werkzeug.wrappers import Response

Kind = Literal["error", "warning", "info", "success"]
SESSION_KEY = "_alerts"
MAX_STASHED = 3

STATUS_ALERTS: dict[int, tuple[str, str]] = {
    400: ("Érvénytelen kérés", "Ellenőrizd a megadott adatokat, és próbáld újra."),
    403: ("Nincs jogosultságod", "Ehhez a művelethez nincs hozzáférésed."),
    404: ("Nem található", "A keresett oldal vagy tartalom nem létezik, vagy törölték."),
    405: ("Nem támogatott művelet", "Ez a művelet itt nem érhető el."),
    409: ("Ütközés", "A művelet ütközik egy már létező elemmel."),
    413: (
        "Túl nagy tartalom",
        "A beküldött tartalom túl nagy (képenként legfeljebb 8 MB, posztonként 10 kép).",
    ),
    422: ("Érvénytelen adatok", "Néhány mező értéke nem megfelelő."),
    429: ("Túl sok próbálkozás", "Várj egy kicsit, mielőtt újra próbálkozol."),
    503: ("A szolgáltatás nem elérhető", "A szerver jelenleg nem válaszol. Próbáld újra később."),
}
FALLBACK = ("Valami hiba történt", "Váratlan hiba lépett fel. Próbáld újra később.")


@dataclass(frozen=True)
class Alert:
    title: str
    message: str = ""
    kind: Kind = "error"


def alert_for_status(status: int) -> Alert:
    title, message = STATUS_ALERTS.get(status, FALLBACK)
    return Alert(title, message, "warning" if status == 429 else "error")  # noqa: PLR2004


def _is_htmx() -> bool:
    return request.headers.get("HX-Request") == "true"


def stash(alert: Alert) -> None:
    """Értesítés eltárolása a következő teljes oldalbetöltéshez."""
    pending = list(session.get(SESSION_KEY, []))[-(MAX_STASHED - 1) :]
    session[SESSION_KEY] = [*pending, asdict(alert)]


def pop_stashed() -> list[Alert]:
    if SESSION_KEY not in session:  # pop() hiányzó kulcsra is "módosítottá" tenné a sessiont
        return []
    return [Alert(**a) for a in session.pop(SESSION_KEY)]


def htmx_alert(alert: Alert, status: int = 200) -> Response:
    """htmx: a popup az #alerts konténerbe kerül, a cél elem érintetlen marad."""
    resp = make_response(render_template("partials/alert.html", alert=alert), status)
    resp.headers["HX-Retarget"] = "#alerts"
    resp.headers["HX-Reswap"] = "afterbegin"
    resp.headers["HX-Push-Url"] = "false"
    return resp


def _safe_referrer() -> str | None:
    ref = request.referrer
    if not ref:
        return None
    parsed = urlparse(ref)
    if parsed.netloc != request.host or parsed.path == request.path:
        return None
    return parsed.path + (f"?{parsed.query}" if parsed.query else "")


def error_response(alert: Alert, status: int) -> Response:
    """Hiba megjelenítése popupként, üres hibaoldal helyett.

    A popupos átirányítás (303) a metrikákban az eredeti hibakóddal szerepel, különben a
    backend kiesése sikeres átirányításnak látszana az elérhetőségi SLI-ben.
    """
    g.outcome_status = status
    if _is_htmx():
        return htmx_alert(alert, status)
    if status == 404 and request.method == "GET":  # noqa: PLR2004 - nem létező oldal: valódi 404
        return error_page(alert, status)
    target = _safe_referrer() or ("/" if request.path != "/" else None)
    if target:
        stash(alert)
        return redirect(target, 303)
    # végső eset: a főoldal maga hibázik → önálló hibaoldal (a popup itt is megjelenik)
    return error_page(alert, status)


def error_page(alert: Alert, status: int) -> Response:
    html = render_template("pages/error.html", status=status, detail=alert.message, alerts=[alert])
    return make_response(html, status)
