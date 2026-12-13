import os
from dataclasses import dataclass
from pathlib import Path


def _secret(name: str, default: str = "") -> str:
    path = os.environ.get(f"{name}_FILE")
    return Path(path).read_text(encoding="utf-8").strip() if path else os.environ.get(name, default)


@dataclass(frozen=True)
class Config:
    backend_url: str
    internal_token: str
    secret_key: str
    secure_cookies: bool = True

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            backend_url=os.environ.get("BACKEND_URL", "http://backend:8000"),
            internal_token=_secret("INTERNAL_TOKEN"),
            secret_key=_secret("FLASK_SECRET"),
            secure_cookies=os.environ.get("SECURE_COOKIES", "1") == "1",
        )
