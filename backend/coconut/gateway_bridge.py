"""Turns of the agents of a space through the agent runner: the service side of the `coconut` gateway platform.

The service gives each turn of a space (team_turns.py) to the `coconut` adapter of the harness that runs the agent. The
adapter calls these loopback routes on the main listener, with the token of `<data>/gateway/bridge.json`
(server.TEAM_GATEWAY_ROUTES):

- `POST /v1/gateway/poll` waits for turns of one agent folder, and for turns to stop. The request lists the turns that
  still run in the gateway. An adapter whose harness lacks a part of the chat names it (`lacking`) and gets no turn.
  The runner of Coconut (runner/) marks its polls with `bundled: true`. Each other adapter is an outside adapter. A
  home has one answerer, and the record of the homes says which one (Homes): a home for which an outside adapter ever
  polled gives the runner no turn, with no limit of time, and its bundled poll gets `outside: true`.
- `POST /v1/gateway/events` reports what the gateway does with a turn: `typing`, `send`, `edit`, `delete`, `tool` and
  `done`. A `done` can carry `usage`: what the turn used, as an object with `harness` (the name of the harness), the
  fields of usage.TOKEN_FIELDS, `cost_usd`, `model`, `provider`, `session`, `total` and `resumed`
  (usage.record_gateway_usage). Coconut keeps it as one row of the usage record, with the starter of the turn. A bad
  object loses the row, never the turn.
- `POST /v1/gateway/tools` answers every tool call with a 409: a direct chat has no tool of Coconut since 2026-12-10
  (TeamTurns.gateway_tool).
- `POST /v1/gateway/messages` and `POST /v1/gateway/files` go to Service.gateway_message and .gateway_file.

The service thread of the turn translates these events into the events of a reply (TurnEvents). A turn that no
adapter takes in TAKE_SECONDS fails with GatewayUnavailable.
"""
from __future__ import annotations

import hmac
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import threading
import time
import uuid


TAKE_SECONDS = 30
# The adapter polls at most POLL_SECONDS apart and lists its running turns in each poll.
POLL_SECONDS = 25
SILENT_SECONDS = 90
ADAPTER_SECONDS = 60
# A turn of the team chat counts as taken only when the adapter that got it shows that it has it: an event of the
# turn, or a later poll that lists it in `active`. A living adapter does both at once: it lists a turn that it took in
# its next poll, which it sends as soon as it gave the turns to the harness. A gateway that stops can still hold a poll for
# some seconds and take a turn that it drops. So a poll of the same home that starts this long after the hand-out and
# does not list the turn takes it again, and a turn that nobody shows for TAKE_SECONDS counts as not taken.
HANDOFF_SECONDS = 5
# What the harness of an adapter of the team chat lacks for the chat ( of a
# poll): field names of the harness, separated by ", ". `coconut status` shows the text, so the bridge takes nothing else.
LACKING = re.compile(r'[a-z_]+(, [a-z_]+)*')
MAX_LACKING = 200
MAX_TEXT = 200_000
# `delta` stays known: a gateway that still runs the plugin of an earlier version sends partial text for each turn.
# The bridge drops it (event), so the turn goes on with its complete sends. Remove `delta` when no install has that plugin.
# `typing`, `tool`, `tool_result` and `subagent` show that the adapter has the turn. They change no message.
# After its start, the service gives the runner of Coconut no turn of a home for this long, unless the record says
# that the runner answers there (Homes). An outside adapter that this Mac has from before this record polls first: its
# poll waits at most POLL_SECONDS, and after a fault it tries again at most 60 seconds later. A turn of that time
# waits (grace_left).
GRACE_SECONDS = 90
KINDS = ('typing', 'send', 'edit', 'delete', 'done', 'delta', 'tool', 'tool_result', 'subagent')


class GatewayUnavailable(RuntimeError):
    """No adapter took the turn. Nothing ran, so the turn can wait for another adapter."""


class GatewayStopped(RuntimeError):
    """The gateway went silent during a turn, usually because the harness or Coconut restarted."""


class GatewayInterrupted(GatewayStopped):
    """The harness ended a turn early by itself, for example because the session of the chat lost its turn lease. The
    harness counts such a turn as a success with the reply that it had, often none. The work of the turn is not done."""

    def __init__(self, reason: str):
        super().__init__(f'The runner ended this turn early ({reason}).')


