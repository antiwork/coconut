"""The blockers of a phone member (team_phones.py): the questions of the agents for that member.

A question of an agent for a phone member (coconut_ask in a turn, or `ask` of POST /v1/gateway/messages, as a blocker
file of the agent sends it) is a direct message of the agent with `ask` in the chat of the member, as for a member with
a Mac (team_turns.question). This Mac keeps no blocker: the blockers of a phone are the open questions of its chats, read at
each state.

- An open question has a title and options, no choice of the member (a reply with `answer`), no newer line of its key,
  and is less than team_asks.ASK_SECONDS old. A reply in words alone leaves it open, so the member can reply again or
  choose later. A close of its key ("Handled: <reason>.") is a newer line, so it ends the blocker.
- The blocker names the direct chat of the phone with the agent (`dm-<team agent ID>`), so it waits in the Inbox of the app
  (exact/app.ts). Its ID is the entry of the question, and its revision is 1: an ask again with the key is a new blocker.
- POST /v1/decisions/<card>/answer writes "Chose: <option>" or the typed reply as a reply of the member to the question
  (TeamPhones._phone_send), in the conversation of the blocker (TeamPhones._phone_blocker_thread), and the reply starts
  the next turn of the agent in that conversation.
- A phone member linked to a member of the log (`of`, team_phones.phone_pairing) also has the open keyed questions of
  that member, with their own entry: one record for each blocker. Its answer goes into the chat of the phone first,
  with its trigger, and the quote of its turn names the key of the blocker. After a choice the phone no longer shows the
  blocker, and the choice closes the blocker for that member through the log ("Handled: Answered on the phone."), under the lock of the
  space and only while the question is still open there (_phone_blocker_close). So the blocker of the member's Mac resolves.
  A close that does not reach the relay answers 503, and a repeat of the answer sends it again. An answer of the
  member's Mac that was on its way gets the rule STALE_CLOSED in its turn (team_turns.py).
"""
from __future__ import annotations

import json
import logging
import time

from .service_base import ServiceError, digest, instant
from .team_asks import ASK_SECONDS, CHOSE, HIDDEN, ask_context, ask_fields, ask_labels, ask_options, decision_correction
from .team_directs import MAIN
from .team_pages import team_id, team_ids
from .team_store import CHOICE
from .team_turns import KEY_LINE, REASSIGNED, SAID

log = logging.getLogger(__name__)

# The questions of the agents of this Mac in the chats of one member, oldest first, without a choice of the member and
# without a newer line of the same key. A reply in words alone leaves the question open (CHOICE). The last
# argument is the second of the cutoff (ASK_SECONDS) as text: a time of that second or later sorts after it.
OPEN = ("SELECT d.entry, d.bot, d.text, d.ask, d.created_at FROM team_directs d JOIN team_rooms r ON r.room=d.room "
        "WHERE d.room=? AND d.member=? AND d.writer=r.member AND d.ask IS NOT NULL AND d.created_at>=? "
        "AND NOT EXISTS (SELECT 1 FROM team_directs a WHERE a.room=d.room AND a.member=d.member AND a.bot=d.bot "
        f"AND a.writer=d.member AND a.reply_to=d.entry AND {CHOICE}) "
        "AND NOT EXISTS (SELECT 1 FROM team_directs n WHERE n.room=d.room AND n.member=d.member AND n.bot=d.bot "
        "AND n.writer=d.writer AND n.first>d.first AND json_extract(d.ask,'$.key') IS NOT NULL "
        "AND json_extract(n.ask,'$.key')=json_extract(d.ask,'$.key')) ORDER BY d.first")
# An answer to a blocker: its option, its agent and its conversation. FIRST is the first answer of a repeat: the reply of
# the member to the blocker with the entry of the Idempotency-Key.
SENT = 'SELECT answer, bot, thread FROM team_directs WHERE room=? AND entry=?'
FIRST = f'{SENT} AND writer=? AND reply_to=?'
# The choice of this phone for a blocker of its member of the log (`of`), with the question: a send again of that choice
# with a new key closes that blocker.
MINE = ('SELECT a.answer, a.bot, a.thread, q.ask FROM team_directs a JOIN team_directs q ON q.room=a.room AND '
        f'q.entry=a.reply_to WHERE a.room=? AND a.writer=? AND a.reply_to=? AND q.member=? AND {CHOICE}')
