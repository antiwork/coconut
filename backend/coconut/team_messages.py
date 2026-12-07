"""What is left of the Team chat: the checks of a message text and of a query.

A space has no chat of people (team.GONE_CHAT), so this Mac serves no route of the Team chat, and agents of different
Macs no longer write to each other there. The direct chats with an agent (team_directs.py, team_phones.py) use the
checks of this module.
"""
from __future__ import annotations

from .team_store import MAX_TEXT, unicode_text

# The size of a page of messages: the default and the most.
PAGE = 50
MAX_PAGE = 100
# The start of the text that the chat list shows for the newest message of a space.
PREVIEW = 200
GONE_MESSAGE = 'This message is no longer in the chat.'


def message_text(value) -> str:
    """The text of a message that this Mac writes, with one text for a person for each problem."""
    from .service_base import ServiceError
    if not isinstance(value, str) or not value.strip():
        raise ServiceError(400, 'Write a message.')
    if len(value) > MAX_TEXT:
        raise ServiceError(400, f'Use at most {MAX_TEXT:,} characters for a message.')
    if not unicode_text(value):
        raise ServiceError(400, 'Use only valid text in the message.')
    return value


def query_number(data: dict, name: str, default: int | None, low: int, high: int, text: str) -> int | None:
    """A whole number of the query of a GET, or the default when the query does not have it."""
    from .service_base import ServiceError
    value = data.get(name)
    if value is None:
        return default
    if not isinstance(value, str) or not value.isascii() or not value.isdigit() or not low <= int(value) <= high:
        raise ServiceError(400, text)
    return int(value)