class GatewayBusy(RuntimeError):
    """The gateway did not run the turn, because it already ran another turn in the session of the chat. Nothing of
    the turn ran, so it can wait until the session is free."""


class Homes:
    """Which answerer each agent folder has, in `<data>/runner/homes.json`, so it holds over a restart.

    - `outside`: the homes for which an outside adapter ever polled. The runner of Coconut never takes a turn there.
    - `bundled`: the homes of which the runner of Coconut took a turn. They have no wait at a start of the service.
    - `chosen`: a person chose a harness with `python -m coconut.runner use <name>` (claim). No home has a wait then.

    Only claim() empties `outside`: it is the step of a person that moves this Mac from an outside adapter to the
    runner of Coconut. An outside adapter that still polls after it is in the record again at its next poll.

    A data folder without the record is from before the runner of Coconut, or new. Each agent that answers in its chats
    there got its chat from an outside adapter, so the first start writes those homes as `outside`
    (GatewayBridge.seed). A new Mac has no such agent.
    """

    def __init__(self, root):
        self.file = Path(root) / 'runner' / 'homes.json'
        self.new = not self.file.exists()
        try:
            record = json.loads(self.file.read_text())
        except (OSError, ValueError):
            record = {}
        record = record if isinstance(record, dict) else {}
        self.outside, self.bundled = ({home for home in record.get(name) or [] if isinstance(home, str)}
                                      for name in ('outside', 'bundled'))
        self.chosen = record.get('chosen') is True

    def save(self) -> None:
        """Write the record. A fault keeps it in this process only: the next poll of the outside adapter writes it
        again."""
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.NamedTemporaryFile('w', dir=self.file.parent, prefix='.homes-', delete=False) as handle:
                json.dump({'outside': sorted(self.outside), 'bundled': sorted(self.bundled), 'chosen': self.chosen},
                          handle, indent=1)
            os.replace(handle.name, self.file)
        except OSError:
            import logging
            logging.getLogger(__name__).exception('The record of the answerers of the homes was not written.')

    @classmethod
    def claim(cls, root) -> list[str]:
        """A person chose a harness: forget the outside adapters, and wait for none. Return the homes that had one.
        The service reads the record at its start."""
        homes = cls(root)
        had, homes.outside, homes.chosen = sorted(homes.outside), set(), True
        homes.save()
        return had


class _Turn:
    def __init__(self, task_id, home, chat_id, text, chat_name):
        self.id = str(uuid.uuid4())
        self.task_id, self.home, self.chat_id = task_id, home, chat_id
        self.request = {'id': self.id, 'chat_id': chat_id, 'chat_name': chat_name, 'text': text}
        self.state = 'pending'  # pending, active, done, cancelled, stopping
        self.created = self.seen = time.monotonic()
        self.events: list[dict] = []
        # The monotonic time at which the turn stops (team_turns.TURN_SECONDS).
        self.deadline = None
        # The time of the last hand-out of the turn to a poll, and whether the adapter showed that it has it
        # (HANDOFF_SECONDS).
        self.taken, self.shown = 0.0, False
        # A delivered space file counts as an answer when the turn ends without text.
        self.file_sent = False
        # Whether a bundled poll took the turn. Its stop goes to a poll of the same kind.
        self.bundled = False


