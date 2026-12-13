"""Gunicorn-beállítások: ``gunicorn -c python:pixie_web.gunicorn_conf "pixie_web:create_app()"``.

A Prometheus-metrikák többfolyamatos módban gyűlnek (``PROMETHEUS_MULTIPROC_DIR``); a master
a ``METRICS_PORT`` porton összesítve szolgálja ki a workerek értékeit.
"""

import os
import shutil
from pathlib import Path
from typing import Any

from prometheus_client import CollectorRegistry, multiprocess, start_http_server

bind = "0.0.0.0:8000"
# gthread: a DM-polling és a képfeltöltés ne foglalja le a teljes workert
worker_class = "gthread"
workers = 2
threads = 8
timeout = 120
worker_tmp_dir = "/tmp"  # noqa: S108 - tmpfs, a konténer fájlrendszere csak olvasható
# a gunicorn 27 vezérlő socketje a (csak olvasható) home könyvtárba írna; nem használjuk
control_socket_disable = True

if os.environ.get("LOG_FORMAT", "text") == "json":
    logconfig_dict: dict[str, Any] = {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {"json": {"()": "pixie_web.observability.JsonFormatter"}},
        "handlers": {
            "stdout": {
                "class": "logging.StreamHandler",
                "formatter": "json",
                "stream": "ext://sys.stdout",
            }
        },
        "root": {"level": "INFO", "handlers": ["stdout"]},
        "loggers": {
            "gunicorn.error": {"level": "INFO", "handlers": [], "propagate": True},
            "gunicorn.access": {"level": "INFO", "handlers": [], "propagate": False},
        },
    }


def on_starting(_server: object) -> None:
    """Indításkor üres metrikakönyvtár (egy korábbi futás értékei ne keveredjenek be)."""
    if path := os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        shutil.rmtree(path, ignore_errors=True)
        Path(path).mkdir(parents=True)


def when_ready(_server: object) -> None:
    port = int(os.environ.get("METRICS_PORT", "0"))
    if port and os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        start_http_server(port, registry=registry)


def child_exit(_server: object, worker: Any) -> None:  # noqa: ANN401
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        # a csomag ezt a függvényt típusjelölés nélkül exportálja
        multiprocess.mark_process_dead(worker.pid)  # pyright: ignore[reportUnknownMemberType]
