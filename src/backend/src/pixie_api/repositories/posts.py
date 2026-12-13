from collections import defaultdict
from datetime import datetime
from typing import Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pixie_api.repositories.users import AVATAR_JOIN, SUMMARY_COLS, summary
from pixie_api.schemas.posts import ImageRead, PostRead, PostViewer
from pixie_api.schemas.users import UserSummary
from pixie_api.services.images import ProcessedImage


async def create(
    session: AsyncSession,
    author_id: int,
    caption: str,
    images: list[ProcessedImage],
    tags: list[str],
) -> int:
    post_id = int(
        (
            await session.execute(
                text("INSERT INTO posts (author_id, caption) VALUES (:a, :c) RETURNING id"),
                {"a": author_id, "c": caption},
            )
        ).scalar_one()
    )
    await session.execute(
        text("""INSERT INTO post_images
                  (post_id, position, mime_type, width, height, data, thumb_mime, thumb, sha256)
                VALUES (:p, :pos, :m, :w, :h, :d, :tm, :t, :s)"""),
        [
            {
                "p": post_id,
                "pos": pos,
                "m": img.mime_type,
                "w": img.full.width,
                "h": img.full.height,
                "d": img.full.data,
                "tm": img.mime_type,
                "t": img.thumb.data,
                "s": img.sha256,
            }
            for pos, img in enumerate(images)
        ],
    )
    if tags:
        await session.execute(
            text("""INSERT INTO hashtags (tag) SELECT unnest(CAST(:tags AS text[]))
                    ON CONFLICT (tag) DO NOTHING"""),
            {"tags": tags},
        )
        await session.execute(
            text("""INSERT INTO post_hashtags (post_id, hashtag_id)
                    SELECT :p, id FROM hashtags WHERE tag = ANY(CAST(:tags AS text[]))"""),
            {"p": post_id, "tags": tags},
        )
    return post_id


async def hydrate(session: AsyncSession, ids: list[int], viewer_id: int) -> list[PostRead]:
    """Teljes posztobjektumok a megadott id-k sorrendjében (a nem létezők kimaradnak)."""
    if not ids:
        return []
    params = {"ids": ids, "v": viewer_id}
    rows = (
        await session.execute(
            text(f"""
            SELECT p.id, p.author_id, p.caption, p.like_count, p.comment_count, p.created_at,
                   {SUMMARY_COLS},
                   EXISTS (SELECT 1 FROM likes l WHERE l.post_id = p.id AND l.user_id = :v)
                     AS liked,
                   EXISTS (SELECT 1 FROM saved_posts s WHERE s.post_id = p.id AND s.user_id = :v)
                     AS saved
            FROM posts p JOIN users u ON u.id = p.author_id {AVATAR_JOIN}
            WHERE p.id = ANY(CAST(:ids AS bigint[]))"""),
            params,
        )
    ).all()
    images: dict[int, list[ImageRead]] = defaultdict(list)
    for r in await session.execute(
        text("""SELECT id, post_id, position, width, height FROM post_images
                WHERE post_id = ANY(CAST(:ids AS bigint[])) ORDER BY post_id, position"""),
        {"ids": ids},
    ):
        images[r.post_id].append(
            ImageRead(id=r.id, position=r.position, width=r.width, height=r.height)
        )
    tags: dict[int, list[str]] = defaultdict(list)
    for r in await session.execute(
        text("""SELECT ph.post_id, h.tag FROM post_hashtags ph
                JOIN hashtags h ON h.id = ph.hashtag_id
                WHERE ph.post_id = ANY(CAST(:ids AS bigint[])) ORDER BY ph.post_id, h.tag"""),
        {"ids": ids},
    ):
        tags[r.post_id].append(r.tag)
    by_id = {
        r.id: PostRead(
            id=r.id,
            author=summary(r),
            caption=r.caption,
            hashtags=tags[r.id],
            images=images[r.id],
            like_count=r.like_count,
            comment_count=r.comment_count,
            created_at=r.created_at,
            viewer=PostViewer(liked=r.liked, saved=r.saved, is_author=r.author_id == viewer_id),
        )
        for r in rows
    }
    return [by_id[i] for i in ids if i in by_id]


async def get_one(session: AsyncSession, post_id: int, viewer_id: int) -> PostRead | None:
    found = await hydrate(session, [post_id], viewer_id)
    return found[0] if found else None


async def author_of(session: AsyncSession, post_id: int) -> int | None:
    r = (
        await session.execute(text("SELECT author_id FROM posts WHERE id = :p"), {"p": post_id})
    ).first()
    return int(r.author_id) if r else None


async def delete(session: AsyncSession, post_id: int) -> None:
    await session.execute(text("DELETE FROM posts WHERE id = :p"), {"p": post_id})


def _before(before: int | None) -> tuple[str, dict[str, int]]:
    # asyncpg nem tudja kikövetkeztetni a ":x IS NULL" paraméter típusát → feltételes SQL
    return (" AND p.id < :before", {"before": before}) if before is not None else ("", {})


