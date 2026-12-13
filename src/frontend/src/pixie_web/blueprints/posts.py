from flask import (
    Blueprint,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.wrappers import Response

from pixie_web import get_api
from pixie_web.api_client import ApiHTTPError
from pixie_web.auth import is_htmx
from pixie_web.notify import Alert, htmx_alert, stash
from pixie_web.uploads import to_uploads

bp = Blueprint("posts", __name__)
MAX_IMAGES = 10
MAX_CAPTION = 2200
IMMUTABLE = "private, max-age=31536000, immutable"


@bp.get("/p/<int:post_id>")
def view(post_id: int) -> str:
    api = get_api()
    return render_template(
        "pages/post.html", post=api.post(post_id), comments=api.comments(post_id)
    )


@bp.get("/p/<int:post_id>/comments")
def more_comments(post_id: int) -> str:
    page = get_api().comments(post_id, request.args.get("cursor"))
    return render_template("partials/comments_page.html", page=page, post_id=post_id)


@bp.post("/p/<int:post_id>/comments")
def add_comment(post_id: int) -> str | Response:
    api = get_api()
    body = request.form.get("body", "").strip()
    if not body:
        return htmx_alert(Alert("Üres hozzászólás", "Írj valamit a küldés előtt.", "warning"), 422)
    comment = api.add_comment(post_id, body[:1000])
    post = api.post(post_id)
    return render_template("partials/comment_added.html", comment=comment, post=post)


@bp.delete("/p/<int:post_id>/comments/<int:comment_id>")
def delete_comment(post_id: int, comment_id: int) -> str:
    api = get_api()
    api.delete_comment(comment_id)
    return render_template("partials/comment_count_oob.html", post=api.post(post_id))


@bp.route("/p/<int:post_id>/like", methods=["PUT", "DELETE"])
def like(post_id: int) -> str:
    api = get_api()
    api.set_like(post_id, on=request.method == "PUT")
    return render_template("partials/like_update.html", post=api.post(post_id))


@bp.route("/p/<int:post_id>/save", methods=["PUT", "DELETE"])
def save(post_id: int) -> str:
    api = get_api()
    api.set_saved(post_id, on=request.method == "PUT")
    return render_template("partials/save_button.html", post=api.post(post_id))


@bp.get("/p/<int:post_id>/likes")
def likers(post_id: int) -> str:
    return render_template("partials/likers_sheet.html", users=get_api().likers(post_id))


@bp.post("/p/<int:post_id>/delete")
def delete(post_id: int) -> Response:
    get_api().delete_post(post_id)
    stash(Alert("Poszt törölve", "A poszt és a képei véglegesen törlődtek.", "success"))
    target = url_for("users.profile", username=session.get("username", ""))
    if is_htmx():
        resp = Response(status=204)
        resp.headers["HX-Redirect"] = target
        return resp
    return redirect(target, 303)


@bp.route("/create", methods=["GET", "POST"])
def create() -> str | Response:
    if request.method == "GET":
        return render_template("pages/create.html")
    caption = request.form.get("caption", "").strip()
    uploads = to_uploads(request.files.getlist("images"))

    def fail(alert: Alert, status: int) -> Response:
        html = render_template("pages/create.html", caption=caption, alerts=[alert], shake=True)
        return make_response(html, status)

    if not uploads:
        return fail(Alert("Nincs kép", "Válassz ki legalább egy képet.", "warning"), 422)
    if len(uploads) > MAX_IMAGES:
        return fail(
            Alert("Túl sok kép", f"Egy poszthoz legfeljebb {MAX_IMAGES} kép tartozhat."), 422
        )
    if len(caption) > MAX_CAPTION:
        return fail(Alert("Túl hosszú leírás", f"Legfeljebb {MAX_CAPTION} karakter."), 422)
    try:
        post = get_api().create_post(caption, uploads)
    except ApiHTTPError as e:
        if e.status == 422:  # noqa: PLR2004
            # a backend képhibája magyar, felhasználónak szóló üzenet (pl. "2. kép: ...")
            msg = e.detail if e.body.get("title") == "Invalid image" else "Ellenőrizd a képeket."
            return fail(Alert("A kép nem tölthető fel", msg), 422)
        raise
    stash(Alert("Megosztva", "A poszt megjelent a profilodon.", "success"))
    return redirect(url_for("posts.view", post_id=post.id), 303)


def _proxy(path: str, params: dict[str, str] | None, cache: str) -> Response:
    """A backend belső hálózaton van: a képeket a frontend továbbítja (ETag-gel)."""
    r = get_api().media(path, request.headers.get("If-None-Match"), params)
    headers = {"Cache-Control": r.headers.get("Cache-Control", cache)}
    if etag := r.headers.get("ETag"):
        headers["ETag"] = etag
    if r.status_code == 304:  # noqa: PLR2004
        return Response(status=304, headers=headers)
    return Response(r.content, mimetype=r.headers.get("content-type"), headers=headers)


@bp.get("/media/<int:image_id>/<any(full, thumb):size>")
def media(image_id: int, size: str) -> Response:
    return _proxy(f"/images/{image_id}", {"size": size}, IMMUTABLE)


@bp.get("/avatar/<username:username>")
def avatar(username: str) -> Response:
    return _proxy(f"/users/{username}/avatar", None, "private, max-age=86400")
