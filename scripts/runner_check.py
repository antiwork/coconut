#!/usr/bin/env python3
"""Check the runner of Coconuts (backend/coconut/runner/) against a service of its own, with no real model and no key.

    python3 scripts/runner_check.py

It makes a scratch data folder under /tmp, starts the service of this checkout in this process on a free port of
127.0.0.1, declares one agent, and starts the runner as the service does (runner.RunnerChild). A turn goes in with
GatewayBridge.submit_turn, as team_turns.py gives one, and the check reads what the chat would get (follow). It never
uses the data folder, the bridge file or the port of an installed Coconuts.

The harnesses are real code with a stand-in at the far end:
- mote is the copy in vendor/mote, and its model is a small server here that speaks the Messages API (ModelServer). The
  key file of the scratch folder names that server and a key that is no key. Without vendor/mote, its checks are skipped.
- Claude Code is a script that speaks stream-json (FAKE_CLAUDE), found through COCONUT_CLAUDE.

The wait after a start of the service (gateway_bridge.GRACE_SECONDS, 90 seconds) is GRACE seconds in the service of
the check, so the check does not wait a minute and a half for each start. The service of the check also holds a poll
for POLL seconds at most, not 25. The service holds the poll of a runner that ended until its time is over, and such a
poll can take one turn, which the next poll of the living runner then takes again 5 seconds later
(gateway_bridge.HANDOFF_SECONDS). That is how the bridge works for each adapter that restarts. The check stops runners
on purpose, so it waits until such a poll is over before it gives the next turn. Nothing else of the bridge is changed.

Each line of the output is one check. The exit status is 1 when a check fails.
"""
from __future__ import annotations

import contextlib
import io
import json
import logging
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

from coconut import gateway_bridge, runner  # noqa: E402
from coconut.runner import __main__ as loop  # noqa: E402
from coconut.server import APIServer  # noqa: E402
from coconut.service import Service  # noqa: E402
from coconut.team_turns import UNFINISHED  # noqa: E402
from coconut.usage import GATEWAY_USAGE, checked_usage  # noqa: E402

# The wait after a start, in the service of this process (see above).
GRACE = 4
# The longest time for which the service of this process holds a poll (see above).
POLL = 3
OUTSIDE = 'from outside'

FAKE_CLAUDE = r'''#!/usr/bin/env python3
"""A stand-in for Claude Code: `auth status --json`, and `-p` with stream-json in and out."""
import json, pathlib, subprocess, sys, time, uuid
args = sys.argv[1:]
here = pathlib.Path(__file__).parent
if (here / 'crash').exists() and args[:2] != ['auth', 'status']:
    sys.exit(1)  # as a process that ends before its first line, for example in an update
if args[:2] == ['auth', 'status']:
    signed = not (here / 'signed-out').exists()
    print(json.dumps({'loggedIn': signed, 'authMethod': 'fake' if signed else 'none'}))
    sys.exit(0)
resumed = '--resume' in args
session = args[args.index('--resume') + 1] if resumed else str(uuid.uuid4())
def out(value):
    print(json.dumps(value), flush=True)
known = here / 'sessions.txt'
if resumed and session not in (known.read_text().split() if known.exists() else []):
    # As Claude Code 2.1.341 answers --resume with a session that it does not have.
    out({'type': 'result', 'subtype': 'error_during_execution', 'is_error': True, 'num_turns': 0,
         'errors': [f'No conversation found with session ID: {session}'],
         'startup_failure_reason': 'resume_target_not_found', 'session_id': str(uuid.uuid4())})
    sys.exit(1)
with known.open('a') as file:
    file.write(session + '\n')
out({'type': 'system', 'subtype': 'init', 'session_id': session, 'claude_code_version': '2.1.341'})
for line in sys.stdin:
    event = json.loads(line)
    if event.get('type') != 'user':
        continue
    text = event['message']['content'].rsplit('\n\n', 1)[-1]
    if 'command' in text:
        # A command of the turn that still runs when the turn ends, in the process group of this process.
        (here / 'command.pid').write_text(str(subprocess.Popen(['sleep', '300']).pid))
    if 'hang' in text:
        stop = json.loads(sys.stdin.readline() or '{}')
        if (stop.get('request') or {}).get('subtype') == 'interrupt':
            out({'type': 'result', 'subtype': 'error_during_execution', 'terminal_reason': 'aborted_streaming'})
        continue
    if 'slow' in text:
        time.sleep(3)
    out({'type': 'assistant', 'uuid': str(uuid.uuid4()), 'message': {'id': 'm', 'content': [
        {'type': 'text', 'text': f'pong: {text} resumed={resumed}'}]}})
    out({'type': 'result', 'subtype': 'success', 'is_error': False, 'total_cost_usd': 0.01, 'modelUsage': {
        'fake-model': {'inputTokens': 12, 'outputTokens': 5, 'cacheReadInputTokens': 3,
                       'cacheCreationInputTokens': 1}}})
'''


class ModelServer(ThreadingHTTPServer):
    """A stand-in for the Messages API: it answers the last message of each request as one streamed text."""
    daemon_threads = True

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', '0'))))
            asked = [message for message in body.get('messages') or [] if message.get('role') == 'user']
            content = asked[-1]['content'] if asked else ''
            if not isinstance(content, str):
                content = '\n'.join(block.get('text', '') for block in content if isinstance(block, dict))
            text = content.rsplit('\n\n', 1)[-1]
            if 'hang' in text:
                time.sleep(120)
            if 'slow' in text:
                time.sleep(3)
            events = [
                {'type': 'message_start', 'message': {
                    'id': 'msg_check', 'type': 'message', 'role': 'assistant', 'model': body.get('model'),
                    'content': [], 'stop_reason': None, 'stop_sequence': None,
                    'usage': {'input_tokens': 12, 'cache_creation_input_tokens': 1, 'cache_read_input_tokens': 3,
                              'output_tokens': 1}}},
                {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}},
                {'type': 'content_block_delta', 'index': 0, 'delta': {
                    'type': 'text_delta', 'text': f'pong: {text} turns={len(asked)}'}},
                {'type': 'content_block_stop', 'index': 0},
                {'type': 'message_delta', 'delta': {'stop_reason': 'end_turn', 'stop_sequence': None},
                 'usage': {'output_tokens': 5}},
                {'type': 'message_stop'}]
            data = ''.join(f'event: {event["type"]}\ndata: {json.dumps(event)}\n\n' for event in events).encode()
            try:
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except OSError:
                pass


