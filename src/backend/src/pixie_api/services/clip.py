"""HTTP kliens a CLIP mikroszolgáltatáshoz (src/clip)."""

import math
import time
from collections.abc import Awaitable, Callable
from typing import Any, Final, Protocol

import httpx

from pixie_api.observability import CLIP_DURATION, CLIP_REQUESTS

DIM: Final = 512


class ClipUnavailableError(Exception):
    """A CLIP szolgáltatás nem érhető el vagy hibát adott (újrapróbálható)."""


class ClipRejectedError(Exception):
    """A CLIP szolgáltatás elutasította a bemenetet (nem újrapróbálható)."""


class ClipClient(Protocol):
    async def embed_text(self, text: str) -> list[float]: ...
    async def embed_image(self, data: bytes) -> list[float]: ...
    async def aclose(self) -> None: ...


def _vector(resp: httpx.Response) -> list[float]:
    if 400 <= resp.status_code < 500:  # noqa: PLR2004
        raise ClipRejectedError(resp.text[:200])
    if resp.status_code != 200:  # noqa: PLR2004
        msg = f"CLIP status {resp.status_code}"
        raise ClipUnavailableError(msg)
    try:
        data: Any = resp.json()
        raw: Any = data["embedding"]
        vec = [float(x) for x in raw]
    except (ValueError, KeyError, TypeError) as exc:
        msg = "invalid CLIP response"
        raise ClipUnavailableError(msg) from exc
    if not all(math.isfinite(x) for x in vec):
        msg = "non-finite embedding"
        raise ClipUnavailableError(msg)
    if len(vec) != DIM:
        msg = f"unexpected embedding size {len(vec)}"
        raise ClipUnavailableError(msg)
    return vec


async def _measured(op: str, call: Callable[[], Awaitable[httpx.Response]]) -> list[float]:
    """A CLIP-hívás kimenetele és ideje metrikaként (a CLIP elérhetőségének SLI-je)."""
    start = time.perf_counter()
    outcome = "unavailable"
    try:
        vec = _vector(await call())
    except ClipRejectedError:
        outcome = "rejected"
        raise
    else:
        outcome = "ok"
        return vec
    finally:
        CLIP_REQUESTS.labels(op, outcome).inc()
        CLIP_DURATION.labels(op).observe(time.perf_counter() - start)


class HttpClipClient:
    def __init__(
        self,
        base_url: str,
        timeout_s: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._http = httpx.AsyncClient(base_url=base_url, timeout=timeout_s, transport=transport)

    async def _post(self, path: str, **kw: Any) -> httpx.Response:  # noqa: ANN401
        try:
            return await self._http.post(path, **kw)
        except httpx.HTTPError as exc:
            raise ClipUnavailableError(str(exc) or type(exc).__name__) from exc

    async def embed_text(self, text: str) -> list[float]:
        return await _measured("text", lambda: self._post("/embed/text", json={"text": text}))

    async def embed_image(self, data: bytes) -> list[float]:
        headers = {"Content-Type": "application/octet-stream"}
        return await _measured(
            "image", lambda: self._post("/embed/image", content=data, headers=headers)
        )

    async def aclose(self) -> None:
        await self._http.aclose()


def to_pgvector(vec: list[float]) -> str:
    """Pgvector szöveges alakja: '[0.1,0.2,...]' (CAST(:v AS vector)-hoz)."""
    return "[" + ",".join(repr(float(x)) for x in vec) + "]"
