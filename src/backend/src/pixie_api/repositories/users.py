from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

from pixie_api.schemas.users import Profile, ProfileViewer, UserListItem, UserSummary
from pixie_api.services.images import ProcessedImage

# a felhasználó-összefoglaló oszlopai (u = users, a = avatars LEFT JOIN)
SUMMARY_COLS = (
    "u.username::text AS username, u.display_name AS display_name,"
    " left(a.sha256, 12) AS avatar_version"
)
AVATAR_JOIN = "LEFT JOIN avatars a ON a.user_id = u.id"
FOLLOWER_COUNT = "(SELECT count(*) FROM follows fc WHERE fc.followee_id = u.id)"


def summary(r: Row[Any]) -> UserSummary:
    """UserSummary a SUMMARY_COLS oszlopaiból."""
    return UserSummary(
        username=r.username, display_name=r.display_name, avatar_version=r.avatar_version
    )


@dataclass(frozen=True)
class UserRow:
    id: int
    username: str
    password_hash: str


_SEL = "SELECT id, username::text AS username, password_hash FROM users"


async def by_username(session: AsyncSession, username: str) -> UserRow | None:
    r = (await session.execute(text(_SEL + " WHERE username = :u"), {"u": username})).first()
    return UserRow(r.id, r.username, r.password_hash) if r else None


async def by_id(session: AsyncSession, user_id: int) -> UserRow | None:
    r = (await session.execute(text(_SEL + " WHERE id = :i"), {"i": user_id})).first()
    return UserRow(r.id, r.username, r.password_hash) if r else None


async def id_by_username(session: AsyncSession, username: str) -> int | None:
    r = (
        await session.execute(text("SELECT id FROM users WHERE username = :u"), {"u": username})
    ).first()
    return int(r.id) if r else None


async def summary_by_id(session: AsyncSession, user_id: int) -> UserSummary:
    r = (
        await session.execute(
            text(f"SELECT {SUMMARY_COLS} FROM users u {AVATAR_JOIN} WHERE u.id = :i"),
            {"i": user_id},
        )
    ).one()
    return summary(r)


async def create(session: AsyncSession, username: str, email: str | None, pw_hash: str) -> int:
    res = await session.execute(
        text("INSERT INTO users (username, email, password_hash) VALUES (:u, :e, :p) RETURNING id"),
        {"u": username, "e": email, "p": pw_hash},
    )
    return int(res.scalar_one())


async def profile(session: AsyncSession, username: str, viewer_id: int) -> Profile | None:
    r = (
        await session.execute(
            text(f"""
            SELECT u.id, {SUMMARY_COLS}, u.bio,
              (SELECT count(*) FROM posts p WHERE p.author_id = u.id) AS post_count,
              {FOLLOWER_COUNT} AS follower_count,
              (SELECT count(*) FROM follows f WHERE f.follower_id = u.id) AS following_count,
              EXISTS (SELECT 1 FROM follows f
                      WHERE f.follower_id = :v AND f.followee_id = u.id) AS follows,
              EXISTS (SELECT 1 FROM follows f
                      WHERE f.follower_id = u.id AND f.followee_id = :v) AS follows_you
            FROM users u {AVATAR_JOIN}
            WHERE u.username = :u"""),
            {"u": username, "v": viewer_id},
        )
    ).first()
    if r is None:
        return None
    return Profile(
        **summary(r).model_dump(),
        bio=r.bio,
        post_count=r.post_count,
        follower_count=r.follower_count,
        following_count=r.following_count,
        viewer=ProfileViewer(
            is_self=r.id == viewer_id, follows=r.follows, follows_you=r.follows_you
        ),
    )


async def update_profile(session: AsyncSession, user_id: int, display_name: str, bio: str) -> None:
    await session.execute(
        text("UPDATE users SET display_name = :d, bio = :b WHERE id = :i"),
        {"d": display_name, "b": bio, "i": user_id},
    )


async def set_avatar(session: AsyncSession, user_id: int, img: ProcessedImage) -> None:
    await session.execute(
        text("""INSERT INTO avatars (user_id, mime_type, data, sha256) VALUES (:u, :m, :d, :s)
                ON CONFLICT (user_id) DO UPDATE
                SET mime_type = EXCLUDED.mime_type, data = EXCLUDED.data,
                    sha256 = EXCLUDED.sha256, updated_at = now()"""),
        {"u": user_id, "m": img.mime_type, "d": img.full.data, "s": img.sha256},
    )


async def delete_avatar(session: AsyncSession, user_id: int) -> None:
    await session.execute(text("DELETE FROM avatars WHERE user_id = :u"), {"u": user_id})


async def avatar(session: AsyncSession, username: str) -> tuple[bytes, str, str] | None:
    r = (
        await session.execute(
            text("""SELECT a.data, a.mime_type, a.sha256 FROM avatars a
                    JOIN users u ON u.id = a.user_id WHERE u.username = :u"""),
            {"u": username},
        )
    ).first()
    return (bytes(r.data), r.mime_type, r.sha256) if r else None


