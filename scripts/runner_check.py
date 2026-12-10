#!/usr/bin/env python3
"""Check the runner of Coconut (backend/coconut/runner/) against a service of its own, with no real model and no key.

    python3 scripts/runner_check.py

It makes a scratch data folder under /tmp, starts the service of this checkout in this process on a free port of
127.0.0.1, declares one agent, and starts the runner as the service does (runner.RunnerChild). A turn goes in with
GatewayBridge.submit_turn, as team_turns.py gives one, and the check reads what the chat would get (follow). It never
uses the data folder, the bridge file or the port of an installed Coconut.

The harnesses are real code with a stand-in at the far end:
- mote is the copy in vendor/mote, and its model is a small server here that speaks the Messages API (ModelServer). The
  key file of the scratch folder names that server and a key that is no key. Without vendor/mote, its checks are skipped.
- Claude Code is a script that speaks stream-json (FAKE_CLAUDE), found through COCONUT_CLAUDE.

Each line of the output is one check. The exit status is 1 when a check fails.
"""
from __future__ import annotations

import json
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
from coconut.usage import GATEWAY_USAGE, checked_usage  # noqa: E402

FAKE_CLAUDE = r'''#!/usr/bin/env python3
"""A stand-in for Claude Code: `auth status --json`, and `-p` with stream-json in and out."""
import json, pathlib, sys, time, uuid
args = sys.argv[1:]
here = pathlib.Path(__file__).parent
if args[:2] == ['auth', 'status']:
    signed = not (here / 'signed-out').exists()
    print(json.dumps({'loggedIn': signed, 'authMethod': 'fake' if signed else 'none'}))
    sys.exit(0)
resumed = '--resume' in args
session = args[args.index('--resume') + 1] if resumed else str(uuid.uuid4())
def out(value):
    print(json.dumps(value), flush=True)
out({'type': 'system', 'subtype': 'init', 'session_id': session, 'claude_code_version': '2.1.341'})
for line in sys.stdin:
    event = json.loads(line)
    if event.get('type') != 'user':
        continue
    text = event['message']['content'].rsplit('\n\n', 1)[-1]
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
        self.failed = 0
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
        self.service = Service(self.data)
        self.server = APIServer(('127.0.0.1', 0), self.service)
        self.port = self.server.server_address[1]
        assert self.port != 8960 and '/tmp/' in str(self.data)
        threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': .2}, daemon=True).start()
        self.bridge = self.service.gateway_bridge
        self.bridge.publish(f'http://127.0.0.1:{self.port}')
        self.service.start()
        self.usage: dict[str, dict] = {}
        self.bridge.spent = lambda turn, chat, starter, spent, started: self.usage.__setitem__(turn, spent)
        agent = self.call('POST', '/v1/team/bots', {'name': 'Check', 'home': str(self.home)})['bot']
        self.call('PATCH', f'/v1/team/bots/{agent["id"]}', {'chat': True})
        self.home = Path(agent['home'])
        self.child = None

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        request = urllib.request.Request(
            f'http://127.0.0.1:{self.port}{path}', method=method, data=None if body is None else json.dumps(body).encode(),
            headers={'Authorization': 'Bearer ' + self.bridge.token, 'Content-Type': 'application/json'})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=40) as response:
            return json.loads(response.read())

    def say(self, name: str, ok: bool, detail: str = '') -> None:
        self.failed += not ok
        print(f'{"ok  " if ok else "FAIL"} {name}' + (f' ({detail})' if detail else ''), flush=True)

    def ask(self, text: str, chat: str = 'chat-1') -> dict:
        """Give one turn to the bridge and follow it in a thread. The answer has its events, each with its time."""
        turn = {'events': [], 'error': None, 'done': threading.Event()}
        turn['id'] = self.bridge.submit_turn('check', str(self.home), chat, text, chat_name='Check', team={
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

    def answer(self, text: str, chat: str = 'chat-1', wait: float = 60) -> dict:
        turn = self.ask(text, chat)
        turn['done'].wait(wait)
        return turn

    @staticmethod
    def texts(turn: dict) -> list[str]:
        return [text for kind, text, _ in turn['events'] if kind == 'interim_message']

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
        runner.choose(self.data, name)
        with self.bridge.lock:
            # The poll of a runner that the check stopped before does not count for this one.
            self.bridge.adapters.clear()
        self.child = runner.RunnerChild(self.data, name)
        self.child.start()
        self.say(f'{name}: the runner polls for the agent folder', self.until(
            lambda: self.child.process is not None and self.bridge.connected(str(self.home))))

    def harness(self, name: str, resumed: str, sign_out, sign_in, signed_out: str) -> None:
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

        slow, quick = self.ask('slow one'), self.ask('quick two')
        slow['done'].wait(60), quick['done'].wait(60)
        order = [event for event in slow['events'] + quick['events'] if event[0] in ('interim_message', 'completed')]
        self.say(f'{name}: a second message waits behind a running turn',
                 self.ended(slow) == self.ended(quick) == 'completed' and bool(quick['events'])
                 and slow['events'][-1][2] <= quick['events'][0][2] and len(order) == 4,
                 f'{quick["events"][0][2] - slow["events"][-1][2]:.2f} s after the end of the first'
                 if slow['events'] and quick['events'] else 'no events')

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
        self.say(f'{name}: a signed-out harness makes one message and a failed turn',
                 self.texts(out) == [signed_out] and self.ended(out) == 'failed' and not self.below(pid),
                 repr(self.texts(out)))
        sign_in()

        self.outside(name)

        hung = self.ask('hang', 'chat-3')
        running = self.until(lambda: self.below(pid) and self.bridge.turns[hung['id']].shown)
        below = self.below(pid)
        self.child.close()
        self.say(f'{name}: a stop of the runner kills its harness process', running and self.until(
            lambda: not any(alive(process) for process in (pid, *below)), 15))
        self.bridge.cancel(hung['id'])

    def outside(self, name: str) -> None:
        """An outside adapter polls for the same home: it gets the turn, and the runner gets none."""
        stop, taken = threading.Event(), []

        def adapter():
            while not stop.is_set():
                answer = self.call('POST', '/v1/gateway/poll', {'home': str(self.home), 'active': [], 'wait': 1})
                for turn in answer.get('turns') or []:
                    taken.append(turn['id'])
                    for event in ({'kind': 'send', 'message_id': 'o', 'text': 'from outside', 'interim': True},
                                  {'kind': 'done', 'outcome': 'success'}):
                        self.call('POST', '/v1/gateway/events', dict(event, turn_id=turn['id']))
        thread = threading.Thread(target=adapter, daemon=True)
        thread.start()
        self.until(lambda: str(self.home) in self.bridge.outside, 5)
        turns = [self.answer(f'who answers {number}?') for number in range(3)]
        self.say(f'{name}: the runner takes no turn of a home with an outside adapter',
                 all(self.texts(turn) == ['from outside'] for turn in turns) and len(taken) == 3,
                 repr([self.texts(turn) for turn in turns]))
        stop.set()
        thread.join()
        # The bridge counts an outside adapter as there for ADAPTER_SECONDS after its last poll. The check does not
        # wait a minute: it makes that time short, for the bridge of this process only.
        kept, gateway_bridge.ADAPTER_SECONDS = gateway_bridge.ADAPTER_SECONDS, 2
        try:
            time.sleep(2.5)
            back = self.answer('and now?')
            self.say(f'{name}: the runner takes the turns again when the outside adapter is gone',
                     any('pong: and now?' in text for text in self.texts(back)), repr(self.texts(back)))
        finally:
            # The outside adapter of the check is gone for good, so the bridge forgets it with the real time back.
            with self.bridge.lock:
                self.bridge.outside.clear()
            gateway_bridge.ADAPTER_SECONDS = kept

    def missing(self) -> None:
        """A harness that is not installed: the loop of the runner in this process, with a harness without a program."""
        runner.choose(self.data, 'claude-code')
        mine = loop.Runner(self.data, 'claude-code')
        mine.harness.binary = lambda: None
        thread = threading.Thread(target=mine.run, daemon=True)
        thread.start()
        self.until(lambda: self.bridge.connected(str(self.home)))
        turn = self.answer('anyone?', 'chat-4')
        self.say('a missing harness makes one message and a failed turn',
                 self.texts(turn) == [mine.harness.MISSING] and self.ended(turn) == 'failed', repr(self.texts(turn)))
        mine.stopping.set()
        thread.join(5)

    def close(self) -> None:
        if self.child:
            self.child.close()
        self.server.shutdown()
        self.server.server_close()
        self.service.close()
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
    """The real `python -m coconut`: no runner without the setting, one runner with it, and none after its stop."""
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
    process, line = start(data)
    time.sleep(2)
    check.say('with no setting the service starts no runner', line.endswith('It runs no agent.')
              and runner_pid(data) is None and not check.below(process.pid), line)
    process.terminate()
    process.wait(30)

    data = check.scratch / 'data-on'
    runner.choose(data, 'claude-code')
    process, line = start(data)
    check.until(lambda: runner_pid(data) is not None, 10)
    pid = runner_pid(data)
    check.say('with the setting the service starts the runner as its child',
              pid in check.below(process.pid) and 'Its runner runs the agents on claude-code.' in line, line)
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
        check.harness('claude-code', 'resumed=True', lambda: fake.write_text(''), fake.unlink,
                      runner.harness('claude-code', check.data).SIGNED_OUT)
        mote = runner.harness('mote', check.data)
        if mote.installed():
            def key(value: str):
                mote.key_file.parent.mkdir(parents=True, exist_ok=True)
                mote.key_file.write_text(f'ANTHROPIC_BASE_URL=http://127.0.0.1:{check.model.server_address[1]}\n'
                                         + value)
            key('ANTHROPIC_API_KEY=no-key-of-the-check\n')
            check.say('mote: a key file that others can read gets mode 0600',
                      mote.account()['key'] is True and mote.key_file.stat().st_mode & 0o777 == 0o600)
            check.harness('mote', 'turns=2', lambda: key(''), lambda: key('ANTHROPIC_API_KEY=no-key-of-the-check\n'),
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
        else:
            print('skip mote: this checkout has no vendor/mote.')
        check.missing()
        service_process(check)
    finally:
        check.close()
    left = [pid for pid in check.below(os.getpid()) if alive(pid)]
    check.say('the check leaves no process', not left, repr(left))
    if not check.failed:
        shutil.rmtree(check.scratch, ignore_errors=True)
    print('Each check passed.' if not check.failed else f'{check.failed} checks failed. The scratch folder stays.')
    return 1 if check.failed else 0


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    sys.exit(main())
