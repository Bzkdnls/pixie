import uuid
from datetime import timedelta

from fastapi import APIRouter, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pixie_api.config import Settings
from pixie_api.deps import CurrentUserDep, SessionDep, SettingsDep, client_ip, rate_limit
from pixie_api.errors import ApiError
from pixie_api.repositories import users as repo
from pixie_api.schemas.users import (
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPair,
    UserRead,
)
from pixie_api.services import auth as svc

router = APIRouter(tags=["auth"])


async def _issue(session: AsyncSession, settings: Settings, user_id: int, family: str) -> TokenPair:
    raw, hashed = svc.new_refresh_token()
    await repo.store_refresh(
        session, user_id, hashed, family, svc.now_utc() + timedelta(seconds=settings.refresh_ttl_s)
    )
    return TokenPair(
        access_token=svc.create_access_token(user_id, settings.jwt_secret, settings.access_ttl_s),
        refresh_token=raw,
    )


@router.post("/auth/register", status_code=201)
async def register(
    body: RegisterRequest, request: Request, session: SessionDep, settings: SettingsDep
) -> TokenPair:
    await rate_limit(request, f"register:{client_ip(request)}", 600, 10)
    try:
        async with session.begin_nested():
            uid = await repo.create(
                session, body.username, body.email, svc.hash_password(body.password)
            )
    except IntegrityError:
        raise ApiError(409, "Conflict", "username or email already taken") from None
    return await _issue(session, settings, uid, uuid.uuid4().hex)


@router.post("/auth/login")
async def login(
    body: LoginRequest, request: Request, session: SessionDep, settings: SettingsDep
) -> TokenPair:
    await rate_limit(request, f"login:{client_ip(request)}:{body.username.lower()}", 60, 5)
    row = await repo.by_username(session, body.username)
    # konstans idejű viselkedés: nem létező felhasználónál is van hash-ellenőrzés
    ok = svc.verify_password(row.password_hash if row else svc.DUMMY_HASH, body.password)
    if row is None or not ok:
        raise ApiError(401, "Unauthorized", "invalid credentials")
    return await _issue(session, settings, row.id, uuid.uuid4().hex)


@router.post("/auth/refresh")
async def refresh(body: RefreshRequest, session: SessionDep, settings: SettingsDep) -> TokenPair:
    row = await repo.consume_refresh(session, svc.hash_refresh(body.refresh_token))
    if row is None:
        raise ApiError(401, "Unauthorized", "invalid refresh token")
    if row.was_revoked is not None:  # újrahasználat → a teljes lánc visszavonása
        await repo.revoke_family(session, row.family_id)
        await session.commit()
        raise ApiError(401, "Unauthorized", "refresh token reuse detected")
    if row.expires_at <= row.now:
        raise ApiError(401, "Unauthorized", "refresh token expired")
    user = await repo.by_id(session, row.user_id)
    if user is None:
        raise ApiError(401, "Unauthorized", "unknown user")
    return await _issue(session, settings, user.id, row.family_id)


@router.post("/auth/logout", status_code=204)
async def logout(body: RefreshRequest, session: SessionDep) -> None:
    row = await repo.consume_refresh(session, svc.hash_refresh(body.refresh_token))
    if row is not None:
        await repo.revoke_family(session, row.family_id)


@router.get("/me")
async def me(user: CurrentUserDep) -> UserRead:
    return UserRead(id=user.id, username=user.username)
