from typing import Any

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

from pixie_api.repositories.users import AVATAR_JOIN, SUMMARY_COLS, summary
from pixie_api.schemas.messages import ConversationRead, MessageRead

PAIR = "LEAST(m.sender_id, m.recipient_id), GREATEST(m.sender_id, m.recipient_id)"


def _msg(r: Row[Any], me: int) -> MessageRead:
    return MessageRead(
        id=r.id,
        body=r.body,
        created_at=r.created_at,
        from_me=r.sender_id == me,
        read=r.read_at is not None,
    )


async def send(session: AsyncSession, sender: int, recipient: int, body: str) -> MessageRead:
    r = (
        await session.execute(
            text("""INSERT INTO messages (sender_id, recipient_id, body) VALUES (:s, :r, :b)
                    RETURNING id, sender_id, body, created_at, read_at"""),
            {"s": sender, "r": recipient, "b": body},
        )
    ).one()
    return _msg(r, sender)


async def conversations(session: AsyncSession, me: int, limit: int) -> list[ConversationRead]:
    """Beszélgetések a legutóbbi üzenet szerint (legfrissebb elöl)."""
    rows = await session.execute(
        text(f"""
        WITH last AS (
          SELECT DISTINCT ON ({PAIR}) m.id, m.sender_id, m.recipient_id, m.body,
                 m.created_at, m.read_at,
                 CASE WHEN m.sender_id = :me THEN m.recipient_id ELSE m.sender_id END AS other_id
          FROM messages m
          WHERE m.sender_id = :me OR m.recipient_id = :me
          ORDER BY {PAIR}, m.id DESC
        )
        SELECT last.*, {SUMMARY_COLS},
          (SELECT count(*) FROM messages un
           WHERE un.recipient_id = :me AND un.sender_id = last.other_id
             AND un.read_at IS NULL) AS unread_count
        FROM last JOIN users u ON u.id = last.other_id {AVATAR_JOIN}
        ORDER BY last.id DESC LIMIT :n"""),
        {"me": me, "n": limit},
    )
    return [
        ConversationRead(user=summary(r), last_message=_msg(r, me), unread_count=r.unread_count)
        for r in rows
    ]


async def thread(  # noqa: PLR0913
    session: AsyncSession,
    me: int,
    other: int,
    *,
    before: int | None = None,
    after: int | None = None,
    limit: int = 50,
) -> list[MessageRead]:
    """Két felhasználó üzenetei növekvő id szerint.

    ``after``: csak az ennél újabbak (polling); ``before``: az ennél régebbi ``limit`` darab.
    Alapból a legutóbbi ``limit`` üzenet.
    """
    cond, params = "", {"me": me, "o": other, "n": limit}
    if after is not None:
        cond, params["after"] = " AND m.id > :after", after
        order = "ASC"
    else:
        if before is not None:
            cond, params["before"] = " AND m.id < :before", before
        order = "DESC"
    rows = await session.execute(
        text(f"""SELECT m.id, m.sender_id, m.body, m.created_at, m.read_at FROM messages m
                 WHERE ((m.sender_id = :me AND m.recipient_id = :o)
                     OR (m.sender_id = :o AND m.recipient_id = :me)){cond}
                 ORDER BY m.id {order} LIMIT :n"""),
        params,
    )
    msgs = [_msg(r, me) for r in rows]
    return msgs if order == "ASC" else msgs[::-1]


async def mark_read(session: AsyncSession, me: int, other: int) -> None:
    await session.execute(
        text("""UPDATE messages SET read_at = now()
                WHERE recipient_id = :me AND sender_id = :o AND read_at IS NULL"""),
        {"me": me, "o": other},
    )


async def unread_count(session: AsyncSession, me: int) -> int:
    return int(
        (
            await session.execute(
                text("SELECT count(*) FROM messages WHERE recipient_id = :me AND read_at IS NULL"),
                {"me": me},
            )
        ).scalar_one()
    )