async def feed_ids(session: AsyncSession, viewer_id: int, before: int | None, n: int) -> list[int]:
    """A követett fiókok és a saját posztok, legújabb elöl."""
    cond, extra = _before(before)
    rows = await session.execute(
        text(f"""SELECT p.id FROM posts p
                 WHERE (p.author_id = :v OR p.author_id IN
                        (SELECT followee_id FROM follows WHERE follower_id = :v)){cond}
                 ORDER BY p.id DESC LIMIT :n"""),
        {"v": viewer_id, "n": n, **extra},
    )
    return [int(r.id) for r in rows]


async def user_post_ids(
    session: AsyncSession, author_id: int, before: int | None, n: int
) -> list[int]:
    cond, extra = _before(before)
    rows = await session.execute(
        text(f"""SELECT p.id FROM posts p WHERE p.author_id = :a{cond}
                 ORDER BY p.id DESC LIMIT :n"""),
        {"a": author_id, "n": n, **extra},
    )
    return [int(r.id) for r in rows]


async def tag_post_ids(session: AsyncSession, tag: str, before: int | None, n: int) -> list[int]:
    cond, extra = _before(before)
    rows = await session.execute(
        text(f"""SELECT p.id FROM posts p
                 JOIN post_hashtags ph ON ph.post_id = p.id
                 JOIN hashtags h ON h.id = ph.hashtag_id
                 WHERE h.tag = :t{cond}
                 ORDER BY p.id DESC LIMIT :n"""),
        {"t": tag, "n": n, **extra},
    )
    return [int(r.id) for r in rows]


async def tag_post_count(session: AsyncSession, tag: str) -> int:
    return int(
        (
            await session.execute(
                text("""SELECT count(*) FROM post_hashtags ph
                        JOIN hashtags h ON h.id = ph.hashtag_id WHERE h.tag = :t"""),
                {"t": tag},
            )
        ).scalar_one()
    )


async def saved_ids(
    session: AsyncSession, viewer_id: int, cursor: tuple[datetime, int] | None, n: int
) -> list[tuple[int, datetime]]:
    """Mentett posztok a mentés ideje szerint (legutóbbi elöl): (post_id, saved_at)."""
    cond = " AND (s.created_at, s.post_id) < (:ts, :pid)" if cursor else ""
    extra = {"ts": cursor[0], "pid": cursor[1]} if cursor else {}
    rows = await session.execute(
        text(f"""SELECT s.post_id, s.created_at FROM saved_posts s WHERE s.user_id = :v{cond}
                 ORDER BY s.created_at DESC, s.post_id DESC LIMIT :n"""),
        {"v": viewer_id, "n": n, **extra},
    )
    return [(int(r.post_id), r.created_at) for r in rows]


async def exists(session: AsyncSession, post_id: int) -> bool:
    r = await session.execute(text("SELECT 1 FROM posts WHERE id = :p"), {"p": post_id})
    return r.first() is not None


async def set_like(session: AsyncSession, user_id: int, post_id: int, *, on: bool) -> int:
    """Kedvelés be/ki (idempotens); az új kedvelésszám."""
    if on:
        await session.execute(
            text("INSERT INTO likes (user_id, post_id) VALUES (:u, :p) ON CONFLICT DO NOTHING"),
            {"u": user_id, "p": post_id},
        )
    else:
        await session.execute(
            text("DELETE FROM likes WHERE user_id = :u AND post_id = :p"),
            {"u": user_id, "p": post_id},
        )
    return int(
        (
            await session.execute(
                text("SELECT like_count FROM posts WHERE id = :p"), {"p": post_id}
            )
        ).scalar_one()
    )


async def set_saved(session: AsyncSession, user_id: int, post_id: int, *, on: bool) -> None:
    if on:
        await session.execute(
            text(
                "INSERT INTO saved_posts (user_id, post_id) VALUES (:u, :p) ON CONFLICT DO NOTHING"
            ),
            {"u": user_id, "p": post_id},
        )
    else:
        await session.execute(
            text("DELETE FROM saved_posts WHERE user_id = :u AND post_id = :p"),
            {"u": user_id, "p": post_id},
        )


async def likers(session: AsyncSession, post_id: int, limit: int) -> list[UserSummary]:
    rows = await session.execute(
        text(f"""SELECT {SUMMARY_COLS} FROM likes l JOIN users u ON u.id = l.user_id
                 {AVATAR_JOIN} WHERE l.post_id = :p
                 ORDER BY l.created_at DESC, u.id DESC LIMIT :n"""),
        {"p": post_id, "n": limit},
    )
    return [summary(r) for r in rows]


async def image(
    session: AsyncSession, image_id: int, size: Literal["full", "thumb"]
) -> tuple[bytes, str, str] | None:
    col, mime = ("data", "mime_type") if size == "full" else ("thumb", "thumb_mime")
    r = (
        await session.execute(
            text(f"SELECT {col} AS body, {mime} AS mime, sha256 FROM post_images WHERE id = :i"),
            {"i": image_id},
        )
    ).first()
    return (bytes(r.body), r.mime, r.sha256) if r else None
