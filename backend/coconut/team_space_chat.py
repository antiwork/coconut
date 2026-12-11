"""The chat of the space: one chat of an agent that every member of the space reads and writes (docs/team-log.md,
"The chat of the space"). It lives on the phone side only: the members that have a phone of this Mac
(team_phones.py). Each message is a row of `team_directs` with `member` = the space ID, so it never enters the log, the
relay or another Mac, and the old chats of one member with the agent stay as they are.

The agent sees who wrote each message (`writer`, and its name in the context of the turn). The ME.md facts of a member
are for the messages of that member only (TeamTurns.RULES_SPACE). Not built here: conversations, files, reactions, edit,
delete and drafts; members who use a Mac of their own through the log; a notification on the phone.
"""
from __future__ import annotations

import json
import math
from secrets import token_hex

from .service_base import ServiceError, digest, instant
from .team_messages import GONE_MESSAGE, MAX_PAGE, PAGE, PREVIEW, message_text, query_number
from .team_directs import BOT_SILENT
from .team_pages import team_id
from .team_relay import MAX_NUMBER, number
from .team_store import ACTIVE, DIRECT_FIELDS, OWN_BOT_DIRECT, TeamStore, entry_id

SCHEMA = '''
CREATE TABLE IF NOT EXISTS team_space_reads (room TEXT NOT NULL, member TEXT NOT NULL, first INTEGER NOT NULL,
    PRIMARY KEY (room, member));
'''


