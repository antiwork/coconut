"""Photos and files in the chat of a phone member of a team-only Mac (docs/team-log.md, "Phones of a Mac for a team
only").

A phone member is not in the log, so a file of its chat never goes to the relay. The file is a copy on this Mac only:
the bytes in `<data>/members/<member>/files/<file ID><suffix>` (folders 0700, file 0600), the folder of the member that
team_turns.member_rules names, and one row in `team_phone_files`. The limits are those of the team chats (team_files.py):
4 MB a file, 4 files a message, 320 MiB of one member in 90 days, and a draft goes after 24 hours.

- `POST /v1/team/rooms/<room>/files` with `{name, content, type?, width?, height?}`: a draft of the member.
- `POST .../directs/<agent>/messages` with `files`: the draft IDs of the member. TeamPhones._phone_send binds them to
  the message (_phone_files_bind). With files, the text can be empty.
- `GET .../directs/<agent>/messages/<message>/files/<id>`: the bytes. Only a file of a message of the chat of the member
  of the device with that agent; each other value answers 404.
- The turn of the agent gets one line for each file, with the path of the copy, so the agent on this Mac opens it.
- The agent sends a file into the chat with `POST /v1/gateway/files` (_phone_gateway_file), as in a team chat.

A direct chat of a member of the log takes no file, as before. The room of a phone has `direct_files: true`, so the app
offers files only here.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from secrets import token_hex
import time

from .service_base import ServiceError, uid
from .team_files import DRAFT_SECONDS, FILE_BUDGET, GONE_DRAFT, GONE_FILE, SPACE_FULL, SPACE_SECONDS, FileContent, \
    checked_file
from .team_store import MAX_FILES, MAX_TEXT, entry_id, unicode_text
from .team_turns import reply_entry

SCHEMA = '''
CREATE TABLE IF NOT EXISTS team_phone_files (member TEXT NOT NULL, id TEXT NOT NULL, room TEXT NOT NULL,
    name TEXT NOT NULL, type TEXT, size INTEGER NOT NULL, hash TEXT NOT NULL, width INTEGER, height INTEGER,
    created REAL NOT NULL, entry TEXT, PRIMARY KEY (member, id));
CREATE INDEX IF NOT EXISTS team_phone_files_entry ON team_phone_files (member, entry);
'''
FIELDS = ('id', 'name', 'type', 'size', 'width', 'height')
NO_FILES = 'Coconut sends files in team chats only.'


class TeamPhoneFiles:
    """The files of the chats of phone members. TeamOnlyService mixes this class in before TeamPhones."""

    def _init_team_phones(self, phones: bool) -> None:
        super()._init_team_phones(phones)
        if phones:
            self.db.executescript(SCHEMA)

    def _phone_file_path(self, member: str, file: str, name: str) -> Path:
        suffix = Path(name).suffix
        return self.root / 'members' / member / 'files' / (file + (suffix if re.fullmatch(r'\.\w{1,10}', suffix,
                                                                                        re.ASCII) else ''))

    def _phone_file_keep(self, room: str, member: str, data: dict, file: str, entry: str | None = None) -> dict:
        """Check an upload and keep its bytes and its row. The caller holds the transaction."""
        item, content = checked_file(data, file)
        cutoff = time.time() - DRAFT_SECONDS
        for old, name, owner in self.db.execute('SELECT id, name, member FROM team_phone_files WHERE entry IS NULL '
                                                'AND created<?', (cutoff,)).fetchall():
            self._phone_file_path(owner, old, name).unlink(missing_ok=True)
        self.db.execute('DELETE FROM team_phone_files WHERE entry IS NULL AND created<?', (cutoff,))
        used = self.db.execute('SELECT COALESCE(SUM(size), 0) FROM team_phone_files WHERE member=? AND created>?',
                               (member, time.time() - SPACE_SECONDS)).fetchone()[0]
        if used + item['size'] > FILE_BUDGET:
            raise ServiceError(413, SPACE_FULL)
        path = self._phone_file_path(member, file, item['name'])
        for folder in (path.parents[2], path.parents[1], path.parent):
            folder.mkdir(mode=0o700, exist_ok=True)
        part = path.with_name(path.name + '.part')
        handle = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(handle, 'wb') as stream:
            stream.write(content)
        os.replace(part, path)
        self.db.execute('''INSERT OR REPLACE INTO team_phone_files (member, id, room, name, type, size, hash, width,
            height, created, entry) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                        (member, file, room, *(item[name] for name in ('name', 'type', 'size', 'hash', 'width',
                                                                         'height')), time.time(), entry))
        return {name: item[name] for name in FIELDS}

    def _phone_files_bind(self, room: str, member: str, entry: str, ids) -> None:
        """Bind the drafts of a send to its message, or answer 400. The caller holds the transaction."""
        if ids is None:
            return
        if (not isinstance(ids, list) or not 0 < len(ids) <= MAX_FILES or not all(map(entry_id, ids))
                or len(set(ids)) != len(ids)):
            raise ServiceError(400, f'Add 1 to {MAX_FILES} files to a message.')
        for file in ids:
            if not self.db.execute('''UPDATE team_phone_files SET entry=? WHERE member=? AND room=? AND id=?
                AND entry IS NULL AND created>?''', (entry, member, room, file, time.time() - DRAFT_SECONDS)).rowcount:
                raise ServiceError(400, GONE_DRAFT)

    def _phone_files_of(self, member: str, entries: list[str]) -> dict[str, list[dict]]:
        """The files of the messages of a member, by entry, in the order of their upload. The caller holds the lock."""
        found: dict[str, list[dict]] = {}
        for row in self.db.execute(f'''SELECT entry, {", ".join(FIELDS)} FROM team_phone_files WHERE member=? AND
            entry IN ({", ".join("?" * len(entries))}) ORDER BY rowid''', (member, *entries)):
            found.setdefault(row[0], []).append(dict(zip(FIELDS, row[1:]), complete=True))
        return found

    # The hooks of TeamPhones and TeamTurns

    def phone_request(self, method, path, data, place, repeat=''):
        room, member = place
        parts = path.strip('/').split('/')
        if method == 'POST' and parts[:3] == ['v1', 'team', 'rooms'] and parts[4:] == ['files']:
            if parts[3] != room:
                raise ServiceError(404, 'This phone is not in this team.')
            with self.transaction():
                return {'room': room, 'file': self._phone_file_keep(room, member, data, token_hex(16))}
        if (method == 'GET' and len(parts) == 10 and parts[:3] == ['v1', 'team', 'rooms'] and parts[4] == 'directs'
                and parts[6] == 'messages' and parts[8] == 'files'):
            if parts[3] != room:
                raise ServiceError(404, 'This phone is not in this team.')
            share = self._phone_share(room, parts[5])
            with self.lock:
                row = self.db.execute('''SELECT f.name, f.type FROM team_phone_files f JOIN team_directs d
                    ON d.room=f.room AND d.entry=f.entry AND d.member=f.member WHERE f.member=? AND f.room=? AND f.entry=?
                    AND f.id=? AND d.bot=?''', (member, room, parts[7], parts[9], share)).fetchone()
            path = row and self._phone_file_path(member, parts[9], row[0])
            if row is None or not path.is_file():
                raise ServiceError(404, GONE_FILE)
            return FileContent(path.read_bytes(), row[0], row[1] or 'application/octet-stream')
        return super().phone_request(method, path, data, place, repeat)

    def _phone_room(self, room: dict, member: str) -> dict:
        return dict(super()._phone_room(room, member), direct_files=True)

    def _phone_view(self, room, member, share, rows):
        views = super()._phone_view(room, member, share, rows)
        files = self._phone_files_of(member, [view['id'] for view in views]) if views else {}
        for view in views:
            view['files'] = files.get(view['id'], [])
        return views

    def _team_take(self, room: str, bot: str):
        """The turn of a message of a phone member names each of its files with the path of its copy."""
        turn = super()._team_take(room, bot)
        if isinstance(turn, dict) and not turn.get('late') and turn.get('direct') and self.team_phones:
            with self.lock:
                files = self._phone_files_of(turn['direct'], [turn['entry']]).get(turn['entry'], [])
            lines = [f'[File: {item["name"]}, {item["type"] or "no type"}, {item["size"]:,} bytes, '
                     f'{self._phone_file_path(turn["direct"], item["id"], item["name"])}]' for item in files]
            turn['text'] = '\n'.join(([turn['text']] if turn['text'] else []) + lines)
        return turn

    def _phone_gateway_file(self, data: dict, target: str, chat: tuple, bot: dict) -> dict:
        """POST /v1/gateway/files into the chat of a phone member: the file goes into `team_directs` of this Mac with
        a copy in the folder of the member, never into the log. Another direct chat takes no file."""
        room, bot_id, _, direct, _ = chat
        with self.lock:
            if self._phone_room_of(direct) != room:
                raise ServiceError(409, NO_FILES)
        turn_id, request, turn = data.get('turn_id'), None, None
        if turn_id is not None:
            with self.gateway_bridge.lock:
                turn = self.gateway_bridge.turns.get(turn_id) if isinstance(turn_id, str) else None
                if (turn is None or not turn.team or turn.state != 'active'
                        or (turn.home, turn.chat_id, turn.task_id) != (bot['home'], target, f'team:{room}:{bot_id}')):
                    raise ServiceError(409, 'This file no longer belongs to an active turn of this chat.')
                current = self._turns_current.get((room, bot_id))
            if current is None or current[1] != direct:
                raise ServiceError(409, 'This file has no active request in this chat.')
            request = current[0]
        name, caption = data.get('filename'), data.get('caption')
        text = caption if isinstance(caption, str) and caption != name else ''
        if len(text) > MAX_TEXT or not unicode_text(text or ' '):
            raise ServiceError(400, f'Use valid text of at most {MAX_TEXT:,} characters for a file caption.')
        trigger = data.get('message_id') if isinstance(data.get('message_id'), str) and data['message_id'] \
            else 'file:' + uid()
        import mimetypes
        upload = {'name': name, 'content': data.get('content_base64'),
                  'type': mimetypes.guess_type(name)[0] if isinstance(name, str) else None}
        file, entry = reply_entry(room, trigger, bot_id, 'file'), reply_entry(room, trigger, bot_id, 0)
        with self.transaction():
            if not self.db.execute('SELECT 1 FROM team_directs WHERE room=? AND entry=?', (room, entry)).fetchone():
                share = self._team_share(room, bot_id, request, direct)
                if share is None:
                    raise ServiceError(409, 'Coconut could not send the file to this team chat.')
                self._phone_file_keep(room, direct, upload, file, entry)
                self._phone_write(room, entry, self.team_store.room(room)['member'], direct, share, text)
        if turn is not None:
            with self.gateway_bridge.lock:
                turn.file_sent = True
        return {'id': file, 'message_id': entry}
