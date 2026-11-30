"""A card for a named person: the question of a team agent for one member (docs/team-log.md, "A question for a person").

The log has no new kind. The question is a `message` of the agent with the field `ask` (title, options), and
`mentions` names the member. On that member's Mac, the sync turns it into a card of the Inbox (DecisionInbox._lone_card),
which rings the phone as each card does. A tap on an option writes the answer as a reply to the question, "Chose:
<option>", with the field `answer`. That reply starts the next turn of the agent as each reply does. The first answer of
a named member closes the card on each Mac that holds it, and so does a removal of the question. A typed reply on the
card is a plain reply to the question, and it closes the card too.

The agent side is team_turns.Reply.ask. This replaces later the alerts of team_alerts.py and the inbox chat for a
question to a person: both go when the Swift app goes.
"""
from __future__ import annotations

import hashlib
import json
import threading

# The longest title and option of an `ask`, and the most options: the limits of a card.
MAX_ASK = 300
MAX_OPTIONS = 8
# A question older than this, for example in the history that a Mac reads again, makes no card.
ASK_SECONDS = 7 * 86400
CHOSE = 'Chose: {label}'
GONE = 'The question is no longer in the team chat.'
ANSWERED = '{name} answered in the team chat.'
# The open cards of team questions in one room: pending, or dismissed while Undo can bring them back. The partial
# index decisions_team_ask holds them.
PENDING = ("SELECT data FROM decisions WHERE json_extract(data,'$._team_ask.room')=? AND (json_extract(data,'$.status')"
           "='pending' OR json_extract(data,'$.inbox_undo_until') IS NOT NULL)")
# One answer of a card at a time on this Mac, so two devices cannot both post one (answer_team_ask).
ANSWERING = threading.Lock()
INDEX = ("CREATE INDEX IF NOT EXISTS decisions_team_ask ON decisions (json_extract(data,'$._team_ask.room')) "
         "WHERE json_extract(data,'$._team_ask') IS NOT NULL")


def ask_fields(value) -> dict | None:
    """The `ask` of a message payload, or None when it is absent or does not fit: a title and 1 to MAX_OPTIONS
    distinct options, each a text of 1 to MAX_ASK characters. A reader ignores each other key, and a question that
    does not fit stays a plain message."""
    if not isinstance(value, dict):
        return None
    title, options = value.get('title'), value.get('options')
    texts = [title, *(options if isinstance(options, list) else [None])]
    # The type check comes first: a set of the options needs texts.
    if (not 1 <= len(texts) - 1 <= MAX_OPTIONS
            or not all(isinstance(text, str) and text.strip() and len(text) <= MAX_ASK for text in texts)
            or len(set(texts[1:])) != len(texts) - 1):
        return None
    return dict(title=title, options=list(options))


def ask_text(title: str, context: str, options: list[dict]) -> str:
    """The text of a question: what an older Mac shows, and the context of the card. Each option is one line with its
    label and its explanation, if any."""
    lines = '\n'.join(f'- {o["label"]}' + (f': {o["explanation"]}' if o.get('explanation') else '') for o in options)
    return '\n\n'.join(part for part in (title.strip(), context.strip(), lines) if part)


def ask_context(text: str, ask: dict) -> str:
    """The context of a question: its text without the title, and without the options when they have no
    explanation. The card shows the labels as its buttons, and the explanations in its text."""
    body = text.strip().removeprefix(ask['title'].strip())
    return body.strip().removesuffix('\n'.join('- ' + o for o in ask['options'])).strip()


