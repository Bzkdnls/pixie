import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, Path, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from pixie_api.config import Settings
from pixie_api.errors import ApiError
from pixie_api.repositories import users as users_repo
from pixie_api.schemas.common import USERNAME_PATTERN
from pixie_api.services import auth as auth_svc
from pixie_api.services.background import EmbeddingWorker
from pixie_api.services.clip import ClipClient


@dataclass(frozen=True)
class CurrentUser:
    id: int
    username: str


def settings_dep(request: Request) -> Settings:
    return request.app.state.settings


SettingsDep = Annotated[Settings, Depends(settings_dep)]


async def verify_internal_token(
    settings: SettingsDep, x_internal_token: Annotated[str | None, Header()] = None
) -> None:
    expected = settings.internal_token.encode()
    given = (x_internal_token or "").encode()
    if not expected or not secrets.compare_digest(given, expected):
        raise ApiError(403, "Forbidden", "invalid internal token")


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.maker() as session, session.begin():
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]


def clip_dep(request: Request) -> ClipClient:
    return request.app.state.clip


ClipDep = Annotated[ClipClient, Depends(clip_dep)]


def worker_dep(request: Request) -> EmbeddingWorker | None:
    return getattr(request.app.state, "worker", None)


WorkerDep = Annotated[EmbeddingWorker | None, Depends(worker_dep)]


async def current_user(
    session: SessionDep,
    settings: SettingsDep,
    authorization: Annotated[str | None, Header()] = None,
) -> CurrentUser:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise ApiError(401, "Unauthorized", "authentication required")
    try:
        user_id = auth_svc.decode_access_token(authorization[7:], settings.jwt_secret)
    except auth_svc.InvalidTokenError:
        raise ApiError(401, "Unauthorized", "invalid or expired token") from None
    row = await users_repo.by_id(session, user_id)
    if row is None:
        raise ApiError(401, "Unauthorized", "unknown user")
    return CurrentUser(row.id, row.username)


CurrentUserDep = Annotated[CurrentUser, Depends(current_user)]


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "?")


async def rate_limit(request: Request, key: str, window_s: int, limit: int) -> None:
    """Fix ablakos számláló, saját, azonnal véglegesített tranzakcióban.

    Így a kérés későbbi hibája (pl. 401 rossz jelszóra) nem görgeti vissza a számlálót.
    """
    async with request.app.state.maker() as session, session.begin():
        exceeded = await users_repo.hit_rate_limit(session, key, window_s, limit)
    if exceeded:
        raise ApiError(429, "Too Many Requests", "rate limit exceeded")


async def user_id_or_404(session: AsyncSession, username: str) -> int:
    uid = await users_repo.id_by_username(session, username)
    if uid is None:
        raise ApiError(404, "Not Found", "user not found")
    return uid


UsernamePath = Annotated[str, Path(pattern=USERNAME_PATTERN)]
CursorQuery = Annotated[str | None, Query(max_length=512)]
