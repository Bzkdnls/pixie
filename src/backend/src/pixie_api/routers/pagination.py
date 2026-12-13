from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from pixie_api.repositories import posts as posts_repo
from pixie_api.schemas.common import IdCursor, Page, decode_cursor, encode_cursor
from pixie_api.schemas.posts import PostRead

IdFetcher = Callable[[int | None, int], Awaitable[list[int]]]


async def id_page(
    session: AsyncSession, viewer_id: int, cursor: str | None, limit: int, fetch: IdFetcher
) -> Page[PostRead]:
    """Csökkenő id szerinti posztoldal: limit+1 elemet kér, abból tudja, van-e tovább."""
    before = decode_cursor(IdCursor, cursor).before if cursor else None
    ids = await fetch(before, limit + 1)
    nxt = encode_cursor(IdCursor(before=ids[limit - 1])) if len(ids) > limit else None
    return Page[PostRead](
        items=await posts_repo.hydrate(session, ids[:limit], viewer_id), next_cursor=nxt
    )
