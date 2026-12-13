from typing import Annotated

import anyio.to_thread
from fastapi import APIRouter, File, Form, Query, Request, UploadFile

from pixie_api.deps import (
    CurrentUserDep,
    CursorQuery,
    SessionDep,
    WorkerDep,
    rate_limit,
)
from pixie_api.errors import ApiError, not_found
from pixie_api.repositories import comments as comments_repo
from pixie_api.repositories import posts as repo
from pixie_api.routers.pagination import id_page
from pixie_api.schemas.common import (
    AfterCursor,
    Page,
    TimeCursor,
    decode_cursor,
    encode_cursor,
)
from pixie_api.schemas.posts import (
    CommentCreate,
    CommentRead,
    LikeState,
    PostRead,
    SaveState,
)
from pixie_api.schemas.users import UserSummary
from pixie_api.services import hashtags
from pixie_api.services.images import (
    MAX_UPLOAD_BYTES,
    ImageRejectedError,
    ProcessedImage,
    process_image,
)

router = APIRouter(tags=["posts"])
MAX_IMAGES = 10
MAX_CAPTION = 2200
COMMENTS_PAGE = 50


@router.post("/posts", status_code=201)
async def create_post(
    request: Request,
    session: SessionDep,
    user: CurrentUserDep,
    worker: WorkerDep,
    images: Annotated[list[UploadFile], File()],
    caption: Annotated[str, Form(max_length=MAX_CAPTION)] = "",
) -> PostRead:
    if not 1 <= len(images) <= MAX_IMAGES:
        raise ApiError(422, "Invalid images", f"1-{MAX_IMAGES} kép tölthető fel posztonként")
    await rate_limit(request, f"post:{user.id}", 3600, 60)
    processed: list[ProcessedImage] = []
    for idx, upload in enumerate(images, start=1):
        data = await upload.read(MAX_UPLOAD_BYTES + 1)
        try:
            processed.append(await anyio.to_thread.run_sync(process_image, data))
        except ImageRejectedError as e:
            raise ApiError(422, "Invalid image", f"{idx}. kép: {e}", index=idx) from None
    text = caption.strip()
    post_id = await repo.create(session, user.id, text, processed, hashtags.extract(text))
    post = await repo.get_one(session, post_id, user.id)
    if post is None:  # pragma: no cover - ugyanabban a tranzakcióban jött létre
        raise not_found("post")
    await session.commit()
    if worker is not None:
        worker.notify()  # a CLIP-beágyazás a háttérben készül
    return post


@router.get("/posts/{post_id}")
async def get_post(post_id: int, session: SessionDep, user: CurrentUserDep) -> PostRead:
    post = await repo.get_one(session, post_id, user.id)
    if post is None:
        raise not_found("post")
    return post


@router.delete("/posts/{post_id}", status_code=204)
async def delete_post(post_id: int, session: SessionDep, user: CurrentUserDep) -> None:
    author = await repo.author_of(session, post_id)
    if author is None:
        raise not_found("post")
    if author != user.id:
        raise ApiError(403, "Forbidden", "only the author can delete this post")
    await repo.delete(session, post_id)


async def _require_post(session: SessionDep, post_id: int) -> None:
    if not await repo.exists(session, post_id):
        raise not_found("post")


@router.put("/posts/{post_id}/like")
async def like(post_id: int, session: SessionDep, user: CurrentUserDep) -> LikeState:
    await _require_post(session, post_id)
    count = await repo.set_like(session, user.id, post_id, on=True)
    return LikeState(liked=True, like_count=count)


@router.delete("/posts/{post_id}/like")
async def unlike(post_id: int, session: SessionDep, user: CurrentUserDep) -> LikeState:
    await _require_post(session, post_id)
    count = await repo.set_like(session, user.id, post_id, on=False)
    return LikeState(liked=False, like_count=count)


@router.get("/posts/{post_id}/likes")
async def likers(
    post_id: int,
    session: SessionDep,
    _user: CurrentUserDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[UserSummary]:
    await _require_post(session, post_id)
    return await repo.likers(session, post_id, limit)


@router.put("/posts/{post_id}/save")
async def save(post_id: int, session: SessionDep, user: CurrentUserDep) -> SaveState:
    await _require_post(session, post_id)
    await repo.set_saved(session, user.id, post_id, on=True)
    return SaveState(saved=True)


@router.delete("/posts/{post_id}/save")
async def unsave(post_id: int, session: SessionDep, user: CurrentUserDep) -> SaveState:
    await _require_post(session, post_id)
    await repo.set_saved(session, user.id, post_id, on=False)
    return SaveState(saved=False)


@router.get("/posts/{post_id}/comments")
async def comments(
    post_id: int, session: SessionDep, user: CurrentUserDep, cursor: CursorQuery = None
) -> Page[CommentRead]:
    await _require_post(session, post_id)
    after = decode_cursor(AfterCursor, cursor).after if cursor else 0
    items = await comments_repo.page(session, post_id, user.id, after, COMMENTS_PAGE + 1)
    nxt = (
        encode_cursor(AfterCursor(after=items[COMMENTS_PAGE - 1].id))
        if len(items) > COMMENTS_PAGE
        else None
    )
    return Page[CommentRead](items=items[:COMMENTS_PAGE], next_cursor=nxt)


@router.post("/posts/{post_id}/comments", status_code=201)
async def add_comment(
    post_id: int, body: CommentCreate, request: Request, session: SessionDep, user: CurrentUserDep
) -> CommentRead:
    await _require_post(session, post_id)
    await rate_limit(request, f"comment:{user.id}", 60, 30)
    return await comments_repo.create(session, post_id, user.id, body.body)


@router.delete("/comments/{comment_id}", status_code=204)
async def delete_comment(comment_id: int, session: SessionDep, user: CurrentUserDep) -> None:
    owners = await comments_repo.owners(session, comment_id)
    if owners is None:
        raise not_found("comment")
    if user.id not in (owners.author_id, owners.post_author_id):
        raise ApiError(403, "Forbidden", "you cannot delete this comment")
    await comments_repo.delete(session, comment_id)


@router.get("/feed")
async def feed(
    session: SessionDep,
    user: CurrentUserDep,
    cursor: CursorQuery = None,
    limit: Annotated[int, Query(ge=1, le=30)] = 10,
) -> Page[PostRead]:
    return await id_page(
        session, user.id, cursor, limit, lambda b, n: repo.feed_ids(session, user.id, b, n)
    )


@router.get("/me/saved")
async def saved(
    session: SessionDep,
    user: CurrentUserDep,
    cursor: CursorQuery = None,
    limit: Annotated[int, Query(ge=1, le=60)] = 24,
) -> Page[PostRead]:
    """A felhasználó mentett posztjai, a mentés ideje szerint (legutóbbi elöl)."""
    cur = decode_cursor(TimeCursor, cursor) if cursor else None
    rows = await repo.saved_ids(session, user.id, (cur.ts, cur.id) if cur else None, limit + 1)
    nxt = (
        encode_cursor(TimeCursor(ts=rows[limit - 1][1], id=rows[limit - 1][0]))
        if len(rows) > limit
        else None
    )
    items = await repo.hydrate(session, [pid for pid, _ in rows[:limit]], user.id)
    return Page[PostRead](items=items, next_cursor=nxt)