async def follow(session: AsyncSession, follower_id: int, followee_id: int) -> None:
    await session.execute(
        text(
            "INSERT INTO follows (follower_id, followee_id) VALUES (:a, :b) ON CONFLICT DO NOTHING"
        ),
        {"a": follower_id, "b": followee_id},
    )


async def unfollow(session: AsyncSession, follower_id: int, followee_id: int) -> None:
    await session.execute(
        text("DELETE FROM follows WHERE follower_id = :a AND followee_id = :b"),
        {"a": follower_id, "b": followee_id},
    )


def _list_item(r: Row[Any], viewer_id: int) -> UserListItem:
    return UserListItem(
        **summary(r).model_dump(),
        follower_count=r.follower_count,
        viewer_follows=r.viewer_follows,
        is_self=r.id == viewer_id,
    )


_LIST_COLS = f"""u.id, {SUMMARY_COLS}, {FOLLOWER_COUNT} AS follower_count,
  EXISTS (SELECT 1 FROM follows vf WHERE vf.follower_id = :v AND vf.followee_id = u.id)
    AS viewer_follows"""


async def followers(
    session: AsyncSession, user_id: int, viewer_id: int, limit: int
) -> list[UserListItem]:
    rows = await session.execute(
        text(f"""SELECT {_LIST_COLS} FROM follows f JOIN users u ON u.id = f.follower_id
                 {AVATAR_JOIN} WHERE f.followee_id = :t
                 ORDER BY f.created_at DESC, u.id DESC LIMIT :n"""),
        {"t": user_id, "v": viewer_id, "n": limit},
    )
    return [_list_item(r, viewer_id) for r in rows]


async def following(
    session: AsyncSession, user_id: int, viewer_id: int, limit: int
) -> list[UserListItem]:
    rows = await session.execute(
        text(f"""SELECT {_LIST_COLS} FROM follows f JOIN users u ON u.id = f.followee_id
                 {AVATAR_JOIN} WHERE f.follower_id = :t
                 ORDER BY f.created_at DESC, u.id DESC LIMIT :n"""),
        {"t": user_id, "v": viewer_id, "n": limit},
    )
    return [_list_item(r, viewer_id) for r in rows]


async def suggestions(session: AsyncSession, viewer_id: int, limit: int) -> list[UserListItem]:
    """Még nem követett felhasználók: előbb a legtöbb követővel, majd a legújabbak."""
    rows = await session.execute(
        text(f"""SELECT {_LIST_COLS} FROM users u {AVATAR_JOIN}
                 WHERE u.id <> :v AND NOT EXISTS (
                   SELECT 1 FROM follows f WHERE f.follower_id = :v AND f.followee_id = u.id)
                 ORDER BY follower_count DESC, u.id DESC LIMIT :n"""),
        {"v": viewer_id, "n": limit},
    )
    return [_list_item(r, viewer_id) for r in rows]


# ---- auth ----
async def store_refresh(
    session: AsyncSession, user_id: int, token_hash: str, family: str, expires: datetime
) -> None:
    await session.execute(
        text(
            "INSERT INTO refresh_tokens (user_id, token_hash, family_id, expires_at)"
            " VALUES (:u, :h, :f, :e)"
        ),
        {"u": user_id, "h": token_hash, "f": family, "e": expires},
    )


@dataclass(frozen=True)
class ConsumedRefresh:
    user_id: int
    family_id: str
    expires_at: datetime
    was_revoked: datetime | None
    now: datetime


async def consume_refresh(session: AsyncSession, token_hash: str) -> ConsumedRefresh | None:
    """Forgatás: a használt token visszavonódik; a sor korábbi állapotát adja vissza."""
    r = (
        await session.execute(
            text("""WITH old AS (SELECT id, user_id, family_id, expires_at, revoked_at
                             FROM refresh_tokens WHERE token_hash = :h FOR UPDATE)
                UPDATE refresh_tokens r SET revoked_at = COALESCE(r.revoked_at, now())
                FROM old WHERE r.id = old.id
                RETURNING old.user_id, old.family_id, old.expires_at, old.revoked_at AS was_revoked,
                          now() AS now"""),
            {"h": token_hash},
        )
    ).first()
    if r is None:
        return None
    return ConsumedRefresh(r.user_id, r.family_id, r.expires_at, r.was_revoked, r.now)


async def revoke_family(session: AsyncSession, family: str) -> None:
    await session.execute(
        text(
            "UPDATE refresh_tokens SET revoked_at = COALESCE(revoked_at, now())"
            " WHERE family_id = :f"
        ),
        {"f": family},
    )


async def hit_rate_limit(session: AsyncSession, key: str, window_s: int, limit: int) -> bool:
    """Fix ablakos számláló. True, ha a limit túllépve."""
    res = await session.execute(
        text("""INSERT INTO rate_limits (key, window_start, count)
                VALUES (:k, to_timestamp(floor(extract(epoch FROM now()) / :w) * :w), 1)
                ON CONFLICT (key, window_start) DO UPDATE SET count = rate_limits.count + 1
                RETURNING count"""),
        {"k": key, "w": window_s},
    )
    return int(res.scalar_one()) > limit
