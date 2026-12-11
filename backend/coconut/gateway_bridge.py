"""Turns of the agents of a space through the agent runner: the service side of the `coconut` gateway platform.

The service gives each turn of a space (team_turns.py) to the `coconut` adapter of the harness that runs the agent. The
adapter calls these loopback routes on the main listener, with the token of `<data>/gateway/bridge.json`
(server.TEAM_GATEWAY_ROUTES):

- `POST /v1/gateway/poll` waits for turns of one agent folder, and for turns to stop. The request lists the turns that
  still run in the gateway. An adapter whose harness lacks a part of the chat names it (`lacking`) and gets no turn.
  The runner of Coconuts (runner/) marks its polls with `bundled: true`. Each other adapter is an outside adapter. A
  home has one answerer, and the record of the homes says which one (Homes): a home for which an outside adapter ever
  polled gives the runner no turn, with no limit of time, and its bundled poll gets `outside: true`.
- `POST /v1/gateway/events` reports what the gateway does with a turn: `typing`, `send`, `edit`, `delete`, `tool` and
  `done`. A `done` can carry `usage`: what the turn used, as an object with `harness` (the name of the harness), the
  fields of usage.TOKEN_FIELDS, `cost_usd`, `model`, `provider`, `session`, `total` and `resumed`
  (usage.record_gateway_usage). Coconuts keeps it as one row of the usage record, with the starter of the turn. A bad
  object loses the row, never the turn.
- `POST /v1/gateway/tools` answers every tool call with a 409: a direct chat has no tool of Coconuts since 2026-12-10
  (TeamTurns.gateway_tool).
- `POST /v1/gateway/messages` and `POST /v1/gateway/files` go to Service.gateway_message and .gateway_file.

The service thread of the turn translates these events into the events of a reply (TurnEvents). A turn that no
adapter takes in TAKE_SECONDS fails with GatewayUnavailable.
"""
from __future__ import annotations

import contextlib
import fcntl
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
# poll): field names of the harness, separated by ", ". `coconuts status` shows the text, so the bridge takes nothing else.
LACKING = re.compile(r'[a-z_]+(, [a-z_]+)*')
MAX_LACKING = 200
MAX_TEXT = 200_000
# `delta` stays known: a gateway that still runs the plugin of an earlier version sends partial text for each turn.
# The bridge drops it (event), so the turn goes on with its complete sends. Remove `delta` when no install has that plugin.
# `typing`, `tool`, `tool_result` and `subagent` show that the adapter has the turn. They change no message.
# The runner of Coconuts gets no turn of a home for this long after its first poll for the home, or after the chat of
# the agent went on (GatewayBridge.began), unless the record says that the runner answers there (Homes). So an outside
# adapter of the home polls first: its poll waits at most POLL_SECONDS, and after a fault it tries again at most 60
# seconds later. A turn of that time waits (grace_left).
GRACE_SECONDS = 90
# What a person does for a home that counts as one of an outside adapter only because the record was lost
# (Homes.unsure). The log, `status` of the runner and the chat of the home say it.
UNSURE = ('If this Mac has no program of its own for this agent, run `coconuts agent use mote --take-over` '
          '(python -m coconut.runner use mote --take-over --data-dir <data folder>).')
KINDS = ('typing', 'send', 'edit', 'delete', 'done', 'delta', 'draft', 'tool', 'tool_result', 'subagent')


class GatewayUnavailable(RuntimeError):
    """No adapter took the turn. Nothing ran, so the turn can wait for another adapter."""