class TeamAsks:
    """The cards of the questions of team agents on a person's Mac. Team mixes this class in."""

    def _team_asks(self, room_id: str, entries: list[str]) -> None:
        """Make a card for each new question that names this Mac's person, then close each pending card of the room
        whose question is gone or has an answer. The sync calls it after a change of the chat. The caller holds the
        transaction."""
        from .decision_inbox import decision_options
        store = self.team_store
        room = store.room(room_id)
        bot = self._agent_fuse_chat() if entries and room else None
        for entry in entries if bot else []:
            message, row = store.message(room_id, entry), store.entry(room_id, entry)
            ask = ask_fields(json.loads(row['payload']).get('ask')) if row else None
            if message is None and ask is not None and row['kind'] == 'message':
                # The `bot` entry or the chat of the question can come on a later page of the log. It waits for them.
                store.asked.setdefault(room_id, []).append(entry)
                continue
            members = [member['member'] for member in store.members(room_id)
                       if message and member['entry'] in json.loads(message['mentions'])]
            if message is None or ask is None or self._team_ask_answer(room_id, message, members) is not None:
                continue
            chat = store.chat(room_id, message['chat']) if message['chat'] else None
            place = room['name'] + (f' · {chat["name"]}' if chat else '')
            context = ask_context(message['text'], ask)
            text = f'{message["bot_name"] or "An agent"} asks you in {place}.' + (f'\n\n{context}' if context else '')
            options = decision_options([dict(id=str(index), label=label) for index, label in enumerate(ask['options'])])
            self._lone_card(bot, ask['title'], text, options, {'type': 'team_ask'},
                            _team_ask=dict(room=room_id, entry=entry, chat=message['chat'], members=members))
        for decision in (json.loads(data) for (data,) in self.db.execute(PENDING, (room_id,)).fetchall()):
            ask = decision['_team_ask']
            message = store.message(room_id, ask['entry'])
            answer = self._team_ask_answer(room_id, message, ask['members']) if message else None
            if message is None or answer is not None:
                name = 'You' if answer == (room or {}).get('member') else (
                    (store.member(room_id, answer) or {}).get('name') or 'A member')
                self._team_ask_close(decision, GONE if message is None else ANSWERED.format(name=name))

    def _team_ask_answer(self, room_id: str, message: dict, members: list[str]) -> str | None:
        """The member of the first answer to a question: a reply of one of the named `members`, or None."""
        row = self.db.execute(f'''SELECT member FROM team_messages WHERE room=? AND chat IS ? AND first>? AND reply_to=?
            AND bot IS NULL AND member IN ({",".join("?" * len(members))}) ORDER BY first LIMIT 1''',
                              (room_id, message['chat'], message['first'], message['entry'], *members)).fetchone()
        return row[0] if row else None

    def _team_ask_close(self, decision: dict, outcome: str) -> None:
        """Close a card whose question ended on another Mac or in the chat. The caller holds the transaction."""
        from .service_base import now
        decision.update(status='resolved', resolution='source_changed', resolved_at=now(), outcome=outcome,
                        revision=decision['revision'] + 1, inbox_undo_until=None)
        self._put('decisions', decision)
        self._event('decision.updated', self._public(decision), decision['bot_id'], decision['task_id'])

    def answer_team_ask(self, decision_id: str, data: dict, device: str, key: str) -> dict:
        """POST /v1/decisions/<id>/answer for the card of a team question. A tap on an option writes "Chose: <option>"
        with `answer`, and a typed reply (`choice` reply with `correction`) writes the reply, each as a reply to the
        question in its chat. The write goes to the relay, so this runs outside the service transaction. A repeat with
        the same key writes no second message (team_send)."""
        with ANSWERING:
            return self._team_ask_answer_once(decision_id, data, device, key)

    def _team_ask_answer_once(self, decision_id: str, data: dict, device: str, key: str) -> dict:
        from .decision_inbox import closed_reason
        from .service import decision_correction
        from .service_base import ServiceError, now
        with self.lock:
            decision = self._get('decisions', decision_id)
            ask = decision.get('_team_ask') or {}
            repeat = f'card:{decision_id}:{device}:{key}' if key else ''
            # The entry ID of team_send: a repeat finds the answer that reached the relay without an answer here.
            sent = bool(repeat) and self.team_store.entry(
                ask['room'], hashlib.sha256(f'{ask["room"]}:{repeat}'.encode()).hexdigest()[:32]) is not None
        if key and decision.get('_team_answer_key') == key:
            return self._public(decision)
        if decision['status'] != 'pending' and not sent:
            raise ServiceError(409, closed_reason(decision, 'This decision is no longer pending.'))
        if data.get('revision') != decision['revision'] and not sent:
            raise ServiceError(409, 'This decision changed. Review it before answering.')
        option = next((item for item in decision['options'] if item['id'] == data.get('option_id')), None)
        if option is None and not (data.get('choice') == 'reply' and decision_correction(data).strip()):
            raise ServiceError(400, 'Choose one of the options, or reply.')
        text = CHOSE.format(label=option['label']) if option else decision_correction(data)
        try:
            self.team_send(ask['room'], {'text': text, 'reply_to': ask['entry'], 'chat': ask['chat']},
                           repeat=repeat, answer=option['label'] if option else None)
        except ServiceError:
            with self.transaction():
                decision = self._get('decisions', decision_id)
                if decision['status'] == 'pending' and self.team_store.message(ask['room'], ask['entry']) is None:
                    self._team_ask_close(decision, GONE)
            raise
        with self.transaction():
            decision = self._get('decisions', decision_id)
            decision.update(status='approved' if option else 'replied', resolution=None, decided_at=now(),
                            decided_by=device, decided_by_name=self._actor_name(device), _team_answer_key=key,
                            selected_option_id=option and option['id'], selected_option_label=option and option['label'],
                            outcome='Your answer is in the team chat.')
            decision['_answers'].append(dict(choice='approve' if option else 'reply', option_id=option and option['id'],
                                              correction=None if option else text, decided_by=device))
            self._put('decisions', decision)
            self._event('decision.updated', self._public(decision), decision['bot_id'], decision['task_id'])
        return self._public(decision)
