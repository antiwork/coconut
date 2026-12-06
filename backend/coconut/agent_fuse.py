"""A fuse for the work that agents start for each other.

An agent can start a turn of another agent: a message between the person's own agents (coconut_message_bot: a request,
a result or a return), and new input to another agent's finished work (coconut_continue_work). Each saves one row in
`deliveries`. The count reads those rows and not `source_bot_id` of tasks: a task of an agent's own board work, which an
older build made, kept the `source_bot_id` of the request that it served, and a return or a continuation can start a
turn on a task that exists. Until 2026-12-04 a message of another Mac's agent in a team chat (`_agent_mail` of a task)
started a turn too. A space has no such chat now, so the fuse no longer counts that source.
Nothing bounds how long two agents keep that up, and each turn costs a model run. A turn limit would also stop a long
goal that works through the night, so the fuse counts instead how many such turns started in the last 24 hours.

When that count reaches five times the daily average of the seven days before (and at least 50), the fuse closes:
new work between agents is not sent, and nothing waits. A held message could go stale, need a wake-up, or outlive a
Stop, so the fuse keeps no queue and makes no task.
A request or new input between own agents is refused, and the sending agent gets the reason. Results of earlier
requests still return, so no agent waits forever.
One blocker in the Coconut chat tells the person, at most once in 24 hours; a new blocker closes an older one. Continue opens
the fuse for 24 hours; Stop keeps it closed for 24 hours. Without an answer it opens again when the count falls. A typed
reply on the blocker goes to the Coconut chat as the person's message, and the blocker stays open: the Coconut agent answers
there, and coconut_settings "read" shows it the state of the fuse. Only a tap on the blocker chooses. An agent that could
choose for the person could be led by content that it reads, or act on a reply that a later tap overruled.

The person's own messages, routines and turns that already run never wait. A team-only Mac has no person and no Inbox,
so it has no fuse; its queue of eight triggers for each agent bounds it.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from .service_base import instant

FACTOR = 5
# A day with few such turns never closes the fuse: a surprise costs one blocker.
FLOOR = 50
WINDOW = timedelta(hours=24)
# A delivery of coconut_message_bot has no `turn_id`. A delivery of coconut_continue_work has one, and counts only when it
# gives input to the work of another agent (`_agent_started`). A result that steers a turn that runs starts no turn, but
# it counts too: that is at most one for each request, and the average of the days before counts it the same way.
AGENT_DELIVERY = "(json_type({t}data,'$.turn_id') IS NULL OR json_extract({t}data,'$._agent_started'))"
INDEXES = ("CREATE INDEX IF NOT EXISTS deliveries_agent_started ON deliveries (json_extract(data,'$.created_at')) WHERE "
           + AGENT_DELIVERY.format(t=''),
           "CREATE INDEX IF NOT EXISTS decisions_agent_fuse_card ON decisions (json_extract(data,'$.created_at')) "
           "WHERE json_extract(data,'$._agent_fuse_card')")
# A delivery to a turn that was cancelled before it ran does not count: the task of a message, or the turn of a
# continuation (`turn_id`). A result to a native owner reuses the owner's task, so a cancel of the owner also drops its
# earlier results. A person cancels rarely, and that only makes the count smaller.
COUNT = ("SELECT json_extract(d.data,'$.created_at') FROM deliveries d "
         "LEFT JOIN tasks t ON t.id = json_extract(d.data,'$.receipt.task_id') "
         "WHERE " + AGENT_DELIVERY.format(t='d.') + " AND json_extract(d.data,'$.created_at') >= ? "
         "AND NOT (IFNULL(json_extract(t.data,'$.status'),'') = 'cancelled' AND (json_type(d.data,'$.turn_id') IS NULL "
         "OR IFNULL(json_extract(d.data,'$.turn_id') = json_extract(t.data,'$._native_turn_id'), 0)))")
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
                                        (start, _iso(now - WINDOW))).fetchone()
        return recent, (total - recent) / 7

    def _agent_fuse_chat(self) -> dict | None:
        """The Coconut chat, where the fuse blocker goes. Without it nobody could answer, so the fuse never holds."""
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

        A hold makes the blocker, at most one in 24 hours. Nothing waits: the caller refuses or drops the work. The caller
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
        agent = self._agent_fuse_chat()
        if agent is None:
            return None
        if not self.db.execute("SELECT 1 FROM decisions WHERE json_extract(data,'$._agent_fuse_card') "
                               "AND json_extract(data,'$.created_at') >= ? LIMIT 1", (_iso(now - WINDOW),)).fetchone():
            self._agent_fuse_card(agent, recent, average)
        return 'hold'

    def _agent_fuse_card(self, agent: dict, recent: int, average: float) -> None:
        from .decision_inbox import decision_options
        from .service_base import now as stamp
        moment = stamp()
        # A new blocker replaces an older one, so an old answer cannot undo a newer one. A dismissed blocker counts too, because
        # Undo can bring it back. `resolved` shows the outcome in the apps, as a blocker that its source closed.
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
        options = decision_options([dict(id='continue', label='Continue', explanation=CONTINUE),
                                    dict(id='stop', label='Stop', explanation=STOP)])
        options[1]['answer'] = 'reject'
        # A typed reply quotes the blocker in the Coconut chat (_agent_fuse_reply).
        self._lone_blocker(agent, title, text, options, {'type': 'agent_fuse'}, _agent_fuse_card=True)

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
        """POST /v1/decisions/<id>/answer for the fuse blocker. The caller holds the transaction.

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

    def _agent_fuse_reply(self, blocker: dict, data: dict) -> dict:
        """A typed reply on the blocker becomes the person's message in the Coconut chat, as a reply to the blocker, so the
        Coconut agent answers it. The blocker stays open, and only a tap on it chooses."""
        from .service_base import require_text
        text = require_text(data, 'correction', 20000)
        agent = self._get('bots', blocker['bot_id'])
        self._bring_back(agent)
        self._message_interaction = dict(reply_to=dict(message_id=blocker.get('_message_id'), text=blocker['title'],
                                                       author=agent['name'], role='assistant', author_bot_id=None))
        try:
            self._send(agent, {'text': text, 'mode': 'queue'})
        finally:
            self._message_interaction = None
        return self._public(blocker)
