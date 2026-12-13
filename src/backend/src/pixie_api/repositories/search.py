from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pixie_api.repositories.users import AVATAR_JOIN, FOLLOWER_COUNT, SUMMARY_COLS, summary
from pixie_api.schemas.search import HashtagHit, ImageHit, UserHit
from pixie_api.services.clip import to_pgvector


def like_escape(raw: str) -> str:
    return raw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def hashtags(session: AsyncSession, q: str, limit: int) -> list[HashtagHit]:
    """Előtag szerinti találatok elöl, utána a tartalmazók; posztszám szerint."""
    esc = like_escape(q)
    rows = await session.execute(
        text(r"""SELECT h.tag, count(ph.post_id) AS post_count,
                        h.tag LIKE :prefix ESCAPE '\' AS is_prefix
                 FROM hashtags h JOIN post_hashtags ph ON ph.hashtag_id = h.id
                 WHERE h.tag LIKE :contains ESCAPE '\'
                 GROUP BY h.id, h.tag
                 ORDER BY is_prefix DESC, post_count DESC, h.tag LIMIT :n"""),
        {"prefix": esc + "%", "contains": "%" + esc + "%", "n": limit},
    )
    return [HashtagHit(tag=r.tag, post_count=r.post_count) for r in rows]


async def users(session: AsyncSession, q: str, limit: int) -> list[UserHit]:
    esc = like_escape(q)
    rows = await session.execute(
        text(rf"""SELECT {SUMMARY_COLS}, {FOLLOWER_COUNT} AS follower_count,
                         u.username::text ILIKE :prefix ESCAPE '\' AS is_prefix
                  FROM users u {AVATAR_JOIN}
                  WHERE u.username::text ILIKE :contains ESCAPE '\'
                     OR u.display_name ILIKE :contains ESCAPE '\'
                  ORDER BY is_prefix DESC, follower_count DESC, u.username LIMIT :n"""),
        {"prefix": esc + "%", "contains": "%" + esc + "%", "n": limit},
    )
    return [UserHit(**summary(r).model_dump(), follower_count=r.follower_count) for r in rows]


async def images(session: AsyncSession, vec: list[float], limit: int) -> list[ImageHit]:
    """Koszinusz-hasonlóság szerinti legközelebbi képek (HNSW index)."""
    rows = await session.execute(
        text("""WITH nn AS (
                  SELECT i.id, i.post_id, i.width, i.height,
                         i.embedding <=> CAST(:q AS vector) AS dist
                  FROM post_images i WHERE i.embedding IS NOT NULL
                  ORDER BY i.embedding <=> CAST(:q AS vector) LIMIT :n)
                SELECT nn.*, u.username::text AS author FROM nn
                JOIN posts p ON p.id = nn.post_id JOIN users u ON u.id = p.author_id
                ORDER BY nn.dist, nn.id"""),
        {"q": to_pgvector(vec), "n": limit},
    )
    return [
        ImageHit(
            image_id=r.id,
            post_id=r.post_id,
            author=r.author,
            width=r.width,
            height=r.height,
            score=round(1.0 - float(r.dist), 4),
        )
        for r in rows
    ]
