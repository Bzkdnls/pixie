from datetime import datetime
from typing import Annotated

from pydantic import Field

from pixie_api.schemas.common import Schema, Stripped
from pixie_api.schemas.users import UserSummary


class ImageRead(Schema):
    id: int
    position: int
    width: int
    height: int


class PostViewer(Schema):
    liked: bool
    saved: bool
    is_author: bool


class PostRead(Schema):
    id: int
    author: UserSummary
    caption: str
    hashtags: list[str]
    images: list[ImageRead]
    like_count: int
    comment_count: int
    created_at: datetime
    viewer: PostViewer


class CommentCreate(Schema):
    body: Annotated[str, Stripped, Field(min_length=1, max_length=1000)]


class CommentRead(Schema):
    id: int
    author: UserSummary
    body: str
    created_at: datetime
    can_delete: bool


class TagPage(Schema):
    tag: str
    post_count: int
    items: list[PostRead]
    next_cursor: str | None = None


class LikeState(Schema):
    liked: bool
    like_count: int


class SaveState(Schema):
    saved: bool
