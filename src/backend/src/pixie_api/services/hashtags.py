"""Hashtagek kinyerése a posztleírásból.

Hashtag: ``#`` után 1-64 betű, szám vagy aláhúzás (Unicode), amelyet nem előz meg
betű/szám és nem követ további betű/szám. Kisbetűsítve tároljuk, posztonként
legfeljebb MAX_TAGS különbözőt.
"""

import re
from typing import Final

MAX_TAGS: Final = 30
MAX_LEN: Final = 64
TAG_RE: Final = re.compile(r"(?<![\w#&/])#(\w{1,64})(?!\w)")


def normalize(tag: str) -> str:
    return tag.lower()


def extract(caption: str) -> list[str]:
    seen: dict[str, None] = {}
    for m in TAG_RE.finditer(caption):
        tag = normalize(m.group(1))
        if len(tag) <= MAX_LEN:  # a kisbetűsítés ritkán megnövelheti a hosszt
            seen.setdefault(tag)
        if len(seen) >= MAX_TAGS:
            break
    return list(seen)


def clean_query(raw: str) -> str:
    """Keresőkifejezés: a vezető '#'-ek és szóközök nélkül, kisbetűsítve."""
    return normalize(raw.strip().lstrip("#").strip())