class Check:
    def __init__(self):
        self.failed: list[str] = []
        self.scratch = Path(tempfile.mkdtemp(prefix='coconut-runner-check-', dir='/tmp')).resolve()
        self.data, self.home = self.scratch / 'data', self.scratch / 'agent'
        self.home.mkdir()
        self.fake = self.scratch / 'bin' / 'claude'
        self.fake.parent.mkdir()
        self.fake.write_text(FAKE_CLAUDE)
        self.fake.chmod(0o700)
        os.environ['COCONUT_CLAUDE'] = str(self.fake)
        self.model = ModelServer(('127.0.0.1', 0), ModelServer.Handler)
        threading.Thread(target=self.model.serve_forever, daemon=True).start()
        self.usage: dict[str, dict] = {}
        self.child = self.service = None
        gateway_bridge.GRACE_SECONDS = GRACE
        gateway_bridge.POLL_SECONDS = POLL
        self.open(self.data)
        self.home = self.declare(self.home)

    def open(self, data: Path) -> None:
        """Start the service of the checkout on a data folder, in this process, as server.main does."""
        self.data = data
        self.service = Service(data)
        self.server = APIServer(('127.0.0.1', 0), self.service)
        self.port = self.server.server_address[1]
        assert self.port != 8960 and '/tmp/' in str(data)
        threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': .2}, daemon=True).start()
        self.bridge = self.service.gateway_bridge
        self.bridge.publish(f'http://127.0.0.1:{self.port}')
        self.service.start()
        self.bridge.spent = lambda turn, chat, starter, spent, started: self.usage.__setitem__(turn, spent)

    def shut(self) -> None:
        if self.child:
            self.child.close()
            self.child = None
        if self.service:
            self.server.shutdown()
            self.server.server_close()
            self.service.close()
            self.service = None

    def declare(self, home: Path) -> Path:
        """Declare an agent for the folder, and connect its chat."""
        home.mkdir(exist_ok=True)
        agent = self.call('POST', '/v1/team/bots', {'name': home.name.capitalize(), 'home': str(home)})['bot']
        self.call('PATCH', f'/v1/team/bots/{agent["id"]}', {'chat': True})
        return Path(agent['home'])

    def child_start(self) -> str | None:
        """Start the runner as server.main does: for the harness that the setting gives."""
        name = runner.chosen(self.data)
        if name:
            self.child = runner.RunnerChild(self.data, name)
            self.child.start()
            self.bridge.bundled_on = True
            self.until(lambda: self.child.process is not None, 10)
        return name

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        request = urllib.request.Request(
            f'http://127.0.0.1:{self.port}{path}', method=method, data=None if body is None else json.dumps(body).encode(),
            headers={'Authorization': 'Bearer ' + self.bridge.token, 'Content-Type': 'application/json'})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=40) as response:
            return json.loads(response.read())

    def say(self, name: str, ok: bool, detail: str = '') -> None:
        if not ok:
            self.failed.append(name)
        print(f'{"ok  " if ok else "FAIL"} {name}' + (f' ({detail})' if detail else ''), flush=True)

    def ask(self, text: str, chat: str = 'chat-1', home: Path | None = None) -> dict:
        """Give one turn to the bridge and follow it in a thread. The answer has its events, each with its time."""
        turn = {'events': [], 'error': None, 'done': threading.Event()}
        turn['id'] = self.bridge.submit_turn('check', str(home or self.home), chat, text, chat_name='Check', team={
            'member': '', 'member_name': 'Ada', 'rules': 'You are in a check.', 'context': None},
            deadline=time.monotonic() + 120)

        def follow():
            try:
                self.bridge.follow(turn['id'], lambda kind, payload: turn['events'].append(
                    (kind, payload.get('text'), time.monotonic())))
            except Exception as error:
                turn['error'] = error
            turn['done'].set()
        threading.Thread(target=follow, daemon=True).start()
        return turn

    def answer(self, text: str, chat: str = 'chat-1', wait: float = 60, home: Path | None = None) -> dict:
        turn = self.ask(text, chat, home)
        turn['done'].wait(wait)
        return turn

    @staticmethod
    def texts(turn: dict) -> list[str]:
        return [text for kind, text, _ in turn['events'] if kind == 'interim_message']

    @classmethod
    def shown(cls, turn: dict) -> list[str]:
        """What the chat shows for the turn: its messages, and the notice that the service adds to a failed turn and
        to a turn without a word (team_turns.Reply.emit)."""
        texts = cls.texts(turn)
        return texts + ([UNFINISHED] if cls.ended(turn) == 'failed' or (cls.ended(turn) and not texts) else [])

    @staticmethod
    def ended(turn: dict) -> str | None:
        return next((kind for kind, _, _ in turn['events'] if kind in ('completed', 'failed')), None)

    def below(self, pid: int) -> set[int]:
        """The processes below a process, by the parent of each process that `ps` lists."""
        rows = subprocess.run(['ps', '-axo', 'pid=,ppid='], capture_output=True, text=True).stdout.split('\n')
        children: dict[int, list[int]] = {}
        for row in rows:
            fields = row.split()
            if len(fields) == 2:
                children.setdefault(int(fields[1]), []).append(int(fields[0]))
        found, pending = set(), [pid]
        while pending:
            for child in children.get(pending.pop(), []):
                found.add(child)
                pending.append(child)
        return found

    def until(self, test, seconds: float = 30) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if test():
                return True
            time.sleep(0.2)
        return False

    def start(self, name: str) -> None:
        # Only the file of the setting: `use`, which also empties the record of the outside adapters, has its own check.
        (self.data / runner.SETTING).write_text(name + '\n')
        time.sleep(POLL + 0.5)  # The poll of a runner that the check stopped before is over.
        with self.bridge.lock:
            # The poll of a runner that the check stopped before does not count for this one.
            self.bridge.adapters.clear()
        self.child_start()
        self.say(f'{name}: the runner polls for the agent folder', self.until(
            lambda: self.child.process is not None and self.bridge.connected(str(self.home))))

    def restarted(self, old: int) -> int:
        """Wait for the runner that the child starts after the runner `old` ended, and for its first poll. Return its
        process ID. A poll of the old runner that the service still holds does not count."""
        self.until(lambda: self.child.process is not None and self.child.process.pid != old, 60)
        time.sleep(POLL + 0.5)  # The poll of the old runner is over.
        with self.bridge.lock:
            self.bridge.adapters.clear()
        self.until(lambda: self.bridge.connected(str(self.home)), 60)
        return self.child.process.pid

    def harness(self, name: str, resumed: str, fresh: str, sign_out, sign_in, signed_out: str) -> None:
        self.start(name)
        pid = self.child.process.pid
        first = self.answer('first')
        self.say(f'{name}: a turn is answered end to end', self.ended(first) == 'completed'
                 and any('pong: first' in text for text in self.texts(first)), repr(self.texts(first)))
        spent = self.usage.get(first['id']) or {}
        try:
            checked_usage(spent, GATEWAY_USAGE)
            good = spent.get('harness') == name and spent.get('session') and spent.get('input_tokens') == 12 \
                and spent.get('output_tokens') == 5
        except ValueError as error:
            good, spent = False, str(error)
        self.say(f'{name}: the done has the usage', bool(good), json.dumps(spent))
        try:
            kept = json.loads((self.data / 'runner' / 'sessions.json').read_text())[name]['chat-1']
        except (OSError, ValueError, KeyError):
            kept = None
        self.say(f'{name}: the session of the chat is in the data folder', kept == spent.get('session') and bool(kept))
        second = self.answer('second')
        self.say(f'{name}: the next turn continues the session', any(resumed in text for text in self.texts(second)),
                 repr(self.texts(second)))

        # The harness lost the session of the chat: the turn runs in a new one, and the chat is not broken for good.
        sessions = self.data / 'runner' / 'sessions.json'
        sessions.write_text(json.dumps({name: {'chat-1': '20200101-000000-gone'}}))
        os.kill(pid, signal.SIGTERM)  # The runner reads the map at its start.
        pid = self.restarted(pid)
        lost = self.answer('after a lost session')
        self.say(f'{name}: a session that the harness lost starts a new one', self.ended(lost) == 'completed'
                 and any(fresh in text for text in self.texts(lost)) and len(self.shown(lost)) == 1
                 and json.loads(sessions.read_text())[name]['chat-1'] != '20200101-000000-gone', repr(self.shown(lost)))
        again = self.answer('and once more')
        self.say(f'{name}: the turn after it continues the new session',
                 any(resumed in text for text in self.texts(again)), repr(self.texts(again)))

        # The service does not answer for a moment in a turn: the bridge file is away while the message comes.
        bridge_file = self.data / 'gateway' / 'bridge.json'
        slow = self.ask('slow and no service')
        time.sleep(2)
        os.replace(bridge_file, bridge_file.with_suffix('.away'))
        time.sleep(2.5)
        os.replace(bridge_file.with_suffix('.away'), bridge_file)
        slow['done'].wait(60)
        self.say(f'{name}: a call that fails for a moment loses no message and stops no turn',
                 self.ended(slow) == 'completed' and len(self.shown(slow)) == 1
                 and 'pong: slow and no service' in self.shown(slow)[0], repr(self.shown(slow)))
        self.until(lambda: self.bridge.connected(str(self.home)), 30)

        # The order is the order in which the events of the runner reach the bridge. The time at which the thread of
        # the check that follows a turn sees an event says nothing: on a busy Mac the thread of the first turn can see
        # its end after the thread of the second turn sees its start.
        came, real = [], self.bridge.event

        def event(data):
            came.append((data.get('turn_id'), data.get('kind'), time.monotonic()))
            return real(data)
        self.bridge.event = event
        try:
            slow, quick = self.ask('slow one'), self.ask('quick two')
            slow['done'].wait(60), quick['done'].wait(60)
        finally:
            del self.bridge.event
        order = [event for event in slow['events'] + quick['events'] if event[0] in ('interim_message', 'completed')]
        first, second = ([time for turn, _, time in came if turn == each['id']] for each in (slow, quick))
        self.say(f'{name}: a second message waits behind a running turn',
                 self.ended(slow) == self.ended(quick) == 'completed' and bool(first) and bool(second)
                 and [kind for turn, kind, _ in came if turn == slow['id']][-1] == 'done'
                 and max(first) <= min(second) and len(order) == 4,
                 f'{min(second) - max(first):.2f} s after the end of the first' if first and second else 'no events')

        hung = self.ask('hang', 'chat-2')
        running = self.until(lambda: self.below(pid) and self.bridge.turns[hung['id']].shown)
        started = time.monotonic()
        self.bridge.cancel(hung['id'])
        gone = self.until(lambda: not self.below(pid), loop.STOP_SECONDS + 15)
        self.say(f'{name}: a stop in a turn ends the harness process', running and gone and hung['done'].is_set()
                 and self.ended(hung) is None, f'{time.monotonic() - started:.1f} s')
        after = self.answer('after the stop', 'chat-2')
        self.say(f'{name}: the chat answers again after a stop', self.ended(after) == 'completed', repr(self.texts(after)))

        sign_out()
        out = self.answer('signed out?')
        self.say(f'{name}: a signed-out harness puts one message in the chat',
                 self.shown(out) == [signed_out] and not self.below(pid), repr(self.shown(out)))
        sign_in()

        if name == 'claude-code':
            # A process that ends without a word is a failed turn, and the chat keeps its session.
            sessions_before = sessions.read_text()
            (self.fake.parent / 'crash').write_text('')
            crashed = self.answer('the harness crashes')
            (self.fake.parent / 'crash').unlink()
            kept = self.answer('after the crash')
            self.say(f'{name}: a process that ends without a word fails the turn and keeps the session',
                     self.shown(crashed) == [UNFINISHED] and sessions.read_text() == sessions_before
                     and any(resumed in text for text in self.texts(kept)), repr(self.shown(crashed) + self.texts(kept)))
            # Only the stand-in for Claude Code can start a command that outlives its turn.
            command = self.fake.parent / 'command.pid'
            done = self.answer('a command stays')
            self.say(f'{name}: a command that a turn left running ends with the turn', self.ended(done) == 'completed'
                     and self.until(lambda: not alive(int(command.read_text())), 5))
            # A runner that is killed leaves the command of its turn. The next runner ends it.
            hung = self.ask('hang with a command', 'chat-5')
            self.until(lambda: self.below(pid) and self.bridge.turns[hung['id']].shown)
            time.sleep(0.5)
            left = int(command.read_text())
            os.kill(pid, signal.SIGKILL)
            time.sleep(1)
            orphan = alive(left)
            self.bridge.cancel(hung['id'])
            pid = self.restarted(pid)
            self.say(f'{name}: the next runner ends what the turn of a killed runner left',
                     orphan and self.until(lambda: not alive(left), 20) and self.until(
                         lambda: json.loads((self.data / 'runner' / 'running.json').read_text()) == {}, 10))

        hung = self.ask('hang', 'chat-3')
        running = self.until(lambda: self.below(pid) and self.bridge.turns[hung['id']].shown)
        below = self.below(pid)
        self.child.close()
        self.say(f'{name}: a stop of the runner kills its harness process', running and self.until(
            lambda: not any(alive(process) for process in (pid, *below)), 15))
        self.bridge.cancel(hung['id'])

    def adapter(self, home: Path):
        """An outside adapter of a home: it polls without the mark `bundled` and answers each turn with OUTSIDE.
        Return the event that stops it, its thread, and the turns that it took."""
        stop, taken = threading.Event(), []

        def poll():
            while not stop.is_set():
                answer = self.call('POST', '/v1/gateway/poll', {'home': str(home), 'active': [], 'wait': 1})
                for turn in answer.get('turns') or []:
                    taken.append(turn['id'])
                    for event in ({'kind': 'send', 'message_id': 'o', 'text': OUTSIDE, 'interim': True},
                                  {'kind': 'done', 'outcome': 'success'}):
                        self.call('POST', '/v1/gateway/events', dict(event, turn_id=turn['id']))
        thread = threading.Thread(target=poll, daemon=True)
        thread.start()
        return stop, thread, taken

    def record(self) -> dict:
        try:
            return json.loads((self.data / 'runner' / 'homes.json').read_text())
        except (OSError, ValueError):
            return {}

    def waits(self, text: str, seconds: float, home: Path | None = None) -> tuple[dict, bool]:
        """Give a turn and watch it for some seconds. Return it, and whether nobody took it in that time."""
        turn = self.ask(text, home=home)
        time.sleep(seconds)
        state = self.bridge.turns[turn['id']].state if turn['id'] in self.bridge.turns else 'gone'
        return turn, state == 'pending' and not turn['events'] and not self.bridge.connected(str(home or self.home))

    def existing_mac(self, key) -> None:
        """A Mac from before the runner of Coconuts: an agent that answers in its chats through an outside adapter, no
        file `harness`, and no record of the answerers. The model has a key, so a turn that the runner took would show
        as "pong", and without a key as the message of the set-up."""
        self.shut()
        self.open(self.scratch / 'data-existing')
        self.home = self.declare(self.scratch / 'existing')
        self.shut()
        (self.data / 'runner' / 'homes.json').unlink()
        # The agent folder is a mote home already, with its own owner and its own key. The data folder has no key.
        (self.home / 'sessions').mkdir()
        (self.home / 'config.json').write_text('{"owner": "Ada Lovelace (Analytical Engines)", "effort": "low"}\n')
        (self.home / 'SOUL.md').write_text('You are the agent of the check.\n')
        (self.home / '.env').write_text('ANTHROPIC_API_KEY=no-key-of-the-home\nOTHER=1\nPYTHONHOME=/nonexistent\n'
                                        'HOME=/nonexistent\nDYLD_INSERT_LIBRARIES=/nonexistent/x.dylib\n'
                                        'OPENAI_BASE_URL=http://127.0.0.1:1\n'
                                        'GOOGLE_APPLICATION_CREDENTIALS=/nonexistent/account.json\n' + key())
        (self.home / '.env').chmod(0o640)

        def own():
            return [(path.name, path.read_bytes(), path.stat().st_mode & 0o777, path.stat().st_mtime_ns)
                    for path in (self.home / 'config.json', self.home / 'SOUL.md', self.home / '.env')]
        before = own()
        self.say('existing Mac: the data folder has an agent with its chat on, no setting and no record',
                 not (self.data / runner.SETTING).exists() and not self.record())

        self.open(self.data)
        name = self.child_start()
        pid = self.child.process.pid
        self.say('existing Mac: the update starts the runner with mote, the default',
                 name == 'mote' and runner.setting(self.data) == ('mote', False) and alive(pid))
        view = self.call('GET', '/v1/team/bots')['bots'][0]
        self.say('existing Mac: the first start writes the home as a home of an outside adapter',
                 self.record().get('outside') == [str(self.home)] and view['outside'] is True
                 and self.bridge.grace_left(str(self.home)) == 0, json.dumps(self.record()))
        # No outside adapter polls yet, for longer than the wait after a start.
        turn, waited = self.waits('before the adapter is back', GRACE + 6)
        self.say(f'existing Mac: with the adapter silent for {GRACE + 6} s the runner takes no turn and counts as no '
                 'adapter', waited and not self.below(pid), self.bridge.turns[turn['id']].state)
        stop, thread, taken = self.adapter(self.home)
        turn['done'].wait(20)
        more = [self.answer(f'who answers {number}?') for number in range(3)]
        self.say('existing Mac: the outside adapter answers each turn, also the one that waited',
                 all(self.texts(each) == [OUTSIDE] for each in (turn, *more)) and len(taken) == 4
                 and not self.below(pid), repr([self.texts(each) for each in (turn, *more)]))
        stop.set()
        thread.join()

        # A restart of the service, and the adapter stays silent: the record holds, with no limit of time.
        self.shut()
        self.open(self.data)
        self.child_start()
        pid = self.child.process.pid
        turn, waited = self.waits('after a restart', GRACE + 6)
        self.say('existing Mac: after a restart of the service the runner still takes no turn there',
                 waited and self.record().get('outside') == [str(self.home)] and not self.below(pid)
                 and own() == before and not list((self.home / 'sessions').iterdir()),
                 self.bridge.turns[turn['id']].state)
        self.bridge.cancel(turn['id'])
        status = loop.status(self.data)
        self.say('existing Mac: status names the default and the home of the outside adapter',
                 status['harness'] == 'mote' and status['default'] is True
                 and status['homes'] == [{'home': str(self.home), 'outside': True, 'bundled': False, 'unsure': False,
                                          'signed_in': True, 'key_in': 'home'}] and 'note' not in status,
                 json.dumps({name: status[name] for name in ('harness', 'setting', 'default', 'homes')}))

        # The step of a person: `use mote`. It empties the record, and the next start has no wait.
        self.shut()
        # Before it: the commands of the set-up change nothing on such a Mac without the word of the person.
        record, setting = self.record(), runner.setting(self.data)
        with contextlib.redirect_stderr(io.StringIO()) as said:
            refused = [loop.main([*words, '--data-dir', str(self.data)]) for words in (['use', 'claude-code'], ['key'])]
        self.say('existing Mac: `use <harness>` and `key` refuse without --take-over, and the record and the setting stay',
                 refused == [3, 3] and self.record() == record and runner.setting(self.data) == setting
                 and '--take-over' in said.getvalue() and loop.brief(self.data, self.home)['outside'] == [str(self.home)],
                 repr(refused))
        # The same without a record, and with one that cannot be read, while the chat of the agent is on. The commands
        # and `status --brief` only read: no file moves, and none is made.
        path, kept = self.data / 'runner' / 'homes.json', (self.data / 'runner' / 'homes.json').read_text()
        (self.data / 'runner' / 'homes.lock').unlink(missing_ok=True)
        found = []
        with contextlib.redirect_stderr(io.StringIO()) as said:
            for text in (None, '', '{"outside": 1}'):
                path.unlink() if text is None else path.write_text(text)
                found.append([loop.main([*words, '--data-dir', str(self.data)])
                              for words in (['use', 'claude-code'], ['key'])]
                             + [loop.brief(self.data, self.home)['outside'], path.read_text() if path.exists() else None])
        self.say('existing Mac: without a record that can be read, and a chat on, `use <harness>` and `key` refuse too, '
                 'and nothing is made or moved',
                 found == [[3, 3, [], None], [3, 3, [], ''], [3, 3, [], '{"outside": 1}']]
                 and runner.setting(self.data) == setting and 'has no record' in said.getvalue()
                 and not (self.data / 'runner' / 'homes.lock').exists()
                 and not (self.data / 'runner' / 'homes.json.bad').exists(), repr(found))
        path.write_text(kept)
        # A Mac without a store and without a record is new: `use` works. With --take-over, `use` empties a record.
        new = self.scratch / 'guard'
        (new / 'runner').mkdir(parents=True)
        with contextlib.redirect_stdout(io.StringIO()):
            first = loop.main(['use', 'mote', '--data-dir', str(new)])
            (new / 'runner' / 'homes.json').write_text(json.dumps(
                {'outside': ['/a', '/b'], 'bundled': [], 'chosen': False, 'unsure': ['/a']}))
            with contextlib.redirect_stderr(io.StringIO()):
                plain = loop.main(['use', 'mote', '--data-dir', str(new)])
            taken = loop.main(['use', 'mote', '--take-over', '--data-dir', str(new)])
        self.say('a new Mac: `use` works. `use --take-over` empties the outside and the unsure homes of a record',
                 (first, plain, taken) == (0, 3, 0) and json.loads((new / 'runner' / 'homes.json').read_text())
                 == {'outside': [], 'bundled': [], 'chosen': True, 'unsure': []}, repr((first, plain, taken)))
        had = runner.choose(self.data, 'mote')
        gateway_bridge.GRACE_SECONDS = 60
        try:
            self.open(self.data)
            self.child_start()
            started = time.monotonic()
            turn = self.answer('after use mote', wait=30)
            self.say('existing Mac: `use mote` empties the record, and the runner answers at once',
                     had == [str(self.home)] and any('pong: after use mote' in text for text in self.texts(turn))
                     and runner.setting(self.data) == ('mote', True), f'{time.monotonic() - started:.1f} s, '
                     + repr(self.texts(turn)))
            passed = runner.harness('mote', self.data).command_line(self.home, None)[1]
            self.say('existing Mac: of the key file of the home, mote gets the key and the address of the model only',
                     passed.get('ANTHROPIC_API_KEY') == 'no-key-of-the-home' and 'ANTHROPIC_BASE_URL' in passed
                     and passed.get('OPENAI_BASE_URL') == 'http://127.0.0.1:1'
                     and passed.get('GOOGLE_APPLICATION_CREDENTIALS') == '/nonexistent/account.json'
                     and not {'PYTHONHOME', 'DYLD_INSERT_LIBRARIES', 'OTHER'} & set(passed)
                     and passed.get('HOME') == os.environ.get('HOME'))
            self.say('existing Mac: mote ran with the key of the home, and the home keeps its config, soul and key file',
                     own() == before and not (self.data / 'mote' / 'mote.env').exists()
                     and len(list((self.home / 'sessions').glob('*.jsonl'))) == 1)
        finally:
            gateway_bridge.GRACE_SECONDS = GRACE
        self.call('POST', '/v1/gateway/poll', {'home': str(self.home), 'active': [], 'wait': 0,
                                               'lacking': 'trusted_inbound'})
        self.call('POST', '/v1/gateway/poll', {'home': str(self.home), 'active': [], 'wait': 0, 'bundled': True})
        self.say('existing Mac: a poll of the runner keeps what the harness of the outside adapter lacks',
                 self.bridge.lacking_of(str(self.home)) == 'trusted_inbound')
        stop, thread, taken = self.adapter(self.home)
        self.until(lambda: self.bridge.lacking_of(str(self.home)) is None, 5)
        turn = self.answer('the adapter is back')
        self.say('existing Mac: an outside adapter that polls again has the home again',
                 self.texts(turn) == [OUTSIDE] and self.record().get('outside') == [str(self.home)]
                 and self.record().get('bundled') == [], repr(self.texts(turn)))
        stop.set()
        thread.join()

        # `use` while the service runs: the service sees it, and its next write keeps it.
        had = runner.choose(self.data, 'mote')
        seen = not self.bridge.outside(str(self.home))
        other = str(self.scratch / 'other')
        self.call('POST', '/v1/gateway/poll', {'home': other, 'active': [], 'wait': 0})
        self.say('existing Mac: `use` while the service runs is not lost when the service writes the record',
                 had == [str(self.home)] and seen and self.record() == {'outside': [other], 'bundled': [],
                                                                        'chosen': True, 'unsure': []},
                 json.dumps(self.record()))

        # The record is broken at a start, here an empty file as after a crash: it counts as no record. No person chose
        # a harness on this Mac (no setting file), so the start stays on the safe side.
        self.shut()
        (self.data / 'runner' / 'homes.json').write_text('')
        (self.data / runner.SETTING).unlink()
        self.open(self.data)
        self.child_start()
        pid = self.child.process.pid
        self.say('existing Mac: a record that cannot be read is set aside, and the homes of the chats are outside again',
                 self.record() == {'outside': [str(self.home)], 'bundled': [], 'chosen': False,
                                   'unsure': [str(self.home)]}
                 and (self.data / 'runner' / 'homes.json.bad').exists() and self.bridge.outside(str(self.home)),
                 json.dumps(self.record()))
        status, text = loop.status(self.data), io.StringIO()
        with contextlib.redirect_stdout(text):
            loop.main(['status', '--data-dir', str(self.data)])
        self.say('existing Mac: after a lost record, the service and `status` say that `use mote --take-over` is the way out',
                 self.bridge.unsure(str(self.home)) and status.get('note') == gateway_bridge.UNSURE
                 and '`coconuts agent use mote --take-over`' in gateway_bridge.UNSURE and status['homes'][0]['unsure'] is True
                 and f'{self.home}: Coconuts lost its record' in text.getvalue()
                 and gateway_bridge.UNSURE in text.getvalue(), text.getvalue().splitlines()[1])

        # An agent whose chat goes on after the update, before its outside adapter polled: a mote home with a key.
        late = self.scratch / 'late'
        late.mkdir()
        (late / 'sessions').mkdir()
        (late / 'config.json').write_text('{"owner": "Ada Lovelace (Analytical Engines)", "effort": "low"}\n')
        (late / '.env').write_text('ANTHROPIC_API_KEY=no-key-of-the-home\n' + key())
        late = self.declare(late)
        view = next(agent for agent in self.call('GET', '/v1/team/bots')['bots'] if agent['home'] == str(late))
        turn, waited = self.waits('to the late agent', GRACE + 6, late)
        self.say('existing Mac: the runner takes no turn of an agent whose chat goes on later, before its adapter polled',
                 waited and view['outside'] is True and self.bridge.grace_left(str(late)) == 0
                 and not self.below(pid) and not list((late / 'sessions').iterdir()),
                 self.bridge.turns[turn['id']].state)
        stop, thread, taken = self.adapter(late)
        turn['done'].wait(20)
        self.say('existing Mac: the outside adapter of that agent answers the turn that waited',
                 self.texts(turn) == [OUTSIDE], repr(self.texts(turn)))
        stop.set()
        thread.join()
        self.say('existing Mac: a home whose outside adapter polls is no longer unsure',
                 not self.bridge.unsure(str(late)) and self.bridge.unsure(str(self.home))
                 and self.record().get('unsure') == [str(self.home)], json.dumps(self.record()))

        # The record is broken again, and this time a person chose the harness before (the setting file): the runner
        # answers again, after the wait of a new Mac.
        self.shut()
        (self.data / 'runner' / 'homes.json').write_text('{"outside": 1}')
        (self.data / runner.SETTING).write_text('mote\n')
        self.open(self.data)
        self.child_start()
        written, left = self.record(), self.bridge.grace_left(str(self.home))
        turn = self.answer('after the lost record')
        after = turn['events'][0][2] - self.bridge.first[str(self.home)] if turn['events'] else 0
        self.say('existing Mac: a lost record on a Mac where a person chose the harness gives the runner its homes '
                 'again, after the wait', written == {'outside': [], 'bundled': [], 'chosen': False, 'unsure': []}
                 and 0 < left <= GRACE and after >= GRACE and not self.bridge.unsure(str(self.home))
                 and any('pong: after the lost record' in text for text in self.texts(turn))
                 and self.record().get('bundled') == [str(self.home)],
                 f'answered {after:.1f} s after the first poll of the runner: ' + json.dumps(self.record()))

    def record_faults(self, mote) -> None:
        """The record of the answerers with a disk that takes no write, a folder that cannot be made, and `status`."""
        root = self.scratch / 'faults'
        root.mkdir()
        homes = gateway_bridge.Homes(root)
        homes.change(lambda record: record.outside.add('/a'))
        real = os.replace

        def full(*arguments, **named):
            raise OSError(28, 'No space left on device')
        # No service and no runner of the check run now, so no other thread calls os.replace.
        os.replace = full
        logging.disable(logging.CRITICAL)
        try:
            homes.change(lambda record: record.outside.add('/b'))
            homes.change(lambda record: record.outside.add('/c'))
            homes.tried = 0.0
            homes.fresh()
        finally:
            os.replace = real
        on_disk = json.loads(homes.file.read_text())['outside']
        kept = homes.outside == {'/a', '/b', '/c'} and homes.dirty and on_disk == ['/a']
        names = sorted(path.name for path in homes.file.parent.iterdir())
        homes.tried = 0.0
        homes.fresh()
        self.say('the record: a write that fails loses nothing, leaves no temporary file, and the next look writes it',
                 kept and names == ['homes.json', 'homes.lock'] and not homes.dirty
                 and json.loads(homes.file.read_text())['outside'] == ['/a', '/b', '/c'], f'{on_disk} {names}')

        root = self.scratch / 'no-folder'
        root.mkdir()
        (root / 'runner').write_text('a file where the folder of the record would be\n')
        try:
            bridge = gateway_bridge.GatewayBridge(root)
            bridge.seed(['/a'])
            fine = bridge.outside('/a') and bridge.homes.dirty
        except OSError as error:
            fine = False
            print(repr(error))
        finally:
            logging.disable(logging.NOTSET)
        self.say('the record: a folder that cannot be written does not stop the start, and the service keeps the record',
                 fine)

        root = self.scratch / 'read-only'
        (root / 'runner').mkdir(parents=True)
        (root / 'runner' / 'homes.json').write_text('broken')
        empty = self.scratch / 'empty'
        empty.mkdir()

        def files(folder):
            return sorted((str(path), path.stat().st_mtime_ns) for path in folder.rglob('*'))
        before = files(root)
        loop.status(root)
        loop.status(empty)
        self.say('the record: `status` writes and moves nothing, also with a broken record',
                 files(root) == before and (root / 'runner' / 'homes.json').read_text() == 'broken'
                 and not list(empty.iterdir()), repr([name for name, _ in files(root)] + list(empty.iterdir())))

        # fill_owner keeps the mode of the config.json that it writes.
        home = self.scratch / 'mode'
        home.mkdir()
        (home / 'SOUL.md').write_text('You are the agent of the check.\n')
        (home / 'config.json').write_text('{"effort": "low"}\n')
        (home / 'config.json').chmod(0o640)
        mote.prepare(home)
        self.say('mote: the config.json of a mote home that gets an owner keeps its mode',
                 bool(json.loads((home / 'config.json').read_text()).get('owner'))
                 and (home / 'config.json').stat().st_mode & 0o777 == 0o640)

    def new_mac(self, key, signed_out: str) -> None:
        """A new Mac: no setting, no record, and the agent comes after the first start of the service."""
        self.shut()
        self.open(self.scratch / 'data-new')
        self.say('new Mac: the first start writes an empty record', self.record() == {
            'outside': [], 'bundled': [], 'chosen': False, 'unsure': []}, json.dumps(self.record()))
        name = self.child_start()
        self.home = self.declare(self.scratch / 'new')
        left = self.bridge.grace_left(str(self.home))
        turn = self.answer('no key yet')
        after = turn['events'][0][2] - self.bridge.first[str(self.home)] if turn['events'] else 0
        self.say('new Mac: a turn in the wait after a start is not dropped, and without a key the chat gets one '
                 'message of the set-up', name == 'mote' and 0 < left <= GRACE and after >= GRACE
                 and self.texts(turn) == [signed_out] and self.ended(turn) == 'completed'
                 and len(turn['events']) == 2, f'answered {after:.1f} s after its chat went on, wait {GRACE} s: '
                 + repr(self.texts(turn)))
        key(self.data)
        turn = self.answer('with a key')
        self.say('new Mac: with a key the runner answers, and the record names the home as its own',
                 any('pong: with a key' in text for text in self.texts(turn))
                 and self.record().get('bundled') == [str(self.home)], json.dumps(self.record()))
        # An agent whose chat goes on long after the start of the service: its wait counts from that moment.
        time.sleep(max(0.0, self.bridge.started + GRACE + 1 - time.monotonic()))
        second = self.declare(self.scratch / 'second')
        on = time.monotonic()
        turn = self.answer('to the second agent', home=second)
        after = turn['events'][0][2] - on if turn['events'] else 0
        self.say('new Mac: the wait of an agent counts from the moment its chat went on',
                 GRACE - 0.5 <= after and any('pong: to the second agent' in text for text in self.texts(turn)),
                 f'answered {after:.1f} s after its chat went on, {on - self.bridge.started:.1f} s after the start')
        # An agent folder with the config.json of another program: the runner leaves it, and the agent says so.
        foreign = self.scratch / 'foreign'
        foreign.mkdir()
        (foreign / 'config.json').write_text('{"name": "another tool"}\n')
        foreign = self.declare(foreign)
        turn = self.answer('to the foreign folder', home=foreign)
        told = runner.harness('mote', self.data).NOT_A_HOME
        self.say('new Mac: a config.json of another program stays as it is, and the chat gets one message that says so',
                 self.shown(turn) == [told] and told != signed_out and 'another program' in told and sorted(path.name for path in foreign.iterdir()) == ['config.json']
                 and (foreign / 'config.json').read_text() == '{"name": "another tool"}\n', repr(self.shown(turn)))
        self.shut()
        gateway_bridge.GRACE_SECONDS = 60
        try:
            self.open(self.data)
            self.child_start()
            started = time.monotonic()
            turn = self.answer('after a restart', wait=30)
            self.say('new Mac: a home that the runner answered before has no wait after a restart',
                     any('pong: after a restart' in text for text in self.texts(turn)),
                     f'{time.monotonic() - started:.1f} s')
        finally:
            gateway_bridge.GRACE_SECONDS = GRACE

    def missing(self) -> None:
        """A harness that is not installed: the loop of the runner in this process, with a harness without a program."""
        (self.data / runner.SETTING).write_text('claude-code\n')
        mine = loop.Runner(self.data, 'claude-code')
        mine.harness.binary = lambda: None
        thread = threading.Thread(target=mine.run, daemon=True)
        thread.start()
        self.until(lambda: self.bridge.connected(str(self.home)))
        turn = self.answer('anyone?', 'chat-4')
        self.say('a missing harness puts one message in the chat',
                 self.shown(turn) == [mine.harness.MISSING], repr(self.shown(turn)))
        mine.stopping.set()
        thread.join(5)

    def close(self) -> None:
        self.shut()
        self.model.shutdown()


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # A child of this process that ended and was not waited for still has its ID.
    state = subprocess.run(['ps', '-o', 'stat=', '-p', str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith('Z')


def service_process(check: Check) -> None:
    """The real `python -m coconut`: no runner with the setting off, one runner without a setting, and none after its
    stop."""
    def start(data: Path):
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        assert port != 8960
        process = subprocess.Popen([sys.executable, '-m', 'coconut', '--data-dir', str(data), '--port', str(port)],
                                   cwd=ROOT / 'backend', stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        return process, process.stdout.readline().strip()

    def runner_pid(data: Path):
        try:
            return int((data / 'runner' / runner.PID_FILE).read_text())
        except (OSError, ValueError):
            return None

    data = check.scratch / 'data-off'
    runner.choose(data, runner.OFF)
    process, line = start(data)
    time.sleep(2)
    check.say('with the setting off the service starts no runner', line.endswith('It runs no agent.')
              and runner_pid(data) is None and not check.below(process.pid), line)
    process.terminate()
    process.wait(30)

    data = check.scratch / 'data-on'
    process, line = start(data)
    check.until(lambda: runner_pid(data) is not None, 10)
    pid = runner_pid(data)
    check.say('with no setting the service starts the runner with mote as its child',
              pid in check.below(process.pid) and 'Its runner runs the agents on mote.' in line
              and json.loads((data / 'process.json').read_text()).get('harness') == 'mote', line)
    process.terminate()
    process.wait(30)
    check.say('a stop of the service stops the runner', pid is not None and check.until(lambda: not alive(pid), 15)
              and runner_pid(data) is None)

    process, line = start(data)
    check.until(lambda: runner_pid(data) is not None, 10)
    pid = runner_pid(data)
    process.kill()
    process.wait(30)
    check.say('a runner whose service was killed ends by itself', pid is not None
              and check.until(lambda: not alive(pid), 15))


def main() -> int:
    check = Check()
    print(f'The scratch folder is {check.scratch}. The service of the check listens on 127.0.0.1:{check.port}.')
    try:
        fake = check.fake.parent / 'signed-out'
        check.harness('claude-code', 'resumed=True', 'resumed=False', lambda: fake.write_text(''), fake.unlink,
                      runner.harness('claude-code', check.data).SIGNED_OUT)
        mote = runner.harness('mote', check.data)
        if mote.installed():
            def key(value: str):
                mote.key_file.parent.mkdir(parents=True, exist_ok=True)
                mote.key_file.write_text(f'ANTHROPIC_BASE_URL=http://127.0.0.1:{check.model.server_address[1]}\n'
                                         + value)

            def give_key(data: Path):
                (data / 'mote').mkdir(parents=True, exist_ok=True)
                (data / 'mote' / 'mote.env').write_text(mote.key_file.read_text())
            key('ANTHROPIC_API_KEY=no-key-of-the-check\n')
            check.say('mote: a key file that others can read gets mode 0600',
                      mote.account()['key'] is True and mote.key_file.stat().st_mode & 0o777 == 0o600)
            # The key command of the set-up (`python -m coconut.runner key`, Harness.set_key and remove_key).
            mote.remove_key()
            none = mote.has_key() is False and 'ANTHROPIC_BASE_URL' in mote.key_file.read_text()
            mote.set_key('ANTHROPIC_API_KEY=no-key-of-the-check-0123456789\n')
            check.say('mote: the key command keeps a key with mode 0600 beside the other lines of the file, and removes it',
                      none and mote.has_key() is True and mote.key_file.stat().st_mode & 0o777 == 0o600
                      and mote.key_file.read_text().count('=') == 2)
            key('ANTHROPIC_API_KEY=no-key-of-the-check\n')
            check.harness('mote', 'turns=2', 'turns=1', lambda: key(''), lambda: key('ANTHROPIC_API_KEY=no-key-of-the-check\n'),
                          mote.SIGNED_OUT)
            config = json.loads((check.home / 'config.json').read_text())
            check.say('mote: the new home names an owner', bool(config.get('owner')))
            config['owner'] = ''
            (check.home / 'config.json').write_text(json.dumps(config))
            mote.prepare(check.home)
            check.say('mote: a home without an owner gets one, and the shell of the agent has the command mote',
                      bool(json.loads((check.home / 'config.json').read_text()).get('owner'))
                      and 'recall' in subprocess.run([str(check.data / 'mote' / 'bin' / 'mote'), 'recall', '--help'],
                                                     capture_output=True, text=True,
                                                     env=dict(os.environ, MOTE_HOME=str(check.home))).stdout)
            check.missing()
            check.existing_mac(lambda: f'ANTHROPIC_BASE_URL=http://127.0.0.1:{check.model.server_address[1]}\n')
            check.new_mac(give_key, mote.SIGNED_OUT)
            check.shut()
            check.record_faults(mote)
        else:
            print('skip mote: this checkout has no vendor/mote.')
            check.missing()
        service_process(check)
    except Exception:
        import traceback
        traceback.print_exc()
        check.failed.append('the check itself had a fault (see the lines above)')
    finally:
        try:
            check.close()
        except Exception:
            check.failed.append('the service of the check did not close')
        left = [pid for pid in check.below(os.getpid()) if alive(pid)]
        check.say('the check leaves no process', not left, repr(left))
        # The scratch folder always goes, also after a failed check or a fault of the check itself.
        shutil.rmtree(check.scratch, ignore_errors=True)
    if not check.failed:
        print('Each check passed.')
        return 0
    print(f'{len(check.failed)} checks failed:')
    for name in check.failed:
        print(f'FAIL {name}')
    return 1


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    sys.exit(main())
