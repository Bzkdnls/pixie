"""A CLIP szolgáltatás előfeldolgozása és HTTP rétege (modellfájlok nélkül, hamis modellel)."""

import http.client
import io
import json
import threading
from collections.abc import Iterator
from typing import cast

import numpy as np
import pytest
from PIL import Image

from pixie_clip import model as m
from pixie_clip.server import MAX_IMAGE_BYTES, MAX_JSON_BYTES, ClipServer


def _png(size: tuple[int, int], color: tuple[int, int, int] = (255, 0, 0)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


def test_preprocess_shape_and_normalization() -> None:
    with Image.new("RGB", (640, 320), (255, 255, 255)) as img:
        arr = m.preprocess(img)
    assert arr.shape == (1, 3, m.SIZE, m.SIZE)
    assert arr.dtype == np.float32
    expected = (1.0 - m.MEAN) / m.STD
    np.testing.assert_allclose(arr[0, :, 100, 100], expected, rtol=1e-5)


def test_preprocess_center_crop() -> None:
    # bal fele fekete, jobb fele fehér, közepén piros sáv → a középre vágás után a piros középen van
    img = Image.new("RGB", (900, 300), (0, 0, 0))
    img.paste((255, 255, 255), (450, 0, 900, 300))
    img.paste((255, 0, 0), (440, 0, 460, 300))
    arr = m.preprocess(img)
    center = arr[0, :, 112, 112] * m.STD + m.MEAN
    assert center[0] > 0.9 and center[1] < 0.1  # noqa: PT018


def test_load_image_rejects_garbage_and_bombs(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(m.InvalidInputError):
        m.load_image(b"definitely not an image")
    monkeypatch.setattr(m, "MAX_PIXELS", 50)
    with pytest.raises(m.InvalidInputError, match="felbontása"):
        m.load_image(_png((10, 10)))


class FakeModel:
    info = m.ModelInfo("fake", m.DIM)

    def embed_text(self, text: str) -> m.Vector:
        if not text.strip():
            raise m.InvalidInputError("a szöveg nem lehet üres")
        return np.ones(m.DIM, dtype=np.float32) / np.sqrt(m.DIM)

    def embed_image(self, data: bytes) -> m.Vector:
        with m.load_image(data):
            pass
        return np.ones(m.DIM, dtype=np.float32) / np.sqrt(m.DIM)


@pytest.fixture(scope="module")
def server() -> Iterator[tuple[str, int]]:
    srv = ClipServer(("127.0.0.1", 0), cast("m.ClipModel", FakeModel()), concurrency=2)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield "127.0.0.1", srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def _req(
    server: tuple[str, int],
    method: str,
    path: str,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, object]]:
    conn = http.client.HTTPConnection(*server, timeout=5)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        return resp.status, json.loads(resp.read())
    finally:
        conn.close()


def test_healthz(server: tuple[str, int]) -> None:
    assert _req(server, "GET", "/healthz") == (200, {"status": "ok", "model": "fake", "dim": m.DIM})


def test_embed_text_and_image(server: tuple[str, int]) -> None:
    status, body = _req(server, "POST", "/embed/text", json.dumps({"text": "a cat"}).encode())
    assert status == 200
    vec = cast("list[float]", body["embedding"])
    assert len(vec) == m.DIM
    assert abs(sum(x * x for x in vec) - 1.0) < 1e-4
    status, body = _req(server, "POST", "/embed/image", _png((50, 40)))
    assert status == 200
    assert body["dim"] == m.DIM


@pytest.mark.parametrize(
    ("path", "body", "status"),
    [
        ("/embed/text", b"{not json", 400),
        ("/embed/text", b'["text"]', 400),
        ("/embed/text", b'{"text": 5}', 400),
        ("/embed/text", b'{"text": "   "}', 422),
        ("/embed/text", b"x" * (MAX_JSON_BYTES + 1), 413),
        ("/embed/image", b"garbage", 422),
        ("/embed/nope", b"{}", 404),
    ],
)
def test_errors(server: tuple[str, int], path: str, body: bytes, status: int) -> None:
    assert _req(server, "POST", path, body)[0] == status


def test_rejects_oversized_image_without_reading(server: tuple[str, int]) -> None:
    headers = {"Content-Length": str(MAX_IMAGE_BYTES + 1)}
    conn = http.client.HTTPConnection(*server, timeout=5)
    conn.putrequest("POST", "/embed/image")
    for k, v in headers.items():
        conn.putheader(k, v)
    conn.endheaders()
    resp = conn.getresponse()
    assert resp.status == 413
    conn.close()


def test_rejects_chunked(server: tuple[str, int]) -> None:
    # csak a fejlécek: a szerver a törzs beolvasása nélkül válaszol és bont; ha a kliens a
    # törzset is küldené, a bontás után BrokenPipeError-t kaphatna (versenyhelyzet a CI-ban)
    conn = http.client.HTTPConnection(*server, timeout=5)
    conn.putrequest("POST", "/embed/image")
    conn.putheader("Transfer-Encoding", "chunked")
    conn.endheaders()
    resp = conn.getresponse()
    assert resp.status == 411
    assert resp.getheader("Connection") == "close"
    conn.close()
