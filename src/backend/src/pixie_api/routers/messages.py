from typing import Annotated

from fastapi import APIRouter, Query, Request

from pixie_api.deps import (
    CurrentUserDep,
    CursorQuery,
    SessionDep,
    UsernamePath,
    rate_limit,
    user_id_or_404,
)
from pixie_api.errors import ApiError
from pixie_api.repositories import messages as repo
from pixie_api.repositories import users as users_repo
from pixie_api.schemas.common import IdCursor, decode_cursor, encode_cursor
from pixie_api.schemas.messages import (
    ConversationRead,
    MessageCreate,
    MessageRead,
    Thread,
    UnreadCount,
)

router = APIRouter(tags=["messages"])
THREAD_PAGE = 50


@router.get("/messages")
async def inbox(
    session: SessionDep,
    user: CurrentUserDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ConversationRead]:
    return await repo.conversations(session, user.id, limit)


@router.get("/messages/unread")
async def unread(session: SessionDep, user: CurrentUserDep) -> UnreadCount:
    return UnreadCount(count=await repo.unread_count(session, user.id))


@router.get("/messages/with/{username}")
async def thread(
    username: UsernamePath,
    session: SessionDep,
    user: CurrentUserDep,
    cursor: CursorQuery = None,
    after: Annotated[int | None, Query(ge=0)] = None,
) -> Thread:
    """Beszélgetés: a legutóbbi üzenetek; ``cursor``: régebbiek; ``after``: csak az újak."""
    other = await user_id_or_404(session, username)
    if other == user.id:
        raise ApiError(400, "Bad Request", "you cannot message yourself")
    before = decode_cursor(IdCursor, cursor).before if cursor else None
    msgs = await repo.thread(
        session, user.id, other, before=before, after=after, limit=THREAD_PAGE + 1
    )
    older = None
    if after is None and len(msgs) > THREAD_PAGE:
        msgs = msgs[1:]  # a legrégebbi többletelem csak a "van még" jelzéshez kellett
        older = encode_cursor(IdCursor(before=msgs[0].id))
    elif after is not None:
        msgs = msgs[:THREAD_PAGE]
    await repo.mark_read(session, user.id, other)
    return Thread(
        user=await users_repo.summary_by_id(session, other), messages=msgs, older_cursor=older
    )


@router.post("/messages/with/{username}", status_code=201)
async def send(
    username: UsernamePath,
    body: MessageCreate,
    request: Request,
    session: SessionDep,
    user: CurrentUserDep,
) -> MessageRead:
    other = await user_id_or_404(session, username)
    if other == user.id:
        raise ApiError(400, "Bad Request", "you cannot message yourself")
    await rate_limit(request, f"dm:{user.id}", 60, 60)
    return await repo.send(session, user.id, other, body.body)
