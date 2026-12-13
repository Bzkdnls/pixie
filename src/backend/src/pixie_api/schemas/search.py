from typing import Literal

from pydantic import Field

from pixie_api.schemas.common import Schema
from pixie_api.schemas.users import UserSummary

SearchType = Literal["hashtag", "user", "image"]


class HashtagHit(Schema):
    tag: str
    post_count: int


class UserHit(UserSummary):
    follower_count: int


class ImageHit(Schema):
    image_id: int
    post_id: int
    author: str
    width: int
    height: int
    score: float


class SearchResults(Schema):
    type: SearchType
    query: str
    hashtags: list[HashtagHit] = Field(default_factory=list[HashtagHit])
    users: list[UserHit] = Field(default_factory=list[UserHit])
    images: list[ImageHit] = Field(default_factory=list[ImageHit])
