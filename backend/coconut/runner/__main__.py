"""The loop and the commands of the runner of Coconuts (see __init__.py).

    python -m coconut.runner run --data-dir <dir>              run the turns, until stopped (the service starts this)
    python -m coconut.runner status --json --data-dir <dir>    each harness: installed, signed in, and the chosen one
    python -m coconut.runner use <name> --data-dir <dir>       write the setting: a harness, or off
    python -m coconut.runner status --brief --data-dir <dir> [--home <agent folder>]
                                                               the chosen harness only, from files: no program runs
    python -m coconut.runner key --data-dir <dir>              keep the key of the model, read from standard input
    python -m coconut.runner key --remove --data-dir <dir>     remove that key
    python -m coconut.runner key [--remove] --json --data-dir <dir>
                                                               the same, and print {harness, key, changed}: never the key

`use <harness>` and `key` refuse on a Mac where an outside adapter answers for an agent (the record of the homes), and
on a Mac without that record while an agent has its chat on: `use` would hand that agent to this runner.
`--take-over` is the word of a person who wants that (outside_refusal).

`run` is one adapter of the gateway bridge (gateway_bridge.py), with the standard library only. It reads the address
and the token of the service in `<data>/gateway/bridge.json` at each call, because the service writes new ones at each
start. It asks the service for the agents of this Mac, and polls the bridge for the home of each agent whose chat is
connected.

The rules, the same for each harness:
- One process of the harness runs one turn of one chat, in the agent folder. A chat runs one turn at a time, and a
  later message of the chat waits for its turn. Other chats run at the same time.
- Each message of the agent goes to the chat at once (`send` with `interim`). A typing beat goes each BEAT seconds.
- While the agent writes a message, the text so far goes to the service as a `draft`, at most once in DRAFT_SECONDS.
  A draft is never a message: a draft that does not reach the service is lost, and the `send` has the whole text.
- `<data>/runner/sessions.json` keeps the session of each chat, by harness, so the next turn continues it. A session
  that the harness no longer has starts a new one.
- A stop from the bridge stops the turn with the stop line of the harness. A process that still runs STOP_SECONDS
  later is killed, with the commands that it started. Each process leads a process group of its own, and
  `<data>/runner/running.json` names the groups that run: a runner that starts ends the groups that a killed runner
  left, so a session never has two processes.
- A call to the service that fails is tried again some times. Only the answer of the service that it no longer runs a
  turn stops the turn.
- A harness that is missing or signed out makes one message in the chat, which says what the person does. The turn
  ends there, so the chat shows only that message.
- The runner polls for no home that has an outside adapter (`outside` of an agent in GET /v1/team/bots).
- The end of a turn is `done` with the outcome and the usage that the harness reported.
- The runner ends when its service is gone, and stops its processes first.
"""
from __future__ import annotations

import argparse
import collections
import json
import logging
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import NAMES, OFF, SERVICE, choose, chosen, harness, setting

log = logging.getLogger('coconut.runner')

# `status --brief` asks a harness whether it is signed in at most once in BRIEF_SECONDS, for at most BRIEF_WAIT seconds.
# An ask without an answer ("nobody knows") is asked again after BRIEF_UNKNOWN seconds.
BRIEF_SECONDS = 60
BRIEF_UNKNOWN = 10
BRIEF_WAIT = 4
# The service ends a turn whose adapter is silent for 90 seconds (gateway_bridge.SILENT_SECONDS).
BEAT = 20
# The text that the agent writes now goes to the service at most this often, from DRAFT_START characters on.
DRAFT_SECONDS = 0.3
DRAFT_START = 12
POLL_SECONDS = 25
STOP_SECONDS = 15
# A call for an event that gets no answer is tried this often, one second apart.
TRIES = 4
# A log of the harness over this size becomes harness.log.1, and the older one goes.
LOG_BYTES = 5_000_000
# How often the runner reads the agents of this Mac again.
AGENTS_SECONDS = 10
# The fields of the usage of a `done` (usage.GATEWAY_USAGE), without `harness`, `session` and `resumed`.
USAGE = ('model', 'provider', 'total', 'cost_usd', 'input_tokens', 'output_tokens', 'cache_read_tokens',
         'cache_write_tokens', 'reasoning_tokens')
