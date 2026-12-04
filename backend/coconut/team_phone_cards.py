"""The cards of a phone member of a team-only Mac (team_phones.py): the questions of the agents for that member.

A question of an agent for a phone member (coconut_ask in a turn, or `ask` of POST /v1/gateway/messages, as a blocker
file of the agent sends it) is a direct message of the agent with `ask` in the chat of the member, as for a member with
a Mac (team_turns.question). This Mac keeps no card: the cards of a phone are the open questions of its chats, read at
each state.

- An open question has a title and options, no reply of the member, no newer line of its key, and is less than
  team_asks.ASK_SECONDS old. A close of its key ("Handled: <reason>.") is a newer line, so it ends the card.
- The card names the direct chat of the phone with the agent (`dm-<team bot ID>`), so it waits in the Inbox of the app
  (exact/app.ts). Its ID is the entry of the question, and its revision is 1: an ask again with the key is a new card.
- POST /v1/decisions/<card>/answer writes "Chose: <option>" or the typed reply as a reply of the member to the question
  (TeamPhones._phone_send), and the reply starts the next turn of the agent in that chat.
"""
from __future__ import annotations

import json
import time

from .service_base import ServiceError, digest, instant
from .team_asks import ASK_SECONDS, CHOSE, ask_context, ask_fields, ask_options
from .team_pages import team_id, team_ids

# The questions of the agents of this Mac in the chats of one member, oldest first, without a reply of the member and
# without a newer line of the same key. The last argument is the second of the cutoff (ASK_SECONDS) as text: a time of
# that second or later sorts after it.
OPEN = ("SELECT d.entry, d.bot, d.text, d.ask, d.created_at FROM team_directs d JOIN team_rooms r ON r.room=d.room "
        "WHERE d.room=? AND d.member=? AND d.writer=r.member AND d.ask IS NOT NULL AND d.created_at>=? "
        "AND NOT EXISTS (SELECT 1 FROM team_directs a WHERE a.room=d.room AND a.member=d.member AND a.bot=d.bot "
        "AND a.writer=d.member AND a.reply_to=d.entry) "
        "AND NOT EXISTS (SELECT 1 FROM team_directs n WHERE n.room=d.room AND n.member=d.member AND n.bot=d.bot "
        "AND n.writer=d.writer AND n.first>d.first AND json_extract(d.ask,'$.key') IS NOT NULL "
        "AND json_extract(n.ask,'$.key')=json_extract(d.ask,'$.key')) ORDER BY d.first")
# The first answer of a repeat: the reply of the member to the card with the entry of the Idempotency-Key.
FIRST = 'SELECT answer FROM team_directs WHERE room=? AND entry=? AND writer=? AND reply_to=?'
CLOSED = 'This decision is no longer pending.'
CHANGED = 'This decision changed. Review it before answering.'


class TeamPhoneCards:
    """The part of TeamOnlyService that shows the questions of the agents to a phone member as cards."""

    def _phone_cards(self, room: str, member: str) -> list[dict]:
        """The open cards of the member, as decisions of GET /v1/state. The caller holds the service lock."""
        room_row = self.team_store.room(room)
        names = self._phone_names(room_row) if room_row else {}
        cards = []
        cutoff = time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(time.time() - ASK_SECONDS))
        for entry, share, text, raw, created in self.db.execute(OPEN, (room, member, cutoff)).fetchall():
            ask = ask_fields(json.loads(raw))
            moment = instant(created)
            if (ask is None or 'closed' in ask or share not in names or moment is None
                    or time.time() - moment.timestamp() >= ASK_SECONDS):
                continue
            context = ask_context(text, ask)
            cards.append(dict(
                id=entry, bot_id=f'dm-{team_id(room, share)}', task_id=None, title=ask['title'],
                explanation=f'{names[share]} asks you in {room_row["name"]}.' + (f'\n\n{context}' if context else ''),
                action_type='question', resource='', options=ask_options(ask), recommended_option_id=None,
                status='pending', revision=1, risk='', risk_level=None, created_at=created, updated_at=created,
                inbox_kind='decision'))
        return cards

    def _phone_answer(self, room: str, member: str, card: str, data: dict, repeat: str) -> dict:
        """POST /v1/decisions/<card>/answer: the reply of the member to the question of the card, as a message of the
        member (TeamPhones._phone_send). A repeat with the same Idempotency-Key finds the first write: its entry is
        the one of _phone_send."""
        with self.lock:
            found = next((item for item in self._phone_cards(room, member) if item['id'] == card), None)
            first = self.db.execute(FIRST, (room, digest(f'{room}:phone:{member}:{repeat}')[:32], member, card)
                                    ).fetchone() if repeat else None
        done = dict(id=card, outcome='Your answer is in your chat with the agent.')
        if first is not None:
            return dict(done, status='approved' if first[0] else 'replied', selected_option_label=first[0])
        if found is None:
            raise ServiceError(409, CLOSED)
        from .service import decision_correction
        option = next((item for item in found['options'] if item['id'] == data.get('option_id')), None)
        text = CHOSE.format(label=option['label']) if option else decision_correction(data).strip()
        if not text:
            raise ServiceError(400, 'Choose one of the options, or reply.')

        def still_open():
            # In the transaction of the write: the card is still open, and it is the card that the phone showed.
            current = next((item for item in self._phone_cards(room, member) if item['id'] == card), None)
            if current is None:
                raise ServiceError(409, CLOSED)
            if data.get('revision') != current['revision']:
                raise ServiceError(409, CHANGED)

        share = team_ids(found['bot_id'].removeprefix('dm-'))[1]
        self._phone_send(room, member, share, {'text': text, 'reply_to': card}, repeat,
                         answer=option and option['label'], check=still_open)
        return dict(found, **done, status='approved' if option else 'replied',
                    selected_option_id=option and option['id'], selected_option_label=option and option['label'])
