from dataclasses import dataclass
from typing import Any

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

from pixie_api.repositories.users import AVATAR_JOIN, SUMMARY_COLS, summary
from pixie_api.schemas.posts import CommentRead

_SELECT = f"""SELECT c.id, c.body, c.created_at, c.author_id, p.author_id AS post_author_id,
                     {SUMMARY_COLS}
              FROM comments c JOIN posts p ON p.id = c.post_id
              JOIN users u ON u.id = c.author_id {AVATAR_JOIN}"""


def _read(r: Row[Any], viewer_id: int) -> CommentRead:
    return CommentRead(
        id=r.id,
        author=summary(r),
        body=r.body,
        created_at=r.created_at,
        # a hozzászólást a szerzője és a poszt szerzője törölheti
        can_delete=viewer_id in (r.author_id, r.post_author_id),
    )


async def page(
    session: AsyncSession, post_id: int, viewer_id: int, after: int, n: int
) -> list[CommentRead]:
    """Hozzászólások időrendben (legrégebbi elöl), id > after."""
    rows = await session.execute(
        text(_SELECT + " WHERE c.post_id = :p AND c.id > :after ORDER BY c.id LIMIT :n"),
        {"p": post_id, "after": after, "n": n},
    )
    return [_read(r, viewer_id) for r in rows]


async def create(session: AsyncSession, post_id: int, author_id: int, body: str) -> CommentRead:
    cid = int(
        (
            await session.execute(
                text(
                    "INSERT INTO comments (post_id, author_id, body) VALUES (:p, :a, :b)"
                    " RETURNING id"
                ),
                {"p": post_id, "a": author_id, "b": body},
            )
        ).scalar_one()
    )
    r = (await session.execute(text(_SELECT + " WHERE c.id = :c"), {"c": cid})).one()
    return _read(r, author_id)


@dataclass(frozen=True)
class CommentOwners:
    post_id: int
    author_id: int
    post_author_id: int


async def owners(session: AsyncSession, comment_id: int) -> CommentOwners | None:
    r = (
        await session.execute(
            text("""SELECT c.post_id, c.author_id, p.author_id AS post_author_id
                    FROM comments c JOIN posts p ON p.id = c.post_id WHERE c.id = :c"""),
            {"c": comment_id},
        )
    ).first()
    return CommentOwners(r.post_id, r.author_id, r.post_author_id) if r else None


async def delete(session: AsyncSession, comment_id: int) -> None:
    await session.execute(text("DELETE FROM comments WHERE id = :c"), {"c": comment_id})
