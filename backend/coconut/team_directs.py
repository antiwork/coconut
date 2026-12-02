"""Direct messages: a private chat between two people of a team, or between a person and a bot of a Mac for a team only
(docs/team-log.md, "Direct messages" and "Direct chat with an agent").

A direct message is a `direct` entry of the log. Its text is in a box that only the writer and the member that the
message is for can open: the pair key of the two Macs seals it a second time. The other members store the entry and
show nothing. Each Mac keeps its direct chats in `team_directs` (team_store.py), apart from the Team chat. A message of
a chat with a bot names the `bot` entry of the bot in its box, and the member is the Mac that runs the bot. The routes
are for the app of the person, and only a paired device reaches them on a person's Mac (team.tool_route). `<chat>` is
the member ID of the other person, or the team bot ID of a bot (`t-<room ID>-<entry ID of the bot entry>`):

- `GET /v1/team/rooms/<room>/directs/<chat>/messages?before=<first>&limit=<n>`: one page of the chat, newest first.
- `POST /v1/team/rooms/<room>/directs/<chat>/messages` with `{text, reply_to?, preview?}`: send a direct message. A
  message to a bot can also have `about_document_id`: the Library ID of a page of that bot.
- `PATCH /v1/team/rooms/<room>/directs/<chat>/messages/<id>` with `{text}`: change a message of this Mac's person.
- `DELETE /v1/team/rooms/<room>/directs/<chat>/messages/<id>`: remove a message of this Mac's person.
- `POST /v1/team/rooms/<room>/directs/<chat>/read` with `{first}`: move the read position of the chat.
- `PUT /v1/team/rooms/<room>/directs/<chat>/pin` with `{pinned}`: the person pins or unpins the chat, with the rules
  of the pin of a named chat (TeamChats.team_chat_pin). Its item in `GET /v1/team/rooms` then has `pinned`.
- `PUT /v1/team/rooms/<room>/directs/<chat>/messages/<id>/reaction` with `{emoji}`: the reaction of this Mac's person
  on a message of the chat (team_reactions.py).

A chat with a bot has conversations (docs/team-log.md, "Conversations with an agent"): the routes of messages and
of the read position take an optional `thread` (`main`, `new` for a send, or the ID of a conversation), and
`GET .../threads` and `PUT .../threads/<id>` with `{archived}` list and archive them. Without `thread`, each route
answers as before.

An answer names a chat of two people with `member`, and a chat with a bot with `bot` (the team bot ID). A Mac for a
team only has no person, so it answers 409. The text of a direct message is private, so no log line of this module
has it.
"""
from __future__ import annotations

import hashlib
import json
import math
from secrets import token_hex

from . import team_keys
from .team_messages import GONE_MESSAGE, MAX_PAGE, PAGE, PREVIEW, message_preview, message_text, query_number
from .team_relay import HEX64, MAX_NUMBER, number
from .team_store import (ACTIVE, BOT_DIRECTS_EVENT, DIRECTS_EVENT, entry_id, preview_fields, preview_view,
                         reaction_views)

# The answers of a person's Mac when the member of a chat cannot get a direct message now (rule 2 of the contract).
NOT_HERE = 'This person is not in this team.'
SELF = 'You cannot send a direct message to yourself.'
LEFT = 'This person is no longer in the team.'
BOT_ONLY = 'This Mac runs only agents for the team. Write to its agents in the team chat.'
NOT_YET = 'This person cannot get direct messages yet. Ask them to update the Coconut app.'
NOT_ON = 'Direct messages are not on for this Mac yet. Open the Team screen of the Coconut app, then try again.'
# The answers of a person's Mac when a bot cannot get a direct message now (docs/team-log.md, "Who can write to an
# agent"), and when `about_document_id` does not name a page of the bot of the chat.
BOT_GONE = 'This agent is no longer in the team.'
BOT_SILENT = 'This agent does not answer direct messages now.'
CHOOSE_PAGE = 'Choose a page of this agent in the Library.'
# The answer of a Mac for a team only to each route of this module.
TEAM_ONLY = 'This Mac runs Coconut for a team only, so it has no direct messages.'
# The conversations of a chat with an agent (docs/team-log.md, "Conversations with an agent"). `main` names the original
# conversation in a route and in an answer.
MAIN = 'main'
NO_THREADS = 'Only a chat with an agent has conversations.'
NO_THREAD = 'This conversation is not in the chat.'