class GatewayBridge:
    def __init__(self, root):
        self.folder = Path(root) / 'gateway'
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Condition()
        self.adapters: dict[str, float] = {}
        # Which answerer each home has (Homes), and the start of this service for GRACE_SECONDS.
        self.homes = Homes(root)
        self.started = time.monotonic()
        # What the harness of each home lacks for the team chat, while the polls of its adapter name it (LACKING).
        self.lacking: dict[str, str] = {}
        self.turns: dict[str, _Turn] = {}
        self.closed = False
        # Takes the `usage` of a `done`. The service sets it (usage.UsageRecord.record_gateway_usage).
        self.spent = None

    @property
    def address_file(self) -> Path:
        return self.folder / 'bridge.json'

    def publish(self, url: str) -> None:
        """Write the address of the main listener and this process's token for the adapter. Mode 0600."""
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.folder, 0o700)
        with tempfile.NamedTemporaryFile('w', dir=self.folder, prefix='.bridge-', delete=False) as handle:
            json.dump({'url': url, 'token': self.token}, handle)
        os.chmod(handle.name, 0o600)
        os.replace(handle.name, self.address_file)

    def authorized(self, header: str) -> bool:
        return hmac.compare_digest(str(header or '').encode(), ('Bearer ' + self.token).encode())

    def connected(self, home) -> bool:
        with self.lock:
            last = self.adapters.get(os.path.realpath(home))
        return last is not None and time.monotonic() - last < ADAPTER_SECONDS

    def seed(self, homes) -> None:
        """At the first start with the record (Homes): the homes of the agents that answer in their chats already
        have an outside adapter."""
        with self.lock:
            if self.homes.new:
                self.homes.outside |= {os.path.realpath(home) for home in homes}
                self.homes.new = False
                self.homes.save()

    def outside(self, home) -> bool:
        """Whether an outside adapter ever polled for the home, so the runner of Coconut takes no turn there."""
        with self.lock:
            return os.path.realpath(home) in self.homes.outside

    def grace_left(self, home) -> float:
        """The seconds for which the runner of Coconut still takes no turn of the home after this start of the service
        (GRACE_SECONDS): 0 for a home with an outside adapter, for a home that the runner answered before, and after a
        person chose a harness."""
        home = os.path.realpath(home)
        with self.lock:
            if self.homes.chosen or home in self.homes.outside or home in self.homes.bundled:
                return 0.0
            return max(0.0, self.started + GRACE_SECONDS - time.monotonic())

    def lacking_of(self, home) -> str | None:
        """What the harness of a connected adapter of `home` lacks for the team chat, or None."""
        home = os.path.realpath(home)
        with self.lock:
            return self.lacking.get(home) if self.connected(home) else None

    def poll(self, data: dict) -> dict:
        home = data.get('home')
        if not isinstance(home, str) or not home:
            raise ValueError('Name the agent folder of the adapter.')
        home = os.path.realpath(home)
        lacking = data.get('lacking')
        if lacking is not None and not (isinstance(lacking, str) and len(lacking) <= MAX_LACKING
                                        and LACKING.fullmatch(lacking)):
            raise ValueError('Name what the harness lacks as a short list of field names.')
        bundled = data.get('bundled') is True
        active = {value for value in data.get('active') or [] if isinstance(value, str)}
        wait = max(0.0, min(float(data.get('wait', POLL_SECONDS)), POLL_SECONDS))
        started = time.monotonic()
        deadline = started + wait
        with self.lock:
            if bundled:
                # What the harness of the outside adapter lacks stays: the runner of Coconut says nothing about it.
                lacking = None
            elif lacking:
                self.lacking[home] = lacking
            else:
                self.lacking.pop(home, None)
            while True:
                current = time.monotonic()
                if not bundled and home not in self.homes.outside:
                    # The first poll of an outside adapter of this home: from now on only it answers there.
                    self.homes.outside.add(home)
                    self.homes.bundled.discard(home)
                    self.homes.save()
                # The runner of Coconut takes no turn of a home with an outside adapter, and none in the wait after a
                # start of the service. Such a poll does not count as an adapter of the home (connected).
                outside = bundled and home in self.homes.outside
                grace = self.grace_left(home) if bundled else 0.0
                yields = outside or grace > 0
                if not yields:
                    self.adapters[home] = current
                mine = [turn for turn in self.turns.values() if turn.home == home]
                for turn in mine:
                    if turn.id in active:
                        turn.seen, turn.shown = current, True
                    elif (turn.state == 'active' and not turn.shown and turn.bundled == bundled
                          and turn.taken + HANDOFF_SECONDS < started):
                        # The adapter that got this turn did not show it, and an adapter of the home polls without
                        # it: nothing of the turn ran, so this poll takes it again.
                        turn.state, turn.created = 'pending', current
                # A harness that lacks a part of the team chat gets no turn (team_turns.py posts the notice).
                offered = [turn for turn in mine if turn.state == 'pending' and not lacking and not yields]
                stopping = [turn for turn in mine if turn.state == 'stopping' and turn.bundled == bundled]
                if offered or stopping or self.closed or current >= deadline:
                    break
                # A poll in the wait after a start looks again at the end of the wait.
                self.lock.wait(min(deadline - current, grace) if grace > 0 else deadline - current)
            if offered and bundled and home not in self.homes.bundled:
                self.homes.bundled.add(home)
                self.homes.save()
            for turn in offered:
                turn.state, turn.seen = 'active', time.monotonic()
                turn.taken, turn.shown, turn.bundled = turn.seen, False, bundled
            for turn in stopping:
                self.turns.pop(turn.id, None)
            self.lock.notify_all()
            # A turn that the adapter lists and that this process does not know, for example after a restart of the
            # service: the adapter stops it.
            unknown = sorted(active - set(self.turns))
        result = {'turns': [turn.request for turn in offered], 'stop': [turn.chat_id for turn in stopping]}
        if unknown:
            result['unknown'] = unknown
        if outside:
            result['outside'] = True
        return result

    def event(self, data: dict) -> dict:
        kind, text, message_id = data.get('kind'), data.get('text'), data.get('message_id')
        if kind not in KINDS or (text is not None and not isinstance(text, str)) or len(text or '') > MAX_TEXT:
            raise ValueError('Send a known gateway event.')
        if kind in ('send', 'edit', 'delete') and not isinstance(message_id, str):
            raise ValueError('Name the message of this event.')
        with self.lock:
            turn = self.turns.get(data.get('turn_id'))
            if turn is None or turn.state != 'active':
                # A cancelled or finished turn. The gateway may still send its last messages.
                return {'ok': False}
            turn.seen, turn.shown = time.monotonic(), True
            if kind == 'delta':
                return {'ok': True}
        if kind in ('typing', 'tool', 'tool_result', 'subagent') or data.get('subagent'):
            # The event only shows that the adapter has the turn, or it is of a helper.
            return {'ok': True}
        with self.lock:
            if turn.state != 'active':
                return {'ok': False}
            turn.events.append({key: data[key] for key in ('kind', 'text', 'message_id', 'interim', 'outcome', 'stopped')
                                if key in data})
            if kind == 'done':
                turn.state = 'done'
                spent = data.get('usage')
                # The wall time at which the adapter took the turn.
                started = time.time() - (time.monotonic() - (turn.taken or turn.created))
            self.lock.notify_all()
        if kind == 'done' and spent is not None and self.spent is not None:
            # After the end of the turn and outside the lock of the bridge. A fault loses only the row.
            try:
                self.spent(turn.id, turn.chat_id, turn.request.get('starter') or '', spent, started)
            except Exception:
                import logging
                logging.getLogger(__name__).exception('The usage of a gateway turn was not kept.')
        return {'ok': True}

    def submit_turn(self, task_id: str, home, chat_id: str, text: str, *, chat_name: str, team: dict,
                    deadline: float) -> str:
        """Register a turn for the adapter of `home`, and return its ID for follow(). From then on, cancel() of its
        task stops it, also before an adapter takes it.

        `team` has the sender, the context and the rules of the chat of a space (team_turns.py), which the adapter
        reads. Its member is the starter of the turn (usage.TURN_USAGE). `deadline` stops the turn at that monotonic
        time."""
        turn = _Turn(task_id, os.path.realpath(home), chat_id, text, chat_name)
        turn.request['team'] = team
        starter = team.get('member') or ''
        if starter:
            turn.request['starter'] = starter
        turn.deadline = deadline
        with self.lock:
            # A stop that no adapter collected is old news after this long.
            for old in [old for old in self.turns.values()
                        if old.state == 'stopping' and time.monotonic() - old.seen > SILENT_SECONDS]:
                del self.turns[old.id]
            self.turns[turn.id] = turn
            self.lock.notify_all()
        return turn.id

    def follow(self, turn_id: str, emit) -> None:
        """Translate the events of a registered turn with `emit` until the turn ends."""
        with self.lock:
            turn = self.turns[turn_id]
        events = TurnEvents(emit)
        try:
            while True:
                with self.lock:
                    while not turn.events and turn.state in ('pending', 'active') and not self.closed:
                        current = time.monotonic()
                        if turn.deadline is not None and current > turn.deadline:
                            raise TimeoutError('The turn ran past its time.')
                        # An adapter whose harness lacks a part of the team chat never takes the turn (poll).
                        if turn.state == 'pending' and (current - turn.created > TAKE_SECONDS
                                                        or self.lacking.get(turn.home)):
                            raise GatewayUnavailable('No agent runner took this turn.')
                        if turn.state == 'active' and current - turn.seen > SILENT_SECONDS:
                            raise GatewayStopped('The agent runner stopped answering during this turn.')
                        if turn.state == 'active' and not turn.shown and current - turn.taken > TAKE_SECONDS:
                            # A living adapter shows a turn at once. One that never does dropped it, so nothing ran.
                            raise GatewayUnavailable('No agent runner kept this turn.')
                        self.lock.wait(1)
                    if turn.state in ('cancelled', 'stopping'):
                        return
                    if self.closed and not turn.events:
                        raise RuntimeError('The Coconut service stops.')
                    if turn.deadline is not None and time.monotonic() > turn.deadline:
                        # A turn that sends without a pause also stops at its time.
                        raise TimeoutError('The turn ran past its time.')
                    batch, turn.events = turn.events, []
                for event in batch:
                    if events.apply(event):
                        return
        except BaseException:
            with self.lock:
                if turn.state == 'active':
                    # The gateway may still run the turn. The next poll tells the adapter to stop it.
                    turn.state = 'stopping'
                    self.lock.notify_all()
            raise
        finally:
            with self.lock:
                if turn.state != 'stopping':
                    self.turns.pop(turn.id, None)

    def cancel(self, task_id: str) -> bool:
        """Stop the turns of a task, or the one turn with this ID. Return whether a registered turn stops."""
        stopped = False
        with self.lock:
            for turn in list(self.turns.values()):
                if task_id in (turn.task_id, turn.id) and turn.state in ('pending', 'active'):
                    turn.state = 'stopping' if turn.state == 'active' else 'cancelled'
                    stopped = True
            self.lock.notify_all()
        return stopped

    def close(self) -> None:
        with self.lock:
            self.closed = True
            self.lock.notify_all()


