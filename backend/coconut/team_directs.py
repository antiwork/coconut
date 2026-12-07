"""Direct messages between a member and an agent of this Mac (docs/team-log.md, "Direct chat with an agent").

A direct message is a `direct` entry of the log. Its text is in a box that only the writer and the member that the
message is for can open: the pair key of the two Macs seals it a second time. The other members store the entry and
show nothing. Each Mac keeps its direct chats in `team_directs` (team_store.py). A message of a chat with an agent names
the `bot` entry of the agent in its box. An agent of this Mac writes its messages with _team_write_direct (team_turns.py),
and the phone of a member reads its chat through _team_direct_views (team_phones.py).

No person uses Coconut on this Mac, so the routes under `/v1/team/rooms/<room>/directs/<chat>` answer 409 with
TEAM_ONLY (team.py). A space has no chat of two people since 2026-12-04: team.py answers 410 to a route with a member
ID, and only the history of such a chat stays in the store. The text of a direct message is private, so no log line of
this module has it.
"""
from __future__ import annotations

import json

from . import team_keys
from .team_messages import PREVIEW
from .team_relay import HEX64
from .team_store import preview_view, reaction_views

# The answers when an agent cannot get a direct message now (docs/team-log.md, "Who can write to an agent"), and when
# `about_document_id` does not name a page of the agent of the chat.
BOT_SILENT = 'This agent does not answer direct messages now.'
CHOOSE_PAGE = 'Choose a page of this agent in the Library.'
# The answer of this Mac to each route of a direct chat.
TEAM_ONLY = 'No person uses Coconut on this Mac, so it has no direct messages.'
# The conversations of a chat with an agent (docs/team-log.md, "Conversations with an agent"). `main` names the original
# conversation in a route and in an answer.
MAIN = 'main'
NO_THREAD = 'This conversation is not in the chat.'


def member_id(value) -> bool:
    """True when a value is a member ID: 64 lowercase hex characters."""
    return isinstance(value, str) and HEX64.fullmatch(value) is not None


def thread_field(thread: str | None) -> dict:
    """The field `thread` of an answer to a route with the parameter `thread`, and nothing without it."""
    return {} if thread is None else {'thread': thread or MAIN}


def card_kind(row: dict) -> str | None:
    """`ask` for a question of a blocker, `answer` for the option that the person chose on a blocker, else None. The close
    of a blocker (team_asks.ask_fields) is a plain message: "Handled: <reason>."."""
    return 'ask' if row['ask'] and 'closed' not in json.loads(row['ask']) else 'answer' if row['answer'] else None


class TeamDirects:
    """The write and the views of a direct message. Team mixes this class in."""

    def _team_shown_page(self, room_id: str, entry: str) -> dict | None:
        """A space page that the Library of this Mac shows now, by the rules of the Library, or None. The caller holds
        the service lock."""
        from .documents import expired
        page = self.team_store.page(room_id, entry)
        return page if page is not None and not expired(page, self._now()) else None

    def _team_write_direct(self, space: dict, entry: str, member: str, agreement: str, fields: dict, text: str,
                           reply_to: str | None, agent: str | None = None, page: str | None = None,
                           tries: int = 2, preview: dict | None = None, extra: dict | None = None) -> None:
        """Seal the box of a direct message to `member` and write its entry. `fields` are the other fields of the
        payload. A message to an agent names its `bot` entry, and the page that it is about. `preview` is the checked link
        preview of a message of the person. `extra` has the fields of a question (`ask`) or of its answer (`answer`)
        for the box (team_asks.py). The caller holds the lock of the space, and no lock of the service."""
        plaintext = {'to': member, 'text': text}
        for name, value in (('bot', agent), ('reply_to', reply_to), ('page', page), ('preview', preview),
                            *(extra or {}).items()):
            if value is not None:
                plaintext[name] = value
        secrets = team_keys.read(self.root, space['room'])
        box = self.team_helper.seal_direct(space['room'], entry, secrets['agreement_key'], space['member'], member,
                                           agreement, json.dumps(plaintext, ensure_ascii=False,
                                                                 separators=(',', ':')).encode())
        self._team_write(space, entry, False, dict(fields, box=box), tries=tries,
                         direct={'member': member, 'text': text, 'reply_to': reply_to, 'bot': agent, 'page': page,
                                 'preview': preview, **{name: (extra or {}).get(name)
                                                        for name in ('ask', 'thread', 'answer')}})

    def _team_direct_views(self, space: dict, member: str | None, agent: str | None, rows: list[dict],
                           threads: bool = False) -> list[dict]:
        """The messages of a direct chat as the app gets them. `reply` quotes the message of the same chat that
        `reply_to` names, or is null when the chat does not show it. One query reads the answered messages of the
        page, and one query its reactions. A message of a chat with an agent also has `page`: null, the ID and the title of
        a page that the Library shows now, or `{"id": null, "title": null}` for a page that no longer shows. The caller
        holds the service lock."""
        from .team_pages import team_id
        answered = self.team_store.directs_of(space['room'], member,
                                              [row['reply_to'] for row in rows if row['reply_to']], agent)
        reactions = self.team_store.reactions_of(space['room'], [row['entry'] for row in rows], member, agent)

        def quote(entry):
            row = answered.get(entry)
            return row and {'id': row['entry'], 'this_mac': row['writer'] == space['member'], 'text': row['text'][:PREVIEW]}

        def about(entry):
            if entry is None:
                return None
            page = self._team_shown_page(space['room'], entry)
            return {'id': team_id(space['room'], entry), 'title': page['title']} if page else {'id': None, 'title': None}
        views = [{'id': row['entry'], 'first': row['first'], 'this_mac': row['writer'] == space['member'],
                  'text': row['text'], 'reply_to': row['reply_to'], 'reply': quote(row['reply_to']),
                  'reactions': reaction_views(reactions.get(row['entry'], []), space['member']),
                  'preview': preview_view(row['preview']),
                  'created_at': row['created_at'], 'edited_at': row['updated_at'] if row['edited'] else None}
                 for row in rows]
        if agent is not None:
            for view, row in zip(views, rows):
                view['page'] = about(row['page'])
                # Only an app that asks for conversations gets their fields, so the answers of today stay the same.
                if threads:
                    view.update(thread=row['thread'] or MAIN, card=card_kind(row))
        return views