def member_id(value) -> bool:
    """True when a value is a member ID: 64 lowercase hex characters."""
    return isinstance(value, str) and HEX64.fullmatch(value) is not None


def thread_field(thread: str | None) -> dict:
    """The field `thread` of an answer to a route with the parameter `thread`, and nothing without it."""
    return {} if thread is None else {'thread': thread or MAIN}


def card_kind(row: dict) -> str | None:
    """`ask` for a question of a card, `answer` for the option that the person chose on a card, else None. The close
    of a card (team_asks.ask_fields) is a plain message: "Handled: <reason>."."""
    return 'ask' if row['ask'] and 'closed' not in json.loads(row['ask']) else 'answer' if row['answer'] else None


class TeamDirects:
    """The routes of the direct messages. Team mixes this class in.

    A chat is (member, bot): the other member and None for a chat of two people, or the member of the `bot` entry and
    the entry ID of that entry for a chat with a bot. Each route finds the chat at its start (_team_direct_chat), and
    then runs one path for both kinds."""

    def _team_direct_route(self, method: str, parts: list[str], data: dict, repeat: str) -> dict:
        """Serve a route under `/v1/team/rooms/<room>/directs/<chat>`. `parts` are the parts after `/v1/team`."""
        from .service_base import ServiceError
        room, chat, rest = parts[1], parts[3], parts[4:]
        routes = {('GET', 'messages'): lambda: self.team_direct_messages(room, chat, data),
                  ('POST', 'messages'): lambda: self.team_direct_send(room, chat, data, repeat),
                  ('PATCH', 'message'): lambda: self.team_direct_edit(room, chat, rest[1], data),
                  ('DELETE', 'message'): lambda: self.team_direct_unsend(room, chat, rest[1]),
                  ('POST', 'read'): lambda: self.team_direct_mark_read(room, chat, data),
                  ('PUT', 'pin'): lambda: self.team_direct_pin(room, chat, data),
                  ('PUT', 'message reaction'): lambda: self.team_direct_react(room, chat, rest[1], data),
                  ('GET', 'threads'): lambda: self.team_direct_threads(room, chat),
                  ('PUT', 'threads item'): lambda: self.team_direct_archive(room, chat, rest[1], data)}
        if len(rest) == 3 and rest[0] == 'messages' and rest[2] == 'reaction':
            shape = 'message reaction'
        else:
            shape = {'messages': 'message', 'threads': 'threads item'}.get(rest[0], '') if len(rest) == 2 else (
                rest[0] if len(rest) == 1 else '')
        route = routes.get((method, shape))
        if route is None:
            raise ServiceError(404, 'This route was not found.')
        if self._team_bot_only:
            raise ServiceError(409, TEAM_ONLY)
        return route()

    def team_direct_messages(self, room_id: str, chat: str, data: dict) -> dict:
        """One page of a direct chat, newest first, as a page of the Team chat. A chat with a member or a bot that left
        keeps its history."""
        member, bot = self._team_direct_chat(room_id, chat)
        before = query_number(data, 'before', None, 1, MAX_NUMBER, 'Use a whole number for before.')
        limit = query_number(data, 'limit', PAGE, 1, MAX_PAGE, f'Ask for 1 to {MAX_PAGE} messages.')
        with self.lock:
            thread = self._team_direct_thread(room_id, member, bot, data.get('thread'))
            room = self.team_store.room(room_id)
            rows = self.team_store.directs(room_id, member, before, limit + 1, bot, thread)
            messages = self._team_direct_views(room, member, bot, rows[:limit], thread is not None)
        older = rows[limit - 1]['first'] if len(rows) > limit else None
        return {'room': room_id, **self._team_direct_key(room_id, member, bot), **thread_field(thread),
                'messages': messages, 'before': older}

    def team_direct_send(self, room_id: str, chat: str, data: dict, repeat: str = '', answer: str | None = None,
                         check=None, by: str | None = None) -> dict:
        """Write a direct message of this Mac's person in a chat, and return it as the chat shows it.

        With an `Idempotency-Key`, the entry ID comes from the room, the device and the key, as for a message of the
        Team chat (TeamMessages.team_send). So a repeat after a write without an answer finds that write and sends no
        second message. In a chat with a bot, `about_document_id` names the page that the message is about.
        `answer` is the option of a question of the agent that the message answers, from its card (team_asks.py), and
        goes into the box. `check` runs under the room lock before a new write, and can refuse it. `by` is the mark of a
        message that the Coconut agent wrote for the person (team_seat), and goes into the box only.
        """
        from .service_base import ServiceError
        from .team import team_errors
        if data.get('files') is not None:
            raise ServiceError(400, 'A direct message cannot have a file yet. Send the file in a team chat.')
        text = message_text(data.get('text'))
        preview = message_preview(data.get('preview'), text)
        reply_to = data.get('reply_to')
        if reply_to is not None and not entry_id(reply_to):
            raise ServiceError(400, GONE_MESSAGE)
        member, bot = self._team_direct_chat(room_id, chat)
        entry = hashlib.sha256(f'{room_id}:direct:{repeat}'.encode()).hexdigest()[:32] if repeat else token_hex(16)
        with team_errors(), self._team_room_lock(room_id):
            room = self._team_writable(room_id)
            with self.lock:
                if bot is not None:
                    # The read of _team_writable can bring the `bot` entry, so the member of the chat comes again from
                    # the store under the lock.
                    member = self.team_store.bot_member(room_id, bot)
                if self.team_store.entry(room_id, entry) is not None:
                    return self._team_direct_answer(room_id, member, bot, entry, 'thread' in data)
                if check is not None:
                    check()
                agreement = self._team_direct_reachable(room, member, bot)
                # A new conversation is the entry ID of its first message. A reply in it can answer a message of
                # another conversation of the chat: "Reply in chat" of a card answers the question there.
                thread = self._team_direct_thread(room_id, member, bot, data.get('thread'), entry)
                if reply_to is not None and not self.team_store.directs_of(room_id, member, [reply_to], bot):
                    raise ServiceError(409, 'The message that you answer is no longer in the chat.')
                page = self._team_direct_page(room, bot, data) if bot is not None else None
            self._team_write_direct(room, entry, member, agreement, {'kind': 'direct'}, text, reply_to, bot, page,
                                    preview=preview, extra={'answer': answer, 'thread': thread or None, 'by': by})
        return self._team_direct_answer(room_id, member, bot, entry, 'thread' in data)

    def team_seat(self, task_id: str, arguments: dict) -> dict:
        """coconut_team_direct: the Coconut agent writes in the person's own chat with an agent of another Mac, or reads
        it (docs/team-log.md, "Coconut in the person's seat"). Only a turn of the Coconut chat that the person started
        can call it. A message starts with "Coconut, for <person>: " and its box has `by`: "coconut". It never answers
        a card: it has no reply_to, and a card closes only on a reply to its question (team_asks.py)."""
        from .coconut_chat import is_coconut
        from .service_base import ServiceError, require_text
        from .team_pages import team_id
        if not isinstance(arguments, dict):
            raise ServiceError(400, 'Send agent, an optional team, an optional thread and an optional text.')
        with self.lock:
            task = self._get('tasks', task_id)
        if not is_coconut(self, task['bot_id']) or any(task.get(name) for name in (
                '_bot_messages', '_agent_mail', '_outside_origin', '_technical_lane')):
            raise ServiceError(403, "Only the Coconut chat writes in the person's chats, when the person asks there.")
        if self._team_bot_only:
            raise ServiceError(409, TEAM_ONLY)
        wanted = require_text(arguments, 'agent', 200).strip().casefold()
        team = str(arguments.get('team') or '').strip().casefold()
        found, names = [], set()
        with self.lock:
            for room in self.team_store.rooms():
                if team and room['name'].casefold() != team:
                    continue
                for bot in self.team_store.bots(room['room']):
                    names.add(f'{bot["name"]} ({room["name"]})')
                    if bot['name'].casefold() == wanted:
                        found.append((room, bot))
        if len(found) != 1:
            raise ServiceError(400, f'Name one agent of another member exactly, with its team when two have its name. '
                                    f'The agents: {", ".join(sorted(names)) or "none"}.')
        room, bot = found[0]
        chat = team_id(room['room'], bot['entry'])
        thread = arguments.get('thread')
        if arguments.get('text') is None:
            page = self.team_direct_messages(room['room'], chat, {'thread': thread or MAIN, 'limit': '10'})
            return {'team': room['name'], 'agent': bot['name'], 'thread': page['thread'],
                    'messages': [{'id': m['id'], 'from': 'you' if m['this_mac'] else bot['name'], 'text': m['text'],
                                  'card': m.get('card'), 'at': m['created_at']} for m in reversed(page['messages'])]}
        with self.lock:
            # A write needs a message that the person typed in this turn: a routine, a resume or a merge has none. A
            # turn that a card resumes keeps the messages of the turn that asked the card, so only one typed after it
            # counts: the answer to a card is not a word to send.
            card = self.db.execute("SELECT json_extract(data,'$.created_at') FROM decisions WHERE id=?",
                                   (task.get('_resume_decision'),)).fetchone()
            asked = any(m['role'] == 'user' and m.get('_human_source_kind') == 'chat' and not m.get('decision_id')
                        and not m.get('merged_chat') and not m.get('_deleted')
                        and (card is None or m['created_at'] > (card[0] or '')) for m in (json.loads(data) for (data,) in
                        self.db.execute('SELECT data FROM messages WHERE id IN (SELECT value FROM json_each(?))',
                                        (json.dumps(task.get('_turn_message_ids') or []),))))
            person = self.team_store.member(room['room'], room['member'])
        if not asked:
            raise ServiceError(403, "Only the Coconut chat writes in the person's chats, when the person asks there.")
        text = f'Coconut, for {person["name"] if person else "the person"}: {message_text(arguments["text"])}'
        repeat = hashlib.sha256(f'{task_id}:{chat}:{thread}:{text}'.encode()).hexdigest()
        sent = self.team_direct_send(room['room'], chat, {'text': text, 'thread': thread or 'new'}, repeat, by='coconut')
        return {'status': 'sent', 'team': room['name'], 'agent': bot['name'], 'thread': sent['thread'],
                'message_id': sent['message']['id'],
                'note': ('Read the answer later with the same agent and this thread, and no text. An agent on an older '
                         'Mac answers in thread main.')}

    def team_direct_edit(self, room_id: str, chat: str, entry: str, data: dict) -> dict:
        """Change the text of a direct message of this Mac's person. The reply, the bot and the page stay. The link
        preview stays only while the new text still contains its `url`. The same text writes nothing.

        As for an edit in the Team chat, the Mac first reads the room to its end, so the store has the time of the
        relay before the edit replaces the write. The new box needs the agreement key of the other member, so a member
        or a bot that can no longer get a direct message answers 409.
        """
        from .team import team_errors
        text = message_text(data.get('text'))
        member, bot = self._team_direct_chat(room_id, chat)
        with team_errors(), self._team_room_lock(room_id):
            while self._team_read(room_id):
                pass
            room, existing, row = self._team_own_direct(room_id, member, bot, entry)
            if row['text'] != text:
                with self.lock:
                    agreement = self._team_direct_reachable(room, member, bot)
                fields = {name: value for name, value in json.loads(existing['payload']).items()
                          if name not in ('rev', 'at', 'box')}
                self._team_write_direct(room, entry, member, agreement, fields, text, row['reply_to'], bot, row['page'],
                                        preview=preview_fields(preview_view(row['preview']), text),
                                        extra={'thread': row['thread'], 'answer': row['answer']})
        return self._team_direct_answer(room_id, member, bot, entry)

    def team_direct_unsend(self, room_id: str, chat: str, entry: str) -> dict:
        """Remove a direct message of this Mac's person with a `delete` entry. A repeat after a delete without an
        answer finds the `delete` entry of this Mac, and gets the same answer without a write."""
        from .team import team_errors
        member, bot = self._team_direct_chat(room_id, chat)
        with team_errors(), self._team_room_lock(room_id):
            room, existing, _ = self._team_own_direct(room_id, member, bot, entry, deleted=True)
            if existing['kind'] != 'delete':
                self._team_write(room, entry, False, {'kind': 'delete'}, tries=2)
        return {'room': room_id, **self._team_direct_key(room_id, member, bot), 'id': entry, 'deleted': True}

    def team_direct_mark_read(self, room_id: str, chat: str, data: dict) -> dict:
        """Move the read position of a direct chat to `first`. It only moves forward, and never past the newest message
        of the chat. A move tells the other devices of the person."""
        from .service_base import ServiceError
        first = data.get('first')
        if not number(first):
            raise ServiceError(400, 'Give the first of the newest message that the person read.')
        member, bot = self._team_direct_chat(room_id, chat)
        key = self._team_direct_key(room_id, member, bot)
        with self.transaction():
            if self.team_store.room(room_id) is None:
                raise ServiceError(404, 'This Mac is not in this team.')
            thread = self._team_direct_thread(room_id, member, bot, data.get('thread'))
            if thread is not None:
                # The read position of one conversation: only its unread count counts here.
                if self.team_store.mark_direct_thread(room_id, member, bot, thread, first):
                    self._event(BOT_DIRECTS_EVENT, {'team': room_id, **key})
                return {'room': room_id, **key, **thread_field(thread),
                        'read': self.team_store.direct_read_position(room_id, member, bot, thread),
                        'unread': self.team_store.direct_thread_unread(room_id, member, bot, thread)}
            if self.team_store.mark_direct_read(room_id, member, first, bot) is not None:
                self._event(DIRECTS_EVENT if bot is None else BOT_DIRECTS_EVENT, {'team': room_id, **key})
            return {'room': room_id, **key, 'read': self.team_store.direct_read_position(room_id, member, bot),
                    'unread': self.team_store.direct_unread(room_id, member, bot)}

    def team_direct_pin(self, room_id: str, chat: str, data: dict) -> dict:
        """Pin or unpin a direct chat of this Mac's person: the chat with a member, or the chat with a bot. The choice
        is the person's, so it stays on this Mac and never goes into the log. The route has the rules of the pin of a
        named chat (TeamChats.team_chat_pin): only a person's Mac has it, and TEAM_EVENT tells the other devices of
        the person. A chat that this Mac knows answers; another value answers 404."""
        from .service_base import ServiceError
        from .team_sync import TEAM_EVENT
        pinned = data.get('pinned')
        if type(pinned) is not bool:
            raise ServiceError(400, 'Supply true or false for pinned.')
        member, bot = self._team_direct_chat(room_id, chat)
        key = self._team_direct_key(room_id, member, bot)
        with self.transaction():
            if self.team_store.room(room_id) is None:
                raise ServiceError(404, 'This Mac is not in this team.')
            if self.team_store.pin_direct(room_id, key.get('bot') or key.get('member'), pinned):
                self._event(TEAM_EVENT, {'team': room_id, **key})
        return {'room': room_id, **key, 'pinned': pinned}

    def team_direct_threads(self, room_id: str, chat: str) -> dict:
        """The conversations of a chat with a bot (docs/team-log.md, "Conversations with an agent"), newest first: each
        one with a message that shows and that the person did not archive since its newest message. The title is the
        first line of the oldest message that shows; the original conversation has none. The last message is the
        newest one that is no question of a card and no answer of a card, while the conversation has one."""
        from .service_base import ServiceError
        member, bot = self._team_direct_chat(room_id, chat)
        if bot is None:
            raise ServiceError(404, NO_THREADS)
        items = []
        with self.lock:
            room = self.team_store.room(room_id)
            for thread, archived in self.team_store.direct_threads(room_id, member, bot) if member else []:
                rows = self.team_store.directs(room_id, member, None, PAGE, bot, thread)
                if not rows or archived is not None and rows[0]['first'] <= archived:
                    continue
                last = next((row for row in rows if not card_kind(row)), rows[0])
                oldest = self.team_store.direct_thread_first(room_id, member, bot, thread) if thread else None
                items.append({'id': thread or MAIN,
                              'title': oldest and (oldest['text'].strip().splitlines() or [''])[0][:PREVIEW],
                              'unread': self.team_store.direct_thread_unread(room_id, member, bot, thread),
                              'last_message': {'first': last['first'], 'this_mac': last['writer'] == room['member'],
                                               'text': last['text'][:PREVIEW], 'created_at': last['created_at'],
                                               'card': card_kind(last)}})
        items.sort(key=lambda item: item['last_message']['first'], reverse=True)
        return {'room': room_id, **self._team_direct_key(room_id, member, bot), 'threads': items}

    def team_direct_archive(self, room_id: str, chat: str, thread: str, data: dict) -> dict:
        """Archive a conversation of a chat with a bot, or show it again. The mark stays on this Mac: the messages stay
        in the log. A new message in the conversation shows it again."""
        from .service_base import ServiceError
        archived = data.get('archived')
        if type(archived) is not bool:
            raise ServiceError(400, 'Supply true or false for archived.')
        member, bot = self._team_direct_chat(room_id, chat)
        key = self._team_direct_key(room_id, member, bot)
        with self.transaction():
            thread = self._team_direct_thread(room_id, member, bot, thread)
            if self.team_store.mark_direct_thread(room_id, member, bot, thread, archived=archived):
                self._event(BOT_DIRECTS_EVENT, {'team': room_id, **key})
        return {'room': room_id, **key, **thread_field(thread), 'archived': archived}

    # Steps

    def _team_direct_thread(self, room_id: str, member: str | None, bot: str | None, value,
                            new: str | None = None) -> str | None:
        """The conversation that a route names: None without the parameter, an empty text for `main` (the original
        conversation), the entry ID `new` of the message that a send writes for `new`, or a conversation of the chat
        that the person started. Another value answers 404. The caller holds the service lock."""
        from .service_base import ServiceError
        if value is None:
            return None
        if bot is None:
            raise ServiceError(404, NO_THREADS)
        if value == 'new' and new is not None:
            return new
        # A chat whose `bot` entry the store never showed has no message, so it has no conversation either.
        if member is None or not (value == MAIN or entry_id(value) and self.team_store.direct_thread_known(
                room_id, member, bot, value)):
            raise ServiceError(404, NO_THREAD)
        return '' if value == MAIN else value

    def _team_direct_chat(self, room_id: str, chat) -> tuple[str | None, str | None]:
        """The chat that a route names, as (member, bot). A member ID is a chat of two people. A team bot ID of this
        room is a chat with that bot, and its member is the member that team_names has for the `bot` entry: None when
        the store never showed the entry, so the chat has no message. Another value answers 404."""
        from .service_base import ServiceError
        from .team_pages import team_ids
        self._team_room(room_id)
        if member_id(chat):
            return chat, None
        ids = team_ids(chat)
        if ids is None or ids[0] != room_id:
            raise ServiceError(404, NOT_HERE)
        with self.lock:
            return self.team_store.bot_member(room_id, ids[1]), ids[1]

    @staticmethod
    def _team_direct_key(room_id: str, member: str | None, bot: str | None) -> dict:
        """The field that names a chat in an answer: `member` for a chat of two people, `bot` (the team bot ID) for a
        chat with a bot."""
        from .team_pages import team_id
        return {'member': member} if bot is None else {'bot': team_id(room_id, bot)}

    @staticmethod
    def _team_can_direct(room: dict, member: dict) -> bool:
        """True when this Mac, which reads direct messages, can send one to the member now (rule 2 of the contract):
        the room is active, and the member is another member of the list now, with `direct`, and not a Mac for a team
        only."""
        return (room['state'] == ACTIVE and member['member'] != room['member'] and bool(member['direct'])
                and not member['bot_only'])

    def _team_direct_reachable(self, room: dict, member: str | None, bot: str | None = None) -> str:
        """The public agreement key of the member of a chat when this Mac can send it a direct message now, else a 409
        with the reason. For a chat with a bot, the store has a valid `bot` entry with `direct`, and its member is
        another member of the list now. The caller holds the service lock."""
        from .service_base import ServiceError
        if bot is not None:
            if not self._team_reads_directs:
                raise ServiceError(409, NOT_ON)
            row = next((row for row in self.team_store.bots(room['room']) if row['entry'] == bot), None)
            if row is None and self.team_store.bot_member(room['room'], bot) == room['member']:
                # A bot of this Mac: a person's Mac never marks its own bot.
                raise ServiceError(409, BOT_SILENT)
            peer = self.team_store.member(room['room'], row['member']) if row else None
            if peer is None:
                raise ServiceError(409, BOT_GONE)
            if not row['direct']:
                raise ServiceError(409, BOT_SILENT)
            return peer['agreement']
        if member == room['member']:
            raise ServiceError(409, SELF)
        if not self._team_reads_directs:
            raise ServiceError(409, NOT_ON)
        row = self.team_store.member(room['room'], member)
        if row is None:
            raise ServiceError(409, LEFT)
        if row['bot_only']:
            raise ServiceError(409, BOT_ONLY)
        if not row['direct']:
            raise ServiceError(409, NOT_YET)
        return row['agreement']

    def _team_direct_page(self, room: dict, bot: str, data: dict) -> str | None:
        """The entry ID of the page that a message to a bot is about, from `about_document_id`, or None without the
        field. The value is the Library ID of a team page of this room that shows now and whose bot is the bot of the
        chat. Each other value answers 409. The caller holds the service lock."""
        from .service_base import ServiceError
        from .team_pages import team_ids
        value = data.get('about_document_id')
        if value is None:
            return None
        ids = team_ids(value)
        page = self._team_shown_page(room['room'], ids[1]) if ids and ids[0] == room['room'] else None
        if page is None or page['bot'] != bot:
            raise ServiceError(409, CHOOSE_PAGE)
        return ids[1]

    def _team_shown_page(self, room_id: str, entry: str) -> dict | None:
        """A team page that the Library of this Mac shows now, by the rules of the Library, or None. The caller holds
        the service lock."""
        from .documents import expired
        page = self.team_store.page(room_id, entry)
        return page if page is not None and not expired(page, self._now()) else None

    def _team_write_direct(self, room: dict, entry: str, member: str, agreement: str, fields: dict, text: str,
                           reply_to: str | None, bot: str | None = None, page: str | None = None,
                           tries: int = 2, preview: dict | None = None, extra: dict | None = None) -> None:
        """Seal the box of a direct message to `member` and write its entry. `fields` are the other fields of the
        payload. A message to a bot names its `bot` entry, and the page that it is about. `preview` is the checked link
        preview of a message of the person. `extra` has the fields of a question (`ask`) or of its answer (`answer`)
        for the box (team_asks.py). The caller holds the lock of the room, and no lock of the service."""
        plaintext = {'to': member, 'text': text}
        for name, value in (('bot', bot), ('reply_to', reply_to), ('page', page), ('preview', preview),
                            *(extra or {}).items()):
            if value is not None:
                plaintext[name] = value
        secrets = team_keys.read(self.root, room['room'])
        box = self.team_helper.seal_direct(room['room'], entry, secrets['agreement_key'], room['member'], member,
                                           agreement, json.dumps(plaintext, ensure_ascii=False,
                                                                 separators=(',', ':')).encode())
        self._team_write(room, entry, False, dict(fields, box=box), tries=tries,
                         direct={'member': member, 'text': text, 'reply_to': reply_to, 'bot': bot, 'page': page,
                                 'preview': preview, **{name: (extra or {}).get(name)
                                                        for name in ('ask', 'thread', 'answer')}})

    def _team_own_direct(self, room_id: str, member: str | None, bot: str | None, entry: str,
                         deleted: bool = False) -> tuple[dict, dict, dict | None]:
        """The room, the entry and the row of a direct message that this Mac's person wrote in a chat. With `deleted`,
        also a `delete` entry of this Mac, without a row. The caller holds the lock of the room."""
        from .service_base import ServiceError
        if not entry_id(entry):
            raise ServiceError(404, GONE_MESSAGE)
        room = self._team_writable(room_id)
        with self.lock:
            existing = self.team_store.entry(room_id, entry)
            row = self.team_store.direct(room_id, entry)
        if deleted and existing and existing['kind'] == 'delete' and existing['member'] == room['member']:
            return room, existing, None
        if (existing is None or existing['kind'] != 'direct' or row is None or row['member'] != member
                or row['bot'] != bot):
            raise ServiceError(404, GONE_MESSAGE)
        if row['writer'] != room['member']:
            raise ServiceError(403, 'You can change only your own messages.')
        return room, existing, row

    def _team_direct_answer(self, room_id: str, member: str | None, bot: str | None, entry: str,
                            threads: bool = False) -> dict:
        from .service_base import ServiceError
        with self.lock:
            room = self.team_store.room(room_id)
            row = self.team_store.direct(room_id, entry) if room else None
            if row is None or row['member'] != member or row['bot'] != bot:
                raise ServiceError(404, GONE_MESSAGE)
            return {'room': room_id, **self._team_direct_key(room_id, member, bot),
                    **(thread_field(row['thread'] or '') if threads else {}),
                    'message': self._team_direct_views(room, member, bot, [row], threads)[0]}

    def _team_direct_views(self, room: dict, member: str | None, bot: str | None, rows: list[dict],
                           threads: bool = False) -> list[dict]:
        """The messages of a direct chat as the app gets them. `reply` quotes the message of the same chat that
        `reply_to` names, or is null when the chat does not show it. One query reads the answered messages of the
        page, and one query its reactions. A message of a chat with a bot also has `page`: null, the ID and the title of
        a page that the Library shows now, or `{"id": null, "title": null}` for a page that no longer shows. The caller
        holds the service lock."""
        from .team_pages import team_id
        answered = self.team_store.directs_of(room['room'], member,
                                              [row['reply_to'] for row in rows if row['reply_to']], bot)
        reactions = self.team_store.reactions_of(room['room'], [row['entry'] for row in rows], member, bot)

        def quote(entry):
            row = answered.get(entry)
            return row and {'id': row['entry'], 'this_mac': row['writer'] == room['member'], 'text': row['text'][:PREVIEW]}

        def about(entry):
            if entry is None:
                return None
            page = self._team_shown_page(room['room'], entry)
            return {'id': team_id(room['room'], entry), 'title': page['title']} if page else {'id': None, 'title': None}
        views = [{'id': row['entry'], 'first': row['first'], 'this_mac': row['writer'] == room['member'],
                  'text': row['text'], 'reply_to': row['reply_to'], 'reply': quote(row['reply_to']),
                  'reactions': reaction_views(reactions.get(row['entry'], []), room['member']),
                  'preview': preview_view(row['preview']),
                  'created_at': row['created_at'], 'edited_at': row['updated_at'] if row['edited'] else None}
                 for row in rows]
        if bot is not None:
            for view, row in zip(views, rows):
                view['page'] = about(row['page'])
                # Only an app that asks for conversations gets their fields, so the answers of today stay the same.
                if threads:
                    view.update(thread=row['thread'] or MAIN, card=card_kind(row))
        return views

    def _team_direct_summary(self, room: dict) -> list[dict]:
        """The direct chats of two people of a room for GET /v1/team/rooms: one item for each chat with a message that
        shows, newest chat first. A chat with a member that left stays. On a person's Mac each item also has `pinned`:
        true when the person pinned the chat (TeamDirects.team_direct_pin), so the app shows it with the pinned
        chats. The caller holds the service lock."""
        pinned = self.team_store.pinned_directs(room['room']) if self._team_has_phones else None
        return [{'member': row['member'], 'member_name': row['member_name'],
                 'unread': self.team_store.direct_unread(room['room'], row['member']),
                 'last_message': {'first': row['first'], 'this_mac': row['writer'] == room['member'],
                                  'text': row['text'][:PREVIEW], 'created_at': row['created_at']},
                 **({'pinned': row['member'] in pinned} if pinned is not None else {})}
                for row in self.team_store.direct_chats(room['room'])]

    def _team_bot_direct_summary(self, room: dict) -> list[dict]:
        """The direct chats with a bot of a room for GET /v1/team/rooms: one item for each chat with a message that
        shows, newest chat first. A chat with a bot that left stays. `member` and `member_name` name the Mac of the
        `bot` entry: a reader does not check that this Mac runs Coconut for a team only. `typing` is the whole number
        of seconds that are left of the typing sign of the bot, or null. A sign shows only while the room is active and
        the member of the bot is in the member list. On a person's Mac each item also has `pinned`: true when the
        person pinned the chat. The caller holds the service lock."""
        from .team_pages import team_id

        pinned = self.team_store.pinned_directs(room['room']) if self._team_has_phones else None

        def typing(row) -> int | None:
            if room['state'] != ACTIVE or self.team_store.member(room['room'], row['member']) is None:
                return None
            seconds = self.team_store.direct_typing_now(room['room'], row['member'], row['bot'])
            return None if seconds is None else math.ceil(seconds)
        return [{'bot': team_id(room['room'], row['bot']), 'bot_name': row['bot_name'], 'member': row['member'],
                 'member_name': row['member_name'],
                 'unread': self.team_store.direct_unread(room['room'], row['member'], row['bot']),
                 'last_message': {'first': row['first'], 'this_mac': row['writer'] == room['member'],
                                  'text': row['text'][:PREVIEW], 'created_at': row['created_at']},
                 'typing': typing(row),
                 **({'pinned': team_id(room['room'], row['bot']) in pinned} if pinned is not None else {})}
                for row in self.team_store.bot_direct_chats(room['room'])]
