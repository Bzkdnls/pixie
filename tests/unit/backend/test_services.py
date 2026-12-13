"""A backend tiszta (adatbázis nélküli) szolgáltatásai."""

import io
import json
from datetime import UTC, datetime, timedelta
from typing import cast

import httpx
import pytest
from PIL import Image

from pixie_api.schemas.common import CursorError, IdCursor, TimeCursor, decode_cursor, encode_cursor
from pixie_api.services import auth, hashtags, images
from pixie_api.services.clip import (
    DIM,
    ClipRejectedError,
    ClipUnavailableError,
    HttpClipClient,
    to_pgvector,
)


def _img(
    fmt: str = "PNG", size: tuple[int, int] = (800, 600), mode: str = "RGB", **save: object
) -> bytes:
    buf = io.BytesIO()
    color = (200, 30, 30, 0) if mode == "RGBA" else (200, 30, 30)
    Image.new(mode, size, color).save(buf, fmt, **save)
    return buf.getvalue()


# ---------------- hashtagek ----------------
@pytest.mark.parametrize(
    ("caption", "expected"),
    [
        ("Szép nap #Balaton #nyár #balaton", ["balaton", "nyár"]),
        ("e-mail a#b nem tag, de #ok igen", ["ok"]),
        ("##dupla és #vége.", ["vége"]),
        ("url.hu/#anchor &#39; #x_1", ["x_1"]),
        ("@bob#nem (#zárójel)", ["zárójel"]),
        ("nincs tag", []),
    ],
)
def test_extract_hashtags(caption: str, expected: list[str]) -> None:
    assert hashtags.extract(caption) == expected


def test_extract_hashtags_limits() -> None:
    caption = " ".join(f"#t{i}" for i in range(50)) + " #" + "a" * 65
    tags = hashtags.extract(caption)
    assert len(tags) == hashtags.MAX_TAGS
    assert tags[0] == "t0"


def test_clean_query() -> None:
    assert hashtags.clean_query("  ##Macska ") == "macska"


# ---------------- képfeldolgozás ----------------
def test_process_image_reencodes_and_resizes() -> None:
    out = images.process_image(_img("PNG", (3000, 1500)))
    assert (out.full.width, out.full.height) == (images.FULL_SIDE, 720)
    assert max(out.thumb.width, out.thumb.height) == images.THUMB_SIDE
    with Image.open(io.BytesIO(out.full.data)) as im:
        assert im.format == "JPEG"
        assert not im.getexif()  # metaadatok (pl. GPS) nem maradnak meg
    assert len(out.sha256) == 64


def test_process_image_small_image_not_upscaled() -> None:
    out = images.process_image(_img("WEBP", (100, 50)))
    assert (out.full.width, out.full.height) == (100, 50)


def test_process_image_applies_exif_orientation() -> None:
    exif = Image.Exif()
    exif[0x0112] = 6  # 90°-kal elforgatva
    out = images.process_image(_img("JPEG", (400, 200), exif=exif.tobytes()))
    assert (out.full.width, out.full.height) == (200, 400)


def test_transparency_flattened_to_white() -> None:
    out = images.process_image(_img("PNG", (10, 10), mode="RGBA"))
    with Image.open(io.BytesIO(out.full.data)) as im:
        px = cast("tuple[int, int, int]", im.convert("RGB").getpixel((5, 5)))
    assert min(px) > 240


@pytest.mark.parametrize(
    "data",
    [b"", b"not an image", _img("GIF", (10, 10)), _img("PNG", (10, 10))[:40]],
)
def test_process_image_rejects_invalid(data: bytes) -> None:
    with pytest.raises(images.ImageRejectedError):
        images.process_image(data)


def test_process_image_rejects_huge_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(images, "MAX_PIXELS", 100)
    with pytest.raises(images.ImageRejectedError, match="felbontása"):
        images.process_image(_img("PNG", (20, 20)))


def test_process_image_rejects_oversized_upload() -> None:
    with pytest.raises(images.ImageRejectedError, match="8 MB"):
        images.process_image(b"x" * (images.MAX_UPLOAD_BYTES + 1))


