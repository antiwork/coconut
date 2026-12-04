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
each one. The relay then frees their space, each other Mac removes their bytes, and the count of the space no longer
counts them. One place writes these entries: a pass of the sync of a room (_team_clean_pieces), after a read of the
room to its end. It takes the noted files of a deleted own message at once (_team_note_pieces), and each other own
piece that no message names after 24 hours.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
from typing import NamedTuple

from . import team_keys
from .team_store import ACTIVE, CHUNK, MAX_FILE, MAX_FILE_NAME, MAX_SIDE, file_name, media_type, whole_number

# The label of the entry ID of a piece (file_entry).
FILE_LABEL = b'coconut room file'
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


def file_entry(token: str, room: str, file: str, index: int) -> str:
    """The entry ID of a piece: from the room, the file and the index, so a repeat writes the same entry. The member
    token is the key of the HMAC, as for a reaction (team_reactions.reaction_entry), so another member cannot take the
    ID first."""
    message = FILE_LABEL + bytes.fromhex(room) + bytes.fromhex(file) + index.to_bytes(4, 'big')
    return hmac.new(token.encode(), message, hashlib.sha256).hexdigest()[:32]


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

    def _team_note_pieces(self, room_id: str, message: dict) -> None:
        """Note the files of an own message that this Mac's person deleted, and ask for a pass of the sync of the
        room. The route writes no `delete` over a piece: the store can lack a later own message that names the same
        file, for example after a send without an answer and a restart. So only the pass (_team_clean_pieces), after a
        read of the room to its end, writes these entries. The note is in memory only. A restart loses it, and then
        the hourly pass takes the pieces off after 24 hours, as each other orphan."""
        from .team_store import files_fields
        files = files_fields(json.loads(message['payload']).get('files')) or []
        if files:
            # The accept of the message dropped its drafts already. This holds also for a store of a version before
            # that rule.
            with self.transaction():
                for item in files:
                    self.team_store.drop_draft(room_id, item['id'])
            noted = self._team_noted.setdefault(room_id, {})
            noted.update((item['id'], item['size']) for item in files)
            self.team_wake(room=room_id)

    def _team_clean_pieces(self, room_id: str) -> None:
        """Write a `delete` entry over the own pieces that no message of this Mac names, at most CLEAN_LIMIT in one
        run. Two kinds of work, in this order:

        1. The noted files of the deleted own messages (_team_note_pieces), at each run, with no rule of 24 hours: the
           person removed the message. A file leaves the note when each of its pieces is done, or when a message names
           it. After an error it stays for the next run.
        2. At most one time in CLEAN_SECONDS for each room, the other own pieces that no message names and that are
           older than DRAFT_SECONDS. A send takes no older draft, so no later message can name such a piece. A piece
           older than SPACE_SECONDS is gone from the relay already, so the pass leaves it. This finishes the work of a
           lost note, and takes off the pieces of a send that failed, of a message that the admin erased, and of a
           chat that the admin removed. The time of the last run is in memory only. A run that does not start sets no
           time, and a run that an error ends keeps its time, so the next one is at most one hour later.

        The store must have each own message that the relay has, else a piece of a shown message looks like an orphan,
        and its `delete` cannot be taken back. So the sync calls this only after it read the room to its end, never
        while the service stops, and with the lock of the room. A pending body of this member (a body that waits for
        its room key) can be such a message, so a room with one has no run."""
        from .team_sync import ROOM_ERRORS
        now = time.monotonic()
        last = self._team_cleaned.get(room_id)
        hourly = last is None or now - last >= CLEAN_SECONDS
        noted = self._team_noted.get(room_id, {})
        if not noted and not hourly:
            return
        try:
            # A send in the gap between the last read of the sync and this run can have reached the relay without an
            # answer. Its message can name a noted file, so the store reads it back before the selection. The caller
            # holds the lock of the room from here to the last write, so no send runs in between.
            self._team_settle(room_id)
            token = team_keys.read(self.root, room_id)['token']
            with self.lock:
                room = self.team_store.room(room_id)
                if room is None or room['state'] != ACTIVE or self.team_store.pending_of(room_id, room['member']):
                    return
                work, done = [], []
                for file, size in list(noted.items()):
                    if self.team_store.file_named(room_id, room['member'], file):
                        done.append(file)
                        continue
                    pieces = [entry for entry in (file_entry(token, room_id, file, index)
                                                  for index in range(-(-size // CHUNK)))
                              if self.team_store.own_piece(room_id, room['member'], entry)]
                    work.append((file, pieces))
                for file in done:
                    noted.pop(file, None)
                budget = CLEAN_LIMIT - sum(len(pieces) for _, pieces in work)
                orphans = []
                if hourly and budget > 0:
                    clock = self.team_store.clock()
                    noted_pieces = {entry for _, pieces in work for entry in pieces}
                    orphans = [entry for entry in self.team_store.orphan_pieces(
                        room_id, room['member'], int((clock - SPACE_SECONDS) * 1000),
                        int((clock - DRAFT_SECONDS) * 1000), CLEAN_LIMIT) if entry not in noted_pieces][:budget]
            if hourly:
                self._team_cleaned[room_id] = now
            written = 0
            for file, pieces in work:
                for entry in pieces:
                    if self.stopping.is_set() or written == CLEAN_LIMIT:
                        return
                    self._team_write(room, entry, False, {'kind': 'delete'})
                    written += 1
                noted.pop(file, None)
            for entry in orphans:
                if self.stopping.is_set():
                    return
                self._team_write(room, entry, False, {'kind': 'delete'})
        except ROOM_ERRORS as error:
            log.warning('coconut.team_log room %s: the old pieces wait for the next pass. %s', room_id[:8], error)
