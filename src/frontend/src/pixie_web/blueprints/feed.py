from flask import Blueprint, render_template, request

from pixie_web import get_api

bp = Blueprint("feed", __name__)


@bp.get("/")
def home() -> str:
    api = get_api()
    page = api.feed(None)
    return render_template("pages/feed.html", page=page, suggestions=api.suggestions(6))


@bp.get("/feed/more")
def more() -> str:
    page = get_api().feed(request.args.get("cursor"))
    return render_template("partials/feed_items.html", page=page)
