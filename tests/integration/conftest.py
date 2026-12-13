"""Integrációs tesztek valódi PostgreSQL + pgvector adatbázissal.

Előfeltétel: ``make test-db`` (docker-compose.test.yml, 127.0.0.1:55432).
A sémát a tulajdonos szerepkör migrálja, az API pedig a korlátozott ``pixie_app``
szerepkörrel csatlakozik — így a jogosultságok (GRANT-ok) is tesztelve vannak.
"""

import io
import os
from collections.abc import Iterator
from typing import cast

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, text

from pixie_api.config import Settings
from pixie_api.main import create_app

HOST = os.environ.get("TEST_DB_HOST", "127.0.0.1")
PORT = os.environ.get("TEST_DB_PORT", "55432")
OWNER_URL = f"postgresql+psycopg://pixie_owner:test@{HOST}:{PORT}/pixie"
APP_URL = f"postgresql+asyncpg://pixie_app:test-app-password@{HOST}:{PORT}/pixie"
TOKEN = "integration-internal-token"

COLORS = {"red": (220, 30, 30), "green": (30, 200, 40), "blue": (30, 40, 220)}


class FakeClip:
    """Determinisztikus "CLIP": a kép átlagszíne, illetve a szövegben szereplő színnév."""

    def __init__(self) -> None:
        self.available = True
        self.image_calls = 0

    @staticmethod
    def _vec(r: float, g: float, b: float) -> list[float]:
        norm = (r * r + g * g + b * b) ** 0.5 or 1.0
        return [r / norm, g / norm, b / norm] + [0.0] * 509

    async def embed_text(self, text: str) -> list[float]:
        from pixie_api.services.clip import ClipUnavailableError  # noqa: PLC0415

        if not self.available:
            raise ClipUnavailableError("down")
        for name, rgb in COLORS.items():
            if name in text.lower():
                return self._vec(*rgb)
        return self._vec(1, 1, 1)

    async def embed_image(self, data: bytes) -> list[float]:
        from pixie_api.services.clip import ClipUnavailableError  # noqa: PLC0415

        if not self.available:
            raise ClipUnavailableError("down")
        self.image_calls += 1
        with Image.open(io.BytesIO(data)) as img:
            px = cast("tuple[int, int, int]", img.convert("RGB").resize((1, 1)).getpixel((0, 0)))
        r, g, b = px
        return self._vec(float(r), float(g), float(b))

    async def aclose(self) -> None:
        return None


def png(color: str, size: tuple[int, int] = (64, 48)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, COLORS[color]).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture(scope="session")
def migrated() -> None:
    from alembic import command  # noqa: PLC0415
    from alembic.config import Config  # noqa: PLC0415

    import pixie_db  # noqa: PLC0415

    cfg = Config()
    cfg.set_main_option("script_location", os.path.join(pixie_db.__path__[0], "migrations"))  # noqa: PTH118
    cfg.set_main_option("sqlalchemy.url", OWNER_URL)
    try:
        command.upgrade(cfg, "head")
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"teszt-adatbázis nem elérhető ({exc}); futtasd: make test-db")


@pytest.fixture
def clean_db(migrated: None) -> None:  # noqa: ARG001 - sorrendi függőség
    engine = create_engine(OWNER_URL)
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE users, posts, hashtags, messages, rate_limits, refresh_tokens"
                " RESTART IDENTITY CASCADE"
            )
        )
    engine.dispose()


@pytest.fixture
def fake_clip() -> FakeClip:
    return FakeClip()


@pytest.fixture
def client(clean_db: None, fake_clip: FakeClip) -> Iterator[TestClient]:  # noqa: ARG001
    settings = Settings(
        database_url=APP_URL, internal_token=TOKEN, jwt_secret="x" * 32, run_background=False
    )
    app = create_app(settings, clip=fake_clip)
    with TestClient(app, headers={"X-Internal-Token": TOKEN}) as c:
        yield c
