"""Sablonszűrők: relatív idő, számformátum, poszt-/kommentszöveg hashtag- és @-linkekkel."""

import os
import re
from datetime import UTC, datetime
from typing import Final
from zoneinfo import ZoneInfo

from flask import url_for
from markupsafe import Markup, escape

# ugyanaz a szabály, mint a backendben (pixie_api.services.hashtags), plusz @említés
TOKEN_RE: Final = re.compile(
    r"(?P<tag>(?<![\w#&/])#(?P<tagname>\w{1,64})(?!\w))"
    r"|(?P<mention>(?<![\w@])@(?P<user>[A-Za-z0-9_][A-Za-z0-9._]{1,28}[A-Za-z0-9_])(?![\w]))"
)
NBSP: Final = "\u00a0"
LOCAL_TZ: Final = ZoneInfo(os.environ.get("APP_TIMEZONE", "Europe/Budapest"))
MONTHS: Final = ("jan.", "febr.", "márc.", "ápr.", "máj.", "jún.", "júl.", "aug.", "szept.",
                 "okt.", "nov.", "dec.")  # fmt: skip


def rich_text(text: str) -> Markup:
    """HTML-escape-elt szöveg, a hashtagek és @említések linkként."""
    out: list[str] = []
    pos = 0
    for m in TOKEN_RE.finditer(text):
        out.append(str(escape(text[pos : m.start()])))
        if m.group("tag"):
            name = m.group("tagname")
            href = url_for("search.tag", tag=name.lower())
            out.append(f'<a class="tag" href="{escape(href)}">#{escape(name)}</a>')
        else:
            user = m.group("user")
            href = url_for("users.profile", username=user)
            out.append(f'<a class="mention" href="{escape(href)}">@{escape(user)}</a>')
        pos = m.end()
    out.append(str(escape(text[pos:])))
    return Markup("".join(out))  # noqa: S704 - minden darab escape-elve


def ago(when: datetime, now: datetime | None = None) -> str:
    """Rövid relatív idő magyarul: most, 5 perce, 3 órája, 2 napja, 3 hete, vagy dátum."""
    ref = now or datetime.now(UTC)
    secs = max(0, int((ref - when).total_seconds()))
    if secs < 60:  # noqa: PLR2004
        return "most"
    for limit, size, unit in (
        (3600, 60, "perce"),
        (86400, 3600, "órája"),
        (604800, 86400, "napja"),
    ):
        if secs < limit:
            return f"{secs // size} {unit}"
    if secs < 4 * 604800:
        return f"{secs // 604800} hete"
    local = when.astimezone(LOCAL_TZ)
    year = "" if local.year == ref.astimezone(LOCAL_TZ).year else f"{local.year}. "
    return f"{year}{MONTHS[local.month - 1]} {local.day}."


def full_date(when: datetime) -> str:
    local = when.astimezone(LOCAL_TZ)
    return f"{local.year}. {MONTHS[local.month - 1]} {local.day}. {local:%H:%M}"


def count(n: int) -> str:
    """Ezres tagolás nem törő szóközzel; 10 000 fölött rövidítve (12,3 E, 1,2 M)."""
    if n >= 1_000_000:  # noqa: PLR2004
        return f"{n / 1_000_000:.1f} M".replace(".", ",").replace(",0 ", " ")
    if n >= 10_000:  # noqa: PLR2004
        return f"{n / 1000:.1f} E".replace(".", ",").replace(",0 ", " ")
    return f"{n:,}".replace(",", NBSP)
