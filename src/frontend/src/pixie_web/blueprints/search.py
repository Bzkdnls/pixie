from flask import Blueprint, render_template, request, url_for

from pixie_web import get_api
from pixie_web.api_client import ApiHTTPError, SearchResultsDTO
from pixie_web.auth import is_htmx
from pixie_web.notify import Alert

bp = Blueprint("search", __name__)
TYPES = ("hashtag", "user", "image")
AI_DOWN = Alert(
    "Az AI keresés nem elérhető", "A CLIP szolgáltatás most nem válaszol. Próbáld újra később."
)


@bp.get("/search")
def search() -> str:
    q = request.args.get("q", "").strip()[:200]
    kind = request.args.get("type", "hashtag")
    if kind not in TYPES:
        kind = "hashtag"
    results: SearchResultsDTO | None = None
    alert: Alert | None = None
    if q:
        try:
            results = get_api().search(q, kind)
        except ApiHTTPError as e:
            if e.status != 503:  # noqa: PLR2004
                raise
            alert = AI_DOWN
    # a "results" cél: csak a találati lista frissül (élő keresés gépelés közben)
    if is_htmx() and request.headers.get("HX-Target") == "search-results":
        return render_template(
            "partials/search_results.html", results=results, q=q, kind=kind, error=alert
        )
    return render_template("pages/search.html", results=results, q=q, kind=kind, error=alert)


@bp.get("/tags/<tag>")
def tag(tag: str) -> str:
    page = get_api().tag_posts(tag, None)
    return render_template("pages/tag.html", page=page, more_url=url_for(".tag_grid", tag=page.tag))


@bp.get("/tags/<tag>/grid")
def tag_grid(tag: str) -> str:
    page = get_api().tag_posts(tag, request.args.get("cursor"))
    return render_template(
        "partials/grid_items.html", page=page, more_url=url_for(".tag_grid", tag=page.tag)
    )
