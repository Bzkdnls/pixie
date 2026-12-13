from flask import Blueprint, make_response, redirect, render_template, request, url_for
from werkzeug.wrappers import Response

from pixie_web import get_api
from pixie_web.api_client import ApiHTTPError
from pixie_web.auth import is_htmx
from pixie_web.notify import Alert, stash
from pixie_web.uploads import to_uploads

bp = Blueprint("users", __name__)


@bp.get("/u/<username:username>")
def profile(username: str) -> str:
    api = get_api()
    prof = api.profile(username)
    return render_template("pages/profile.html", profile=prof, page=api.user_posts(username, None))


@bp.get("/u/<username:username>/grid")
def grid(username: str) -> str:
    page = get_api().user_posts(username, request.args.get("cursor"))
    more = url_for("users.grid", username=username)
    return render_template("partials/grid_items.html", page=page, more_url=more)


@bp.get("/u/<username:username>/<any(followers, following):kind>")
def connections(username: str, kind: str) -> str:
    api = get_api()
    people = api.followers(username) if kind == "followers" else api.following(username)
    return render_template(
        "pages/connections.html", profile=api.profile(username), kind=kind, people=people
    )


@bp.route("/u/<username:username>/follow", methods=["PUT", "DELETE"])
def follow(username: str) -> str:
    api = get_api()
    api.set_follow(username, on=request.method == "PUT")
    variant = request.args.get("variant", "list")
    prof = api.profile(username)
    return render_template("partials/follow_update.html", profile=prof, variant=variant)


@bp.get("/saved")
def saved() -> str:
    return render_template("pages/saved.html", page=get_api().saved(None))


@bp.get("/saved/grid")
def saved_grid() -> str:
    page = get_api().saved(request.args.get("cursor"))
    return render_template("partials/grid_items.html", page=page, more_url=url_for(".saved_grid"))


@bp.route("/settings", methods=["GET", "POST"])
def settings() -> str | Response:
    api = get_api()
    if request.method == "POST":
        display_name = request.form.get("display_name", "").strip()[:50]
        bio = request.form.get("bio", "").strip()[:300]
        api.update_profile(display_name, bio)
        stash(Alert("Mentve", "A profilod frissült.", "success"))
        return redirect(url_for(".settings"), 303)
    me = api.me()
    return render_template("pages/settings.html", profile=api.profile(me.username))


@bp.post("/settings/avatar")
def avatar_upload() -> Response:
    api = get_api()
    uploads = to_uploads(request.files.getlist("avatar"))
    if not uploads:
        stash(Alert("Nincs kép", "Válassz ki egy képet.", "warning"))
    else:
        try:
            api.set_avatar(uploads[0])
            stash(Alert("Profilkép frissítve", "", "success"))
        except ApiHTTPError as e:
            if e.status != 422:  # noqa: PLR2004
                raise
            stash(Alert("A kép nem tölthető fel", e.detail or "Érvénytelen kép."))
    return redirect(url_for(".settings"), 303)


@bp.post("/settings/avatar/delete")
def avatar_delete() -> Response:
    get_api().delete_avatar()
    stash(Alert("Profilkép eltávolítva", "", "success"))
    if is_htmx():
        resp = make_response("", 204)
        resp.headers["HX-Redirect"] = url_for(".settings")
        return resp
    return redirect(url_for(".settings"), 303)
