"""Chat turns in an agent harness other than Hermes, such as mote (mote_runtime.py): the part that each harness shares.

A runner takes the turns of its homes from the gateway bridge (gateway_bridge.py), as the coconut adapter of Hermes
takes the others (hermes_plugin/coconut/adapter.py). A thread of this service polls the bridge for each home. Each turn
runs in a thread of its own, which starts one process of the harness and reports what the process does to the bridge:
typing, tool, send and done.

The runner keeps these rules the same for each harness:
- A chat has one running turn. Another turn of that chat ends as busy, and the service runs it when the chat is free.
- The home keeps the session of each chat in SESSIONS, with the records that the session holds and the revision of the
  instructions that it saw. So a record goes to a session once, and the note about changed instructions goes once for
  each revision.
- The process finds the command `coconut` (mote_tool.py) on its PATH. COCONUT_TURN and COCONUT_BRIDGE let the command
  act for the turn. A card or a recorded wait writes the file COCONUT_PAUSE, and the runner then stops the turn.
- A stop of the chat from the bridge stops the turn. At the end of the turn the process gets the end of its input, and
  the runner kills a process that still runs STOP_SECONDS later.

A harness fills the hooks of Runner: its home, its command line and environment, the line that starts a turn and the
line that stops it, the events of one line of its output, and the file of a session.
"""
from __future__ import annotations

import collections
import json
import logging
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import threading
import time

from .gateway_bridge import POLL_SECONDS

LOG = logging.getLogger(__name__)

# The session of each chat of the agent, and the records (native_conversation.turn_records) that it holds.
SESSIONS = 'coconut-sessions.json'
STOP_SECONDS = 15


def _read(path: Path) -> str:
    try:
        return path.read_text(errors='replace')
    except OSError:
        return ''


