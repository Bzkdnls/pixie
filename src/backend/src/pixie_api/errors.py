from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from pixie_api.schemas.common import CursorError


class ApiError(Exception):
    def __init__(self, status: int, title: str, detail: str = "", **extra: object) -> None:
        super().__init__(title)
        self.status, self.title, self.detail, self.extra = status, title, detail, extra


def _problem(status: int, title: str, detail: str, extra: dict[str, object]) -> JSONResponse:
    return JSONResponse(
        {"type": "about:blank", "title": title, "status": status, "detail": detail, **extra},
        status_code=status,
        media_type="application/problem+json",
    )


def not_found(what: str) -> ApiError:
    return ApiError(404, "Not Found", f"{what} not found")


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api(_: Request, exc: ApiError) -> JSONResponse:
        return _problem(exc.status, exc.title, exc.detail, exc.extra)

    @app.exception_handler(CursorError)
    async def _cursor(_: Request, exc: CursorError) -> JSONResponse:
        return _problem(400, "Invalid cursor", str(exc), {})
