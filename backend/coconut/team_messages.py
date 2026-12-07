"""What is left of the Team chat: the checks of a message text, and the write position of a space.

A space has no chat of people (team.GONE_CHAT), so this Mac serves no route of the Team chat, and agents of different
Macs no longer write to each other there. The direct chats with an agent (team_directs.py, team_phones.py) use the
checks of this module.
"""
from __future__ import annotations

import logging

from .team_store import ACTIVE, MAX_TEXT, preview_fields, unicode_text

log = logging.getLogger(__name__)

# The size of a page of messages: the default and the most.
PAGE = 50
MAX_PAGE = 100
# The start of the text that the chat list shows for the newest message of a space.
PREVIEW = 200
GONE_MESSAGE = 'This message is no longer in the chat.'
# The app sends only a link preview that fits (docs/team-log.md, "Link previews"), so a person never sees this.
PREVIEW_MISFIT = 'The link preview does not fit the rules of a preview, so send the message without it.'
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


def message_preview(value, text: str) -> dict | None:
    """The link preview of a message that this Mac writes, checked and trimmed, or None without one. A request takes
    null as an absent preview."""
    from .service_base import ServiceError
    if value is None:
        return None
    preview = preview_fields(value, text)
    if preview is None:
        raise ServiceError(400, PREVIEW_MISFIT)
    return preview


def query_number(data: dict, name: str, default: int | None, low: int, high: int, text: str) -> int | None:
    """A whole number of the query of a GET, or the default when the query does not have it."""
    from .service_base import ServiceError
    value = data.get(name)
    if value is None:
        return default
    if not isinstance(value, str) or not value.isascii() or not value.isdigit() or not low <= int(value) <= high:
        raise ServiceError(400, text)
    return int(value)


class TeamMessages:
    """The read of all direct chats, and the space of a write. Team mixes this class in."""

    # Steps

    def _team_writable(self, room_id: str) -> dict:
        """The space for a write of the chat, read again after the caller took the lock of the space: a leave can have
        removed it in between. The Mac first reads back an earlier write without an answer (TeamSync._team_settle),
        so the store has the newest `rev` of each own entry."""
        from .service_base import ServiceError
        from .team_sync import INACTIVE
        self._team_settle(room_id)
        with self.lock:
            space = self.team_store.room(room_id)
        if space is None:
            raise ServiceError(404, 'This Mac is not in this space.')
        if space['state'] != ACTIVE:
            raise ServiceError(409, INACTIVE[space['state']])
        return space
