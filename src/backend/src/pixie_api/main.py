import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI

from pixie_api import errors
from pixie_api.config import Settings
from pixie_api.db import make_engine, make_sessionmaker
from pixie_api.deps import verify_internal_token
from pixie_api.observability import ObservabilityMiddleware, configure_logging, start_metrics_server
from pixie_api.routers import auth, media, messages, posts, search, users
from pixie_api.services.background import EmbeddingWorker, maintenance_loop
from pixie_api.services.clip import ClipClient, HttpClipClient

log = logging.getLogger("pixie_api")


def create_app(settings: Settings | None = None, clip: ClipClient | None = None) -> FastAPI:
    cfg = settings or Settings.from_env()
    if settings is None:  # éles indulás (uvicorn --factory); a tesztek nem írják felül
        configure_logging(json_format=cfg.json_logs)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        engine = make_engine(cfg.database_url)
        maker = make_sessionmaker(engine)
        clip_client = clip or HttpClipClient(cfg.clip_url, cfg.clip_timeout_s)
        app.state.engine, app.state.maker, app.state.clip = engine, maker, clip_client
        start_metrics_server(cfg.metrics_port)
        tasks: list[asyncio.Task[None]] = []
        if cfg.run_background:
            worker = EmbeddingWorker(maker, clip_client)
            app.state.worker = worker
            tasks = [
                asyncio.create_task(worker.run(), name="embedding-worker"),
                asyncio.create_task(maintenance_loop(maker), name="maintenance"),
            ]
        try:
            yield
        finally:
            for t in tasks:
                t.cancel()
            for t in tasks:
                with contextlib.suppress(asyncio.CancelledError):
                    await t
            await clip_client.aclose()
            await engine.dispose()

    docs: dict[str, Any] = (
        {} if cfg.expose_docs else {"docs_url": None, "openapi_url": None, "redoc_url": None}
    )
    app = FastAPI(
        title="Pixie API",
        lifespan=lifespan,
        dependencies=[Depends(verify_internal_token)],
        **docs,
    )
    app.state.settings = cfg
    errors.install(app)
    app.add_middleware(ObservabilityMiddleware)
    for r in (auth, users, posts, search, messages, media):
        app.include_router(r.router, prefix="/api/v1")

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app
