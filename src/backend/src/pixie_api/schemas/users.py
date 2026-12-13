from typing import Annotated

from pydantic import Field

from pixie_api.schemas.common import Schema, Stripped, Username


class RegisterRequest(Schema):
    username: Username
    password: Annotated[str, Field(min_length=10, max_length=256)]
    email: Annotated[str, Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")] | None = (
        None
    )


class LoginRequest(Schema):
    username: Annotated[str, Field(max_length=64)]
    password: Annotated[str, Field(max_length=256)]


class RefreshRequest(Schema):
    refresh_token: Annotated[str, Field(max_length=256)]


class TokenPair(Schema):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"  # noqa: S105


class UserRead(Schema):
    id: int
    username: str


class UserSummary(Schema):
    username: str
    display_name: str
    # az avatar tartalmának rövid hash-e (gyorsítótár-kulcs); None, ha nincs avatar
    avatar_version: str | None


class ProfileViewer(Schema):
    is_self: bool
    follows: bool
    follows_you: bool


class Profile(UserSummary):
    bio: str
    post_count: int
    follower_count: int
    following_count: int
    viewer: ProfileViewer


class ProfileUpdate(Schema):
    display_name: Annotated[str, Stripped, Field(max_length=50)] = ""
    bio: Annotated[str, Stripped, Field(max_length=300)] = ""


class UserListItem(UserSummary):
    follower_count: int
    viewer_follows: bool
    is_self: bool
