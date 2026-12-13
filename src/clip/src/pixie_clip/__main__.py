"""python -m pixie_clip [--self-test]."""

import argparse
import io
import json
import logging
import os
import signal
import sys
import threading
from datetime import UTC, datetime
from types import FrameType
from typing import override

import numpy as np
from PIL import Image

from pixie_clip.model import DIM, ClipModel, Vector, model_dir_from_env, threads_from_env
from pixie_clip.server import ClipServer

NORM_TOLERANCE = 1e-3

log = logging.getLogger("pixie_clip")


class JsonFormatter(logging.Formatter):
    """Egy naplósor = egy JSON-objektum, a backend és a frontend naplóival egyező mezőkkel."""

    @override
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "service": "clip",
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def self_test(model: ClipModel) -> None:
    """Build-időben fut: a modellek betölthetők és értelmes beágyazást adnak."""
    red_img = Image.new("RGB", (320, 240), (220, 30, 30))
    vecs: list[Vector] = []
    for fmt in ("PNG", "JPEG", "WEBP"):  # a backend által küldhető formátumok
        buf = io.BytesIO()
        red_img.save(buf, fmt)
        vecs.append(model.embed_image(buf.getvalue()))
    img = vecs[0]
    if min(float(img @ v) for v in vecs) < 0.98:  # noqa: PLR2004
        sys.exit("self-test: a formátumok beágyazása eltér")
    red, blue = model.embed_text("a red image"), model.embed_text("a blue image")
    for vec in (img, red, blue):
        if vec.shape != (DIM,) or abs(float(np.linalg.norm(vec)) - 1.0) > NORM_TOLERANCE:
            sys.exit("self-test: hibás beágyazás")
    if float(img @ red) <= float(img @ blue):
        sys.exit("self-test: a piros kép nem a 'red' szöveghez áll közelebb")
    print("self-test ok")  # noqa: T201


def main() -> None:
    parser = argparse.ArgumentParser(prog="pixie_clip")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--host", default=os.environ.get("CLIP_HOST", "0.0.0.0"))  # noqa: S104
    parser.add_argument("--port", type=int, default=int(os.environ.get("CLIP_PORT", "8000")))
    args = parser.parse_args()
    handler = logging.StreamHandler(sys.stdout)
    if os.environ.get("LOG_FORMAT", "text") == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])

    model = ClipModel(model_dir_from_env(), threads_from_env())
    if args.self_test:
        self_test(model)
        return

    concurrency = max(1, int(os.environ.get("CLIP_CONCURRENCY", "2")))
    server = ClipServer((args.host, args.port), model, concurrency)

    def _stop(signum: int, _frame: FrameType | None) -> None:
        log.info("leállás (%s)", signal.Signals(signum).name)
        # a shutdown() blokkol, amíg a serve_forever ki nem lép → külön szálból
        threading.Thread(target=server.shutdown, daemon=True).start()

    # PID 1-ként a SIGTERM alapértelmezésben hatástalan: saját kezelő kell
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    log.info("CLIP szolgáltatás: %s:%d", args.host, args.port)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
