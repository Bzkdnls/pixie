"""Közös DB-kapcsolati beállítások (*_FILE secretek támogatásával)."""

import os
from pathlib import Path
from urllib.parse import quote


def read_secret(name: str, default: str = "") -> str:
    path = os.environ.get(f"{name}_FILE")
    if path:
        return Path(path).read_text(encoding="utf-8").strip()
    return os.environ.get(name, default)


def database_url(driver: str = "psycopg") -> str:
    host = os.environ.get("DB_HOST", "localhost")
    port = os.environ.get("DB_PORT", "5432")
    name = os.environ.get("DB_NAME", "pixie")
    user = quote(os.environ.get("DB_USER", "pixie_owner"), safe="")
    password = quote(read_secret("DB_PASSWORD"), safe="")
    return f"postgresql+{driver}://{user}:{password}@{host}:{port}/{name}"
