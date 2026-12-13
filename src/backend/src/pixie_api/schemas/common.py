import base64
import json
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError


class Schema(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid", frozen=True)


class Page[T](Schema):
    items: list[T]
    next_cursor: str | None = None


# 3-30 karakter, betű/szám/'_'/'.', ponttal nem kezdődhet és nem végződhet (= DB CHECK)
USERNAME_PATTERN = r"^[A-Za-z0-9_][A-Za-z0-9._]{1,28}[A-Za-z0-9_]$"
Username = Annotated[str, Field(pattern=USERNAME_PATTERN)]
Stripped = StringConstraints(strip_whitespace=True)


class CursorError(ValueError):
    pass


def encode_cursor(model: BaseModel) -> str:
    return base64.urlsafe_b64encode(model.model_dump_json().encode()).decode()


def decode_cursor[M: BaseModel](cls: type[M], raw: str) -> M:
    try:
        data: Any = json.loads(base64.urlsafe_b64decode(raw.encode()))
        return cls.model_validate(data)
    except (ValueError, ValidationError) as exc:
        msg = "invalid cursor"
        raise CursorError(msg) from exc


class IdCursor(Schema):
    """Keyset lapozás csökkenő id szerint: a következő oldal id < before."""

    before: Annotated[int, Field(gt=0)]


class TimeCursor(Schema):
    """Keyset lapozás (időbélyeg, id) pár szerint csökkenő sorrendben."""

    ts: datetime
    id: Annotated[int, Field(gt=0)]


class AfterCursor(Schema):
    """Keyset lapozás növekvő id szerint: a következő oldal id > after."""

    after: Annotated[int, Field(ge=0)]