class TeamSpaceChat:
    """The phone routes of the chat of the space. TeamPhones.phone_request calls `_chat_request`."""

    def _chat_request(self, space: str, member: str, share: str, method: str, rest: list[str], data: dict,
                      repeat: str) -> dict:
        if (method, rest) == ('GET', ['messages']):
            return self._chat_messages(space, member, share, data)
        if (method, rest) == ('POST', ['messages']):
            return self._chat_send(space, member, share, data, repeat)
        if (method, rest) == ('POST', ['read']):
            return self._chat_read(space, member, share, data)
        raise ServiceError(404, 'This route was not found.')

    def _chat_rows(self, space: str, share: str, where: str = '', values: tuple = (), limit: int = PAGE) -> list[dict]:
        """The messages of the chat of the space with the agent, newest first. The caller holds the service lock."""
        return self.team_store._rows(DIRECT_FIELDS, TeamStore._direct_sql(
            f'd.member=d.room AND d.bot=? {where} ORDER BY d.first DESC LIMIT ?', OWN_BOT_DIRECT),
                                     (space, share, *values, limit))

    def _chat_views(self, space: str, member: str, share: str, rows: list[dict]) -> list[dict]:
        """The messages as the app gets them: the author of each one, and `this_mac` for the messages of the reader. A
        quote (`reply`) comes from the same chat. The caller holds the service lock."""
        own = self.team_store.room(space)['member']
        answered = [row['reply_to'] for row in rows if row['reply_to']]
        quoted = {row['entry']: row for row in self._chat_rows(
            space, share, 'AND d.entry IN (SELECT value FROM json_each(?))', (json.dumps(answered),),
            len(answered))} if answered else {}

        def author(row):
            if row['writer'] == own:
                return {'id': team_id(space, share), 'name': row['bot_name'], 'agent': True}
            return {'id': row['writer'], 'name': row['member_name'] or 'A member', 'agent': False}
        views = []
        for row in rows:
            other = quoted.get(row['reply_to'])
            views.append({'id': row['entry'], 'first': row['first'], 'this_mac': row['writer'] == member,
                          'author': author(row), 'text': row['text'], 'reply_to': row['reply_to'],
                          'reply': other and {'id': other['entry'], 'this_mac': other['writer'] == member,
                                              'author': author(other), 'text': other['text'][:PREVIEW]},
                          'reactions': [], 'preview': None, 'page': None, 'created_at': row['created_at'],
                          'edited_at': None})
        return views

    def _chat_messages(self, space: str, member: str, share: str, data: dict) -> dict:
        before = query_number(data, 'before', None, 1, MAX_NUMBER, 'Use a whole number for before.')
        limit = query_number(data, 'limit', PAGE, 1, MAX_PAGE, f'Ask for 1 to {MAX_PAGE} messages.')
        with self.lock:
            rows = self._chat_rows(space, share, 'AND d.first<?', (before or 2 ** 62,), limit + 1)
            messages = self._chat_views(space, member, share, rows[:limit])
        return {'room': space, 'bot': team_id(space, share), 'messages': messages,
                'before': rows[limit - 1]['first'] if len(rows) > limit else None}

    def _chat_send(self, space: str, member: str, share: str, data: dict, repeat: str) -> dict:
        """A message of the member into the chat of the space, and a trigger of the agent. With an `Idempotency-Key`
        the entry ID comes from the space, the member and the key, so a repeat finds the first write."""
        from .team_phones import NOT_ACTIVE, checked_key
        text = message_text(data.get('text'))
        reply_to = data.get('reply_to')
        if reply_to is not None and not entry_id(reply_to):
            raise ServiceError(400, GONE_MESSAGE)
        checked_key(repeat)
        entry = digest(f'{space}:chat:{member}:{repeat}')[:32] if repeat else token_hex(16)
        with self.transaction():
            first = self.db.execute('SELECT writer, member, bot, text, reply_to FROM team_directs WHERE room=? AND entry=?',
                                    (space, entry)).fetchone()
            if first is not None and tuple(first) != (member, space, share, text, reply_to):
                raise ServiceError(409, 'This idempotency key belongs to a different request.')
            if first is None:
                room_row = self.team_store.room(space)
                if room_row is None or room_row['state'] != ACTIVE:
                    raise ServiceError(409, NOT_ACTIVE)
                agents = [agent for agent, entry_of in self.team_store.answering(space) if entry_of == share]
                if not agents:
                    raise ServiceError(409, BOT_SILENT)
                if reply_to is not None and not self._chat_rows(space, share, 'AND d.entry=?', (reply_to,), 1):
                    raise ServiceError(409, 'The message that you answer is no longer in the chat.')
                self._phone_write(space, entry, member, space, share, text, reply_to)
                for agent in agents:
                    self.team_store._queue(space, agent, entry)
            rows = self._chat_rows(space, share, 'AND d.entry=?', (entry,), 1)
            message = self._chat_views(space, member, share, rows)[0]
        self._team_turns_due()
        return {'room': space, 'bot': team_id(space, share), 'message': message}

    def _chat_position(self, space: str, member: str) -> int:
        row = self.db.execute('SELECT first FROM team_space_reads WHERE room=? AND member=?', (space, member)).fetchone()
        return row[0] if row else 0

    def _chat_unread(self, space: str, member: str, share: str) -> int:
        """The messages of the others and of the agent after the read position of the member, at most 99."""
        return self.db.execute('''SELECT COUNT(*) FROM (SELECT 1 FROM team_directs d WHERE d.room=? AND d.member=d.room
            AND d.bot=? AND d.writer!=? AND d.ask IS NULL AND d.first>? LIMIT 99)''',
                               (space, share, member, self._chat_position(space, member))).fetchone()[0]

    def _chat_read(self, space: str, member: str, share: str, data: dict) -> dict:
        """Move the read position of the member to `first`: only forward, and never past the newest message."""
        first = data.get('first')
        if not number(first):
            raise ServiceError(400, 'Give the first of the newest message that the person read.')
        with self.transaction():
            rows = self._chat_rows(space, share, limit=1)
            position = min(first, rows[0]['first'] if rows else 0)
            if position > self._chat_position(space, member):
                self.db.execute('''INSERT INTO team_space_reads (room, member, first) VALUES (?, ?, ?)
                    ON CONFLICT (room, member) DO UPDATE SET first=excluded.first''', (space, member, position))
                self._phones_tell(member)
            return {'room': space, 'bot': team_id(space, share), 'read': self._chat_position(space, member),
                    'unread': self._chat_unread(space, member, share)}

    def _chat_typing(self, space: str, share: str) -> int | None:
        """The typing sign of the agent: the seconds that the newest turn for a message of a member can still last
        (TeamPhones._phone_typing). The caller holds the service lock."""
        from .team_turns import ADAPTER_SECONDS, START_SECONDS, TURN_SECONDS
        row = self.db.execute('''SELECT MAX(d.created_at) FROM team_triggers t JOIN team_directs d ON d.room=t.room
            AND d.entry=t.entry WHERE t.room=? AND d.member=d.room AND d.writer!=? AND d.bot=?''',
                              (space, self.team_store.room(space)['member'], share)).fetchone()
        moment = instant(row[0]) if row[0] else None
        left = moment and moment.timestamp() + START_SECONDS + ADAPTER_SECONDS + TURN_SECONDS - self.team_store.clock()
        return math.ceil(left) if left and left > 0 else None

    def _chat_item(self, space: dict, member: str, share: str, name: str) -> dict:
        """One item of `space_chats` of the space of a phone member: the chat of the space with one agent, also when it
        has no message yet. The caller holds the service lock."""
        rows = self._chat_rows(space['room'], share, limit=1)
        last = None
        if rows:
            view = self._chat_views(space['room'], member, share, rows)[0]
            last = {'first': view['first'], 'this_mac': view['this_mac'], 'author': view['author'],
                    'text': view['text'][:PREVIEW], 'created_at': view['created_at']}
        return {'bot': team_id(space['room'], share), 'bot_name': name,
                'unread': self._chat_unread(space['room'], member, share), 'last_message': last,
                'typing': self._chat_typing(space['room'], share)}
