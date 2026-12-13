from datetime import datetime
from typing import Annotated

from pydantic import Field

from pixie_api.schemas.common import Schema, Stripped
from pixie_api.schemas.users import UserSummary


class MessageCreate(Schema):
    body: Annotated[str, Stripped, Field(min_length=1, max_length=2000)]


class MessageRead(Schema):
    id: int
    body: str
    created_at: datetime
    from_me: bool
    read: bool


class ConversationRead(Schema):
    user: UserSummary
    last_message: MessageRead
    unread_count: int


class Thread(Schema):
    user: UserSummary
    messages: list[MessageRead]
    # régebbi üzenetek lapozása (a lista növekvő id szerinti)
    older_cursor: str | None = None


class UnreadCount(Schema):
    count: int
