"""A fuse for the work that agents start for each other.

An agent can start a turn of another agent: a message between the person's own agents (coconut_message_bot: a request,
a result or a return), new input to another agent's finished work (coconut_continue_work), and a message of another
Mac's agent in a team chat (`_agent_mail`, TeamMessages._team_deliver_mail). The first two each save one row in
`deliveries`. The count reads those rows and not `source_bot_id` of tasks: a task of an agent's own kanban work keeps the
`source_bot_id` of the request that it serves (_adopt_native_outcomes), and a return or a continuation can start a turn
on a task that exists.
Nothing bounds how long two agents keep that up, and each turn costs a model run. A turn limit would also stop a long
goal that works through the night, so the fuse counts instead how many such turns started in the last 24 hours.

When that count reaches five times the daily average of the seven days before (and at least 50), the fuse closes:
new work between agents is not sent, and nothing waits. A held message could go stale, need a wake-up, or outlive a
Stop, so the fuse keeps no queue and makes no task.
- A request or new input between own agents is refused, and the sending agent gets the reason. Results of earlier
  requests still return, so no agent waits forever.
- A message of another Mac's agent is not handed to the agent's chat. It stays in the team chat for the person to read.
One card in the Coconut chat tells the person, at most once in 24 hours; a new card closes an older one. Continue opens
the fuse for 24 hours; Stop keeps it closed for 24 hours. Without an answer it opens again when the count falls. A typed
reply on the card goes to the Coconut chat as the person's message, and the card stays open: the Coconut agent answers
there, and coconut_settings "read" shows it the state of the fuse. Only a tap on the card chooses. An agent that could
choose for the person could be led by content that it reads, or act on a reply that a later tap overruled.

The person's own messages, routines and turns that already run never wait. A team-only Mac has no person and no Inbox,
so it has no fuse; its queue of eight triggers for each agent bounds it.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from .service_base import instant

FACTOR = 5
# Team mail turns from before `_agent_mail` existed carry no marker, so the first week after an update can count fewer
# turns than ran. The floor covers that week: unbounded team mail is new (9741fcc0), and a surprise costs one card.
FLOOR = 50
WINDOW = timedelta(hours=24)
# A delivery of coconut_message_bot has no `turn_id`. A delivery of coconut_continue_work has one, and counts only when it
# gives input to the work of another agent (`_agent_started`). A result that steers a turn that runs starts no turn, but
# it counts too: that is at most one for each request, and the average of the days before counts it the same way.
AGENT_DELIVERY = "(json_type({t}data,'$.turn_id') IS NULL OR json_extract({t}data,'$._agent_started'))"
AGENT_MAIL = "json_type(data,'$._agent_mail') IS NOT NULL"
INDEXES = ("CREATE INDEX IF NOT EXISTS deliveries_agent_started ON deliveries (json_extract(data,'$.created_at')) WHERE "
           + AGENT_DELIVERY.format(t=''),
           "CREATE INDEX IF NOT EXISTS tasks_agent_mail ON tasks (json_extract(data,'$.created_at')) WHERE " + AGENT_MAIL,
           "CREATE INDEX IF NOT EXISTS decisions_agent_fuse_card ON decisions (json_extract(data,'$.created_at')) "
           "WHERE json_extract(data,'$._agent_fuse_card')")
# A delivery to a turn that was cancelled before it ran does not count: the task of a message, or the turn of a
# continuation (`turn_id`). A result to a native owner reuses the owner's task, so a cancel of the owner also drops its
# earlier results. A person cancels rarely, and that only makes the count smaller.
COUNT = ("SELECT json_extract(d.data,'$.created_at') FROM deliveries d "
         "LEFT JOIN tasks t ON t.id = json_extract(d.data,'$.receipt.task_id') "
         "WHERE " + AGENT_DELIVERY.format(t='d.') + " AND json_extract(d.data,'$.created_at') >= ? "
         "AND NOT (IFNULL(json_extract(t.data,'$.status'),'') = 'cancelled' AND (json_type(d.data,'$.turn_id') IS NULL "
         "OR IFNULL(json_extract(d.data,'$.turn_id') = json_extract(t.data,'$._native_turn_id'), 0))) "
         "UNION ALL SELECT json_extract(data,'$.created_at') FROM tasks WHERE " + AGENT_MAIL +
         " AND json_extract(data,'$.created_at') >= ? AND json_extract(data,'$.status') <> 'cancelled'")
CARD_TITLE = 'Agents started {ratio} times their usual work today'
NEW_TITLE = 'Agents started much more work than usual today'
CARD_TEXT = ('In the last 24 hours, agents started {count} turns for each other. A usual day has about {average}. '
             'Coconut stopped sending new work between agents. Work that already runs goes on, and your own messages '
             'still run.')
NEW_TEXT = ('In the last 24 hours, agents started {count} turns for each other, and Coconut checks with you after '
            '{floor}. Coconut stopped sending new work between agents. Work that already runs goes on, and your own '
            'messages still run.')
CONTINUE = 'Let agents start work for each other again, for 24 hours.'
STOP = 'Keep new work between agents stopped for 24 hours.'
HELD = ('Not sent: agents started much more work than usual today, and the person must decide first. Do not send it '
        'again now. Go on with your own work.')
STOPPED = 'Not sent: the person stopped new work between agents for today. Do not send it again today.'
# The settings that hold the person's choice, and its time.
CONTINUED_AT = 'agent_fuse_continued_at'
STOPPED_AT = 'agent_fuse_stopped_at'


def _iso(moment: datetime) -> str:
    return moment.isoformat().replace('+00:00', 'Z')


def _recent(value, now: datetime) -> bool:
    """True when the saved time is inside the last 24 hours."""
    moment = instant(value)
    return moment is not None and now - moment < WINDOW


class AgentFuse:
    def _agent_fuse_counts(self, now: datetime) -> tuple[int, float]:
        """The agent-started turns of the last 24 hours, and the daily average of the seven days before them.

        A cancelled turn does not count, so a turn that never ran does not hold the next day's work.
        """
        start = _iso(now - WINDOW * 8)
        total, recent = self.db.execute('WITH turns(created) AS (' + COUNT + ') SELECT COUNT(*), '
                                        'CAST(TOTAL(created >= ?) AS INTEGER) FROM turns',
                                        (start, start, _iso(now - WINDOW))).fetchone()
        return recent, (total - recent) / 7

    def _agent_fuse_chat(self) -> dict | None:
        """The Coconut chat, where the fuse card goes. Without it nobody could answer, so the fuse never holds."""
        return next((b for b in self._all('bots') if b.get('coconut_chat') and not b.get('_deleted')), None)

    def _agent_fuse_choice(self, now: datetime) -> tuple[str, str] | None:
        """The person's choice that still holds: 'continue' or 'stop', and the time it was made. None without one."""
        for choice, key in (('continue', CONTINUED_AT), ('stop', STOPPED_AT)):
            moment = self._setting(key)
            if _recent(moment, now):
                return choice, moment
        return None

    def agent_fuse_gate(self) -> str | None:
        """None when agents may start one more turn for each other, 'hold' or 'stop' when not.

        A hold makes the card, at most one in 24 hours. Nothing waits: the caller refuses or drops the work. The caller
        holds the transaction.
        """
        now = datetime.now(timezone.utc)
        choice = self._agent_fuse_choice(now)
        if choice:
            return None if choice[0] == 'continue' else 'stop'
        recent, average = self._agent_fuse_counts(now)
        # The count has the turns that already started, so the turn that would pass the bound is the first to wait.
        if recent < max(FLOOR, FACTOR * average):
            return None
        bot = self._agent_fuse_chat()
        if bot is None:
            return None
        if not self.db.execute("SELECT 1 FROM decisions WHERE json_extract(data,'$._agent_fuse_card') "
                               "AND json_extract(data,'$.created_at') >= ? LIMIT 1", (_iso(now - WINDOW),)).fetchone():
            self._agent_fuse_card(bot, recent, average)
        return 'hold'

    def _agent_fuse_card(self, bot: dict, recent: int, average: float) -> None:
        from .decision_inbox import decision_options
        from .service import digest, encoded
        from .service_base import now as stamp, uid
        moment = stamp()
        # A new card replaces an older one, so an old answer cannot undo a newer one. A dismissed card counts too, because
        # Undo can bring it back. `resolved` shows the outcome in the apps, as a card that its source closed.
        for row in self.db.execute("SELECT data FROM decisions WHERE json_extract(data,'$._agent_fuse_card') "
                                   "AND json_extract(data,'$.status') IN ('pending','dismissed')").fetchall():
            old = json.loads(row[0])
            old.update(status='resolved', resolved_at=moment, revision=old['revision'] + 1, inbox_undo_until=None,
                       outcome='A newer card replaced this one.')
            self._put('decisions', old)
            self._event('decision.updated', self._public(old), old['bot_id'], old['task_id'])
        title = CARD_TITLE.format(ratio=f'{recent / average:.1f}') if average >= 1 else NEW_TITLE
        text = (CARD_TEXT.format(count=recent, average=round(average)) if average >= 1
                else NEW_TEXT.format(count=recent, floor=FLOOR))
        # The card has its own task, so it never shares one with a message that the person may answer.
        anchor = dict(id=uid(), parent_task_id=None, bot_id=bot['id'], conversation_bot_id=bot['id'],
                      session_id=bot['session_id'], source_bot_id=None, source_task_id=None,
                      exchange_id=self._new_exchange(), exchange_depth=0, title=title[:72], status='completed',
                      summary='Complete.', created_at=moment, updated_at=moment, scheduled_at=None,
                      _attachment_ids=[], _silent_completion=True)
        anchor['thread_id'] = anchor['id']
        self._put('tasks', anchor)
        self._event('task.updated', self._public(anchor), bot['id'], anchor['id'])
        options = decision_options([dict(id='continue', label='Continue', explanation=CONTINUE),
                                    dict(id='stop', label='Stop', explanation=STOP)])
        options[1]['answer'] = 'reject'
        action = {'type': 'agent_fuse'}
        decision = dict(
            id=uid(), bot_id=bot['id'], task_id=anchor['id'], title=title, explanation=text,
            action_type='question', resource='', consequences='', recommended='approve', options=options,
            recommended_option_id=None, status='pending', urgency='normal', needs_attention_now=False, risk_level=None,
            risk='', created_at=moment, decided_at=None, decided_by=None, decided_by_name=None, correction=None,
            outcome=None, revision=1, inbox_kind='decision', _action=action, _action_hash=digest(encoded(action)),
            _answers=[], _agent_fuse_card=True)
        self._put('decisions', decision)
        message = self._message(bot['id'], title, task_id=anchor['id'], kind='decision', decision_id=decision['id'])
        # A typed reply quotes the card in the Coconut chat (_agent_fuse_reply).
        decision['_message_id'] = message['id']
        self._put('decisions', decision)
        self._event('decision.created', self._public(decision), bot['id'], anchor['id'])

    def agent_fuse_refusal(self, gate: str) -> str:
        """The answer that a sending agent gets when the fuse holds its request."""
        return STOPPED if gate == 'stop' else HELD

    def agent_fuse_state(self) -> str:
        """The fuse in one line, for coconut_settings "read"."""
        now = datetime.now(timezone.utc)
        choice = self._agent_fuse_choice(now)
        if choice:
            return (('continue: the person let agents start work for each other' if choice[0] == 'continue'
                     else 'stop: the person stopped new work between agents') + ', for 24 hours from ' + choice[1])
        recent, average = self._agent_fuse_counts(now)
        bound = max(FLOOR, FACTOR * average)
        return (f'{"closed" if recent >= bound else "open"}: agents started {recent} turns for each other in the last '
                f'24 hours, and the fuse closes at {bound:.0f}')

    def answer_agent_fuse(self, decision: dict, data: dict, device: str) -> dict:
        """POST /v1/decisions/<id>/answer for the fuse card. The caller holds the transaction.

        A tap on Continue or Stop answers it. A typed reply goes to the Coconut chat (_agent_fuse_reply). Neither resumes
        refused work: an agent sends a request again when it still needs it.
        """
        from .service_base import ServiceError, now as stamp
        if data.get('revision') != decision['revision']:
            raise ServiceError(409, 'This decision changed. Review it before answering.')
        if data.get('choice') == 'reply' and data.get('option_id') is None:
            return self._agent_fuse_reply(decision, data)
        if data.get('option_id') not in ('continue', 'stop'):
            raise ServiceError(400, 'Choose Continue or Stop, or reply.')
        stop = data['option_id'] == 'stop'
        moment = stamp()
        self.db.execute('INSERT INTO settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                        (STOPPED_AT if stop else CONTINUED_AT, json.dumps(moment)))
        self.db.execute('DELETE FROM settings WHERE key=?', (CONTINUED_AT if stop else STOPPED_AT,))
        option = next(item for item in decision['options'] if item['id'] == data['option_id'])
        decision.update(status='rejected' if stop else 'approved', selected_option_id=option['id'],
                        selected_option_label=option['label'], decided_at=moment, decided_by=device,
                        decided_by_name=self._actor_name(device),
                        outcome='New work between agents stops for 24 hours.' if stop
                        else 'Agents can start work for each other again.')
        decision['_answers'].append(dict(choice='reject' if stop else 'approve', option_id=option['id'],
                                          correction=None, decided_by=device))
        self._put('decisions', decision)
        self._event('decision.updated', self._public(decision), decision['bot_id'], decision['task_id'])
        self._refresh_bot(decision['bot_id'])
        return self._public(decision)

    def _agent_fuse_reply(self, decision: dict, data: dict) -> dict:
        """A typed reply on the card becomes the person's message in the Coconut chat, as a reply to the card, so the
        Coconut agent answers it. The card stays open, and only a tap on it chooses."""
        from .service_base import require_text
        text = require_text(data, 'correction', 20000)
        bot = self._get('bots', decision['bot_id'])
        self._bring_back(bot)
        self._message_interaction = dict(reply_to=dict(message_id=decision.get('_message_id'), text=decision['title'],
                                                       author=bot['name'], role='assistant', author_bot_id=None))
        try:
            self._send(bot, {'text': text, 'mode': 'queue'})
        finally:
            self._message_interaction = None
        return self._public(decision)