class GatewayStopped(RuntimeError):
    """The gateway went silent during a turn, usually because the harness or Coconuts restarted."""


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

    - `outside`: the homes for which an outside adapter ever polled. The runner of Coconuts never takes a turn there.
    - `bundled`: the homes of which the runner of Coconuts took a turn.
    - `chosen`: a person chose a harness with `python -m coconut.runner use <name>` (claim; with `--take-over` on a Mac that has `outside` homes). No home has a wait then.
    - `unsure`: the homes that a start wrote as `outside` after it lost the record (below), until an outside adapter
      polls for them. Nobody knows whether such a home has an outside adapter, so the log, `status` of the runner and
      the chat of the home name the way out (UNSURE).

    Only claim() empties `outside`: it is the step of a person that moves this Mac from an outside adapter to the
    runner of Coconuts. An outside adapter that still polls after it is in the record again at its next poll.

    A data folder without the record is from before the runner of Coconuts, or new. Each agent that answers in its chats
    there got its chat from an outside adapter, so the first start writes those homes as `outside`
    (GatewayBridge.seed). A new Mac has no such agent. A record that cannot be read, or that is not such a record, counts
    as no record: it goes to `homes.json.bad`, and the start writes the homes of the chats again, as `unsure` too. So a
    broken file never gives a home of an outside adapter to the runner.

    Two processes write the record: the service, and `use` of a person. Each write holds the lock file, reads the file
    again, changes it and writes it whole (change), with the file and its folder synced to the disk. The service looks
    at the file before each use (fresh), so it sees a `use` at once and never writes an older record over it.

    A write that fails, for example on a full disk, loses nothing while the process runs: what the process knows stays
    the record, no read of the older file replaces it, and each later change and each look (fresh, at most each
    RETRY_SECONDS) writes it again. Only a file that another process wrote in that time, a `use`, wins over it. A
    folder that cannot be made or locked is such a fault too: no step of the record raises.

    `read_only` is for `status`: it reads the file once and makes, moves and writes nothing.
    """

    RETRY_SECONDS = 5

    def __init__(self, root, read_only: bool = False):
        self.file = Path(root) / 'runner' / 'homes.json'
        self.read_only = read_only
        self.outside: set[str] = set()
        self.bundled: set[str] = set()
        self.unsure: set[str] = set()
        self.chosen = False
        self.stamp = None
        # A write failed, so the file is older than this object. `tried` is the time of that write.
        self.dirty, self.tried = False, 0.0
        if read_only:
            found = self._load()
        else:
            with self._locked():
                found = self._load()
        # `new`: no record. `lost`: there was a file, and it was no record.
        self.new, self.lost = not found, found is False

    @contextlib.contextmanager
    def _locked(self):
        lock = None
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            lock = open(self.file.with_name('homes.lock'), 'a')
            fcntl.flock(lock, fcntl.LOCK_EX)
        except OSError:
            # The write that follows fails too, and says so (_write).
            pass
        try:
            yield
        finally:
            if lock is not None:
                lock.close()

    def _stamp(self):
        try:
            found = self.file.stat()
        except OSError:
            return None
        return found.st_mtime_ns, found.st_size, found.st_ino

    def _load(self) -> bool | None:
        """Read the file into this object. None for no file. False for a file that is no record: it is set aside,
        unless this object only reads."""
        try:
            record = json.loads(self.file.read_text())
        except (FileNotFoundError, NotADirectoryError):
            return None
        except (OSError, ValueError):
            record = None
        if not (isinstance(record, dict) and isinstance(record.get('chosen'), bool) and all(
                isinstance(record.get(name, default), list) and all(isinstance(home, str) for home in record.get(name, []))
                for name, default in (('outside', None), ('bundled', None), ('unsure', [])))):
            if not self.read_only:
                import logging
                logging.getLogger(__name__).error('The record of the answerers of the homes cannot be read. It is now '
                                                  'homes.json.bad.')
                with contextlib.suppress(OSError):
                    os.replace(self.file, self.file.with_name('homes.json.bad'))
            return False
        self.outside, self.bundled, self.chosen = set(record['outside']), set(record['bundled']), record['chosen']
        self.unsure = set(record.get('unsure', []))
        self.stamp = self._stamp()
        return True

    def _write(self) -> None:
        """Write the record whole, and sync the file and its folder. After a fault this object stays the record, and
        a later change or look writes it again (dirty)."""
        name = None
        try:
            with tempfile.NamedTemporaryFile('w', dir=self.file.parent, prefix='.homes-', delete=False) as handle:
                name = handle.name
                json.dump({'outside': sorted(self.outside), 'bundled': sorted(self.bundled), 'chosen': self.chosen,
                           'unsure': sorted(self.unsure)}, handle, indent=1)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(name, self.file)
            name = None
            folder = os.open(self.file.parent, os.O_RDONLY)
            try:
                os.fsync(folder)
            finally:
                os.close(folder)
            self.stamp, self.dirty = self._stamp(), False
        except OSError:
            if not self.dirty:
                import logging
                logging.getLogger(__name__).exception('The record of the answerers of the homes was not written. The '
                                                      'service keeps it and writes it again later.')
            self.dirty, self.tried = True, time.monotonic()
            if name:
                with contextlib.suppress(OSError):
                    os.unlink(name)

    def fresh(self) -> None:
        """Take the file when another process changed it. A file that went away or went bad while this process runs is
        written again from what this process knows, and so is a record whose last write failed."""
        if self.read_only:
            return
        if self.dirty:
            if time.monotonic() - self.tried >= self.RETRY_SECONDS:
                with self._locked():
                    # Only a `use` writes the file from another process: it wins over what this process kept.
                    if self._stamp() == self.stamp or not self._load():
                        self._write()
                    else:
                        self.dirty = False
        elif self._stamp() != self.stamp:
            with self._locked():
                if not self._load():
                    self._write()

    def change(self, edit) -> None:
        """Read the record again, change it with `edit(self)`, and write it. A record whose last write failed is not
        read again: the file is older than this object, unless another process wrote it."""
        with self._locked():
            if not (self.dirty and self._stamp() == self.stamp):
                self._load()
            edit(self)
            self._write()

    @classmethod
    def claim(cls, root) -> list[str]:
        """A person chose a harness: forget the outside adapters, and wait for none. Return the homes that had one."""
        homes, had = cls(root), []

        def edit(record):
            had.extend(sorted(record.outside))
            record.outside, record.unsure, record.chosen = set(), set(), True
        homes.change(edit)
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
        # When the wait of each home began (GRACE_SECONDS): the first poll of the runner for it, or its chat going on.
        self.first: dict[str, float] = {}
        # Whether this service started the runner of Coconuts. server.main sets it. Without a runner no turn waits for one.
        self.bundled_on = False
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

    def seed(self, homes, person: bool = False) -> None:
        """At a start without a record (Homes): the homes of the agents that answer in their chats already have an
        outside adapter.

        A start that lost the record (a broken file) cannot know that, so it stays on the safe side and writes them as
        `unsure` too. One case is different: `person` says that this data folder has the setting file of the harness.
        Only `use` of a person writes that file, and no outside adapter does, and `use` empties `outside`. So the
        start writes no home as outside then. Each home has the wait of a new Mac (GRACE_SECONDS) instead, in which
        an outside adapter that still runs polls and gets its home back. `chosen` stays false, because it would end
        that wait. The sessions of the runner (`<data>/runner/sessions.json`) are no such evidence: they are kept by
        chat, not by home, and they stay when an outside adapter takes a home after the runner."""
        import logging
        with self.lock:
            if self.homes.new:
                found = {os.path.realpath(home) for home in homes}
                lost, self.homes.new = self.homes.lost, False
                if lost and person:
                    logging.getLogger(__name__).error(
                        'Coconuts lost the record of the answerers of the homes. A person chose the harness of this '
                        'Mac before, so the runner of Coconuts answers again, after a wait of %s seconds for each home.',
                        GRACE_SECONDS)
                    self.homes.change(lambda record: None)
                    return
                self.homes.change(lambda record: (record.outside.update(found),
                                                  record.unsure.update(found if lost else ())))
                if lost and found:
                    logging.getLogger(__name__).error(
                        'Coconuts lost the record of the answerers of the homes. It gives the runner of Coconuts no '
                        'turn of %s now. %s', ', '.join(sorted(found)), UNSURE)

    def unsure(self, home) -> bool:
        """Whether the home counts as one of an outside adapter only because a start lost the record (Homes.unsure)."""
        home = os.path.realpath(home)
        with self.lock:
            self.homes.fresh()
            record = self.homes
            return bool(record.unsure) and self._outside(home) and (home in record.unsure or home not in record.outside)

    def began(self, home) -> None:
        """The chat of the agent of the home went on now: the wait of the home begins (GRACE_SECONDS)."""
        with self.lock:
            self.first[os.path.realpath(home)] = time.monotonic()

    def _outside(self, home: str) -> bool:
        """Whether the home is one of an outside adapter. A Mac that has such homes and where no person chose a harness
        works with outside adapters: there a home that the runner never answered is one too, also before its adapter
        polled for the first time. The caller holds the lock."""
        record = self.homes
        return home in record.outside or (bool(record.outside) and not record.chosen and home not in record.bundled)

    def _grace(self, home: str) -> float:
        """The seconds for which the runner of Coconuts still gets no turn of the home. The caller holds the lock."""
        record = self.homes
        if record.chosen or home in record.bundled or self._outside(home):
            return 0.0
        first = self.first.get(home)
        return GRACE_SECONDS if first is None else max(0.0, first + GRACE_SECONDS - time.monotonic())

    def outside(self, home) -> bool:
        """Whether the home has an outside adapter (_outside), so the runner of Coconuts takes no turn there."""
        with self.lock:
            self.homes.fresh()
            return self._outside(os.path.realpath(home))

    def grace_left(self, home) -> float:
        """The seconds for which a turn of the home waits for the runner of Coconuts (GRACE_SECONDS): 0 without a runner,
        for a home of an outside adapter, for a home that the runner answered before, and after a person chose a
        harness."""
        with self.lock:
            if not self.bundled_on:
                return 0.0
            self.homes.fresh()
            return self._grace(os.path.realpath(home))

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
                # What the harness of the outside adapter lacks stays: the runner of Coconuts says nothing about it.
                lacking = None
            elif lacking:
                self.lacking[home] = lacking
            else:
                self.lacking.pop(home, None)
            while True:
                current = time.monotonic()
                self.homes.fresh()
                if not bundled and home not in self.homes.outside:
                    # The first poll of an outside adapter of this home: from now on only it answers there.
                    self.homes.change(lambda record: (record.outside.add(home), record.bundled.discard(home)))
                if not bundled and home in self.homes.unsure:
                    # The home has an outside adapter after all.
                    self.homes.change(lambda record: record.unsure.discard(home))
                if bundled:
                    self.first.setdefault(home, current)
                # The runner of Coconuts takes no turn of a home of an outside adapter, and none in the wait of the
                # home. Such a poll does not count as an adapter of the home (connected).
                outside = bundled and self._outside(home)
                grace = self._grace(home) if bundled else 0.0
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
                self.homes.change(lambda record: record.bundled.add(home))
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
                        raise RuntimeError('The Coconuts service stops.')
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

    A message of the agent is in the chat only when it is complete. A `draft` has the text so far of the message that
    the agent writes now: the phone of the member shows it until the message comes, and nothing keeps it. A `delta` of
    an older adapter is dropped.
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
        elif kind == 'draft':
            self.emit('draft', {'text': text})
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
