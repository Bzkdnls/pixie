"""Képek kiszolgálása (bináris válasz ETaggel, hosszú, privát gyorsítótárazással)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query, Response

from pixie_api.deps import CurrentUserDep, SessionDep, UsernamePath
from pixie_api.errors import not_found
from pixie_api.repositories import posts as posts_repo
from pixie_api.repositories import users as users_repo

router = APIRouter(tags=["media"])
IMMUTABLE = "private, max-age=31536000, immutable"


def _binary(body: bytes, mime: str, etag: str, if_none_match: str | None, cache: str) -> Response:
    headers = {"ETag": etag, "Cache-Control": cache, "X-Content-Type-Options": "nosniff"}
    if if_none_match and etag in {t.strip() for t in if_none_match.split(",")}:
        return Response(status_code=304, headers=headers)
    return Response(body, media_type=mime, headers=headers)


@router.get("/images/{image_id}")
async def image(
    image_id: int,
    session: SessionDep,
    _user: CurrentUserDep,
    size: Annotated[Literal["full", "thumb"], Query()] = "full",
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    found = await posts_repo.image(session, image_id, size)
    if found is None:
        raise not_found("image")
    body, mime, sha = found
    return _binary(body, mime, f'"{sha[:32]}-{size}"', if_none_match, IMMUTABLE)


@router.get("/users/{username}/avatar")
async def avatar(
    username: UsernamePath,
    session: SessionDep,
    _user: CurrentUserDep,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    found = await users_repo.avatar(session, username)
    if found is None:
        raise not_found("avatar")
    body, mime, sha = found
    # az URL tartalmazza a verziót (?v=hash), de a név alatti tartalom változhat
    return _binary(body, mime, f'"{sha[:32]}"', if_none_match, "private, max-age=86400")
