"""Feltöltött képek ellenőrzése és újrakódolása.

A kliens által küldött bájtokat soha nem tároljuk változatlanul:
- csak JPEG / PNG / WebP fogadható el, a tényleges tartalom alapján (nem a fájlnév vagy a
  kliens által megadott MIME-típus szerint);
- a pixelszám korlátja véd a "decompression bomb" ellen (kis fájl, óriási kép);
- az újrakódolás eldobja a metaadatokat (EXIF, pl. GPS-koordináták) és a képbe rejtett
  egyéb tartalmat (poliglott fájlok); az EXIF szerinti elforgatás megmarad;
- minden kép JPEG lesz: teljes méret (hosszabb oldal ≤ FULL_SIDE) és bélyegkép
  (≤ THUMB_SIDE) a rácsnézetekhez és a CLIP-beágyazáshoz.
"""

import hashlib
import io
import warnings
from dataclasses import dataclass
from typing import Final

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_UPLOAD_BYTES: Final = 8 * 1024 * 1024
MAX_AVATAR_BYTES: Final = 5 * 1024 * 1024
MAX_PIXELS: Final = 40_000_000
FULL_SIDE: Final = 1440
THUMB_SIDE: Final = 640
AVATAR_SIDE: Final = 320
MIME: Final = "image/jpeg"

_FORMATS: Final = frozenset({"JPEG", "PNG", "WEBP"})


class ImageRejectedError(ValueError):
    """A feltöltött tartalom nem fogadható el képként (az üzenet a felhasználónak szól)."""


@dataclass(frozen=True)
class EncodedImage:
    data: bytes
    width: int
    height: int


@dataclass(frozen=True)
class ProcessedImage:
    full: EncodedImage
    thumb: EncodedImage
    sha256: str
    mime_type: str = MIME


def _check_header(fmt: str | None, width: int, height: int) -> None:
    if fmt not in _FORMATS:
        msg = "csak JPEG, PNG vagy WebP kép tölthető fel"
        raise ImageRejectedError(msg)
    if width * height > MAX_PIXELS:
        msg = "a kép felbontása túl nagy"
        raise ImageRejectedError(msg)


def _open_checked(data: bytes) -> Image.Image:
    if not data:
        msg = "üres fájl"
        raise ImageRejectedError(msg)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as probe:
                fmt = probe.format
                width, height = probe.size
                probe.verify()  # sérült / csonka fájlok kiszűrése dekódolás előtt
            _check_header(fmt, width, height)
            img = Image.open(io.BytesIO(data))
            img.load()
    except ImageRejectedError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        msg = "a kép felbontása túl nagy"
        raise ImageRejectedError(msg) from None
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        msg = "a fájl nem érvényes kép"
        raise ImageRejectedError(msg) from None
    return img


def _flatten(img: Image.Image) -> Image.Image:
    """RGB-re alakítás; az átlátszó részek fehér háttérre kerülnek."""
    if img.mode in {"RGBA", "LA"} or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    return img.convert("RGB")


def _encode(img: Image.Image, side: int, quality: int) -> EncodedImage:
    out = img.copy()
    out.thumbnail((side, side), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
    return EncodedImage(buf.getvalue(), out.width, out.height)


def _prepare(data: bytes) -> Image.Image:
    with _open_checked(data) as img:
        try:
            upright = ImageOps.exif_transpose(img)
            return _flatten(upright)
        except (OSError, ValueError):
            msg = "a fájl nem érvényes kép"
            raise ImageRejectedError(msg) from None


def process_image(data: bytes) -> ProcessedImage:
    """Ellenőrzi és újrakódolja a posztképet. CPU-igényes: szálban hívandó."""
    if len(data) > MAX_UPLOAD_BYTES:
        msg = "egy kép legfeljebb 8 MB lehet"
        raise ImageRejectedError(msg)
    rgb = _prepare(data)
    full = _encode(rgb, FULL_SIDE, 88)
    thumb = _encode(rgb, THUMB_SIDE, 82)
    return ProcessedImage(full=full, thumb=thumb, sha256=hashlib.sha256(full.data).hexdigest())


def process_avatar(data: bytes) -> ProcessedImage:
    """Profilkép: középre vágott négyzet, AVATAR_SIDE méretben."""
    if len(data) > MAX_AVATAR_BYTES:
        msg = "a profilkép legfeljebb 5 MB lehet"
        raise ImageRejectedError(msg)
    rgb = _prepare(data)
    square = ImageOps.fit(rgb, (AVATAR_SIDE, AVATAR_SIDE), Image.Resampling.LANCZOS)
    enc = _encode(square, AVATAR_SIDE, 88)
    return ProcessedImage(full=enc, thumb=enc, sha256=hashlib.sha256(enc.data).hexdigest())
