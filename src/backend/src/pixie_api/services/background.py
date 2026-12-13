"""Háttérfeladatok a backend folyamatában.

- ``EmbeddingWorker``: a még be nem ágyazott posztképeket elküldi a CLIP szolgáltatásnak, és
  eltárolja a 512 dimenziós vektort. Új poszt után azonnal felébreszthető (``notify``),
  egyébként időnként maga is ellenőriz — így a CLIP kiesése alatt feltöltött képek is
  bekerülnek a keresőbe, amint a szolgáltatás újra elérhető.
- ``maintenance_loop``: lejárt refresh tokenek és régi rate-limit ablakok törlése.
"""

import asyncio
import contextlib
import logging
from datetime import UTC, datetime
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pixie_api.observability import EMBEDDING_LAG, EMBEDDING_PENDING, EMBEDDING_REJECTED
from pixie_api.services.clip import (
    ClipClient,
    ClipRejectedError,
    ClipUnavailableError,
    to_pgvector,
)

log = logging.getLogger("pixie_api.background")

MAX_ATTEMPTS: Final = 5
BATCH: Final = 8
IDLE_S: Final = 30.0
MAX_BACKOFF_S: Final = 60.0


class EmbeddingWorker:
    def __init__(
        self,
        maker: async_sessionmaker[AsyncSession],
        clip: ClipClient,
        idle_s: float = IDLE_S,
    ) -> None:
        self._maker, self._clip, self._idle_s = maker, clip, idle_s
        self._wake = asyncio.Event()

    def notify(self) -> None:
        self._wake.set()

    async def _pending(self) -> list[tuple[int, bytes, datetime]]:
        async with self._maker() as session:
            waiting = (
                await session.execute(
                    text(
                        "SELECT count(*) FROM post_images"
                        " WHERE embedding IS NULL AND embed_attempts < :max"
                    ),
                    {"max": MAX_ATTEMPTS},
                )
            ).scalar_one()
            EMBEDDING_PENDING.set(int(waiting))
            rows = (
                await session.execute(
                    text(
                        "SELECT i.id, i.thumb, p.created_at FROM post_images i"
                        " JOIN posts p ON p.id = i.post_id"
                        " WHERE i.embedding IS NULL AND i.embed_attempts < :max"
                        " ORDER BY i.id LIMIT :n"
                    ),
                    {"max": MAX_ATTEMPTS, "n": BATCH},
                )
            ).all()
        return [(int(r.id), bytes(r.thumb), r.created_at) for r in rows]

    async def _store(self, image_id: int, vec: list[float]) -> None:
        async with self._maker() as session, session.begin():
            await session.execute(
                text(
                    "UPDATE post_images SET embedding = CAST(:v AS vector), embedded_at = now()"
                    " WHERE id = :id AND embedding IS NULL"
                ),
                {"v": to_pgvector(vec), "id": image_id},
            )

    async def _reject(self, image_id: int) -> None:
        async with self._maker() as session, session.begin():
            await session.execute(
                text("UPDATE post_images SET embed_attempts = embed_attempts + 1 WHERE id = :id"),
                {"id": image_id},
            )

    async def process_batch(self) -> int:
        """Egy adag feldolgozása; a sikeresen vagy véglegesen kezelt képek száma.

        ``ClipUnavailableError``-t továbbdob (a hívó vár, majd újrapróbálja).
        """
        handled = 0
        for image_id, thumb, uploaded_at in await self._pending():
            try:
                vec = await self._clip.embed_image(thumb)
            except ClipRejectedError as exc:
                log.warning("CLIP elutasította a képet (id=%s): %s", image_id, exc)
                EMBEDDING_REJECTED.inc()
                await self._reject(image_id)
            else:
                await self._store(image_id, vec)
                EMBEDDING_LAG.observe(max(0.0, (datetime.now(UTC) - uploaded_at).total_seconds()))
            EMBEDDING_PENDING.dec()
            handled += 1
        return handled

    async def run(self) -> None:
        backoff = 1.0
        while True:
            self._wake.clear()  # a feldolgozás közbeni notify() nem vész el
            try:
                if await self.process_batch():
                    backoff = 1.0
                    continue  # lehet még több várakozó kép
                backoff = 1.0
            except ClipUnavailableError as exc:
                log.warning("CLIP nem elérhető (%s), újra %.0f s múlva", exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_S)
                continue
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("beágyazási hiba")
                await asyncio.sleep(5)
                continue
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), self._idle_s)


async def maintenance_loop(maker: async_sessionmaker[AsyncSession], every_s: float = 3600) -> None:
    while True:
        try:
            async with maker() as session, session.begin():
                await session.execute(
                    text("DELETE FROM refresh_tokens WHERE expires_at < now() - interval '1 day'")
                )
                await session.execute(
                    text("DELETE FROM rate_limits WHERE window_start < now() - interval '1 day'")
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("karbantartási hiba")
        await asyncio.sleep(every_s)
