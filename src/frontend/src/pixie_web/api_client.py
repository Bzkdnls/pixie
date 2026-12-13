"""Típusos httpx kliens a backendhez + saját DTO-k (a backend csomagot nem importáljuk)."""

from collections.abc import Callable, Sequence
from datetime import datetime
from typing import IO, Any

import httpx
from pydantic import BaseModel, ConfigDict

TIMEOUT = 10.0
UPLOAD_TIMEOUT = 120.0
PREFIX = "/api/v1"

Upload = tuple[str, IO[bytes], str]  # (fájlnév, adatfolyam, MIME)


class DTO(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class UserSummaryDTO(DTO):
    username: str
    display_name: str = ""
    avatar_version: str | None = None


class ProfileViewerDTO(DTO):
    is_self: bool
    follows: bool
    follows_you: bool


class ProfileDTO(UserSummaryDTO):
    bio: str = ""
    post_count: int
    follower_count: int
    following_count: int
    viewer: ProfileViewerDTO


class UserListItemDTO(UserSummaryDTO):
    follower_count: int = 0
    viewer_follows: bool = False
    is_self: bool = False


class ImageDTO(DTO):
    id: int
    position: int
    width: int
    height: int

    @property
    def ratio(self) -> float:
        return self.width / self.height if self.height else 1.0


class PostViewerDTO(DTO):
    liked: bool
    saved: bool
    is_author: bool


class PostDTO(DTO):
    id: int
    author: UserSummaryDTO
    caption: str = ""
    hashtags: list[str] = []
    images: list[ImageDTO]
    like_count: int
    comment_count: int
    created_at: datetime
    viewer: PostViewerDTO

    @property
    def aspect(self) -> str:
        """A posztkeret aránya az első kép alapján (CSS-osztály; inline style a CSP miatt nincs)."""
        r = self.images[0].ratio if self.images else 1.0
        if r < 0.9:  # noqa: PLR2004
            return "portrait"
        if r > 1.2:  # noqa: PLR2004
            return "landscape"
        return "square"


class PageDTO[T](DTO):
    items: list[T]
    next_cursor: str | None = None


class TagPageDTO(PageDTO[PostDTO]):
    tag: str
    post_count: int


class CommentDTO(DTO):
    id: int
    author: UserSummaryDTO
    body: str
    created_at: datetime
    can_delete: bool


class LikeStateDTO(DTO):
    liked: bool
    like_count: int


class HashtagHitDTO(DTO):
    tag: str
    post_count: int


class UserHitDTO(UserSummaryDTO):
    follower_count: int = 0


class ImageHitDTO(DTO):
    image_id: int
    post_id: int
    author: str
    width: int
    height: int
    score: float


class SearchResultsDTO(DTO):
    type: str
    query: str
    hashtags: list[HashtagHitDTO] = []
    users: list[UserHitDTO] = []
    images: list[ImageHitDTO] = []


class MessageDTO(DTO):
    id: int
    body: str
    created_at: datetime
    from_me: bool
    read: bool


class ConversationDTO(DTO):
    user: UserSummaryDTO
    last_message: MessageDTO
    unread_count: int


class ThreadDTO(DTO):
    user: UserSummaryDTO
    messages: list[MessageDTO]
    older_cursor: str | None = None


class TokenPairDTO(DTO):
    access_token: str
    refresh_token: str


class UserDTO(DTO):
    id: int
    username: str


class ApiHTTPError(Exception):
    def __init__(self, status: int, detail: str = "", body: dict[str, Any] | None = None) -> None:
        super().__init__(f"{status}: {detail}")
        self.status, self.detail, self.body = status, detail, body or {}


class AuthRequiredError(Exception):
    pass


def _ignore_tokens(_pair: TokenPairDTO | None) -> None:
    return None


def _params(**kw: Any) -> dict[str, Any]:  # noqa: ANN401
    return {k: v for k, v in kw.items() if v is not None}


class ApiClient:
    def __init__(  # noqa: PLR0913, PLR0917
        self,
        base_url: str,
        internal_token: str,
        access: str | None = None,
        refresh: str | None = None,
        on_tokens: Callable[[TokenPairDTO | None], None] | None = None,
        client_ip: str | None = None,
        transport: httpx.BaseTransport | None = None,
        *,
        request_id: str | None = None,
    ) -> None:
        headers = {"X-Internal-Token": internal_token}
        if client_ip:
            headers["X-Forwarded-For"] = client_ip
        if request_id:
            headers["X-Request-ID"] = request_id  # a backend naplójában is ugyanez az azonosító
        self._http = httpx.Client(
            base_url=base_url, timeout=TIMEOUT, headers=headers, transport=transport
        )
        self.access, self.refresh = access, refresh
        self._on_tokens: Callable[[TokenPairDTO | None], None] = on_tokens or _ignore_tokens

    def close(self) -> None:
        self._http.close()

    def _send(self, method: str, path: str, **kw: Any) -> httpx.Response:  # noqa: ANN401
        headers = {"Authorization": f"Bearer {self.access}"} if self.access else {}
        headers |= kw.pop("headers", None) or {}
        return self._http.request(method, PREFIX + path, headers=headers, **kw)

    def request(self, method: str, path: str, **kw: Any) -> httpx.Response:  # noqa: ANN401
        resp = self._send(method, path, **kw)
        if resp.status_code == 401 and self.refresh and not path.startswith("/auth/"):  # noqa: PLR2004
            rr = self._http.post(PREFIX + "/auth/refresh", json={"refresh_token": self.refresh})
            if rr.status_code != 200:  # noqa: PLR2004
                self.access = self.refresh = None
                self._on_tokens(None)
                raise AuthRequiredError
            pair = TokenPairDTO.model_validate(rr.json())
            self.access, self.refresh = pair.access_token, pair.refresh_token
            self._on_tokens(pair)
            # a feltöltött fájlok adatfolyamát újra az elejére kell tekerni
            uploads: list[tuple[str, Upload]] = kw.get("files") or []
            for _name, (_fn, stream, _ct) in uploads:
                stream.seek(0)
            resp = self._send(method, path, **kw)
        if resp.status_code == 401:  # noqa: PLR2004
            raise AuthRequiredError
        if resp.status_code >= 400:  # noqa: PLR2004
            ctype = resp.headers.get("content-type", "")
            body: Any = resp.json() if ctype.endswith("json") else {}
            raise ApiHTTPError(resp.status_code, str(body.get("detail", "")), body)
        return resp

    def _get[M: BaseModel](self, model: type[M], path: str, **params: Any) -> M:  # noqa: ANN401
        return model.model_validate(self.request("GET", path, params=_params(**params)).json())

    def _list[M: BaseModel](self, model: type[M], path: str, **params: Any) -> list[M]:  # noqa: ANN401
        data: list[Any] = self.request("GET", path, params=_params(**params)).json()
        return [model.model_validate(x) for x in data]

    # --- auth ---
    def login(self, username: str, password: str) -> TokenPairDTO:
        r = self.request("POST", "/auth/login", json={"username": username, "password": password})
        return TokenPairDTO.model_validate(r.json())

    def register(self, username: str, password: str, email: str | None) -> TokenPairDTO:
        r = self.request(
            "POST",
            "/auth/register",
            json={"username": username, "password": password, "email": email},
        )
        return TokenPairDTO.model_validate(r.json())

    def logout(self, refresh: str) -> None:
        self.request("POST", "/auth/logout", json={"refresh_token": refresh})

    def me(self) -> UserDTO:
        return self._get(UserDTO, "/me")

    # --- posztok ---
    def feed(self, cursor: str | None) -> PageDTO[PostDTO]:
        return self._get(PageDTO[PostDTO], "/feed", cursor=cursor)

    def post(self, post_id: int) -> PostDTO:
        return self._get(PostDTO, f"/posts/{post_id}")

    def create_post(self, caption: str, images: Sequence[Upload]) -> PostDTO:
        r = self.request(
            "POST",
            "/posts",
            data={"caption": caption},
            files=[("images", img) for img in images],
            timeout=UPLOAD_TIMEOUT,
        )
        return PostDTO.model_validate(r.json())

    def delete_post(self, post_id: int) -> None:
        self.request("DELETE", f"/posts/{post_id}")

    def set_like(self, post_id: int, *, on: bool) -> LikeStateDTO:
        r = self.request("PUT" if on else "DELETE", f"/posts/{post_id}/like")
        return LikeStateDTO.model_validate(r.json())

    def set_saved(self, post_id: int, *, on: bool) -> None:
        self.request("PUT" if on else "DELETE", f"/posts/{post_id}/save")

    def likers(self, post_id: int) -> list[UserSummaryDTO]:
        return self._list(UserSummaryDTO, f"/posts/{post_id}/likes")

    def comments(self, post_id: int, cursor: str | None = None) -> PageDTO[CommentDTO]:
        return self._get(PageDTO[CommentDTO], f"/posts/{post_id}/comments", cursor=cursor)

    def add_comment(self, post_id: int, body: str) -> CommentDTO:
        r = self.request("POST", f"/posts/{post_id}/comments", json={"body": body})
        return CommentDTO.model_validate(r.json())

    def delete_comment(self, comment_id: int) -> None:
        self.request("DELETE", f"/comments/{comment_id}")

    def saved(self, cursor: str | None) -> PageDTO[PostDTO]:
        return self._get(PageDTO[PostDTO], "/me/saved", cursor=cursor)

    def tag_posts(self, tag: str, cursor: str | None) -> TagPageDTO:
        return self._get(TagPageDTO, f"/tags/{tag}/posts", cursor=cursor)

    def media(
        self, path: str, etag: str | None, params: dict[str, str] | None = None
    ) -> httpx.Response:
        headers = {"If-None-Match": etag} if etag else {}
        return self.request("GET", path, headers=headers, params=params)

    # --- felhasználók ---
    def profile(self, username: str) -> ProfileDTO:
        return self._get(ProfileDTO, f"/users/{username}")

    def user_posts(self, username: str, cursor: str | None) -> PageDTO[PostDTO]:
        return self._get(PageDTO[PostDTO], f"/users/{username}/posts", cursor=cursor)

    def followers(self, username: str) -> list[UserListItemDTO]:
        return self._list(UserListItemDTO, f"/users/{username}/followers")

    def following(self, username: str) -> list[UserListItemDTO]:
        return self._list(UserListItemDTO, f"/users/{username}/following")

    def suggestions(self, limit: int = 8) -> list[UserListItemDTO]:
        return self._list(UserListItemDTO, "/suggestions", limit=limit)

    def set_follow(self, username: str, *, on: bool) -> None:
        self.request("PUT" if on else "DELETE", f"/users/{username}/follow")

    def update_profile(self, display_name: str, bio: str) -> UserSummaryDTO:
        r = self.request("PATCH", "/me/profile", json={"display_name": display_name, "bio": bio})
        return UserSummaryDTO.model_validate(r.json())

    def set_avatar(self, image: Upload) -> UserSummaryDTO:
        r = self.request("PUT", "/me/avatar", files=[("image", image)], timeout=UPLOAD_TIMEOUT)
        return UserSummaryDTO.model_validate(r.json())

    def delete_avatar(self) -> UserSummaryDTO:
        return UserSummaryDTO.model_validate(self.request("DELETE", "/me/avatar").json())

    # --- keresés ---
    def search(self, q: str, kind: str) -> SearchResultsDTO:
        return self._get(SearchResultsDTO, "/search", q=q, type=kind)

    # --- üzenetek ---
    def conversations(self) -> list[ConversationDTO]:
        return self._list(ConversationDTO, "/messages")

    def unread(self) -> int:
        return int(self.request("GET", "/messages/unread").json()["count"])

    def thread(
        self, username: str, cursor: str | None = None, after: int | None = None
    ) -> ThreadDTO:
        return self._get(ThreadDTO, f"/messages/with/{username}", cursor=cursor, after=after)

    def send_message(self, username: str, body: str) -> MessageDTO:
        r = self.request("POST", f"/messages/with/{username}", json={"body": body})
        return MessageDTO.model_validate(r.json())