# A choice of any phone linked to a member of the log for a blocker of that member: the space, the member and the blocker.
ANSWERED = ('SELECT 1 FROM team_directs a JOIN team_phones p ON p.room=a.room AND p.member=a.writer '
            f'WHERE a.room=? AND p.of=? AND a.reply_to=? AND {CHOICE}')
CLOSED = 'This decision is no longer pending.'
CHANGED = 'This decision changed. Review it before answering.'
ON_PHONE = 'Answered on the phone'
NOT_CLOSED = 'Your answer is in the chat. The card on the Mac of the member did not close yet. Send the answer again.'


def ask_cutoff() -> str:
    """The second of the cutoff of an open question (ASK_SECONDS) as text, for OPEN."""
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(time.time() - ASK_SECONDS))


class Closed(Exception):
    """The blocker of the member of the log closed before the close of a linked phone (_phone_blocker_close)."""


def linked_card(ask: dict) -> bool:
    """True when a linked phone shows this question of its member of the log: a keyed question, which a close can end
    there, without a task, which runs only on the Mac of that member."""
    return 'key' in ask and 'closed' not in ask and not ask.get('tasks')


class TeamPhoneCards:
    """The part of Service that shows the questions of the agents to a phone member as blockers."""

    def _phone_cards(self, space: str, member: str) -> list[dict]:
        """The open blockers of the member, as blockers of GET /v1/state. The caller holds the service lock."""
        room_row = self.team_store.room(space)
        names = self._phone_names(room_row) if room_row else {}
        blockers = []
        cutoff = ask_cutoff()
        # The blockers of the member of the log of a linked phone (linked_card) that the phone did not answer, while that
        # member is in the space.
        of = self._team_phone_of(space, member)
        of = of if of and self.team_store.member(space, of) else None
        rows = [(False, *row) for row in self.db.execute(OPEN, (space, member, cutoff))] + (
            [(True, *row) for row in self.db.execute(OPEN, (space, of, cutoff))] if of else [])
        for linked, entry, share, text, raw, created in rows:
            ask = ask_fields(json.loads(raw))
            moment = instant(created)
            if (ask is None or 'closed' in ask or share not in names or moment is None
                    or linked and (not linked_card(ask) or self.db.execute(ANSWERED, (space, of, entry)).fetchone())
                    or time.time() - moment.timestamp() >= ASK_SECONDS):
                continue
            context = ask_context(text, ask)
            blockers.append(dict(
                id=entry, bot_id=f'dm-{team_id(space, share)}', task_id=None, title=ask['title'], **ask_labels(ask),
                explanation=f'{names[share]} asks you in {room_row["name"]}.' + (f'\n\n{context}' if context else ''),
                action_type='question', resource='', options=ask_options(ask), recommended_option_id=None,
                status='pending', revision=1, risk='', risk_level=None, created_at=created, updated_at=created,
                inbox_kind='decision'))
        return blockers

    def _phone_answer(self, space: str, member: str, blocker: str, data: dict, repeat: str) -> dict:
        """POST /v1/decisions/<card>/answer: the reply of the member to the question of the blocker, as a message of the
        member (TeamPhones._phone_send). A repeat with the same Idempotency-Key finds the first write: its entry is
        the one of _phone_send, and sends the close of a linked blocker again (_phone_blocker_close)."""
        with self.lock:
            found = next((item for item in self._phone_cards(space, member) if item['id'] == blocker), None)
            first = self.db.execute(FIRST, (space, digest(f'{space}:phone:{member}:{repeat}')[:32], member, blocker)
                                    ).fetchone() if repeat else None
            mine = None if found else self.db.execute(MINE, (space, member, blocker, self._team_phone_of(space, member))
                                                      ).fetchone()
        # Only a send again of the same choice finds it: words or another option get 409.
        if mine and {o['id']: o['label'] for o in ask_options(json.loads(mine[3]))}.get(data.get('option_id')) != mine[0]:
            mine = None
        first, option = first or mine, None
        if first is None:
            if found is None:
                raise ServiceError(409, CLOSED)
            option = next((item for item in found['options'] if item['id'] == data.get('option_id')), None)
            text = CHOSE.format(label=option['label']) if option else decision_correction(data).strip()
            if not text:
                raise ServiceError(400, 'Choose one of the options, or reply.')
            share = team_ids(found['bot_id'].removeprefix('dm-'))[1]
            check = self._phone_blocker_check(space, member, blocker, data.get('revision'))
            sent = self._phone_send(space, member, share, {'text': text, 'reply_to': blocker}, repeat,
                                    answer=option and option['label'], check=check)
            with self.lock:
                first = self.db.execute(SENT, (space, sent['message']['id'])).fetchone()
        # Only a choice ends the blocker: after a reply in words it stays `pending`, and a later choice is taken. The
        # answer names the conversation that holds the reply (`bot_id` and `thread`), so the app opens it.
        if first[0]:
            self._phone_blocker_close(space, member, blocker)
        return dict(found or {}, id=blocker, outcome='Your answer is in your chat with the agent.',
                    status='approved' if first[0] else 'pending', selected_option_id=option and option['id'],
                    selected_option_label=first[0], bot_id=f'dm-{team_id(space, first[1])}', thread=first[2] or MAIN)

    def _phone_reply(self, space: str, member: str, share: str, data: dict, repeat: str) -> dict:
        """POST .../messages. A quote of an open blocker ("Reply in chat" of the app) is a reply in words to that blocker,
        as a reply of _phone_answer: the write checks that the blocker is still open (_phone_blocker_check), and the
        blocker stays open, also on the Mac of the member of the log of a linked phone."""
        blocker = data.get('reply_to')
        with self.lock:
            answers = any(item['id'] == blocker and item['bot_id'] == f'dm-{team_id(space, share)}'
                          for item in self._phone_cards(space, member))
        return self._phone_send(space, member, share, data, repeat,
                                check=self._phone_blocker_check(space, member, blocker) if answers else None)

    def _phone_blocker_check(self, space: str, member: str, blocker: str, revision=1):
        """The check of an answer to an open blocker, which _phone_send runs in the transaction of the write: the blocker is
        still open, and it is the blocker that the phone showed."""
        def still_open():
            current = next((item for item in self._phone_cards(space, member) if item['id'] == blocker), None)
            if current is None:
                raise ServiceError(409, CLOSED)
            if revision != current['revision']:
                raise ServiceError(409, CHANGED)
        return still_open

    def _phone_blocker_close(self, space: str, member: str, blocker: str) -> None:
        """After the answer of a linked phone to a blocker of its member of the log is kept: close that blocker through the
        log ("Handled: Answered on the phone."), under the lock of the space and only while it is still open there.
        The entry ID of the close comes from the blocker, so a repeat writes it once. Nothing for any other message."""
        from .team_turns import SAY_FAILED
        with self.lock:
            of = self._team_phone_of(space, member)
            row = self.db.execute('SELECT member, thread, ask, bot FROM team_directs WHERE room=? AND entry=? '
                                  'AND ask IS NOT NULL', (space, blocker)).fetchone()
            ask = ask_fields(json.loads(row[2])) if row else None
            agents = [agent for agent, entry in self.team_store.answering(space) if row and entry == row[3]]
        if of is None or not ask or row[0] != of or not linked_card(ask) or not agents:
            return

        def open_there(refresh):
            with self.lock:
                if not any(entry == blocker for entry, *_ in self.db.execute(OPEN, (space, of, ask_cutoff()))):
                    raise Closed
        try:
            said = self._team_say(space, agents[0], blocker, 'phone', f'Handled: {ON_PHONE}.', request=False, direct=of,
                                  ask={'key': ask['key'], 'closed': ON_PHONE}, thread=row[1], check=open_there)
        except Closed:
            return
        if said == SAY_FAILED:
            raise ServiceError(503, NOT_CLOSED)

    def _blocker_is_new(self, space: str, entry: str, ask: dict) -> bool:
        """True for a keyed question that the log does not have yet: only a first write reassigns, not a repeat."""
        if 'key' not in ask or 'closed' in ask:
            return False
        with self.lock:
            return self.db.execute('SELECT 1 FROM team_directs WHERE room=? AND entry=?', (space, entry)).fetchone() is None

    def _card_reassign(self, space: str, agent: str, entry: str, member: str, ask: dict) -> None:
        """After an agent asked `member` with a key (entry `entry`; docs/blockers.md, "Reassign"): close each open
        question with that key of the same agent for another person of the space, "Handled: Reassigned to <name>.",
        through the same close as a close of the agent (team_turns.close_card). Phone members with the same `of`, and
        a phone with its member of the log, are one person: that person closes nothing. Only a question older than this
        one closes (time, then entry ID), so two asks of one key at the same moment never close each other. An expired
        blocker of a phone (not of a Mac: that Mac checks the real blocker) and a question that its member answered stay: the close checks the answer inside the write, after a
        read of the relay for a member of the log, and an answer that comes later gets STALE_CLOSED in its turn. A failed
        close is logged: the question of the other member stays open, and the agent can close it."""
        from .team_sync import ROOM_ERRORS
        key = ask['key']
        with self.lock:
            share = dict(self.team_store.answering(space)).get(agent)
            new = self.db.execute('SELECT created_at FROM team_directs WHERE room=? AND entry=?', (space, entry)).fetchone()
            if share is None or new is None:
                return
            person = self._team_person(space, member)
            one = self._team_phone_of(space, member) or member
            phones = {p['member'] for p in self._team_phone_members(space)}
            others = [other for (other,) in self.db.execute(
                "SELECT DISTINCT d.member FROM team_directs d JOIN team_rooms r ON r.room=d.room WHERE d.room=? AND "
                "d.bot=? AND d.writer=r.member AND json_extract(d.ask,'$.key')=? AND d.member!=?",
                (space, share, key, member)) if (self._team_phone_of(space, other) or other) != one]
        # The name comes from a profile of another Mac: one printable line without hiding characters (team_asks.HIDDEN).
        name = person['name'] if person and person['name'].isprintable() and not HIDDEN.search(person['name']) \
            else 'another member'
        reason = REASSIGNED.format(name=name)
        for other in others:
            with self.lock:
                last = self.db.execute(KEY_LINE, (space, share, key, other)).fetchone()
                at = last and self.db.execute('SELECT created_at FROM team_directs WHERE room=? AND entry=?',
                                              (space, last[3])).fetchone()[0]
            moment = at and instant(at)
            if (not last or 'closed' in json.loads(last[2]) or last[4] or moment is None
                    or other in phones and time.time() - moment.timestamp() >= ASK_SECONDS
                    or (instant(at), last[3]) >= (instant(new[0]), entry)):
                continue

            def open_still(refresh=False, last=last, other=other):
                if refresh and other not in phones:
                    # The Mac of the member can have answered: read the relay once more before the close.
                    try:
                        self._team_read(space)
                    except ROOM_ERRORS:
                        log.warning('coconut.team_phone_cards room %s: the read before the close of the card %s failed.',
                                    space[:8], last[3])
                        raise ServiceError(503, 'The log did not answer.')
                with self.lock:
                    line = self.db.execute(KEY_LINE, (space, share, key, other)).fetchone()
                    # A phone linked to the member can have answered under its own ID (ANSWERED).
                    phone = self.team_phones and self.db.execute(ANSWERED, (space, other, last[3])).fetchone()
                if not line or line[3] != last[3] or line[4] or phone:
                    raise ServiceError(409, 'The blocker of this key changed.')
            try:
                result = self._team_say(space, agent, entry, f'reassign:{other}', f'Handled: {reason}.', request=False,
                                        direct=other, ask={'key': key, 'closed': reason}, thread=last[1],
                                        check=open_still)
            except ServiceError:
                continue
            if result != SAID:
                log.warning('coconut.team_phone_cards room %s: the card %s did not close on a reassign (%s).',
                            space[:8], last[3], result)
