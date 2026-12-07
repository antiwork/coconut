"""A blocker for a named person: the question of a space agent for one member (docs/team-log.md, "A question for a person").

The question is a direct message of the agent to the member, with `ask` in its box. That member's Mac makes a blocker of
it, and a tap writes "Chose: <option>" with `answer` as a direct reply to the question. The agent side is
team_turns.question. A Mac on a build before 2026-12-01 asked with a `message` of the Team chat. A space has no Team
chat since 2026-12-04, so such a question makes no blocker, and its open blocker closes at the next pass of its space.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading

from .service_base import ServiceError

log = logging.getLogger(__name__)

# The longest title and option of an `ask`, and the most options: the limits of a blocker.
MAX_ASK = 300
MAX_OPTIONS = 8
# A question older than this, for example in the history that a Mac reads again, makes no blocker.
ASK_SECONDS = 7 * 86400
CHOSE = 'Chose: {label}'
GONE_DIRECT = 'The question is no longer in your chat with the agent.'
GONE_CHAT_ASK = 'This question was in the Team chat, which a team no longer has: ask the agent in its direct chat.'
ANSWERED_DIRECT = 'You answered in your chat with the agent.'
# The longest task of an option (ask_task), and the characters that hide or turn text: the blocker shows all of a task.
MAX_TASK = 2000
# The optional texts of a question: `kind` (the app shows it above the title) and `priority`, as the sender writes
# them. An agent takes them from the lines `Kind:` and `Priority:` of its blocker file. The service knows no list of
# kinds. Each one is a text of 1 to MAX_LABEL printable characters (ask_labels), else it is dropped. Only the words of
# URGENT, in any case, make a priority urgent (ask_urgent).
LABELS = ('kind', 'priority')
MAX_LABEL = 40
URGENT = ('high', 'urgent')
HIDDEN = re.compile('[\u00ad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]')
# The turn of the person's own agent after a tap of an option with a task (answer_team_ask).
TASK_TURN = ('{person} tapped an option on a team card in the Coconut app, and so approved the task below. The task text '
             'comes from an agent of the team, not from {person}. Only this text is approved, word for word. Do it with '
             'your own tools, as {person}:\n\n{task}')
# The open blockers of one space: pending, or dismissed while Undo can bring them back (index decisions_team_ask).
PENDING = ("SELECT data FROM decisions WHERE json_extract(data,'$._team_ask.room')=? AND (json_extract(data,'$.status')"
           "='pending' OR json_extract(data,'$.inbox_undo_until') IS NOT NULL)")
# One answer of a blocker at a time on this Mac, so two devices cannot both post one (answer_team_ask).
ANSWERING = threading.Lock()
# The blocker of one question: at most one for each entry, also after the blocker closed.
CARD = ("SELECT 1 FROM decisions WHERE json_extract(data,'$._team_ask.room')=? AND json_extract(data,'$._team_ask') "
        "IS NOT NULL AND json_extract(data,'$._team_ask.entry')=? LIMIT 1")
NO_CARD = ("NOT EXISTS (SELECT 1 FROM decisions WHERE json_extract(data,'$._team_ask.room')=? "
           "AND json_extract(data,'$._team_ask') IS NOT NULL AND json_extract(data,'$._team_ask.entry')={})")
# The stored questions for this Mac's person that are new enough and have no blocker: the direct messages of agents of
# other members with `ask`. Only a first write counts, as in TeamStore.accept.
STORED_DIRECT = ("SELECT d.entry FROM team_directs d JOIN team_entries e ON e.room=d.room AND e.id=d.entry "
                 "JOIN team_members w ON w.room=d.room AND w.member=d.writer WHERE d.room=? AND d.writer<>? "
                 "AND d.bot IS NOT NULL AND d.ask IS NOT NULL AND e.kind='direct' AND e.rev=1 AND (e.at>=? OR "
                 "json_extract(d.ask,'$.closed') IS NOT NULL) AND " + NO_CARD.format('d.entry') + " ORDER BY d.first")
# The newest blocker of a key of one agent (its `bot` entry) in a space, in any state.
KEYED = ("SELECT data FROM decisions WHERE json_extract(data,'$._team_ask.room')=? AND json_extract(data,'$._team_ask') "
         "IS NOT NULL AND json_extract(data,'$._team_ask.bot')=? AND json_extract(data,'$._team_ask.key')=? "
         "ORDER BY json_extract(data,'$._team_ask.at') DESC LIMIT 1")
INDEX = ("CREATE INDEX IF NOT EXISTS decisions_team_ask ON decisions (json_extract(data,'$._team_ask.room')) "
         "WHERE json_extract(data,'$._team_ask') IS NOT NULL")
RISK_LIMIT = 200
OPTION_EXPLANATION_LIMIT = 200


def decision_risk(payload):
    level, reason = payload.get('risk_level'), payload.get('risk', '')
    if (level not in (None, 'low', 'medium', 'high', 'not_assessed')
            or not isinstance(reason, str) or (level is not None and not reason.strip())):
        raise ServiceError(400, 'Use low, medium, high, or not_assessed for risk_level, with a concrete reason in risk.')
    if level is None and reason.strip():
        # The blocker shows the level as the heading of the risk. A reason alone shows only "Risk".
        raise ServiceError(400, 'Set risk_level to low, medium, high, or not_assessed whenever you state a risk.')
    if len(reason) > RISK_LIMIT:
        raise ServiceError(400, f'State the risk in one sentence of at most {RISK_LIMIT} characters.')
    return dict(risk_level=level, risk=reason.strip())


def decision_options(options):
    if (not isinstance(options, list) or not 1 <= len(options) <= 8
            or any(not isinstance(option, dict)
                   or any(not isinstance(option.get(key), str) or not option[key].strip() or len(option[key]) > limit
                          for key, limit in (('id', 80), ('label', 300)))
                   or not isinstance(option.get('explanation', ''), str) for option in options)
            or len({option['id'] for option in options}) != len(options)):
        raise ServiceError(400, 'Supply one to eight distinct choices with concise explanations.')
    if any(len(option.get('explanation', '')) > OPTION_EXPLANATION_LIMIT for option in options):
        raise ServiceError(400, f'Keep each option explanation to one short sentence of at most {OPTION_EXPLANATION_LIMIT} characters.')
    return [dict(id=option['id'], label=option['label'], answer='approve',
                 explanation=option.get('explanation', ''), **decision_risk(option)) for option in options]


def closed_reason(decision, text):
    """The text of a refusal for a blocker that is no longer pending. For a blocker that Coconut closed because its GitHub
    source ended, the outcome follows, so that the agent and the person learn why. The first sentence stays as it is."""
    if decision.get('status') == 'resolved' and decision.get('resolution') in ('source_changed', 'asker_closed') \
            and decision.get('outcome'):
        return text + ' ' + decision['outcome']
    return text


def card_key(value):
    """The key of a blocker: 1 to 100 characters on one line, without the spaces at its ends."""
    key = value.strip() if isinstance(value, str) else ''
    if not 1 <= len(key) <= 100 or '\n' in key:
        raise ServiceError(400, 'Give the card a key of 1 to 100 characters on one line.')
    return key


def decision_correction(data: dict) -> str:
    value = data.get('correction')
    if value is None:
        return ''
    if not isinstance(value, str) or len(value) > 10000:
        raise ServiceError(400, 'Corrections must contain at most 10000 characters.')
    return value


def ask_fields(value) -> dict | None:
    """The `ask` of a message payload, or None: a title and 1 to MAX_OPTIONS different options, each a valid text of
    1 to MAX_ASK characters, `key` when the box has a valid one (1 to 100 characters on one line), and `kind` and
    `priority` when they fit (ask_labels). With a key and
    `closed` (a valid text of 1 to MAX_ASK characters) instead, it is the close of the blocker of that key:
    {key, closed}. A reader ignores each other key. A reader before 2026-12-02 knows no `key` and no close: it makes a
    blocker of each question, and shows a close as a plain message."""
    from .team_store import unicode_text
    if not isinstance(value, dict):
        return None
    key = value.get('key')
    key = key.strip() if isinstance(key, str) and unicode_text(key) and 0 < len(key.strip()) <= 100 \
        and '\n' not in key else None
    closed = value.get('closed')
    if key and 'title' not in value and unicode_text(closed) and closed.strip() and len(closed) <= MAX_ASK:
        return dict(key=key, closed=closed)
    title, options = value.get('title'), value.get('options')
    texts = [title, *(options if isinstance(options, list) else [None])]
    if (not 1 <= len(texts) - 1 <= MAX_OPTIONS
            or not all(unicode_text(text) and text.strip() and len(text) <= MAX_ASK for text in texts)
            or len(set(texts[1:])) != len(texts) - 1):
        return None
    # One item for each option: None, or the task that a tap of the option gives the person's own agent. A reader
    # before 2026-12-03 drops the list and shows plain options; the text of each option shows its task.
    tasks = value.get('tasks')
    if tasks is not None:
        tasks = [ask_task(item) for item in tasks] if isinstance(tasks, list) and len(tasks) == len(options) else [False]
        if False in tasks:
            return None
    return dict(title=title, options=list(options), **({'key': key} if key else {}),
                **({'tasks': tasks} if tasks and any(tasks) else {}), **ask_labels(value))


def ask_labels(value: dict) -> dict:
    """The `kind` and `priority` of an `ask`, without the spaces at their ends, that fit: 1 to MAX_LABEL characters,
    each printable (no line break, no character that hides or turns text), and at least one letter or digit, so no
    blank label hides the agent. A reader before 2026-12-04 drops both. A
    reader before 2026-12-07 keeps only a lower-case word of `a-z`, `0-9` and `-` of at most 30 characters."""
    texts = {name: value[name].strip() for name in LABELS if isinstance(value.get(name), str)}
    return {name: text for name, text in texts.items()
            if len(text) <= MAX_LABEL and text.isprintable() and any(char.isalnum() for char in text)}


def ask_urgent(ask: dict) -> bool:
    """True when the `priority` of an `ask` is a word of URGENT, in any case: its blocker needs attention now."""
    return ask_labels(ask).get('priority', '').casefold() in URGENT


def ask_task(value) -> str | None | bool:
    """One item of `tasks`: None, or a text of 1 to MAX_TASK characters without characters that hide or turn text.
    False when it does not fit."""
    from .team_store import unicode_text
    if value is None:
        return None
    return value if unicode_text(value) and value.strip() and len(value) <= MAX_TASK and not HIDDEN.search(value) \
        else False


def ask_options(ask: dict) -> list[dict]:
    """The options of the blocker of an `ask`. An option with a task has `task` and `task_hash`, the sha256 of the text
    that the blocker shows: a tap sends the hash back, so only the shown text runs."""
    options = decision_options([dict(id=str(index), label=label) for index, label in enumerate(ask['options'])])
    for option, task in zip(options, ask.get('tasks') or []):
        if task:
            # The turn of the task ends with it, and a message drops the spaces at its end (require_text).
            option.update(task=task.rstrip(), task_hash=hashlib.sha256(task.rstrip().encode()).hexdigest())
    return options


def ask_text(title: str, context: str, options: list[dict]) -> str:
    """The text of a question, which an older Mac shows: one line for each option, with its explanation."""
    lines = '\n'.join(f'- {o["label"]}' + (f': {o["explanation"]}' if o.get('explanation') else '') for o in options)
    return '\n\n'.join(part for part in (title.strip(), context.strip(), lines) if part)


def ask_context(text: str, ask: dict) -> str:
    """The text of a question without its title, and without its options when they have no explanation."""
    body = text.strip().removeprefix(ask['title'].strip())
    return body.strip().removesuffix('\n'.join('- ' + o for o in ask['options'])).strip()


class TeamAsks:
    """The blockers of the questions of space agents on a person's Mac. Team mixes this class in."""

    def _team_ask_of(self, room_id: str, entry: str) -> tuple[dict | None, dict | None, dict | None]:
        """The `ask` of a question, the row of its entry, and the direct message of the agent as its chat shows it
        (None while it does not show). The caller holds the service lock."""
        store = self.team_store
        row = store.entry(room_id, entry)
        if row is not None and row['kind'] == 'direct':
            found = self.db.execute('SELECT ask FROM team_directs WHERE room=? AND entry=? AND writer=?',
                                    (room_id, entry, row['member'])).fetchone()
            ask = ask_fields(json.loads(found[0])) if found and found[0] else None
            return ask, row, store.direct(room_id, entry)
        return None, row, None

    def _team_asks(self, room_id: str, entries: list[str]) -> None:
        """Make a blocker for each new question for this Mac's person, then close each pending blocker of the space whose
        question is gone or has an answer. A question that cannot have its blocker yet waits in `asked` for the next
        pass (_team_asks_waiting). The sync calls it after a change of a chat. The caller holds the transaction."""
        store = self.team_store
        # Each question stays in `asked` until a check finds it done, also one that gets its blocker now: a rollback takes
        # the blocker back, and the next pass drops the question when it finds the blocker.
        queue = store.asked.setdefault(room_id, [])
        queue += [entry for entry in dict.fromkeys(entries) if entry not in queue]
        space = store.room(room_id)
        active = space is not None and space['state'] == 'active'
        if not active:
            store.asked.pop(room_id, None)
        # The own `member` entry can be missing for a while in an active space (_team_announce). The questions wait.
        own = store.member(room_id, space['member']) if active else None
        agent = self._agent_fuse_chat() if own and entries else None
        for entry in dict.fromkeys(entries) if own else []:
            ask, row, message = self._team_ask_of(room_id, entry)
            # A question that is gone, too old, of a member who left, or with its blocker already makes none. A close of
            # any age still closes its blocker: a Mac that was off for a week reads it late.
            if (ask is None or 'closed' not in ask and store.clock() * 1000 - row['at'] >= ASK_SECONDS * 1000
                    or store.member(room_id, row['member']) is None
                    or self.db.execute(CARD, (room_id, entry)).fetchone()):
                queue.remove(entry)
                continue
            if message is None:
                # The `bot` entry or the chat of the question can come on a later page of the log. It waits for them.
                continue
            # Only the person of the chat answers a direct question.
            members = [space['member']] if message['bot'] and message['member'] == row['member'] else []
            if space['member'] not in members or self._team_ask_answer(room_id, message, members) is not None:
                queue.remove(entry)
                continue
            key = ask.get('key')
            if key and self._team_ask_keyed(room_id, message['bot'], key, ask, row, message):
                queue.remove(entry)
                continue
            if 'closed' in ask:
                queue.remove(entry)
                continue
            if agent is None:
                # A Mac without its Coconut chat has no place for the blocker. It waits for the chat.
                continue
            context = ask_context(message['text'], ask)
            text = f'{message["bot_name"] or "An agent"} asks you in {space["name"]}.' + (
                f'\n\n{context}' if context else '')
            options = ask_options(ask)
            # A blocker names the agent (`bot`, its `bot` entry) and its Mac (`peer`). A question with a key names it, and
            # the time of its newest line (_team_ask_keyed).
            where = dict(bot=message['bot'], peer=message['member'], **(dict(key=key, at=row['at']) if key else {}))
            self._lone_blocker(agent, ask['title'], text, options, {'type': 'team_ask'}, **ask_labels(ask),
                            _team_ask=dict(room=room_id, entry=entry, chat=None, members=members, **where))
        for blocker in (json.loads(data) for (data,) in self.db.execute(PENDING, (room_id,)).fetchall()):
            ask = blocker['_team_ask']
            if 'bot' not in ask:
                # A blocker of a question of the Team chat (the form before 2026-12-01). The chat is gone.
                self._team_ask_close(blocker, GONE_CHAT_ASK)
                continue
            message = store.direct(room_id, ask['entry'])
            answer = self._team_ask_answer(room_id, message, ask['members']) if message else None
            if answer is None and store.member(room_id, ask['peer']) is None:
                # The chat keeps its history after the Mac of the agent left, but nobody can answer there.
                message = None
            if message is None or answer is not None:
                self._team_ask_close(blocker, GONE_DIRECT if message is None else ANSWERED_DIRECT,
                                     bump=answer is None or answer != (space or {}).get('member'))

    def _team_ask_keyed(self, room_id: str, agent: str, key: str, ask: dict, row: dict, message: dict) -> bool:
        """A direct question or close with a key of the agent of the `bot` entry: one card for each space, `bot` entry
        and key. True when the line needs no new blocker: the blocker of the key has this line or a newer one, a question
        changed the open blocker in place (its answer replies to the newest question), or a close resolved it with
        "Handled: <reason>.". A close without an open blocker does nothing. The caller holds the transaction."""
        found = self.db.execute(KEYED, (room_id, agent, key)).fetchone()
        blocker = json.loads(found[0]) if found else None
        if blocker is None or blocker['_team_ask']['at'] >= row['at']:
            return blocker is not None
        blocker['_team_ask'].update(at=row['at'])
        if blocker['status'] != 'pending':
            # The blocker of the key ended: a question makes a new blocker, a close finds nothing to close.
            if 'closed' in ask:
                self._put('decisions', blocker)
            return 'closed' in ask
        if 'closed' in ask:
            self._team_ask_close(blocker, f"Handled: {ask['closed'].strip().rstrip('.')}.", resolution='asker_closed')
            return True
        context = ask_context(message['text'], ask)
        blocker['_team_ask']['entry'] = message['entry']
        for name in LABELS:
            blocker.pop(name, None)
        blocker.update(**ask_labels(ask), title=ask['title'], explanation=blocker['explanation'].split('\n\n')[0]
                    + (f'\n\n{context}' if context else ''), revision=blocker['revision'] + 1,
                    options=ask_options(ask),
                    inbox_deferred_at=None, inbox_undo_until=None)
        self._put('decisions', blocker)
        self._event('decision.updated', self._public(blocker), blocker['bot_id'], blocker['task_id'])
        return True

    def _team_asks_waiting(self, room_id: str, start: bool = False) -> bool:
        """Each pass of the sync: try again the questions of the space that wait for their blocker. After the first read
        of the space to its end since a start (`start`), first add the stored questions of the last ASK_SECONDS for
        this Mac's person without a blocker, for example one that came while the Mac had no Coconut chat or while the
        service was down. _team_asks skips each one with an answer. A team-only Mac makes no blocker. False when the
        check of a start must run again: a failure, or an active space without this Mac's member."""
        store = self.team_store
        if store.answers or not (start or store.asked.get(room_id)):
            return True
        try:
            with self.transaction():
                space = store.room(room_id)
                own = store.member(room_id, space['member']) if space and space['state'] == 'active' else None
                entries = list(store.asked.get(room_id, []))
                if start and own:
                    since = int((store.clock() - ASK_SECONDS) * 1000)
                    entries += [entry for (entry,) in self.db.execute(
                        STORED_DIRECT, (room_id, space['member'], since, room_id))]
                self._team_asks(room_id, entries)
            return own is not None
        except Exception:
            log.exception('coconut.team_log room %s: the cards of the questions failed. The next pass tries again.',
                          room_id[:8])
            return False

    def _team_ask_answer(self, room_id: str, message: dict, members: list[str]) -> str | None:
        """The member of the first answer to a question: a direct reply of one of the named `members` in the same chat,
        or None."""
        marks = ",".join("?" * len(members))
        row = self.db.execute(f'''SELECT writer FROM team_directs WHERE room=? AND member=? AND bot=? AND first>?
            AND reply_to=? AND writer IN ({marks}) ORDER BY first LIMIT 1''',
                              (room_id, message['member'], message['bot'], message['first'], message['entry'],
                               *members)).fetchone()
        return row[0] if row else None

    def _team_ask_close(self, blocker: dict, outcome: str, bump: bool = True, resolution: str = 'source_changed'
                        ) -> None:
        """Close a blocker whose question ended. An answer of this Mac's person keeps the revision (`bump` false), so the
        app still sends a retry of that answer. The caller holds the transaction."""
        from .service_base import now
        blocker.update(status='resolved', resolution=resolution, resolved_at=now(), outcome=outcome,
                        revision=blocker['revision'] + int(bump), inbox_undo_until=None)
        self._put('decisions', blocker)
        self._event('decision.updated', self._public(blocker), blocker['bot_id'], blocker['task_id'])

    def answer_team_ask(self, decision_id: str, data: dict, device: str, key: str) -> dict:
        """POST /v1/decisions/<id>/answer of a space blocker: "Chose: <option>" with `answer`, or the typed reply, as a
        reply to the question, in the chat of the question. It writes to the relay, so it runs outside the service
        transaction."""
        with ANSWERING:
            from .service_base import now
            from .team_pages import team_id
            with self.lock:
                blocker = self._get('decisions', decision_id)
                ask = blocker.get('_team_ask') or {}
                direct = 'bot' in ask
                repeat = f'card:{decision_id}:{device}:{key}' if key else ''
                # The entry ID of team_direct_send: a repeat finds the answer that reached the relay without an
                # answer here.
                entry = hashlib.sha256(f'{ask["room"]}:direct:{repeat}'.encode()).hexdigest()[:32]
                sent = self.team_store.entry(ask['room'], entry) if repeat and direct else None
                sent_direct = self.team_store.direct(ask['room'], entry) if sent else None
            if key and blocker.get('_team_answer_key') == key:
                return self._public(blocker)
            if not direct:
                # A question of the Team chat (the form before 2026-12-01). The chat is gone, so nothing goes there: the
                # blocker ends when its ASK_SECONDS pass.
                raise ServiceError(410, GONE_CHAT_ASK)
            if blocker['status'] != 'pending' and not sent:
                raise ServiceError(409, closed_reason(blocker, 'This decision is no longer pending.'))
            if data.get('revision') != blocker['revision'] and not sent:
                raise ServiceError(409, 'This decision changed. Review it before answering.')
            if sent_direct and sent_direct['reply_to'] != ask['entry']:
                # The reply that reached the relay answers an older question: the agent asked the key again since.
                raise ServiceError(409, 'This decision changed. Review it before answering.')
            if sent:
                # The reply that reached the relay decides, not the body of the retry.
                text, label = self._team_ask_reply(blocker, sent_direct)
            else:
                option = next((item for item in blocker['options'] if item['id'] == data.get('option_id')), None)
                if option is None and not (data.get('choice') == 'reply' and decision_correction(data).strip()):
                    raise ServiceError(400, 'Choose one of the options, or reply.')
                text = CHOSE.format(label=option['label']) if option else decision_correction(data)
                label = option and option['label']
                if data.get('task_hash') is not None and data['task_hash'] != (option or {}).get('task_hash'):
                    # The app showed another task than the blocker has: only the shown text can run.
                    raise ServiceError(409, 'This decision changed. Review it before answering.')
                coconut = data.get('task_hash') and self._get('bots', blocker['bot_id'])
                if coconut and (coconut['archived'] or coconut.get('_deleted')):
                    raise ServiceError(409, 'Restore the Coconut chat first: it does the task of this choice.')

            def still_open():
                # Under the space lock of the write: a reply that the sync took in the meantime closed the blocker, or the
                # agent asked the key again, so the blocker shows another question.
                current = self._get('decisions', decision_id)
                if not sent and current['status'] != 'pending':
                    raise ServiceError(409, closed_reason(current, 'This decision is no longer pending.'))
                if not sent and current['revision'] != blocker['revision']:
                    raise ServiceError(409, 'This decision changed. Review it before answering.')
            try:
                # The answer goes into the conversation of the question, so the agent answers in that session.
                with self.lock:
                    question = self.team_store.direct(ask['room'], ask['entry'])
                thread = {'thread': question['thread']} if question and question['thread'] else {}
                posted = self.team_direct_send(ask['room'], team_id(ask['room'], ask['bot']),
                                               {'text': text, 'reply_to': ask['entry'], **thread}, repeat,
                                               answer=label, check=still_open)['message']['id']
            except ServiceError:
                with self.transaction():
                    blocker = self._get('decisions', decision_id)
                    space = self.team_store.room(ask['room'])
                    # An ask again moved the blocker to its newest question: that one decides.
                    newest = blocker['_team_ask']['entry']
                    question = self.team_store.direct(ask['room'], newest)
                    if self.team_store.member(ask['room'], ask['peer']) is None:
                        question = None
                    if blocker['status'] == 'pending' and (space is None or space['state'] != 'active' or question is None):
                        self._team_ask_close(blocker, GONE_DIRECT)
                raise
            # The receipt follows the stored reply: a send returns the earlier write of a repeat.
            with self.lock:
                row = self.team_store.entry(ask['room'], posted)
                row_direct = self.team_store.direct(ask["room"], posted) if row else None
            # A reply that went again in the meantime (an unsend, a leave) keeps the answer of this request.
            # A new direct reply keeps the option of this request: its box is not stored, and a typed text can look
            # like "Chose: <option>".
            if row_direct and sent:
                text, label = self._team_ask_reply(blocker, row_direct)
            option = next((item for item in blocker['options'] if item['label'] == label), None)
            with self.transaction():
                blocker = self._get('decisions', decision_id)
                # A send that found its reply stored did not run still_open, and the sync can have asked the key again
                # since the send: the answer is to the question of this request, also when its reply is gone.
                if blocker['_team_ask']['entry'] != ask['entry']:
                    raise ServiceError(409, 'This decision changed. Review it before answering.')
                blocker.update(status='approved' if option else 'replied', resolution=None, decided_at=now(),
                                decided_by=device, decided_by_name=self._actor_name(device), _team_answer_key=key,
                                selected_option_id=option and option['id'],
                                selected_option_label=option and option['label'],
                                outcome='Your answer is in your chat with the agent.')
                blocker['_answers'].append(dict(choice='approve' if option else 'reply',
                                                  option_id=option and option['id'],
                                                  correction=None if option else text, decided_by=device))
                if option and option.get('task') and data.get('task_hash') == option['task_hash']:
                    # The tap approves the task that the app showed: one turn of the person's own agent, the Coconut
                    # chat of the blocker. An app without the hash (Swift, older) answers as a plain option.
                    space = self.team_store.room(ask['room']) or {}
                    person = (self.team_store.member(ask['room'], space.get('member')) or {}).get('name') or 'The person'
                    # Only the task goes into the turn: the hash covers it. The other text of the blocker comes from the
                    # other Mac and stays on the blocker.
                    turn = TASK_TURN.format(person=person, task=option['task'])
                    started = self._get('tasks', self._send(self._get('bots', blocker['bot_id']), {'text': turn},
                                                            human_authored=False, text_limit=None)['id'])
                    # A blocker answer is a turn of the person's chat, as the continuation of a proposal is.
                    self.join_chat(started)
                    self._put('tasks', started)
                    blocker['agent_task_id'] = started['id']
                    log.info('team card %s: the tap of option %s started task %s of the Coconut chat', decision_id,
                             option['id'], blocker['agent_task_id'])
                self._put('decisions', blocker)
                self._event('decision.updated', self._public(blocker), blocker['bot_id'], blocker['task_id'])
            return self._public(blocker)

    @staticmethod
    def _team_ask_reply(blocker: dict, direct: dict | None) -> tuple[str, str | None]:
        """The text and the chosen option of a stored direct reply to a blocker. The box of the reply is not stored, so its
        option is the one whose "Chose: <option>" is the text."""
        text = direct['text'] if direct else ''
        return text, next((item['label'] for item in blocker['options']
                           if CHOSE.format(label=item['label']) == text), None)