# Requests go to loopback only, never through a proxy from the environment.
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
# This runner gives the agent no tool of Coconuts, so a rule of the chat that names a card of the app gets this line.
NO_TOOLS = ('This run has no card of Coconuts: a question for a person is a GitHub issue on the private repo, and a '
            'message that you write shows in this chat at once.')


class Unreachable(RuntimeError):
    """The service did not answer, or refused the call."""


class Bridge:
    """The loopback routes of the service of one data folder."""

    def __init__(self, data: Path):
        self.file = data / 'gateway' / 'bridge.json'

    def call(self, route: str, payload: dict | None = None, wait: float = 30) -> dict:
        try:
            address = json.loads(self.file.read_text())
            request = urllib.request.Request(
                address['url'].rstrip('/') + route, data=None if payload is None else json.dumps(payload).encode(),
                headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + address['token']})
            with OPENER.open(request, timeout=wait) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            raise Unreachable(f'Coconuts refused {route}: HTTP {error.code}') from None
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise Unreachable(f'Coconuts did not answer {route} ({type(error).__name__})') from None

    def event(self, turn: str, kind: str, **fields) -> bool | None:
        """Report one event of a turn. False when the service no longer runs the turn, and None when the service
        did not answer in TRIES tries: that says nothing about the turn."""
        for attempt in range(TRIES):
            try:
                return self.call('/v1/gateway/events', dict(fields, turn_id=turn, kind=kind)).get('ok') is True
            except Unreachable as error:
                log.warning('%s', error)
                if attempt + 1 < TRIES:
                    time.sleep(1)
        return None


def rotate(path: Path) -> None:
    """Keep a log under LOG_BYTES: a larger one becomes `<name>.1`."""
    try:
        if path.stat().st_size > LOG_BYTES:
            os.replace(path, path.with_name(path.name + '.1'))
    except OSError:
        pass


