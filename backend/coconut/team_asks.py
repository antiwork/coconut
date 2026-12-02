"""A card for a named person: the question of a team agent for one member (docs/team-log.md, "A question for a person").

The question is a direct message of the agent to the member, with `ask` in its box. That member's Mac makes a card of
it, and a tap writes "Chose: <option>" with `answer` as a direct reply to the question. The agent side is
team_turns.question. A Mac on a build before 2026-12-01 asks with a `message` of the Team chat with `ask`, whose
`mentions` names the member, and its answer is a reply there: such a question still makes a card.
This replaces later the alerts of team_alerts.py and the inbox chat as the way to reach one person.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading

log = logging.getLogger(__name__)

# The longest title and option of an `ask`, and the most options: the limits of a card.
MAX_ASK = 300
MAX_OPTIONS = 8
# A question older than this, for example in the history that a Mac reads again, makes no card.
ASK_SECONDS = 7 * 86400
CHOSE = 'Chose: {label}'
GONE = 'The question is no longer in the team chat.'
ANSWERED = '{name} answered in the team chat.'
GONE_DIRECT = 'The question is no longer in your chat with the agent.'
ANSWERED_DIRECT = 'You answered in your chat with the agent.'
UPDATE_APP = 'Update the app to post this comment.'
POSTED_CHANGED = 'Your comment is on GitHub, but the card changed since. Open the card again.'
COMMENT_POSTED = 'Your comment is on GitHub. Choose the same comment, or reply.'
# The open cards of one room: pending, or dismissed while Undo can bring them back (index decisions_team_ask).
PENDING = ("SELECT data FROM decisions WHERE json_extract(data,'$._team_ask.room')=? AND (json_extract(data,'$.status')"
           "='pending' OR json_extract(data,'$.inbox_undo_until') IS NOT NULL)")
# One answer of a card at a time on this Mac, so two devices cannot both post one (answer_team_ask).
ANSWERING = threading.Lock()
# The card of one question: at most one for each entry, also after the card closed.
CARD = ("SELECT 1 FROM decisions WHERE json_extract(data,'$._team_ask.room')=? AND json_extract(data,'$._team_ask') "
        "IS NOT NULL AND json_extract(data,'$._team_ask.entry')=? LIMIT 1")
NO_CARD = ("NOT EXISTS (SELECT 1 FROM decisions WHERE json_extract(data,'$._team_ask.room')=? "
           "AND json_extract(data,'$._team_ask') IS NOT NULL AND json_extract(data,'$._team_ask.entry')={})")
# The stored questions for this Mac's person that are new enough and have no card: the direct messages of agents of
# other members with `ask`, and the messages of the Team chat of other members' agents that name the person. Only a
# first write counts, as in TeamStore.accept. The payload of a member stays out of SQL: _team_asks reads its `ask`.
STORED = ("SELECT m.entry FROM team_messages m JOIN team_entries e ON e.room=m.room AND e.id=m.entry "
          "JOIN team_members w ON w.room=m.room AND w.member=m.member WHERE m.room=? AND m.member<>? "
          "AND m.bot IS NOT NULL AND e.kind='message' AND e.rev=1 "
          "AND EXISTS (SELECT 1 FROM json_each(m.mentions) WHERE value=?) AND e.at>=? AND " + NO_CARD.format('m.entry')
          + " ORDER BY m.first")
STORED_DIRECT = ("SELECT d.entry FROM team_directs d JOIN team_entries e ON e.room=d.room AND e.id=d.entry "
                 "JOIN team_members w ON w.room=d.room AND w.member=d.writer WHERE d.room=? AND d.writer<>? "
                 "AND d.bot IS NOT NULL AND d.ask IS NOT NULL AND e.kind='direct' AND e.rev=1 AND (e.at>=? OR "
                 "json_extract(d.ask,'$.closed') IS NOT NULL) AND " + NO_CARD.format('d.entry') + " ORDER BY d.first")
# The newest card of a key of one agent (its `bot` entry) in a room, in any state.
KEYED = ("SELECT data FROM decisions WHERE json_extract(data,'$._team_ask.room')=? AND json_extract(data,'$._team_ask') "
         "IS NOT NULL AND json_extract(data,'$._team_ask.bot')=? AND json_extract(data,'$._team_ask.key')=? "
         "ORDER BY json_extract(data,'$._team_ask.at') DESC LIMIT 1")
# A comment that a tap posts on GitHub (ask_comment): the card shows all of its text, so nothing in it hides.
MAX_COMMENT = 2000
HIDDEN = re.compile('[\u00ad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]')
INDEX = ("CREATE INDEX IF NOT EXISTS decisions_team_ask ON decisions (json_extract(data,'$._team_ask.room')) "
         "WHERE json_extract(data,'$._team_ask') IS NOT NULL")


def ask_fields(value) -> dict | None:
    """The `ask` of a message payload, or None: a title and 1 to MAX_OPTIONS different options, each a valid text of
    1 to MAX_ASK characters, and `key` when the box has a valid one (1 to 100 characters on one line). With a key and
    `closed` (a valid text of 1 to MAX_ASK characters) instead, it is the close of the card of that key:
    {key, closed}. A reader ignores each other key. A reader before 2026-12-02 knows no `key` and no close: it makes a
    card of each question, and shows a close as a plain message."""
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
    comments = value.get('comments')
    if comments is not None:
        # One item for each option: None, or the comment that its tap posts. A comment needs a key. A reader before
        # 2026-12-03 drops the list and shows plain options; the text of each option says what it would post.
        comments = [ask_comment(item) for item in comments] \
            if key and isinstance(comments, list) and len(comments) == len(options) else [False]
        if any(item is False for item in comments):
            return None
    return dict(title=title, options=list(options), **({'key': key} if key else {}),
                **({'comments': comments} if comments and any(comments) else {}))


def ask_comment(value) -> dict | None | bool:
    """One item of `comments` in an `ask`: None, or {repository, number, body}, the GitHub comment that a tap of its
    option posts with the person's GitHub login. False when it does not fit: a body of 1 to MAX_COMMENT characters
    without `<!--` and without characters that hide or turn text."""
    from .github_items import target
    from .service_base import ServiceError
    from .team_store import unicode_text
    if value is None:
        return None
    body = value.get('body') if isinstance(value, dict) else None
    if (not unicode_text(body) or not body.strip() or len(body) > MAX_COMMENT or '<!--' in body or HIDDEN.search(body)
            or type(value.get('number')) is not int):
        return False
    try:
        target(value.get('repository'), value['number'])
    except ServiceError:
        return False
    return dict(repository=value['repository'], number=value['number'], body=body)


def comment_hash(comment: dict) -> str:
    """The hash of a comment of a card option, which a tap sends back: the post is the text that the app showed."""
    return hashlib.sha256(json.dumps([comment['repository'], comment['number'], comment['body']]).encode()).hexdigest()


def ask_options(ask: dict) -> tuple[list[dict], dict]:
    """The options of a card of an `ask`, each with its comment and that comment's hash, and the fields of the card:
    `sources` with the link of each commented issue, so the card closes when that issue closes or its pull request
    merges (decision_sources.source_change). An `ask` without comments gives the options as before."""
    from .decision_inbox import decision_options
    options = decision_options([dict(id=str(index), label=label) for index, label in enumerate(ask['options'])])
    links = []
    for option, comment in zip(options, ask.get('comments') or []):
        if comment:
            option['comment'] = dict(comment, hash=comment_hash(comment))
            link = dict(kind='issue', title=f"{comment['repository']}#{comment['number']}",
                        url=f"https://github.com/{comment['repository']}/issues/{comment['number']}")
            links += [link] if link not in links else []
    return options, ({'sources': links} if links else {})


def ask_text(title: str, context: str, options: list[dict]) -> str:
    """The text of a question, which an older Mac shows: one line for each option, with its explanation."""
    lines = '\n'.join(f'- {o["label"]}' + (f': {o["explanation"]}' if o.get('explanation') else '') for o in options)
    return '\n\n'.join(part for part in (title.strip(), context.strip(), lines) if part)


def ask_context(text: str, ask: dict) -> str:
    """The text of a question without its title, and without its options when they have no explanation."""
    body = text.strip().removeprefix(ask['title'].strip())
    return body.strip().removesuffix('\n'.join('- ' + o for o in ask['options'])).strip()


class TeamAsks:
    """The cards of the questions of team agents on a person's Mac. Team mixes this class in."""

    def _team_ask_of(self, room_id: str, entry: str) -> tuple[dict | None, dict | None, dict | None]:
        """The `ask` of a question, the row of its entry, and the question as its chat shows it (None while it does not
        show): a direct message of an agent, or a message of the Team chat. The caller holds the service lock."""
        store = self.team_store
        row = store.entry(room_id, entry)
        if row is not None and row['kind'] == 'message':
            return ask_fields(json.loads(row['payload']).get('ask')), row, store.message(room_id, entry)
        if row is not None and row['kind'] == 'direct':
            found = self.db.execute('SELECT ask FROM team_directs WHERE room=? AND entry=? AND writer=?',
                                    (room_id, entry, row['member'])).fetchone()
            ask = ask_fields(json.loads(found[0])) if found and found[0] else None
            return ask, row, store.direct(room_id, entry)
        return None, row, None

    def _team_asks(self, room_id: str, entries: list[str]) -> None:
        """Make a card for each new question for this Mac's person, then close each pending card of the room whose
        question is gone or has an answer. A question that cannot have its card yet waits in `asked` for the next
        pass (_team_asks_waiting). The sync calls it after a change of a chat. The caller holds the transaction."""
        store = self.team_store
        # Each question stays in `asked` until a check finds it done, also one that gets its card now: a rollback takes
        # the card back, and the next pass drops the question when it finds the card.
        queue = store.asked.setdefault(room_id, [])
        queue += [entry for entry in dict.fromkeys(entries) if entry not in queue]
        room = store.room(room_id)
        active = room is not None and room['state'] == 'active'
        if not active:
            store.asked.pop(room_id, None)
        # The own `member` entry can be missing for a while in an active room (_team_announce). The questions wait.
        own = store.member(room_id, room['member']) if active else None
        bot = self._agent_fuse_chat() if own and entries else None
        for entry in dict.fromkeys(entries) if own else []:
            ask, row, message = self._team_ask_of(room_id, entry)
            # A question that is gone, erased, too old, of a member who left, or with its card already makes none. A
            # close of any age still closes its card: a Mac that was off for a week reads it late.
            if (ask is None or 'closed' in ask and row['kind'] != 'direct' or store.erased(room_id, entry)
                    or 'closed' not in ask and store.clock() * 1000 - row['at'] >= ASK_SECONDS * 1000
                    or store.member(room_id, row['member']) is None
                    or self.db.execute(CARD, (room_id, entry)).fetchone()):
                queue.remove(entry)
                continue
            if message is None:
                # The `bot` entry or the chat of the question can come on a later page of the log. It waits for them.
                continue
            direct = row['kind'] == 'direct'
            if direct:
                # Only the person of the chat answers a direct question.
                members = [room['member']] if message['bot'] and message['member'] == row['member'] else []
            else:
                members = [member['member'] for member in store.members(room_id)
                           if member['entry'] in json.loads(message['mentions'])]
            if room['member'] not in members or self._team_ask_answer(room_id, message, members, direct) is not None:
                queue.remove(entry)
                continue
            key = ask.get('key') if direct else None
            if key and self._team_ask_keyed(room_id, message['bot'], key, ask, row, message):
                queue.remove(entry)
                continue
            if 'closed' in ask:
                queue.remove(entry)
                continue
            if bot is None:
                # A Mac without its Coconut chat has no place for the card. It waits for the chat.
                continue
            chat = store.chat(room_id, message['chat']) if not direct and message['chat'] else None
            place = room['name'] + (f' · {chat["name"]}' if chat else '')
            context = ask_context(message['text'], ask)
            text = f'{message["bot_name"] or "An agent"} asks you in {place}.' + (f'\n\n{context}' if context else '')
            options, fields = ask_options(ask)
            # A card of a direct question names the agent (`bot`, its `bot` entry) and its Mac (`peer`).
            # A question with a key names it, and the time of its newest line (_team_ask_keyed).
            where = dict(bot=message['bot'], peer=message['member'], **(dict(key=key, at=row['at']) if key else {})) \
                if direct else {}
            self._lone_card(bot, ask['title'], text, options, {'type': 'team_ask'},
                            _team_ask=dict(room=room_id, entry=entry, chat=None if direct else message['chat'],
                                           members=members, **where), **fields)
        for decision in (json.loads(data) for (data,) in self.db.execute(PENDING, (room_id,)).fetchall()):
            ask = decision['_team_ask']
            direct = 'bot' in ask
            message = store.direct(room_id, ask['entry']) if direct else store.message(room_id, ask['entry'])
            answer = self._team_ask_answer(room_id, message, ask['members'], direct) if message else None
            if direct and answer is None and store.member(room_id, ask['peer']) is None:
                # The chat keeps its history after the Mac of the agent left, but nobody can answer there.
                message = None
            if message is None or answer is not None:
                if direct:
                    outcome = GONE_DIRECT if message is None else ANSWERED_DIRECT
                else:
                    name = 'You' if answer == (room or {}).get('member') else (
                        (store.member(room_id, answer) or {}).get('name') or 'A member')
                    outcome = GONE if message is None else ANSWERED.format(name=name)
                self._team_ask_close(decision, outcome, bump=answer is None or answer != (room or {}).get('member'))

    def _team_ask_keyed(self, room_id: str, bot: str, key: str, ask: dict, row: dict, message: dict) -> bool:
        """A direct question or close with a key of the agent of the `bot` entry: one card for each room, `bot` entry
        and key. True when the line needs no new card: the card of the key has this line or a newer one, a question
        changed the open card in place (its answer replies to the newest question), or a close resolved it with
        "Handled: <reason>.". A close without an open card does nothing. The caller holds the transaction."""
        found = self.db.execute(KEYED, (room_id, bot, key)).fetchone()
        card = json.loads(found[0]) if found else None
        if card is None or card['_team_ask']['at'] >= row['at']:
            return card is not None
        card['_team_ask'].update(at=row['at'])
        if card['status'] != 'pending':
            # The card of the key ended: a question makes a new card, a close finds nothing to close.
            if 'closed' in ask:
                self._put('decisions', card)
            return 'closed' in ask
        if 'closed' in ask:
            self._team_ask_close(card, f"Handled: {ask['closed'].strip().rstrip('.')}.", resolution='asker_closed')
            return True
        context = ask_context(message['text'], ask)
        card['_team_ask']['entry'] = message['entry']
        options, fields = ask_options(ask)
        card.pop('sources', None)
        card.update(title=ask['title'], explanation=card['explanation'].split('\n\n')[0]
                    + (f'\n\n{context}' if context else ''), revision=card['revision'] + 1, options=options,
                    inbox_deferred_at=None, inbox_undo_until=None, **fields)
        self._put('decisions', card)
        self._event('decision.updated', self._public(card), card['bot_id'], card['task_id'])
        return True

    def _team_asks_waiting(self, room_id: str, start: bool = False) -> bool:
        """Each pass of the sync: try again the questions of the room that wait for their card. After the first read
        of the room to its end since a start (`start`), first add the stored questions of the last ASK_SECONDS for
        this Mac's person without a card, for example one that came while the Mac had no Coconut chat or while the
        service was down. _team_asks skips each one with an answer. A team-only Mac makes no card. False when the
        check of a start must run again: a failure, or an active room without this Mac's member."""
        store = self.team_store
        if store.answers or not (start or store.asked.get(room_id)):
            return True
        try:
            with self.transaction():
                room = store.room(room_id)
                own = store.member(room_id, room['member']) if room and room['state'] == 'active' else None
                entries = list(store.asked.get(room_id, []))
                if start and own:
                    since = int((store.clock() - ASK_SECONDS) * 1000)
                    entries += [entry for (entry,) in self.db.execute(
                        STORED_DIRECT, (room_id, room['member'], since, room_id))]
                    entries += [entry for (entry,) in self.db.execute(STORED, (room_id, room['member'], own['entry'],
                                                                               since, room_id))]
                self._team_asks(room_id, entries)
            return own is not None
        except Exception:
            log.exception('coconut.team_log room %s: the cards of the questions failed. The next pass tries again.',
                          room_id[:8])
            return False

    def _team_ask_answer(self, room_id: str, message: dict, members: list[str], direct: bool = False) -> str | None:
        """The member of the first answer to a question: a reply of one of the named `members`, or None. The answer to
        a direct question is a direct message of the same chat."""
        marks = ",".join("?" * len(members))
        if direct:
            row = self.db.execute(f'''SELECT writer FROM team_directs WHERE room=? AND member=? AND bot=? AND first>?
                AND reply_to=? AND writer IN ({marks}) ORDER BY first LIMIT 1''',
                                  (room_id, message['member'], message['bot'], message['first'], message['entry'],
                                   *members)).fetchone()
        else:
            row = self.db.execute(f'''SELECT member FROM team_messages WHERE room=? AND chat IS ? AND first>?
                AND reply_to=? AND bot IS NULL AND member IN ({marks}) ORDER BY first LIMIT 1''',
                                  (room_id, message['chat'], message['first'], message['entry'], *members)).fetchone()
        return row[0] if row else None

    def _team_ask_close(self, decision: dict, outcome: str, bump: bool = True, resolution: str = 'source_changed'
                        ) -> None:
        """Close a card whose question ended. An answer of this Mac's person keeps the revision (`bump` false), so the
        app still sends a retry of that answer. The caller holds the transaction."""
        from .service_base import now
        decision.update(status='resolved', resolution=resolution, resolved_at=now(), outcome=outcome,
                        revision=decision['revision'] + int(bump), inbox_undo_until=None)
        self._put('decisions', decision)
        self._event('decision.updated', self._public(decision), decision['bot_id'], decision['task_id'])

    def answer_team_ask(self, decision_id: str, data: dict, device: str, key: str) -> dict:
        """POST /v1/decisions/<id>/answer of a team card: "Chose: <option>" with `answer`, or the typed reply, as a
        reply to the question, in the chat of the question. It writes to the relay, so it runs outside the service
        transaction."""
        with ANSWERING:
            from .decision_inbox import closed_reason
            from .service import decision_correction
            from datetime import timedelta, timezone
            from .decision_sources import CLOCK_MARGIN_SECONDS
            from .service_base import ServiceError, instant, now
            from .team_pages import team_id
            with self.lock:
                decision = self._get('decisions', decision_id)
                ask = decision.get('_team_ask') or {}
                direct = 'bot' in ask
                repeat = f'card:{decision_id}:{device}:{key}' if key else ''
                # The entry ID of team_send or team_direct_send: a repeat finds the answer that reached the relay
                # without an answer here.
                seed = f'{ask["room"]}:direct:{repeat}' if direct else f'{ask["room"]}:{repeat}'
                entry = hashlib.sha256(seed.encode()).hexdigest()[:32]
                sent = self.team_store.entry(ask['room'], entry) if repeat else None
                sent_direct = self.team_store.direct(ask['room'], entry) if sent and direct else None
                sent_row = (sent_direct if direct else self.team_store.message(ask['room'], entry)) if sent else None
            if key and decision.get('_team_answer_key') == key:
                return self._public(decision)
            if decision['status'] != 'pending' and not sent:
                raise ServiceError(409, closed_reason(decision, 'This decision is no longer pending.'))
            if data.get('revision') != decision['revision'] and not sent:
                raise ServiceError(409, 'This decision changed. Review it before answering.')
            if sent_row and sent_row['reply_to'] != ask['entry']:
                # The reply that reached the relay answers an older question: the agent asked the key again since.
                raise ServiceError(409, 'This decision changed. Review it before answering.')
            if sent:
                # The reply that reached the relay decides, not the body of the retry.
                text, label = self._team_ask_reply(decision, sent, sent_direct)
            else:
                option = next((item for item in decision['options'] if item['id'] == data.get('option_id')), None)
                if option is None and not (data.get('choice') == 'reply' and decision_correction(data).strip()):
                    raise ServiceError(400, 'Choose one of the options, or reply.')
                text = CHOSE.format(label=option['label']) if option else decision_correction(data)
                label = option and option['label']
                comment = option and option.get('comment')
                if comment and data.get('comment_hash') != comment['hash']:
                    # An app that cannot show the comment sends no hash: the person never saw what it posts.
                    raise ServiceError(409, 'This decision changed. Review it before answering.'
                                       if data.get('comment_hash') else UPDATE_APP)
                # [first entry, option, hash, login] of the comment kept for this card, also after a keyed ask.
                earlier = decision.get('_team_comment')
                if option and earlier and (comment or {}).get('hash') != earlier[2]:
                    # A comment is on GitHub already: an answer must not contradict it.
                    raise ServiceError(409, COMMENT_POSTED)

            def still_open():
                # Under the room lock of the write: a reply that the sync took in the meantime closed the card, or the
                # agent asked the key again, so the card shows another question.
                current = self._get('decisions', decision_id)
                if not sent and current['status'] != 'pending':
                    raise ServiceError(409, closed_reason(current, 'This decision is no longer pending.'))
                if not sent and current['revision'] != decision['revision']:
                    raise ServiceError(409, 'This decision changed. Review it before answering.')
            if not sent and comment:
                # The person's tap posts the comment with this Mac's GitHub login, once for each question (its marker),
                # then the answer goes. A failed post leaves the card open with no answer. The search for an earlier
                # post starts an hour before the card: the clock of the Mac can run ahead of GitHub's.
                # The lock of the room holds the sync until the post ends, so the card cannot change in between.
                since = (instant(decision['created_at']) - timedelta(hours=1)).astimezone(timezone.utc)
                # An issue that closes after the card closes the card (source_change), so it refuses the post too.
                shown = instant(decision.get('_revised_at') or decision['created_at'])
                shown += timedelta(seconds=CLOCK_MARGIN_SECONDS)
                with self._team_room_lock(ask['room']):
                    self._team_writable(ask['room'])
                    with self.lock:
                        still_open()
                    # The choice and the login are kept just before the POST: GitHub can take a comment whose answer is
                    # lost. Only a refusal of GitHub (4xx) frees the card for another choice.
                    def keep(value, check=False):
                        with self.transaction():
                            if check:
                                # The card can close or change during the reads of GitHub: then nothing is posted.
                                still_open()
                            current = self._get('decisions', decision_id)
                            current['_team_comment'] = value
                            self._put('decisions', current)
                    marker, held = (earlier or [ask['entry']])[0], []
                    def hold(login):
                        held.append(keep([marker, option['id'], comment['hash'], login], check=True))
                    try:
                        stamp = '%Y-%m-%dT%H:%M:%SZ'
                        self.github_items.comment(comment['repository'], comment['number'], {'body': comment['body']},
                                                  f'team-card:{marker}', since=since.strftime(stamp),
                                                  shown=shown.astimezone(timezone.utc).strftime(stamp),
                                                  account=str(data.get('comment_login') or ''),
                                                  authors=(earlier or [])[3:], hold=hold)
                    except ServiceError as error:
                        if held and error.status < 500:
                            keep(earlier)
                        raise
            try:
                if direct:
                    # The answer goes into the conversation of the question, so the agent answers in that session.
                    with self.lock:
                        question = self.team_store.direct(ask['room'], ask['entry'])
                    thread = {'thread': question['thread']} if question and question['thread'] else {}
                    posted = self.team_direct_send(ask['room'], team_id(ask['room'], ask['bot']),
                                                   {'text': text, 'reply_to': ask['entry'], **thread}, repeat,
                                                   answer=label, check=still_open)['message']['id']
                else:
                    posted = self.team_send(ask['room'], {'text': text, 'reply_to': ask['entry'], 'chat': ask['chat']},
                                            repeat=repeat, answer=label, check=still_open)['message']['id']
            except ServiceError as error:
                with self.transaction():
                    decision = self._get('decisions', decision_id)
                    room = self.team_store.room(ask['room'])
                    # An ask again moved the card to its newest question: that one decides.
                    newest = decision['_team_ask']['entry']
                    question = (self.team_store.direct if direct else self.team_store.message)(ask['room'], newest)
                    if direct and self.team_store.member(ask['room'], ask['peer']) is None:
                        question = None
                    if decision['status'] == 'pending' and (room is None or room['state'] != 'active' or question is None):
                        self._team_ask_close(decision, GONE_DIRECT if direct else GONE)
                if not sent and comment and error.status == 409:
                    raise ServiceError(409, POSTED_CHANGED) from error
                raise
            # The receipt follows the stored reply: a send returns the earlier write of a repeat.
            with self.lock:
                row = self.team_store.entry(ask['room'], posted)
                row_direct = self.team_store.direct(ask['room'], posted) if row and direct else None
            # A reply that went again in the meantime (an unsend, a leave) keeps the answer of this request.
            # A new direct reply keeps the option of this request: its box is not stored, and a typed text can look
            # like "Chose: <option>".
            if row and row['kind'] == 'message' or row_direct and sent:
                text, label = self._team_ask_reply(decision, row, row_direct)
            option = next((item for item in decision['options'] if item['label'] == label), None)
            with self.transaction():
                decision = self._get('decisions', decision_id)
                # A send that found its reply stored did not run still_open, and the sync can have asked the key again
                # since the send: the answer is to the question of this request, also when its reply is gone.
                if decision['_team_ask']['entry'] != ask['entry']:
                    raise ServiceError(409, POSTED_CHANGED if not sent and comment else
                                       'This decision changed. Review it before answering.')
                decision.update(status='approved' if option else 'replied', resolution=None, decided_at=now(),
                                decided_by=device, decided_by_name=self._actor_name(device), _team_answer_key=key,
                                selected_option_id=option and option['id'],
                                selected_option_label=option and option['label'],
                                outcome='Your answer is in your chat with the agent.' if direct
                                else 'Your answer is in the team chat.')
                decision['_answers'].append(dict(choice='approve' if option else 'reply',
                                                  option_id=option and option['id'],
                                                  correction=None if option else text, decided_by=device))
                self._put('decisions', decision)
                self._event('decision.updated', self._public(decision), decision['bot_id'], decision['task_id'])
            return self._public(decision)

    @staticmethod
    def _team_ask_reply(decision: dict, row: dict, direct: dict | None) -> tuple[str, str | None]:
        """The text and the chosen option of a stored reply to a card. A `message` entry has `answer`. The box of a
        direct reply is not stored, so its option is the one whose "Chose: <option>" is the text."""
        if row['kind'] == 'message':
            payload = json.loads(row['payload'])
            return payload.get('text') or '', payload.get('answer')
        text = direct['text'] if direct else ''
        return text, next((item['label'] for item in decision['options']
                           if CHOSE.format(label=item['label']) == text), None)
