"""Végponttól végpontig tartó API-forgatókönyvek valódi adatbázison (FakeClip-pel)."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

from pixie_api.services.background import EmbeddingWorker
from tests.integration.conftest import FakeClip, png

pytestmark = pytest.mark.integration
PASSWORD = "correct horse battery"


def register(client: TestClient, username: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/register", json={"username": username, "password": PASSWORD})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def create_post(
    client: TestClient, auth: dict[str, str], caption: str, colors: list[str]
) -> dict[str, Any]:
    files = [("images", (f"{c}.png", png(c), "image/png")) for c in colors]
    r = client.post("/api/v1/posts", headers=auth, data={"caption": caption}, files=files)
    assert r.status_code == 201, r.text
    return r.json()


def test_internal_token_required(client: TestClient) -> None:
    r = client.get("/api/v1/me", headers={"X-Internal-Token": "wrong"})
    assert r.status_code == 403
    assert client.get("/api/v1/me").status_code == 401


def test_auth_flow(client: TestClient) -> None:
    auth = register(client, "alice")
    assert client.get("/api/v1/me", headers=auth).json()["username"] == "alice"
    dup = client.post("/api/v1/auth/register", json={"username": "ALICE", "password": PASSWORD})
    assert dup.status_code == 409  # a felhasználónév kis-nagybetű érzéketlen
    bad = client.post("/api/v1/auth/register", json={"username": ".x", "password": PASSWORD})
    assert bad.status_code == 422

    login = client.post("/api/v1/auth/login", json={"username": "Alice", "password": PASSWORD})
    assert login.status_code == 200
    refresh = login.json()["refresh_token"]
    rotated = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
    assert rotated.status_code == 200
    # a régi refresh token újrahasználata a teljes láncot visszavonja
    reuse = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
    assert reuse.status_code == 401
    newest = rotated.json()["refresh_token"]
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": newest}).status_code == 401


def test_login_rate_limit_survives_failed_attempts(client: TestClient) -> None:
    register(client, "alice")
    codes = [
        client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": "wrong"}
        ).status_code
        for _ in range(6)
    ]
    assert codes == [401] * 5 + [429]


def test_posts_feed_likes_saves_comments(client: TestClient) -> None:
    alice = register(client, "alice")
    bob = register(client, "bob")
    post = create_post(client, alice, "Naplemente #Sunset #beach a #sunset-ről", ["red", "blue"])
    assert post["hashtags"] == ["beach", "sunset"]
    assert [i["position"] for i in post["images"]] == [0, 1]
    assert post["viewer"] == {"liked": False, "saved": False, "is_author": True}

    # bob még nem követ senkit → üres hírfolyam; követés után megjelenik a poszt
    assert client.get("/api/v1/feed", headers=bob).json()["items"] == []
    assert client.put("/api/v1/users/alice/follow", headers=bob).status_code == 204
    assert client.put("/api/v1/users/alice/follow", headers=bob).status_code == 204  # idempotens
    assert client.put("/api/v1/users/bob/follow", headers=bob).status_code == 400
    feed = client.get("/api/v1/feed", headers=bob).json()
    assert [p["id"] for p in feed["items"]] == [post["id"]]

    pid = post["id"]
    assert client.put(f"/api/v1/posts/{pid}/like", headers=bob).json() == {
        "liked": True,
        "like_count": 1,
    }
    assert client.put(f"/api/v1/posts/{pid}/like", headers=bob).json()["like_count"] == 1
    assert client.put(f"/api/v1/posts/{pid}/like", headers=alice).json()["like_count"] == 2
    likers = client.get(f"/api/v1/posts/{pid}/likes", headers=bob).json()
    assert {u["username"] for u in likers} == {"alice", "bob"}
    assert client.delete(f"/api/v1/posts/{pid}/like", headers=alice).json()["like_count"] == 1
    assert client.get(f"/api/v1/posts/{pid}", headers=bob).json()["viewer"]["liked"] is True

    assert client.put(f"/api/v1/posts/{pid}/save", headers=bob).json() == {"saved": True}
    saved = client.get("/api/v1/me/saved", headers=bob).json()
    assert [p["id"] for p in saved["items"]] == [pid]
    assert client.get("/api/v1/me/saved", headers=alice).json()["items"] == []
    client.delete(f"/api/v1/posts/{pid}/save", headers=bob)
    assert client.get("/api/v1/me/saved", headers=bob).json()["items"] == []

    c1 = client.post(f"/api/v1/posts/{pid}/comments", headers=bob, json={"body": "  Szép!  "})
    assert c1.status_code == 201
    assert c1.json()["body"] == "Szép!"
    empty = client.post(f"/api/v1/posts/{pid}/comments", headers=bob, json={"body": "   "})
    assert empty.status_code == 422
    c2 = client.post(f"/api/v1/posts/{pid}/comments", headers=alice, json={"body": "Köszi"}).json()
    listed = client.get(f"/api/v1/posts/{pid}/comments", headers=bob).json()["items"]
    assert [c["body"] for c in listed] == ["Szép!", "Köszi"]
    assert [c["can_delete"] for c in listed] == [True, False]
    assert client.get(f"/api/v1/posts/{pid}", headers=bob).json()["comment_count"] == 2
    # más hozzászólását csak a poszt szerzője törölheti
    assert client.delete(f"/api/v1/comments/{c2['id']}", headers=bob).status_code == 403
    assert client.delete(f"/api/v1/comments/{c1.json()['id']}", headers=alice).status_code == 204
    assert client.get(f"/api/v1/posts/{pid}", headers=bob).json()["comment_count"] == 1

    assert client.delete(f"/api/v1/posts/{pid}", headers=bob).status_code == 403
    assert client.delete(f"/api/v1/posts/{pid}", headers=alice).status_code == 204
    assert client.get(f"/api/v1/posts/{pid}", headers=alice).status_code == 404
    assert client.put(f"/api/v1/posts/{pid}/like", headers=bob).status_code == 404


def test_pagination(client: TestClient) -> None:
    alice = register(client, "alice")
    ids = [create_post(client, alice, f"#p{i}", ["green"])["id"] for i in range(5)]
    seen: list[int] = []
    cursor = None
    while True:
        params = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        page = client.get("/api/v1/users/alice/posts", headers=alice, params=params).json()
        seen += [p["id"] for p in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == ids[::-1]
    bad = client.get("/api/v1/feed", headers=alice, params={"cursor": "!!"})
    assert bad.status_code == 400


def test_upload_validation(client: TestClient) -> None:
    alice = register(client, "alice")
    not_image = [("images", ("x.png", b"not an image", "image/png"))]
    r = client.post("/api/v1/posts", headers=alice, files=not_image)
    assert r.status_code == 422
    assert r.json()["index"] == 1
    too_many = [("images", (f"{i}.png", png("red"), "image/png")) for i in range(11)]
    assert client.post("/api/v1/posts", headers=alice, files=too_many).status_code == 422
    long_caption = {"caption": "x" * 2201}
    one = [("images", ("a.png", png("red"), "image/png"))]
    assert (
        client.post("/api/v1/posts", headers=alice, data=long_caption, files=one).status_code == 422
    )
    assert client.get("/api/v1/users/alice/posts", headers=alice).json()["items"] == []


def test_images_and_avatar(client: TestClient) -> None:
    alice = register(client, "alice")
    post = create_post(client, alice, "", ["red"])
    img = post["images"][0]
    full = client.get(f"/api/v1/images/{img['id']}", headers=alice)
    assert full.status_code == 200
    assert full.headers["content-type"] == "image/jpeg"
    assert full.content[:3] == b"\xff\xd8\xff"
    etag = full.headers["etag"]
    cached = client.get(f"/api/v1/images/{img['id']}", headers={**alice, "If-None-Match": etag})
    assert cached.status_code == 304
    thumb = client.get(f"/api/v1/images/{img['id']}", headers=alice, params={"size": "thumb"})
    assert thumb.status_code == 200
    assert thumb.headers["etag"] != etag

    assert client.get("/api/v1/users/alice/avatar", headers=alice).status_code == 404
    files = {"image": ("a.png", png("blue", (500, 300)), "image/png")}
    summary = client.put("/api/v1/me/avatar", headers=alice, files=files).json()
    assert summary["avatar_version"]
    avatar = client.get("/api/v1/users/alice/avatar", headers=alice)
    assert avatar.status_code == 200
    from io import BytesIO  # noqa: PLC0415

    from PIL import Image  # noqa: PLC0415

    with Image.open(BytesIO(avatar.content)) as im:
        assert im.size == (320, 320)
    assert client.delete("/api/v1/me/avatar", headers=alice).json()["avatar_version"] is None


def test_profile_and_follow_lists(client: TestClient) -> None:
    alice, bob = register(client, "alice"), register(client, "bob")
    register(client, "carol")
    upd = client.patch(
        "/api/v1/me/profile", headers=alice, json={"display_name": " Alice ", "bio": "Fotós"}
    )
    assert upd.json()["display_name"] == "Alice"
    client.put("/api/v1/users/alice/follow", headers=bob)
    create_post(client, alice, "", ["red"])
    prof = client.get("/api/v1/users/alice", headers=bob).json()
    assert prof["post_count"] == 1
    assert prof["follower_count"] == 1
    assert prof["following_count"] == 0
    assert prof["viewer"] == {"is_self": False, "follows": True, "follows_you": False}
    assert client.get("/api/v1/users/alice", headers=alice).json()["viewer"]["is_self"] is True
    assert client.get("/api/v1/users/nobody", headers=alice).status_code == 404
    followers = client.get("/api/v1/users/alice/followers", headers=alice).json()
    assert [u["username"] for u in followers] == ["bob"]
    following = client.get("/api/v1/users/bob/following", headers=alice).json()
    assert [u["username"] for u in following] == ["alice"]
    sugg = client.get("/api/v1/suggestions", headers=bob).json()
    assert [u["username"] for u in sugg] == ["carol"]


def test_search_hashtag_and_user(client: TestClient) -> None:
    alice = register(client, "alice")
    register(client, "malice_99")
    create_post(client, alice, "#Sunset #sunrise #beach_life #100%", ["red"])
    create_post(client, alice, "#sunset again", ["blue"])

    def search(q: str, kind: str) -> dict[str, Any]:
        r = client.get("/api/v1/search", headers=alice, params={"q": q, "type": kind})
        assert r.status_code == 200, r.text
        return r.json()

    tags = search("#sun", "hashtag")["hashtags"]
    assert tags == [{"tag": "sunset", "post_count": 2}, {"tag": "sunrise", "post_count": 1}]
    assert search("_life", "hashtag")["hashtags"] == [{"tag": "beach_life", "post_count": 1}]
    assert search("%", "hashtag")["hashtags"] == []  # a LIKE-helyettesítők escape-elve
    assert search("#", "hashtag")["hashtags"] == []
    users = [u["username"] for u in search("@ALI", "user")["users"]]
    assert users == ["alice", "malice_99"]  # előtag szerinti találat elöl
    tag_page = client.get("/api/v1/tags/SUNSET/posts", headers=alice).json()
    assert tag_page["tag"] == "sunset"
    assert tag_page["post_count"] == 2
    assert len(tag_page["items"]) == 2


def test_ai_image_search(client: TestClient, fake_clip: FakeClip) -> None:
    alice = register(client, "alice")
    p1 = create_post(client, alice, "", ["red", "blue"])
    p2 = create_post(client, alice, "", ["green"])
    worker = EmbeddingWorker(client.app.state.maker, fake_clip)  # type: ignore[attr-defined]
    assert client.portal.call(worker.process_batch) == 3  # type: ignore[union-attr]
    assert client.portal.call(worker.process_batch) == 0  # type: ignore[union-attr]

    r = client.get("/api/v1/search", headers=alice, params={"q": "a blue sky", "type": "image"})
    assert r.status_code == 200
    hits = r.json()["images"]
    assert len(hits) == 3
    assert hits[0]["image_id"] == p1["images"][1]["id"]
    assert hits[0]["post_id"] == p1["id"]
    assert hits[0]["score"] > hits[1]["score"]
    green = client.get("/api/v1/search", headers=alice, params={"q": "green", "type": "image"})
    assert green.json()["images"][0]["post_id"] == p2["id"]

    fake_clip.available = False
    down = client.get("/api/v1/search", headers=alice, params={"q": "red", "type": "image"})
    assert down.status_code == 503


def test_worker_retries_when_clip_down(client: TestClient, fake_clip: FakeClip) -> None:
    from pixie_api.services.clip import ClipUnavailableError  # noqa: PLC0415

    alice = register(client, "alice")
    create_post(client, alice, "", ["red"])
    worker = EmbeddingWorker(client.app.state.maker, fake_clip)  # type: ignore[attr-defined]
    fake_clip.available = False
    with pytest.raises(ClipUnavailableError):
        client.portal.call(worker.process_batch)  # type: ignore[union-attr]
    fake_clip.available = True
    lag_before = REGISTRY.get_sample_value("pixie_embedding_lag_seconds_count") or 0.0
    assert client.portal.call(worker.process_batch) == 1  # type: ignore[union-attr]
    # a kiesés alatt feltöltött kép késése bekerül a frissességi SLI-be, a sor kiürül
    assert REGISTRY.get_sample_value("pixie_embedding_lag_seconds_count") == lag_before + 1
    assert REGISTRY.get_sample_value("pixie_embedding_pending_images") == 0


def test_messages(client: TestClient) -> None:
    alice, bob = register(client, "alice"), register(client, "bob")
    carol = register(client, "carol")
    s = client.post("/api/v1/messages/with/alice", headers=bob, json={"body": "Szia!"})
    assert s.status_code == 201
    assert s.json()["from_me"] is True
    client.post("/api/v1/messages/with/alice", headers=carol, json={"body": "Hali"})
    client.post("/api/v1/messages/with/alice", headers=bob, json={"body": "Mi újság?"})
    assert (
        client.post("/api/v1/messages/with/bob", headers=bob, json={"body": "x"}).status_code == 400
    )
    assert (
        client.post("/api/v1/messages/with/alice", headers=bob, json={"body": ""}).status_code
        == 422
    )

    assert client.get("/api/v1/messages/unread", headers=alice).json() == {"count": 3}
    inbox = client.get("/api/v1/messages", headers=alice).json()
    assert [(c["user"]["username"], c["unread_count"]) for c in inbox] == [("bob", 2), ("carol", 1)]
    assert inbox[0]["last_message"]["body"] == "Mi újság?"

    thread = client.get("/api/v1/messages/with/bob", headers=alice).json()
    assert [m["body"] for m in thread["messages"]] == ["Szia!", "Mi újság?"]
    assert [m["from_me"] for m in thread["messages"]] == [False, False]
    assert client.get("/api/v1/messages/unread", headers=alice).json() == {"count": 1}

    last_id = thread["messages"][-1]["id"]
    client.post("/api/v1/messages/with/bob", headers=alice, json={"body": "Semmi"})
    new = client.get("/api/v1/messages/with/bob", headers=alice, params={"after": last_id}).json()
    assert [(m["body"], m["from_me"]) for m in new["messages"]] == [("Semmi", True)]
    bob_view = client.get("/api/v1/messages/with/alice", headers=bob).json()["messages"]
    assert [m["from_me"] for m in bob_view] == [True, True, False]
    assert bob_view[0]["read"] is True  # alice megnyitotta a beszélgetést


def test_message_thread_pagination(client: TestClient) -> None:
    alice, bob = register(client, "alice"), register(client, "bob")
    for i in range(55):
        client.post("/api/v1/messages/with/bob", headers=alice, json={"body": f"m{i}"})
    page = client.get("/api/v1/messages/with/alice", headers=bob).json()
    assert [m["body"] for m in page["messages"]] == [f"m{i}" for i in range(5, 55)]
    assert page["older_cursor"]
    older = client.get(
        "/api/v1/messages/with/alice", headers=bob, params={"cursor": page["older_cursor"]}
    ).json()
    assert [m["body"] for m in older["messages"]] == [f"m{i}" for i in range(5)]
    assert older["older_cursor"] is None