def started(pid: int) -> str:
    """When a process started, as `ps` says it, or '' for no such process."""
    try:
        return subprocess.run(['ps', '-o', 'lstart=', '-p', str(pid)], capture_output=True, text=True,
                              timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def prompt(turn: dict) -> str:
    """The text of one turn for the agent: the rules of the chat, what the chat said before, then the message."""
    team = turn.get('team') if isinstance(turn.get('team'), dict) else {}
    parts = [f'(Coconuts, the chat "{turn.get("chat_name") or "Coconut"}". {team.get("rules") or ""} {NO_TOOLS})']
    if team.get('context'):
        parts.append(str(team['context']))
    answered = team.get('reply_to') if isinstance(team.get('reply_to'), dict) else {}
    if answered.get('text'):
        parts.append('This message answers:\n' + str(answered['text']))
    return '\n\n'.join(parts + [str(turn.get('text') or '')])


class Chat:
    """One chat of one agent: its waiting turns, and the one process that runs now."""

    def __init__(self, runner: 'Runner', home: str, chat: str):
        self.runner, self.home, self.id = runner, Path(home), chat
        self.lock = threading.Lock()
        self.waiting: collections.deque = collections.deque()
        self.working = False
        self.current: str | None = None
        self.process: subprocess.Popen | None = None
        self.stopped = False
        self.writing = threading.Lock()

    def put(self, turn: dict) -> None:
        with self.lock:
            self.waiting.append(turn)
            if self.working:
                return
            self.working = True
        threading.Thread(target=self.work, name='runner-chat', daemon=True).start()

    def turns(self) -> list[str]:
        with self.lock:
            return [turn['id'] for turn in self.waiting] + ([self.current] if self.current else [])

    def work(self) -> None:
        while True:
            with self.lock:
                if not self.waiting:
                    self.working = False
                    return
                turn = self.waiting.popleft()
                self.current, self.stopped = turn['id'], False
            try:
                # The first beat also asks whether the service still runs the turn: a stop can come while it waits.
                # Only that answer drops the turn. Each turn that runs ends with a `done`.
                if self.runner.bridge.event(turn['id'], 'typing') is not False:
                    threading.Thread(target=self.beat, args=(turn['id'],), daemon=True).start()
                    outcome, spent = self.turn(turn)
                    self.runner.bridge.event(turn['id'], 'done', outcome=outcome, **({'usage': spent} if spent else {}))
            except Exception:
                log.exception('A turn failed in the runner.')
                self.runner.bridge.event(turn['id'], 'done', outcome='failure')
            finally:
                with self.lock:
                    self.current = None

    def beat(self, turn: str) -> None:
        while not self.runner.stopping.wait(BEAT) and self.current == turn:
            if self.runner.bridge.event(turn, 'typing') is False and self.current == turn:
                # The service no longer runs this turn, for example after its restart.
                self.stop()

    def check(self) -> None:
        """After a stop of this chat from the bridge: stop the running turn and drop each waiting turn that the service
        no longer runs. The bridge names a stop by its chat, so each turn is asked."""
        with self.lock:
            waiting, current = list(self.waiting), self.current
        for turn in waiting:
            if self.runner.bridge.event(turn['id'], 'typing') is False:
                with self.lock:
                    if turn in self.waiting:
                        self.waiting.remove(turn)
        if current and self.runner.bridge.event(current, 'typing') is False and self.current == current:
            self.stop()

    def stop(self) -> None:
        """Stop the running turn: the stop line of the harness, then a kill after STOP_SECONDS."""
        with self.lock:
            process, again = self.process, self.stopped
            # A stop that comes before the process starts ends the turn at its start (run).
            self.stopped = True
        if process is not None and not again:
            threading.Thread(target=self._stop, args=(process,), daemon=True).start()

    def _stop(self, process: subprocess.Popen) -> None:
        # A harness that has not read the start of the turn yet drops a stop line, so the line goes each second until
        # the turn ends.
        for _ in range(STOP_SECONDS):
            if process.poll() is not None or self.process is not process:
                return
            self._write(process, self.runner.harness.stop())
            time.sleep(1)
        self.kill(process)

    @staticmethod
    def kill(process: subprocess.Popen) -> None:
        """Kill the process and the commands that it started: it leads a process group of its own. The group is
        killed also when its leader ended, because a command of the turn can still run. The caller has not waited for
        the leader yet, so its ID still names this group."""
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        if process.poll() is None:
            try:
                os.kill(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass

    def leave(self, process: subprocess.Popen) -> None:
        """Wait up to STOP_SECONDS for the end of the process, then kill what is left of its group, then take its
        status. The wait does not take the status: until then the ID of the leader names its group and no other."""
        end = time.monotonic() + STOP_SECONDS
        while time.monotonic() < end:
            try:
                if os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOWAIT | os.WNOHANG) is not None:
                    break
            except OSError:
                break
            time.sleep(0.05)
        self.kill(process)
        process.wait()

    def _write(self, process: subprocess.Popen, line: dict) -> None:
        # One line at a time: the start of a turn and a stop come from two threads.
        with self.writing:
            try:
                process.stdin.write(json.dumps(line) + '\n')
                process.stdin.flush()
            except (OSError, ValueError):
                pass

    def say(self, turn: dict, key: str, text: str) -> bool:
        """Send one message of the agent. False when the service did not get it in each try."""
        # `interim` marks a complete message: the service shows it at once.
        return self.runner.bridge.event(turn['id'], 'send', message_id=f'{turn["id"]}:{key}', text=text,
                                        interim=True) is not None

    def draft(self, turn: dict, written: list, piece: str) -> None:
        """Add a piece to the message that the agent writes now, and report the text so far when it is due.
        `written` is the text and the time of the last report. One try only: the next draft or the `send` has more."""
        written[0] += piece
        if len(written[0].strip()) < DRAFT_START or time.monotonic() - written[1] < DRAFT_SECONDS:
            return
        written[1] = time.monotonic()
        try:
            self.runner.bridge.call('/v1/gateway/events', {'turn_id': turn['id'], 'kind': 'draft', 'text': written[0]})
        except Unreachable:
            pass

    def turn(self, turn: dict) -> tuple[str, dict | None]:
        """Run one turn. Return the outcome and the usage of its `done`."""
        tool = self.runner.harness
        if not self.home.is_dir():
            log.warning('The agent folder of a turn is not there.')
            return 'failure', None
        signed = tool.account(self.home)['signed_in'] if tool.installed() else False
        if signed is None:
            log.warning('A turn did not run: the harness %s did not say whether it is signed in.', tool.name)
            return 'failure', None
        problem = tool.MISSING if not tool.installed() else None if signed else tool.SIGNED_OUT
        problem = problem or tool.prepare(self.home)
        if problem:
            # The message is the whole answer. A failed turn would add a second message of the service to it.
            log.warning('A turn did not run: the harness %s is %s.', tool.name,
                        {tool.MISSING: 'missing', tool.SIGNED_OUT: 'signed out'}.get(problem, 'not usable in the agent folder'))
            return ('success' if self.say(turn, 'runner', problem) else 'failure'), None
        session = self.runner.session(self.id)
        if session and tool.session_lost(self.home, session):
            log.warning('The harness %s no longer has the session of a chat. The chat starts a new one.', tool.name)
            session = self.runner.session(self.id, forget=True)
        outcome, spent, lost = self.run(turn, session)
        if session and lost and not self.stopped:
            # Only the word of the harness that the session is gone forgets it. A run that fails in another way, for
            # example a process that ends before its first line, is a failed turn, and the chat keeps its session.
            log.warning('The harness %s no longer has the session of a chat. The chat starts a new one.', tool.name)
            self.runner.session(self.id, forget=True)
            outcome, spent, lost = self.run(turn, None)
        return outcome, spent

    def run(self, turn: dict, session: str | None) -> tuple[str, dict | None, bool]:
        """One process of the harness for one turn. Return the outcome, the usage, and whether the harness said that
        it no longer has the session."""
        tool, resumed = self.runner.harness, bool(session)
        arguments, env = tool.command_line(self.home, session)
        rotate(self.runner.data / 'logs' / 'harness.log')
        with open(self.runner.data / 'logs' / 'harness.log', 'ab') as errors:
            # A session of its own, so a kill reaches each command of the turn and a Ctrl-C at a terminal reaches none.
            process = subprocess.Popen(arguments, cwd=self.home, env=env, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=errors, text=True, bufsize=1,
                                       start_new_session=True)
        self.process = process
        self.runner.track(process)
        memory, used, outcome, lost, note, sent, written = {}, {}, None, False, '', True, ['', 0.0]
        try:
            if self.stopped:
                return 'failure', None, False
            self._write(process, tool.prompt(prompt(turn)))
            for line in process.stdout:
                for event in tool.events(line, memory):
                    if event[0] == 'session':
                        session = self.runner.session(self.id, event[1])
                    elif event[0] == 'send':
                        sent = self.say(turn, event[1], event[2]) and sent
                        # The message is complete: the next piece starts the draft of the next message.
                        written[0] = ''
                    elif event[0] == 'text':
                        self.draft(turn, written, event[1])
                    elif event[0] == 'usage':
                        used.update(event[1])
                    elif event[0] == 'note':
                        note = event[1]
                    elif event[0] == 'end':
                        outcome = event[1]
                    elif event[0] == 'lost':
                        # Nothing of the turn ran. With a session, the caller starts the turn again in a new one.
                        outcome, lost = 'failed', True
                if outcome:
                    break
        finally:
            # The end of the input ends the process. One that still runs STOP_SECONDS later is killed.
            try:
                process.stdin.close()
            except OSError:
                pass
            self.leave(process)
            process.stdout.close()
            self.runner.untrack(process)
            self.process = None
        if outcome != 'success':
            log.warning('A turn on %s ended as %s. %s', tool.name, outcome or 'a process that ended early',
                        note[:300])
        spent = {name: used[name] for name in USAGE if used.get(name) is not None}
        if not any(spent.get(name) for name in USAGE[3:]):
            spent = None
        elif session:
            spent.update(harness=tool.name, session=session)
            if spent.get('total') and resumed:
                spent['resumed'] = True
        else:
            spent.pop('total', None)
            spent['harness'] = tool.name
        if not sent:
            # A message did not reach the service: the chat does not have the whole answer.
            log.warning('A message of a turn did not reach the service. The turn fails.')
        return ('success' if outcome == 'success' and sent else 'failure'), spent, lost


class Runner:
    def __init__(self, data: Path, name: str):
        self.data = data
        self.harness = harness(name, data)
        self.bridge = Bridge(data)
        self.stopping = threading.Event()
        self.lock = threading.Lock()
        self.chats: dict[tuple[str, str], Chat] = {}
        self.homes: dict[str, threading.Thread] = {}
        self.wanted: set[str] = set()
        self.processes: set[subprocess.Popen] = set()
        self.running = data / 'runner' / 'running.json'
        self.end_left()
        self.file = data / 'runner' / 'sessions.json'
        try:
            self.sessions = json.loads(self.file.read_text())
        except (OSError, ValueError):
            self.sessions = {}
        if not isinstance(self.sessions, dict):
            self.sessions = {}

    def _groups(self, change=None) -> dict:
        """The process groups of the turns that run, by the ID of their leader, with the start of the leader. With
        `change`, change the record and write it. The caller holds no lock."""
        with self.lock:
            try:
                groups = json.loads(self.running.read_text())
            except (OSError, ValueError):
                groups = {}
            groups = groups if isinstance(groups, dict) else {}
            if change:
                change(groups)
                try:
                    self.running.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    with tempfile.NamedTemporaryFile('w', dir=self.running.parent, prefix='.running-',
                                                     delete=False) as handle:
                        handle.write(json.dumps(groups))
                    os.replace(handle.name, self.running)
                except OSError:
                    log.exception('The record of the running processes was not written.')
            return groups

    def track(self, process: subprocess.Popen) -> None:
        self.processes.add(process)
        self._groups(lambda groups: groups.__setitem__(str(process.pid), started(process.pid)))

    def untrack(self, process: subprocess.Popen) -> None:
        self.processes.discard(process)
        self._groups(lambda groups: groups.pop(str(process.pid), None))

    def end_left(self) -> None:
        """End the harness processes that an earlier runner of this data folder left, for example one that was killed:
        such a process still runs its turn, and the next turn of its chat would start a second process on its session.
        A group is ours when its leader still has the start time of the record, or when the leader is gone and
        processes of the group are left. An ID that another program has now, with another start time, stays."""
        groups = self._groups()
        if not groups:
            return
        try:
            rows = subprocess.run(['ps', '-axo', 'pid=,pgid='], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return
        members: dict[str, list[str]] = {}
        for row in rows.splitlines():
            fields = row.split()
            if len(fields) == 2:
                members.setdefault(fields[1], []).append(fields[0])
        for leader, start in groups.items():
            found = members.get(leader) or []
            if not leader.isdigit() or not found or (leader in found and started(int(leader)) != start):
                continue
            log.warning('A harness process of an earlier runner still ran. The runner ends it.')
            try:
                os.killpg(int(leader), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        self._groups(lambda groups: groups.clear())

    def session(self, chat: str, new: str | None = None, forget: bool = False) -> str | None:
        """The session of a chat on this harness. `new` keeps one, and `forget` drops it."""
        with self.lock:
            mine = self.sessions.setdefault(self.harness.name, {})
            if forget:
                mine.pop(chat, None)
            elif new and mine.get(chat) != new:
                mine[chat] = new
            else:
                return mine.get(chat)
            self.file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            temporary = self.file.with_name(self.file.name + '.new')
            temporary.write_text(json.dumps(self.sessions, indent=1) + '\n')
            os.replace(temporary, self.file)
            return mine.get(chat)

    def poll(self, home: str) -> None:
        """Take the turns of one agent folder, until the agent no longer answers in its chats."""
        failures, told = 0, False
        while not self.stopping.is_set() and home in self.wanted:
            with self.lock:
                chats = [chat for (place, _), chat in self.chats.items() if place == home]
            active = sorted(turn for chat in chats for turn in chat.turns())
            try:
                answer = self.bridge.call('/v1/gateway/poll', {'home': home, 'active': active, 'wait': POLL_SECONDS,
                                                               'bundled': True}, wait=POLL_SECONDS + 20)
                failures = 0
            except Unreachable as error:
                failures += 1
                log.warning('%s', error)
                self.stopping.wait(min(60, 2 ** failures))
                continue
            if bool(answer.get('outside')) != told:
                told = not told
                log.warning('An outside adapter %s the turns of an agent folder.',
                            'takes' if told else 'no longer takes')
            for turn in answer.get('turns') or []:
                with self.lock:
                    chat = self.chats.setdefault((home, turn['chat_id']), Chat(self, home, turn['chat_id']))
                chat.put(turn)
            if answer.get('stop') or answer.get('unknown'):
                stopped = set(answer.get('stop') or [])
                for chat in chats:
                    if chat.id in stopped or set(chat.turns()) & set(answer.get('unknown') or []):
                        threading.Thread(target=chat.check, daemon=True).start()
        with self.lock:
            self.homes.pop(home, None)

    def run(self) -> None:
        """Poll for each agent whose chat is connected, until a stop or until the service is gone."""
        # The service that started this runner, by the ID that it gave. A service that was killed before this line
        # is gone already: the parent that the system names now is not the service.
        given = os.environ.get(SERVICE, '')
        parent = int(given) if given.isdigit() else os.getppid()
        (self.data / 'logs').mkdir(mode=0o700, exist_ok=True)
        log.warning('The runner starts with the harness %s.', self.harness.name)
        read = 0.0
        try:
            while not self.stopping.wait(1):
                if os.getppid() != parent:
                    log.warning('The service of this runner is gone. The runner stops.')
                    return
                if time.monotonic() - read < AGENTS_SECONDS:
                    continue
                read = time.monotonic()
                try:
                    agents = self.bridge.call('/v1/team/bots').get('bots') or []
                except Unreachable:
                    continue
                self.wanted = {agent['home'] for agent in agents if agent.get('chat') is True and agent.get('home')
                               and not agent.get('outside')}
                with self.lock:
                    for home in self.wanted - set(self.homes):
                        self.homes[home] = threading.Thread(target=self.poll, args=(home,), name='runner-home',
                                                            daemon=True)
                        self.homes[home].start()
        finally:
            self.close()

    def close(self) -> None:
        self.stopping.set()
        for process in list(self.processes):
            Chat.kill(process)


def status(data: Path) -> dict:
    """Each harness, the chosen one and whether it is the default, and the answerer of each home of the record. It names
    no secret: an account is the label that the harness itself reports."""
    from ..gateway_bridge import UNSURE, Homes
    # A read only: `status` makes, moves and writes nothing.
    homes = Homes(data, read_only=True)
    found = []
    for name in NAMES:
        tool = harness(name, data)
        found.append({'name': name, 'label': tool.label, 'installed': tool.installed(), 'path': tool.binary(),
                      **tool.account()})
    name, was_set = setting(data)
    return {'harness': chosen(data), 'setting': name, 'default': not was_set, 'harnesses': found,
            # `unsure` of a home: a start lost the record and wrote the home as outside. `note` says what a person does.
            **({'note': UNSURE} if homes.unsure else {}),
            # A home with `outside` has an outside adapter, and the runner takes no turn there until a person runs `use`.
            # `signed_in` is of the chosen harness for that home. For mote, `key_in` says where its key is: 'home' for the
            # `.env` of the agent folder, 'data' for the key file of the data folder.
            'homes': [{'home': home, 'outside': home in homes.outside, 'bundled': home in homes.bundled,
                       'unsure': home in homes.unsure,
                       **({name: value for name, value in harness(chosen(data), data).account(Path(home)).items()
                           if name in ('signed_in', 'key_in')} if chosen(data) else {})}
                      for home in sorted(homes.outside | homes.bundled)]}


def brief(data: Path, home: Path | None) -> dict:
    """The chosen harness for the set-up (`coconuts setup --json` and the setup window, every two seconds): its name,
    whether it is there, whether it has the key that it takes, whether it is signed in, and the persona file of the
    agent folder. `key` is true or false, never the key, and null for a harness that takes none. `signed_in` of a
    harness that signs in by itself is asked at most once in BRIEF_SECONDS, for at most BRIEF_WAIT seconds, and kept
    in `<data>/runner/signed-in.json`; null says that nobody knows. Else it reads files only. `outside` names the
    homes for which an outside adapter answers: the runner takes no turn there. The record of the homes is a read
    only: this makes no lock file and moves no file."""
    from ..gateway_bridge import Homes
    name, was_set = setting(data)
    outside = sorted(Homes(data, read_only=True).outside)
    if chosen(data) is None:
        return {'harness': None, 'default': not was_set, 'outside': outside}
    tool = harness(name, data)
    installed = tool.installed()
    signed = tool.has_key(home) if tool.takes_key else (signed_in(data, tool) if installed else False)
    return {'harness': name, 'default': not was_set, 'label': tool.label, 'installed': installed,
            'takes_key': tool.takes_key, 'key': tool.has_key(home), 'signed_in': signed, 'sign_in': tool.sign_in.format(
                file=getattr(tool, 'key_file', '')), 'persona': tool.persona,
            'persona_there': bool(home and tool.persona and (home / tool.persona).is_file()), 'outside': outside}


def signed_in(data: Path, tool) -> bool | None:
    """Whether a harness that signs in by itself is signed in, from the answer of the last BRIEF_SECONDS or a new ask."""
    path = data / 'runner' / 'signed-in.json'
    try:
        kept = json.loads(path.read_text())
        known = isinstance(kept['signed_in'], bool)
        if kept['harness'] == tool.name and 0 <= time.time() - kept['at'] < (BRIEF_SECONDS if known else BRIEF_UNKNOWN):
            return kept['signed_in'] if known else None
    except (OSError, ValueError, KeyError, TypeError):
        pass
    answer = tool.signed_in(BRIEF_WAIT)
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        new = path.with_name(path.name + '.new')
        new.write_text(json.dumps({'harness': tool.name, 'at': time.time(), 'signed_in': answer}))
        os.replace(new, path)
    except OSError:
        pass
    return answer


def chats_on(data: Path) -> bool | None:
    """Whether an agent of this Mac has its chat on, from the store of the service, as a read. None when the store is
    there and does not say."""
    import sqlite3
    store = data / 'coconut.sqlite3'
    if not store.is_file():
        return False
    try:
        db = sqlite3.connect(f'{store.as_uri()}?mode=ro', uri=True, timeout=5)
        try:
            return any(json.loads(row[0]).get('chat') is True for row in db.execute('SELECT data FROM bots'))
        finally:
            db.close()
    except (sqlite3.Error, ValueError, AttributeError):
        return None


def outside_refusal(data: Path) -> str | None:
    """Why `use <harness>` and `key` stop on this Mac, or None. It is the rule of the service (GatewayBridge.seed and
    _outside): an outside adapter answers for a home of the record, or there is no record that can be read while an
    agent of this Mac has its chat on, and such an agent got its chat from an outside adapter. A store that does not
    say counts as a chat that is on. The record is a read only: no lock file, and no file moves."""
    from ..gateway_bridge import Homes
    record = Homes(data, read_only=True)
    homes = sorted(record.outside | record.unsure)
    end = ('This command would hand that agent to the runner, so it changed nothing. To do that on purpose, stop '
           'your program if there is one, then run the command again with --take-over.')
    if homes:
        return f'A program of your own answers for the agent in {", ".join(homes)}, not the runner of Coconuts. {end}'
    if record.new and chats_on(data) is not False:
        return ('Coconuts has no record of which program answers for the agents of this Mac, and an agent has its chat '
                f'on: a program of your own can answer for it. {end}')
    return None


def read_key() -> str:
    """The key from standard input. A terminal asks for it and does not show it."""
    if sys.stdin.isatty():
        import getpass
        return getpass.getpass('Key of the model (it does not show): ')
    return sys.stdin.read(4096)


def keep_key(data: Path, remove: bool, as_json: bool = False) -> int:
    """Keep or remove the key of the model. With `as_json`, the output is one JSON object: the harness, whether it has
    a key now, and whether this run changed that. No output has the key."""
    def answer(key: bool, changed: bool) -> None:
        print(json.dumps({'harness': name, 'key': key, 'changed': changed}, indent=2, sort_keys=True))

    name = chosen(data) or setting(data)[0]
    if name == OFF:
        print('The runner of Coconuts is off. Choose a harness first: coconuts agent use <harness>.', file=sys.stderr)
        return 1
    tool = harness(name, data)
    if remove:
        removed = tool.remove_key()
        if as_json:
            answer(False, bool(removed))
        else:
            print(f'Coconuts removed the key of the model of {tool.label}.' if removed
                  else f'Coconuts keeps no key of a model for {tool.label}. Nothing changed.')
        return 0
    try:
        tool.set_key(read_key())
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    except OSError as error:
        print(f'Coconuts could not write the key file ({type(error).__name__}). Nothing changed.', file=sys.stderr)
        return 1
    # Never the key, and never a part of it.
    if as_json:
        answer(True, True)
        return 0
    print(f'Coconuts keeps the key of the model for {tool.label}, in a file that only you can read. '
          'The next message to the agent uses it.' + tool.key_note)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='python -m coconut.runner', description='The runner of Coconuts.')
    commands = parser.add_subparsers(dest='command', required=True)
    for name, about in (('run', 'Run the turns of the agents, until stopped.'),
                        ('status', 'Say which harness is installed, signed in and chosen.'),
                        ('use', 'Choose the harness of this Mac.'),
                        ('key', 'Keep the key of the model, read from standard input.')):
        command = commands.add_parser(name, help=about)
        if name == 'use':
            command.add_argument('name', choices=(*NAMES, OFF))
        if name == 'status':
            command.add_argument('--json', action='store_true')
            command.add_argument('--brief', action='store_true')
            command.add_argument('--home', type=Path)
        if name == 'key':
            command.add_argument('--remove', action='store_true')
            command.add_argument('--json', action='store_true')
        if name in ('key', 'use'):
            command.add_argument('--take-over', action='store_true')
        command.add_argument('--data-dir', type=Path, required=True)
    args = parser.parse_args(argv)
    data = args.data_dir.expanduser().resolve()
    if args.command in ('use', 'key') and not args.take_over and getattr(args, 'name', None) != OFF \
            and not getattr(args, 'remove', False):
        refusal = outside_refusal(data)
        if refusal:
            print(refusal, file=sys.stderr)
            return 3
    if args.command == 'use':
        had = choose(data, args.name)
        # The answer of the harness before is not the answer of this one.
        (data / 'runner' / 'signed-in.json').unlink(missing_ok=True)
        if args.name == OFF:
            print('The runner of Coconuts is off. The Coconuts service starts no runner at its next start.')
        else:
            print(f'The harness of this Mac is {args.name}. The Coconuts service starts its runner at its next start.')
        for home in had:
            print(f'An outside adapter answered for {home}. The runner answers there from the next start. Stop that '
                  'adapter: while it polls, it keeps the turns.')
        return 0
    if args.command == 'key':
        return keep_key(data, args.remove, args.json)
    if args.command == 'status' and args.brief:
        print(json.dumps(brief(data, args.home.expanduser() if args.home else None), indent=1))
        return 0
    if args.command == 'status':
        answer = status(data)
        if args.json:
            print(json.dumps(answer, indent=1))
        else:
            print('Harness: ' + (answer['harness'] or 'off. No runner starts.')
                  + (' (the default)' if answer['default'] else ''))
            for home in answer['homes']:
                if home['unsure']:
                    print(f'{home["home"]}: Coconuts lost its record of the answerers, so the runner takes no turn '
                          f'there. {answer["note"]}')
                elif home['outside']:
                    print(f'{home["home"]}: an outside adapter answers. The runner takes no turn there.')
            for found in answer['harnesses']:
                state = ('signed in' if found['signed_in'] else 'signed out') if found['installed'] else 'not installed'
                print(f'{found["name"]}: {state}' + ('' if found['signed_in'] else f'. {found["sign_in"]}'))
        return 0
    name = chosen(data)
    if name is None:
        print('The runner is off, so it does not start. Run: python -m coconut.runner use <name> '
              '--data-dir <dir>.', file=sys.stderr)
        return 1
    logging.basicConfig(format='%(asctime)s %(message)s', level=logging.WARNING)
    runner = Runner(data, name)

    def stop(signum, frame):
        runner.stopping.set()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    runner.run()
    return 0


if __name__ == '__main__':
    sys.exit(main())
