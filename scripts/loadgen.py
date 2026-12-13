"""Egyszerű terhelésgenerátor a futó stackhez (a megfigyelhetőségi mérésekhez).

Virtuális felhasználók a valódi webes felületen keresztül (CSRF-fel, munkamenettel):
regisztráció, hírfolyam, poszt megnyitása, like, hashtag- és AI-keresés, időnként
képfeltöltés. A végén állapotkód szerinti összesítést ír ki.

    uv run --all-packages python scripts/loadgen.py --duration 300 --users 4
"""

import argparse
import io
import random
import re
import secrets
import threading
import time
from collections import Counter
from collections.abc import Callable

import httpx
from PIL import Image

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"|"X-CSRFToken": "([^"]+)"')
POST_RE = re.compile(r'href="/p/(\d+)"')
COLORS = {"red": (220, 30, 30), "green": (30, 200, 40), "blue": (30, 40, 220)}
QUERIES = ["a red square", "a blue image", "green", "sunset"]
PASSWORD = secrets.token_urlsafe(16)  # eldobható tesztfelhasználók

stats: Counter[str] = Counter()
lock = threading.Lock()


def _csrf(html: str) -> str:
    m = CSRF_RE.search(html)
    if not m:
        msg = "nincs CSRF token az oldalon"
        raise RuntimeError(msg)
    return m.group(1) or m.group(2)


def _png(color: str) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (480, 360), COLORS[color]).save(buf, "PNG")
    return buf.getvalue()


def _record(resp: httpx.Response, action: str) -> None:
    with lock:
        stats[f"{resp.status_code}"] += 1
        stats[f"action:{action}"] += 1


def virtual_user(base: str, deadline: float, pause: float) -> None:
    with httpx.Client(base_url=base, timeout=30, follow_redirects=False) as c:
        name = "lg_" + secrets.token_hex(4)
        tok = _csrf(c.get("/register").text)
        r = c.post("/register", data={"csrf_token": tok, "username": name, "password": PASSWORD})
        _record(r, "register")
        if r.status_code != 302:
            return
        hx = {"HX-Request": "true", "X-CSRFToken": _csrf(c.get("/").text)}
        seen_posts: list[str] = []

        def feed() -> None:
            r = c.get("/")
            seen_posts.extend(POST_RE.findall(r.text)[:5])
            _record(r, "feed")
            # az új felhasználó senkit nem követ: a hashtag-oldalról is gyűjt posztokat
            r = c.get("/tags/loadgen")
            seen_posts.extend(POST_RE.findall(r.text)[:5])
            _record(r, "tag_page")

        def open_post() -> None:
            if seen_posts:
                _record(c.get(f"/p/{random.choice(seen_posts)}"), "post")

        def like() -> None:
            if seen_posts:
                pid = random.choice(seen_posts)
                _record(c.put(f"/p/{pid}/like", headers=hx), "like")

        def search_tag() -> None:
            _record(c.get("/search", params={"q": "teszt", "type": "hashtag"}), "search_tag")

        def search_ai() -> None:
            q = random.choice(QUERIES)
            _record(c.get("/search", params={"q": q, "type": "image"}), "search_ai")

        def upload() -> None:
            color = random.choice(list(COLORS))
            files = [("images", (f"{color}.png", _png(color), "image/png"))]
            data = {"csrf_token": hx["X-CSRFToken"], "caption": f"{color} #teszt #loadgen"}
            r = c.post("/create", data=data, files=files)
            _record(r, "upload")
            if m := re.search(r"/p/(\d+)", r.headers.get("Location", "")):
                seen_posts.append(m.group(1))

        actions: list[tuple[Callable[[], None], int]] = [
            (feed, 30),
            (open_post, 25),
            (like, 10),
            (search_tag, 10),
            (search_ai, 15),
            (upload, 3),
        ]
        funcs, weights = zip(*actions, strict=True)
        while time.monotonic() < deadline:
            try:
                random.choices(funcs, weights)[0]()
            except httpx.HTTPError as exc:
                with lock:
                    stats[f"error:{type(exc).__name__}"] += 1
            time.sleep(pause)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8080")
    parser.add_argument("--duration", type=float, default=120, help="másodperc")
    parser.add_argument("--users", type=int, default=4)
    parser.add_argument("--pause", type=float, default=0.2, help="várakozás két művelet között")
    args = parser.parse_args()
    deadline = time.monotonic() + args.duration
    threads = [
        threading.Thread(target=virtual_user, args=(args.base, deadline, args.pause))
        for _ in range(args.users)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    total = sum(v for k, v in stats.items() if k.isdigit())
    print(f"összes kérés: {total}")
    for key, value in sorted(stats.items()):
        print(f"  {key}: {value}")


if __name__ == "__main__":
    main()