class TurnEvents:
    """Translate the gateway events of one turn into the events of a reply (team_turns.Reply.emit).

    The phone shows each message of the agent only when it is complete. The plugin sends no partial text, and the harness
    streams none to the platform.
    The gateway sends a reply in segments: each `send` starts one with its complete text, and `edit` replaces that text.
    The newest segment is the reply of the turn. A new segment keeps the earlier one as a complete interim message. A
    send that the gateway marks as interim, such as commentary, is a complete interim message at once. A `done` ends the
    turn: `completed` for a success, else `failed`.
    """

    def __init__(self, emit):
        self.emit = emit
        # The message ID and the text of the newest segment.
        self.segment = None
        self.text = ''

    def apply(self, event: dict) -> bool:
        """Apply one event. Return True at the end of the turn."""
        kind, text = event['kind'], event.get('text') or ''
        if kind == 'send' and text.strip():
            if event.get('interim'):
                self._seal()
                self.emit('interim_message', {'text': text})
            elif self.segment is not None and text == self.text:
                # A send that repeats the newest segment, for example the final send after an edit. It adds no message.
                self.segment = event['message_id']
            else:
                self._seal()
                self.emit('text_delta', {'text': text})
                self.segment, self.text = event['message_id'], text
        elif kind == 'edit' and event['message_id'] == self.segment and text != self.text:
            self.emit('text_delta', {'text': text, 'replace': True})
            self.text = text
        elif kind == 'delete' and event['message_id'] == self.segment:
            self.emit('text_delta', {'text': '', 'replace': True})
            self.segment, self.text = None, ''
        elif kind == 'done' and event.get('outcome') == 'busy':
            if self.segment is not None:
                # Text of the other turn that reached this turn before the gateway skipped it.
                self.emit('text_delta', {'text': '', 'replace': True})
            raise GatewayBusy('The agent runner runs another turn in the session of this chat.')
        elif kind == 'done' and event.get('stopped'):
            # The harness stopped the turn before its end. Its reply, often none, does not answer the turn.
            raise GatewayInterrupted(str(event['stopped']).replace('_', ' ')[:80])
        elif kind == 'done':
            self.emit('completed' if event.get('outcome') == 'success' else 'failed', {})
            return True
        return False

    def _seal(self):
        if self.segment is not None:
            self.emit('interim_seal', {})
            self.segment, self.text = None, ''
