"""The pieces of the files of a message on the relay (docs/team-log.md, "Files").

A team has no chat of people since 2026-12-04, so no route of a person sends a file here. A phone member sends a file
in a direct chat through team_phone_files.py, which keeps the bytes on this Mac. This module keeps the checks of an
upload (checked_file), the bytes of a file (FileContent), and the pass that takes the own pieces of the files of
older messages off the relay again. No Mac writes a new piece.

A piece is a `file` entry, not kept, with at most CHUNK bytes. The writer derives its entry ID from the file and the
index, so a repeat writes the same entry. The relay refuses each write of a member over 512 MiB of entries that are
not kept, also a plain message. So the Mac sends files only up to FILE_BUDGET in 90 days, and keeps the rest of the
space for messages.

Only the writer of a piece can replace it, so each Mac takes its own pieces off the relay with a `delete` entry over
each one. The relay then frees their space. One place writes these entries: a pass of the sync of a room
(_team_clean_pieces), after a read of the room to its end. It takes each own piece that no message names after 24
hours.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import time
from typing import NamedTuple

from .team_store import ACTIVE, MAX_FILE, MAX_FILE_NAME, MAX_SIDE, file_name, media_type, whole_number

# The most bytes of files that one member sends in one room in SPACE_SECONDS: the relay keeps an entry that is not kept
# for 90 days, and it holds 512 MiB of such entries of one member. A piece of CHUNK bytes needs a body of about 4/3 of
# that, so 320 MiB of files use about 430 MiB, and the rest stays free for the messages.
FILE_BUDGET = 320 * 1024 * 1024
SPACE_SECONDS = 90 * 86400
# A draft that no message used goes this long after its upload.
DRAFT_SECONDS = 86400
FILE_SIZE = 'A file must have between 1 byte and 4 MB.'
SPACE_FULL = ('Your space for files in this team is full. The space of a file is free again 90 days after you sent '
              'it.')
GONE_DRAFT = 'This file is no longer on this Mac. Add it again.'
GONE_FILE = 'This file is no longer in the chat.'
# The pass of the old own pieces (_team_clean_pieces) runs at most one time in CLEAN_SECONDS for each room, and writes at
# most CLEAN_LIMIT `delete` entries in one run. The relay takes 300 writes a minute of one member.
CLEAN_SECONDS = 3600
CLEAN_LIMIT = 48

log = logging.getLogger(__name__)


class FileContent(NamedTuple):
    """The answer of the download route: server.py sends the bytes, not JSON."""
    content: bytes
    name: str
    type: str


def checked_file(data: dict, file_id: str) -> tuple[dict, bytes]:
    """The item of an upload `{name, content, type?, width?, height?}` with the ID `file_id`, and its bytes. A field
    that does not fit the rules of an item answers 400, and a size over MAX_FILE answers 413."""
    from .service_base import ServiceError
    name, kind, width, height = (data.get(field) for field in ('name', 'type', 'width', 'height'))
    if not file_name(name):
        raise ServiceError(400, f'Give the file a name of 1 to {MAX_FILE_NAME} characters, without / or \\.')
    if kind is not None and not media_type(kind):
        raise ServiceError(400, 'Give a media type of at most 100 characters, for example image/png, or none.')
    if (width, height) != (None, None) and not (whole_number(width, 1, MAX_SIDE) and whole_number(height, 1, MAX_SIDE)):
        raise ServiceError(400, f'Give the width and the height of an image from 1 to {MAX_SIDE:,}, or neither.')
    content = data.get('content')
    try:
        content = base64.b64decode(content, validate=True) if isinstance(content, str) else None
    except ValueError:
        content = None
    if content is None:
        raise ServiceError(400, 'Send the file as base64.')
    if not 0 < len(content) <= MAX_FILE:
        raise ServiceError(413, FILE_SIZE)
    return {'id': file_id, 'name': name, 'type': kind, 'size': len(content),
            'hash': hashlib.sha256(content).hexdigest(), 'width': width, 'height': height}, content


class TeamFiles:
    """The old own pieces on the relay. Team mixes this class in."""

    # The pieces of this Mac that no message names

    def _team_clean_pieces(self, room_id: str) -> None:
        """Write a `delete` entry over the own pieces that no message of this Mac names, at most CLEAN_LIMIT in one
        run, and at most one time in CLEAN_SECONDS for each room. A piece counts when it is older than DRAFT_SECONDS: a
        send took no older draft, so no message can name it. A piece older than SPACE_SECONDS is gone from the relay
        already, so the pass leaves it. The time of the last run is in memory only. A run that does not start sets no
        time, and a run that an error ends keeps its time, so the next one is at most one hour later.

        The store must have each own message that the relay has, else a piece of a shown message looks like an orphan,
        and its `delete` cannot be taken back. So the sync calls this only after it read the room to its end, never
        while the service stops, and with the lock of the room. A pending body of this member (a body that waits for
        its room key) can be such a message, so a room with one has no run."""
        from .team_sync import ROOM_ERRORS
        now = time.monotonic()
        last = self._team_cleaned.get(room_id)
        if last is not None and now - last < CLEAN_SECONDS:
            return
        try:
            self._team_settle(room_id)
            with self.lock:
                room = self.team_store.room(room_id)
                if room is None or room['state'] != ACTIVE or self.team_store.pending_of(room_id, room['member']):
                    return
                clock = self.team_store.clock()
                orphans = self.team_store.orphan_pieces(room_id, room['member'], int((clock - SPACE_SECONDS) * 1000),
                                                        int((clock - DRAFT_SECONDS) * 1000), CLEAN_LIMIT)
            self._team_cleaned[room_id] = now
            for entry in orphans:
                if self.stopping.is_set():
                    return
                self._team_write(room, entry, False, {'kind': 'delete'})
        except ROOM_ERRORS as error:
            log.warning('coconut.team_log room %s: the old pieces wait for the next pass. %s', room_id[:8], error)
