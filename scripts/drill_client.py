"""A helyreállítási gyakorlat adatbetöltője és funkcionális ellenőrzője.

A backend konténerében fut (ott van httpx és Pillow, és onnan érhető el az API):

    docker compose exec -T backend python - seed   < scripts/drill_client.py
    docker compose exec -T backend python - verify < scripts/drill_client.py

``seed``: felhasználók, követések, színes képes posztok, like, komment, üzenet, majd
megvárja, hogy minden kép beágyazása elkészüljön. ``verify``: a visszaállítás után a
korábbi jelszóval be lehet lépni, a hírfolyam, a képek és az AI-keresés működik.
"""

import hashlib
import io
import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

PASSWORD = "Drill-jelszo-2026"  # noqa: S105 - eldobható gyakorlati adat
USERS = ("drill_alice", "drill_bob", "drill_cecil")
COLORS = {"red": (220, 30, 30), "green": (30, 200, 40), "blue": (30, 40, 220)}

token = Path("/run/secrets/internal_token").read_text(encoding="utf-8").strip()
api = httpx.Client(
    base_url="http://127.0.0.1:8000/api/v1", headers={"X-Internal-Token": token}, timeout=30
)


def png(color: str) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (400, 300), COLORS[color]).save(buf, "PNG")
    return buf.getvalue()


def login(user: str) -> dict[str, str]:
    r = api.post("/auth/login", json={"username": user, "password": PASSWORD})
    r.raise_for_status()
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def seed() -> None:
    auth: dict[str, dict[str, str]] = {}
    for u in USERS:
        r = api.post("/auth/register", json={"username": u, "password": PASSWORD})
        r.raise_for_status()
        auth[u] = {"Authorization": "Bearer " + r.json()["access_token"]}
    alice, bob, cecil = (auth[u] for u in USERS)
    for who, whom in (("drill_bob", "drill_alice"), ("drill_cecil", "drill_alice")):
        api.put(f"/users/{whom}/follow", headers=auth[who]).raise_for_status()
    posts: list[int] = []
    for color in ("red", "green", "blue", "red"):
        files = [("images", (f"{color}.png", png(color), "image/png"))]
        r = api.post("/posts", headers=alice, data={"caption": f"{color} #drill"}, files=files)
        r.raise_for_status()
        posts.append(r.json()["id"])
    api.put(f"/posts/{posts[0]}/like", headers=bob).raise_for_status()
    api.put(f"/posts/{posts[0]}/save", headers=cecil).raise_for_status()
    api.post(f"/posts/{posts[0]}/comments", headers=bob, json={"body": "szép!"}).raise_for_status()
    api.post("/messages/with/drill_alice", headers=bob, json={"body": "szia"}).raise_for_status()
    # megvárjuk a beágyazásokat: a mentésnek a vektorokat is tartalmaznia kell
    for _ in range(60):
        r = api.get("/search", headers=bob, params={"q": "a red square", "type": "image"})
        if r.status_code == 200 and len(r.json()["images"]) >= len(posts):
            break
        time.sleep(1)
    else:
        sys.exit("a beágyazások nem készültek el 60 s alatt")
    print(json.dumps({"seeded_posts": posts}))


def verify() -> None:
    bob = login("drill_bob")  # a jelszó-hash is visszaállt
    feed: list[dict[str, Any]] = api.get("/feed", headers=bob).json()["items"]
    assert len(feed) == 4, feed
    first = feed[-1]
    assert first["like_count"] == 1, first
    assert first["comment_count"] == 1, first
    img = api.get(f"/images/{first['images'][0]['id']}", headers=bob)
    assert img.status_code == 200, img.status_code
    with Image.open(io.BytesIO(img.content)) as im:
        center = im.convert("RGB").getpixel((im.width // 2, im.height // 2))
    # AI-keresés a visszaállított vektorokkal (újraszámolás nélkül)
    hits: dict[str, Any] = api.get(
        "/search", headers=bob, params={"q": "a red square", "type": "image"}
    ).json()
    top = hits["images"][0]["post_id"]
    top_color = next(p["caption"].split()[0] for p in feed if p["id"] == top)
    thread: dict[str, Any] = api.get("/messages/with/drill_alice", headers=bob).json()
    result = {
        "login": "ok",
        "feed_posts": len(feed),
        "image_sha256": hashlib.sha256(img.content).hexdigest()[:16],
        "image_center_rgb": center,
        "ai_top_hit": f"post {top} ({top_color})",
        "messages": len(thread["messages"]),
    }
    print(json.dumps(result))
    assert top_color == "red", hits
    assert len(thread["messages"]) == 1, thread


if __name__ == "__main__":
    {"seed": seed, "verify": verify}[sys.argv[1]]()