def test_process_avatar_is_square() -> None:
    out = images.process_avatar(_img("JPEG", (900, 300)))
    assert (out.full.width, out.full.height) == (images.AVATAR_SIDE, images.AVATAR_SIDE)


# ---------------- tokenek, jelszó ----------------
SECRET = "s" * 32


def test_password_hash_roundtrip() -> None:
    h = auth.hash_password("correct horse battery")
    assert auth.verify_password(h, "correct horse battery")
    assert not auth.verify_password(h, "wrong password!")
    assert not auth.verify_password("garbage", "x")


def test_access_token_roundtrip_and_expiry() -> None:
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    tok = auth.create_access_token(42, SECRET, ttl_s=60, clock=lambda: t0)
    assert auth.decode_access_token(tok, SECRET, clock=lambda: t0 + timedelta(seconds=30)) == 42
    with pytest.raises(auth.InvalidTokenError):
        auth.decode_access_token(tok, SECRET, clock=lambda: t0 + timedelta(seconds=120))
    with pytest.raises(auth.InvalidTokenError):
        auth.decode_access_token(tok, "x" * 32, clock=lambda: t0)
    with pytest.raises(auth.InvalidTokenError):
        auth.decode_access_token(tok[:-2] + "aa", SECRET, clock=lambda: t0)


def test_refresh_token_hash() -> None:
    raw, hashed = auth.new_refresh_token()
    assert auth.hash_refresh(raw) == hashed
    assert raw not in hashed


# ---------------- kurzorok ----------------
def test_cursor_roundtrip() -> None:
    cur = TimeCursor(ts=datetime(2026, 5, 1, 12, tzinfo=UTC), id=7)
    assert decode_cursor(TimeCursor, encode_cursor(cur)) == cur


@pytest.mark.parametrize(
    "raw", ["", "!!!", "e30=", encode_cursor(TimeCursor(ts=datetime.now(UTC), id=1))]
)
def test_cursor_invalid(raw: str) -> None:
    with pytest.raises(CursorError):
        decode_cursor(IdCursor, raw)


# ---------------- CLIP kliens ----------------
def _clip(handler: httpx.MockTransport) -> HttpClipClient:
    return HttpClipClient("http://clip", transport=handler)


def _vec_response(vec: list[float], status: int = 200) -> httpx.MockTransport:
    return httpx.MockTransport(lambda _r: httpx.Response(status, json={"embedding": vec}))


async def test_clip_client_ok() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={"embedding": [0.5] * DIM})

    client = _clip(httpx.MockTransport(handler))
    assert await client.embed_text("a cat") == [0.5] * DIM
    assert await client.embed_image(b"\x89PNG") == [0.5] * DIM
    await client.aclose()
    assert json.loads(seen[0].content) == {"text": "a cat"}
    assert seen[1].url.path == "/embed/image"
    assert seen[1].content == b"\x89PNG"


async def test_clip_client_errors() -> None:
    with pytest.raises(ClipRejectedError):
        await _clip(_vec_response([], 422)).embed_text("x")
    with pytest.raises(ClipUnavailableError):
        await _clip(_vec_response([], 503)).embed_text("x")
    with pytest.raises(ClipUnavailableError, match="size"):
        await _clip(_vec_response([0.1] * 10)).embed_text("x")
    nan_body = '{"embedding": [' + ",".join(["NaN"] * DIM) + "]}"
    nan = httpx.MockTransport(lambda _r: httpx.Response(200, text=nan_body))
    with pytest.raises(ClipUnavailableError, match="non-finite"):
        await _clip(nan).embed_text("x")
    bad_json = httpx.MockTransport(lambda _r: httpx.Response(200, text="nope"))
    with pytest.raises(ClipUnavailableError):
        await _clip(bad_json).embed_text("x")

    def down(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=req)

    with pytest.raises(ClipUnavailableError):
        await _clip(httpx.MockTransport(down)).embed_text("x")


def test_to_pgvector() -> None:
    assert to_pgvector([0.5, -1.0, 0.0]) == "[0.5,-1.0,0.0]"
