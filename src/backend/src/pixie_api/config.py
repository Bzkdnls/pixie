import os
from pathlib import Path
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict


def _secret(name: str, default: str = "") -> str:
    path = os.environ.get(f"{name}_FILE")
    return Path(path).read_text(encoding="utf-8").strip() if path else os.environ.get(name, default)


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)

    database_url: str
    internal_token: str
    jwt_secret: str
    clip_url: str = "http://clip:8000"
    clip_timeout_s: float = 30.0
    access_ttl_s: int = 900
    refresh_ttl_s: int = 30 * 24 * 3600
    expose_docs: bool = False
    run_background: bool = True
    metrics_port: int = 0
    json_logs: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        url = "postgresql+asyncpg://{u}:{p}@{h}:{port}/{n}".format(
            u=quote(os.environ.get("DB_USER", "pixie_app"), safe=""),
            p=quote(_secret("DB_PASSWORD"), safe=""),
            h=os.environ.get("DB_HOST", "db"),
            port=os.environ.get("DB_PORT", "5432"),
            n=os.environ.get("DB_NAME", "pixie"),
        )
        return cls(
            database_url=url,
            internal_token=_secret("INTERNAL_TOKEN"),
            jwt_secret=_secret("JWT_SECRET"),
            clip_url=os.environ.get("CLIP_URL", "http://clip:8000"),
            expose_docs=os.environ.get("EXPOSE_DOCS", "0") == "1",
            metrics_port=int(os.environ.get("METRICS_PORT", "0")),
            json_logs=os.environ.get("LOG_FORMAT", "text") == "json",
        )
