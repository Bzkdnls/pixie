from flask import Blueprint, redirect, render_template, request, url_for
from werkzeug.wrappers import Response

from pixie_web import get_api
from pixie_web.auth import is_htmx
from pixie_web.notify import Alert, htmx_alert

bp = Blueprint("messages", __name__)


@bp.get("/messages")
def inbox() -> str:
    return render_template("pages/messages.html", conversations=get_api().conversations())


@bp.get("/messages/<username:username>")
def thread(username: str) -> str:
    api = get_api()
    th = api.thread(username)  # megnyitáskor olvasottnak jelöl
    return render_template(
        "pages/messages.html", conversations=api.conversations(), thread=th, peer=username
    )


@bp.get("/messages/<username:username>/poll")
def poll(username: str) -> str:
    after = request.args.get("after", type=int) or 0
    th = get_api().thread(username, after=after)
    last = th.messages[-1].id if th.messages else after
    return render_template(
        "partials/thread_poll.html", messages=th.messages, peer=username, after=last
    )


@bp.get("/messages/<username:username>/older")
def older(username: str) -> str:
    th = get_api().thread(username, cursor=request.args.get("cursor"))
    return render_template("partials/thread_older.html", thread=th, peer=username, older_page=True)


@bp.post("/messages/<username:username>")
def send(username: str) -> Response:
    body = request.form.get("body", "").strip()
    if not body:
        return htmx_alert(Alert("Üres üzenet", "Írj valamit a küldés előtt.", "warning"), 422)
    get_api().send_message(username, body[:2000])
    if is_htmx():
        # az üzenetet a polling hozza le (így nincs duplikáció); azonnali frissítés
        resp = Response(status=204)
        resp.headers["HX-Trigger"] = "dm-sent"
        return resp
    return redirect(url_for(".thread", username=username), 303)


@bp.get("/messages/-/unread")
def unread() -> str:
    return render_template("partials/unread_badge.html", count=get_api().unread())


@bp.get("/messages/-/new")
def new() -> str:
    q = request.args.get("q", "").strip().lstrip("@")[:60]
    users = get_api().search(q, "user").users if q else []
    return render_template("partials/dm_user_results.html", users=users, q=q)