def _write(path: Path, text: str) -> None:
    """Write a file whole, so a reader never sees half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', dir=path.parent, prefix='.' + path.name + '-', delete=False) as handle:
        handle.write(text)
    os.replace(handle.name, path)


class Runner:
    """The threads that take the turns of some homes from the bridge and run them in the processes of one harness."""

    # The name of the harness: in the names of threads, in logs, and as the folder of the runner in the data folder.
    name = ''
    # The text of a turn that is a Hermes command, and the detail of a turn that failed or stopped.
    command_text = failed = stopped = ''
    # The start of the text of a turn with a mode (gateway_bridge.submit_turn), for each mode.
    mode_text: dict[str, str] = {}

    def __init__(self, service):
        self.service = service
        self.bridge = service.gateway_bridge
        self.folder = self.bridge.folder.parent / self.name
        self.lock = threading.Lock()
        # The polling thread of each home, the home of each running turn, and the process of each chat.
        self.pollers: dict[str, threading.Thread] = {}
        self.active: dict[str, str] = {}
        self.running: dict[str, subprocess.Popen | None] = {}

    # The hooks of a harness.

    def prepare_home(self, profile: Path) -> Path | None:
        """The home of the harness for the agent of a profile folder, ready for a turn. None when the harness cannot take
        the turns of the agent."""
        raise NotImplementedError

    def command_line(self, home: Path, session: str | None) -> tuple[list[str], dict]:
        """The command line of a turn in `home` that continues `session` (None for a new session), and the environment of
        its process. The runner adds the variables of the command `coconut`."""
        raise NotImplementedError

    def prompt(self, text: str, turn: dict) -> dict:
        """The line of input that starts a turn: its text and the images of `turn`."""
        raise NotImplementedError

    def stop_message(self) -> dict:
        """The line of input that stops the running turn."""
        raise NotImplementedError

    def events(self, line: str, said: set):
        """The events of one line of output, in order. `said` holds the keys of the messages that the turn sent.

        - ('note', text): what the harness reports in grey. The last note is the detail of a turn that failed.
        - ('session', id): the session of the chat.
        - ('tool', call, tool, args): a tool call, as a tool of Hermes that turn_phase.tool_phase knows.
        - ('send', key, text): a complete message.
        - ('step', outcome): the end of a step of the turn. The runner then checks the pause file. The outcome success,
          cancelled or failed ends the turn, and None continues it.

        The runner reports each call and each message once. Write it as a generator: the runner adds the key of each send
        to `said` before it asks for the next event."""
        raise NotImplementedError

    def session_file(self, home: Path, session: str) -> Path:
        """The file of a session. Without it the session is gone. Its creation time is the start of the session."""
        raise NotImplementedError

    # The runner.

    def polls(self, home) -> bool:
        """Whether a thread of this runner polls the home."""
        with self.lock:
            return os.path.realpath(home) in self.pollers

    def home_for(self, profile: Path) -> Path:
        """The home of the bridge for the turns of the agent of a profile folder, which a thread of this runner polls.
        The profile folder, the home of Hermes, when the harness cannot take the turns."""
        home = self.prepare_home(profile)
        if home is None:
            return profile
        key = os.path.realpath(home)
        with self.lock:
            thread = self.pollers.get(key)
            if thread is None or not thread.is_alive():
                thread = threading.Thread(target=self._poll, args=(home,), daemon=True,
                                          name=f'{self.name} {profile.name}')
                self.pollers[key] = thread
                thread.start()
        # The first poll connects the home, so the turn does not wait for a gateway (gateway_chat._run_in_gateway).
        deadline = time.monotonic() + 3
        while not self.bridge.connected(home) and time.monotonic() < deadline:
            time.sleep(0.05)
        return home

    def _poll(self, home: Path) -> None:
        key = os.path.realpath(home)
        stopping = getattr(self.service, 'stopping', None) or threading.Event()
        while not self.bridge.closed and not stopping.is_set():
            with self.lock:
                active = sorted(turn for turn, owner in self.active.items() if owner == key)
            try:
                answer = self.bridge.poll({'home': key, 'active': active, 'wait': POLL_SECONDS})
            except Exception:
                LOG.exception('The %s thread of %s could not poll the bridge.', self.name, home)
                stopping.wait(5)
                continue
            for chat in answer.get('stop') or []:
                self._stop(str(chat))
            for turn in answer.get('turns') or []:
                if not isinstance(turn, dict) or not turn.get('id') or not turn.get('chat_id'):
                    continue
                with self.lock:
                    self.active[str(turn['id'])] = key
                threading.Thread(target=self._run, args=(home, turn), daemon=True, name=f'{self.name} turn').start()

    def _run(self, home: Path, turn: dict) -> None:
        turn_id = str(turn['id'])
        try:
            outcome, detail = self._turn(home, turn)
        except Exception:
            LOG.exception('A turn of %s failed.', self.name)
            outcome, detail = 'failed', self.failed
        # The phone shows the detail of a turn that did not succeed (gateway_bridge.TurnEvents).
        self._report(turn_id, 'done', outcome=outcome, **({'detail': detail} if detail and outcome != 'success' else {}))
        with self.lock:
            self.active.pop(turn_id, None)

    def _turn(self, home: Path, turn: dict) -> tuple[str, str | None]:
        """Run one turn. Return its outcome and, for a turn that did not succeed, why."""
        turn_id, chat = str(turn['id']), str(turn['chat_id'])
        if turn.get('command'):
            self._report(turn_id, 'send', message_id=f'{turn_id}:command', text=self.command_text)
            return 'success', None
        with self.lock:
            if chat in self.running:
                # One process for each session. The service runs the turn when the chat is free (GatewayBusy).
                return 'busy', None
            self.running[chat] = None
        try:
            return self._process(home, turn, turn_id, chat)
        finally:
            with self.lock:
                self.running.pop(chat, None)

    def _process(self, home: Path, turn: dict, turn_id: str, chat: str) -> tuple[str, str | None]:
        entry = dict(self._sessions(home).get(chat) or {})
        session = entry.get('session')
        if session and not self.session_file(home, session).is_file():
            session, entry = None, {}
        # The harness keeps each prompt in its session, so a record goes to a session once, as Hermes adds it once
        # (hermes_plugin/coconut/hooks.py, add_records).
        sent = set(entry.get('records') or [])
        records = [record for record in turn.get('records') or [] if isinstance(record, dict)
                   and isinstance(record.get('id'), str) and isinstance(record.get('text'), str)
                   and record.get('kind') != 'instructions' and record['id'] not in sent]
        # A harness may have no hook that holds the tools of a turn with a mode, as the Hermes plugin does
        # (hooks.guard_tool). The service refuses the Coconut tools that such a turn may not call, and the note says
        # what the turn may do.
        text = self.mode_text.get(turn.get('mode'), '') + str(turn.get('text') or '')
        instructions = next((record for record in turn.get('records') or [] if isinstance(record, dict)
                             and record.get('kind') == 'instructions' and isinstance(record.get('text'), str)), None)
        if instructions is not None:
            if (not instructions.get('noted') and self._note_due(home, session, entry.get('instructions'), instructions)
                    and instructions['text'] not in text):
                text += '\n\n' + instructions['text']
        if records:
            from .native_conversation import records_text
            text += records_text(records)
        # The first line is ready before the process starts, so a bad turn starts no process.
        first = self.prompt(text, turn)
        pause = self.folder / 'turns' / f'{turn_id}.paused'
        pause.parent.mkdir(parents=True, exist_ok=True)
        args, env = self.command_line(home, session)
        env.update(COCONUT_TURN=turn_id, COCONUT_BRIDGE=str(self.bridge.address_file), COCONUT_PAUSE=str(pause))
        env['PATH'] = f'{self._bin()}:{env["PATH"]}'
        folder = turn.get('folder')
        cwd = folder if isinstance(folder, str) and os.path.isdir(folder) else str(Path.home())
        log = open(self.folder / f'{self.name}.log', 'a')
        try:
            process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, cwd=cwd,
                                       env=env, text=True, bufsize=1, start_new_session=True)
        finally:
            log.close()
        with self.lock:
            self.running[chat] = process
        self._report(turn_id, 'typing')
        if self._send(process, first) and instructions is not None:
            # The entry keeps the one revision that the session saw, once the harness has the prompt. The session event
            # saves it.
            entry['instructions'] = instructions.get('revision')
        calls, said, outcome, paused, stopped, ended = set(), set(), 'failed', False, False, False
        # What the harness reports in grey. The error that ends a turn comes after the end of the turn.
        notes = collections.deque(maxlen=4)
        try:
            for line in process.stdout:
                for event in self.events(line, said):
                    kind = event[0]
                    if kind == 'note':
                        notes.append(event[1])
                    elif ended:
                        break
                    elif kind == 'session':
                        entry['session'] = event[1]
                        self._save_session(home, chat, entry)
                    elif kind == 'tool' and event[1] not in calls:
                        calls.add(event[1])
                        if not self._report(turn_id, 'tool', tool=event[2], args=event[3]):
                            stopped = self._stop_process(process, stopped)
                    elif kind == 'send' and event[1] not in said:
                        said.add(event[1])
                        if not self._report(turn_id, 'send', message_id=f'{turn_id}:{event[1]}', text=event[2]):
                            stopped = self._stop_process(process, stopped)
                    elif kind == 'step':
                        if not paused and pause.exists():
                            # A card or a recorded wait ended the turn (mote_tool.py).
                            paused, stopped = True, self._stop_process(process, stopped)
                        if event[1]:
                            outcome = 'success' if paused else event[1]
                            # The harness then writes its last notes and exits at the end of its input.
                            ended = True
                            self._close(process)
                            timer = threading.Timer(STOP_SECONDS, self._kill, (process,))
                            timer.daemon = True
                            timer.start()
        finally:
            self._close(process)
            try:
                process.wait(timeout=STOP_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            pause.unlink(missing_ok=True)
        if records and entry.get('session'):
            entry['records'] = sorted(sent | {record['id'] for record in records})
            self._save_session(home, chat, entry)
        if outcome == 'cancelled':
            return outcome, self.stopped
        if outcome != 'success':
            LOG.warning('%s did not finish a turn of the chat %s: %s', self.name, chat, ' | '.join(notes) or 'no note')
            return outcome, (self.failed[:-1] + ': ' + notes[-1])[:400] if notes else self.failed
        return outcome, None

    def _note_due(self, home: Path, session: str | None, seen: str | None, record: dict) -> bool:
        """Whether a session gets the note about changed instructions, by the rule of the Hermes plugin
        (hooks.instructions_note_due). The harness writes the system prompt, with SOUL.md, at the start of a new session
        and reuses it when the session continues. So a new session gets no note, and a continuing one gets it once for
        each change. A session without a revision on record gets it when it started before the change: the creation time
        of its session file (st_birthtime, which macOS has; without it, no note)."""
        if not session:
            return False
        if seen is not None:
            return seen != record.get('revision')
        try:
            started = getattr(self.session_file(home, session).stat(), 'st_birthtime', None)
        except OSError:
            return False
        changed = record.get('changed_at')
        return started is not None and isinstance(changed, (int, float)) and started < changed

    @staticmethod
    def _close(process) -> None:
        try:
            process.stdin.close()
        except (OSError, ValueError):
            pass

    @staticmethod
    def _kill(process) -> None:
        if process.poll() is None:
            process.kill()

    def _send(self, process, message: dict) -> bool:
        with self.lock:
            try:
                process.stdin.write(json.dumps(message) + '\n')
                process.stdin.flush()
                return True
            except (OSError, ValueError):
                return False

    def _stop_process(self, process, stopped: bool) -> bool:
        if not stopped:
            self._send(process, self.stop_message())
        return True

    def _stop(self, chat: str) -> None:
        """Stop the running turn of a chat: Coconut cancelled it."""
        with self.lock:
            process = self.running.get(chat)
        if process is not None:
            self._send(process, self.stop_message())

    def _report(self, turn_id: str, kind: str, **fields) -> bool:
        """Report an event of a turn to the bridge. False when the turn no longer runs there."""
        try:
            return bool(self.bridge.event(dict(fields, turn_id=turn_id, kind=kind)).get('ok'))
        except Exception:
            LOG.exception('The bridge did not take a %s of a turn of %s.', kind, self.name)
            return False

    def _sessions(self, home: Path) -> dict:
        try:
            value = json.loads(_read(home / SESSIONS) or '{}')
        except ValueError:
            value = {}
        return value if isinstance(value, dict) else {}

    def _save_session(self, home: Path, chat: str, entry: dict) -> None:
        with self.lock:
            sessions = self._sessions(home)
            sessions[chat] = entry
            _write(home / SESSIONS, json.dumps(sessions, indent=1) + '\n')

    def _bin(self) -> Path:
        """The folder of the command `coconut` (mote_tool.py), which the harness finds on its PATH."""
        folder = self.folder / 'bin'
        script = folder / 'coconut'
        tool = Path(__file__).with_name('mote_tool.py')
        text = f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(tool))} "$@"\n'
        if _read(script) != text:
            _write(script, text)
            script.chmod(0o755)
        return folder
