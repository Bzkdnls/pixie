"""A futó teljes compose stacken (`make up` után `make test-stack`).

Ellenőrzi a hálózati izolációt, a belső token kötelezőségét és a valódi CLIP modellt.
A CLIP és a backend konténerben nincs shell, ezért minden próba Pythonnal fut.
"""

import json
import secrets
import subprocess

import pytest

pytestmark = pytest.mark.integration


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, capture_output=True, text=True, check=False, timeout=60)  # noqa: S603


def _py(service: str, code: str) -> subprocess.CompletedProcess[str]:
    exe = "python3" if service == "clip" else "python"
    return _run("docker", "compose", "exec", "-T", service, exe, "-c", code)


def _resolves(service: str, host: str) -> bool:
    return _py(service, f"import socket; socket.gethostbyname({host!r})").returncode == 0


@pytest.mark.parametrize(
    ("service", "port"), [("db", "5432"), ("backend", "8000"), ("clip", "8000")]
)
def test_internal_services_publish_no_ports(service: str, port: str) -> None:
    assert _run("docker", "compose", "port", service, port).stdout.strip() == ""


def test_frontend_published_only_on_localhost() -> None:
    out = _run("docker", "compose", "port", "frontend", "8000").stdout.strip()
    assert out.startswith("127.0.0.1:")


@pytest.mark.parametrize(
    ("service", "host", "reachable"),
    [
        ("frontend", "backend", True),
        ("frontend", "db", False),
        ("frontend", "clip", False),
        ("backend", "db", True),
        ("backend", "clip", True),
        ("clip", "db", False),
        ("clip", "backend", True),  # közös ml_net (a backend hívja a CLIP-et)
        ("clip", "frontend", False),
    ],
)
def test_network_segmentation(service: str, host: str, *, reachable: bool) -> None:
    assert _resolves(service, host) is reachable


@pytest.mark.parametrize("service", ["backend", "clip"])
def test_internal_services_have_no_internet(service: str) -> None:
    code = "import socket; socket.create_connection(('1.1.1.1', 443), timeout=3)"
    assert _py(service, code).returncode != 0


def test_backend_requires_internal_token() -> None:
    code = (
        "import urllib.request as u, urllib.error as e\n"
        "try: u.urlopen('http://backend:8000/api/v1/feed', timeout=5)\n"
        "except e.HTTPError as x: print(x.code)"
    )
    assert _py("frontend", code).stdout.strip() == "403"


def test_containers_run_as_non_root_with_readonly_fs() -> None:
    for service in ("backend", "frontend", "clip"):
        uid = _py(service, "import os; print(os.getuid())").stdout.strip()
        assert uid not in {"", "0"}, service
        assert _py(service, "open('/x', 'w')").returncode != 0, service


def test_database_runs_as_non_root_without_gosu() -> None:
    """A db image eleve a postgres felhasználóval fut, a gosu el van távolítva (Trivy-kapu)."""
    r = _run("docker", "compose", "exec", "-T", "db", "sh", "-c", "id -u; command -v gosu || true")
    assert r.stdout.split() == ["999"], r.stdout


def test_clip_real_model_ranks_text_correctly() -> None:
    """A valódi modell: egy piros kép a 'red' leírásához áll közelebb, mint a 'blue'-hoz."""
    code = """
import io, json, urllib.request as u
from PIL import Image
def post(path, body, ctype):
    req = u.Request('http://clip:8000' + path, data=body, headers={'Content-Type': ctype})
    return json.load(u.urlopen(req, timeout=30))['embedding']
buf = io.BytesIO(); Image.new('RGB', (256, 256), (220, 20, 20)).save(buf, 'PNG')
img = post('/embed/image', buf.getvalue(), 'application/octet-stream')
sims = {}
for t in ('a red square', 'a blue square'):
    vec = post('/embed/text', json.dumps({'text': t}).encode(), 'application/json')
    sims[t] = sum(a * b for a, b in zip(img, vec))
print(json.dumps({'n': len(img), 'norm': sum(x * x for x in img), **sims}))
"""
    r = _py("backend", code)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["n"] == 512
    assert abs(out["norm"] - 1.0) < 1e-3
    assert out["a red square"] > out["a blue square"]


