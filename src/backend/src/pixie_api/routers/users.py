from typing import Annotated

import anyio.to_thread
from fastapi import APIRouter, File, Query, UploadFile

from pixie_api.deps import (
    CurrentUserDep,
    CursorQuery,
    SessionDep,
    UsernamePath,
    user_id_or_404,
)
from pixie_api.errors import ApiError, not_found
from pixie_api.repositories import posts as posts_repo
from pixie_api.repositories import users as repo
from pixie_api.routers.pagination import id_page
from pixie_api.schemas.common import Page
from pixie_api.schemas.posts import PostRead
from pixie_api.schemas.users import Profile, ProfileUpdate, UserListItem, UserSummary
from pixie_api.services.images import MAX_AVATAR_BYTES, ImageRejectedError, process_avatar

router = APIRouter(tags=["users"])
LIST_LIMIT = 200


@router.get("/suggestions")
async def suggestions(
    session: SessionDep,
    user: CurrentUserDep,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> list[UserListItem]:
    return await repo.suggestions(session, user.id, limit)


@router.get("/users/{username}")
async def profile(username: UsernamePath, session: SessionDep, user: CurrentUserDep) -> Profile:
    found = await repo.profile(session, username, user.id)
    if found is None:
        raise not_found("user")
    return found


@router.get("/users/{username}/posts")
async def user_posts(
    username: UsernamePath,
    session: SessionDep,
    user: CurrentUserDep,
    cursor: CursorQuery = None,
    limit: Annotated[int, Query(ge=1, le=60)] = 24,
) -> Page[PostRead]:
    uid = await user_id_or_404(session, username)
    return await id_page(
        session,
        user.id,
        cursor,
        limit,
        lambda before, n: posts_repo.user_post_ids(session, uid, before, n),
    )


@router.get("/users/{username}/followers")
async def followers(
    username: UsernamePath, session: SessionDep, user: CurrentUserDep
) -> list[UserListItem]:
    uid = await user_id_or_404(session, username)
    return await repo.followers(session, uid, user.id, LIST_LIMIT)


@router.get("/users/{username}/following")
async def following(
    username: UsernamePath, session: SessionDep, user: CurrentUserDep
) -> list[UserListItem]:
    uid = await user_id_or_404(session, username)
    return await repo.following(session, uid, user.id, LIST_LIMIT)


@router.put("/users/{username}/follow", status_code=204)
async def follow(username: UsernamePath, session: SessionDep, user: CurrentUserDep) -> None:
    uid = await user_id_or_404(session, username)
    if uid == user.id:
        raise ApiError(400, "Bad Request", "you cannot follow yourself")
    await repo.follow(session, user.id, uid)


@router.delete("/users/{username}/follow", status_code=204)
async def unfollow(username: UsernamePath, session: SessionDep, user: CurrentUserDep) -> None:
    uid = await user_id_or_404(session, username)
    await repo.unfollow(session, user.id, uid)


@router.patch("/me/profile")
async def update_profile(
    body: ProfileUpdate, session: SessionDep, user: CurrentUserDep
) -> UserSummary:
    await repo.update_profile(session, user.id, body.display_name, body.bio)
    return await repo.summary_by_id(session, user.id)


@router.put("/me/avatar")
async def set_avatar(
    image: Annotated[UploadFile, File()], session: SessionDep, user: CurrentUserDep
) -> UserSummary:
    data = await image.read(MAX_AVATAR_BYTES + 1)
    try:
        processed = await anyio.to_thread.run_sync(process_avatar, data)
    except ImageRejectedError as e:
        raise ApiError(422, "Invalid image", str(e)) from None
    await repo.set_avatar(session, user.id, processed)
    return await repo.summary_by_id(session, user.id)


@router.delete("/me/avatar")
async def delete_avatar(session: SessionDep, user: CurrentUserDep) -> UserSummary:
    await repo.delete_avatar(session, user.id)
    return await repo.summary_by_id(session, user.id)