# ---------------- megfigyelhetőség ----------------
def _sh(service: str, script: str) -> subprocess.CompletedProcess[str]:
    return _run("docker", "compose", "exec", "-T", service, "sh", "-c", script)


def _promql(expr: str) -> str:
    return _run(
        "docker", "compose", "exec", "-T", "prometheus",
        "promtool", "query", "instant", "http://127.0.0.1:9090", expr,
    ).stdout  # fmt: skip


@pytest.mark.parametrize(
    ("service", "host", "reachable"),
    [
        ("prometheus", "nosuchhost", False),  # a próba maga is megkülönböztet
        ("prometheus", "backend", True),
        ("prometheus", "frontend", True),
        ("prometheus", "db", False),
        ("prometheus", "clip", False),
        ("grafana", "prometheus", True),
        ("grafana", "backend", False),
        ("grafana", "frontend", False),
        ("grafana", "db", False),
    ],
)
def test_observability_network_segmentation(service: str, host: str, *, reachable: bool) -> None:
    """Névfeloldás a megfigyelési konténerekből (bennük csak a busybox ``wget`` van meg).

    A ``wget`` névfeloldási hibánál ``bad address``-t ír; minden más kimenet (siker, elutasított
    kapcsolat) azt jelenti, hogy a név feloldható, tehát a két konténer egy hálózaton van.
    """
    r = _sh(service, f"wget -q -T 3 -O /dev/null http://{host}:1/ 2>&1; echo rc=$?")
    out = r.stdout
    # maga a próba fusson le, különben a "nem érhető el" esetek hamisan zöldek lennének
    assert r.returncode == 0, r.stderr
    assert "rc=" in out, out
    assert "not found" not in out, out
    assert ("bad address" not in out) is reachable, out


def test_grafana_published_only_on_localhost() -> None:
    out = _run("docker", "compose", "port", "grafana", "3000").stdout.strip()
    assert out.startswith("127.0.0.1:")
    assert _run("docker", "compose", "port", "prometheus", "9090").stdout.strip() == ""


def test_prometheus_scrapes_all_targets() -> None:
    out = _promql("up")
    for job in ("backend", "frontend", "prometheus"):
        assert f'job="{job}"}} => 1' in out, out
    assert "pixie_http_requests_total" in _promql("count by (__name__) (pixie_http_requests_total)")
    # a szabályok betöltődtek: az SLO-célok rögzített sorai léteznek
    assert 'slo="availability"' in _promql("pixie:slo_objective")


def test_grafana_dashboard_provisioned() -> None:
    r = _sh(
        "grafana",
        'wget -qO- "http://admin:$(cat /run/secrets/grafana_admin_password)@127.0.0.1:3000'
        '/api/dashboards/uid/pixie-overview"',
    )
    assert r.returncode == 0, r.stderr
    dash = json.loads(r.stdout)["dashboard"]
    assert dash["title"].startswith("Pixie")
    assert len(dash["panels"]) > 10


def test_request_id_correlates_frontend_and_backend_logs() -> None:
    rid = "stacktest-" + secrets.token_hex(4)
    code = (
        "import urllib.request as u, urllib.error as e\n"
        "t = open('/run/secrets/internal_token').read().strip()\n"
        f"h = {{'X-Internal-Token': t, 'X-Request-ID': '{rid}'}}\n"
        "try: u.urlopen(u.Request('http://backend:8000/api/v1/feed', headers=h), timeout=5)\n"
        "except e.HTTPError as x: print(x.code, x.headers['X-Request-ID'])"
    )
    assert _py("frontend", code).stdout.split() == ["401", rid]
    logs = _run("docker", "compose", "logs", "--no-log-prefix", "--since", "2m", "backend").stdout
    lines = [json.loads(ln) for ln in logs.splitlines() if rid in ln]
    assert lines, "nincs naplósor a kérésazonosítóval"
    assert lines[-1]["http"] == lines[-1]["http"] | {"route": "/api/v1/feed", "status": 401}
    assert lines[-1]["service"] == "backend"
