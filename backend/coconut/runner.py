"""Chat turns in an agent harness other than the harness: the part that each harness shares. The harnesses are mote
(mote_runtime.py), Claude Code (claude_runtime.py) and Codex (codex_runtime.py), and the setting `harness` chooses one
for every agent (runtimes.py).

A runner takes the turns of its homes from the gateway bridge (gateway_bridge.py), as the coconut adapter of the harness
takes the others. A thread of this service polls the bridge for each home. Each turn
runs in a thread of its own, which starts one process of the harness and reports what the process does to the bridge:
typing, tool, send and done.

The runner keeps these rules the same for each harness:
- A chat has one running turn. Another turn of that chat ends as busy, and the service runs it when the chat is free.
- The home keeps the session of each chat in SESSIONS: of each chat and session root, with the records that the
  session holds and the revision of the instructions that it saw. So the chat of each root resumes, a record
  goes to a session once, and the note about changed instructions goes once for each revision.
- The process finds the command `coconut` (mote_tool.py) on its PATH. COCONUT_TURN and COCONUT_BRIDGE let the command
  act for the turn. A blocker or a recorded wait writes the file COCONUT_PAUSE, and the runner then stops the turn.
- A stop of the chat from the bridge stops the turn. At the end of the turn the process gets the end of its input, and
  the runner kills a process that still runs STOP_SECONDS later.
- A line of an answer that is one Markdown image of a file on the Mac, `![caption](/absolute/path.png)`, becomes a
  photo message of its own (answer_parts): the phone shows such messages as photos in one row.
- At the end of a turn the runner keeps the tokens, the model and the cost that the harness reported, as one row of
  usage (usage.record_turn_usage), so the Spend screen shows the turns of each harness.

A harness fills the hooks of Runner: its command line and environment, the input that starts a turn and the way to stop
it, the events of one line of its output, how a process that ends without a last event ended, the file of a session, the
model of a turn that its output does not name, and what to remove at the end of a turn. The module of the harness
(runtimes.MODULES) prepares its home.
"""
from __future__ import annotations

import collections
import contextlib
import json
import logging
import os
from pathlib import Path
import re
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

from . import displays
from .gateway_bridge import POLL_SECONDS

LOG = logging.getLogger(__name__)

# The session of each chat of the agent, by chat and session root (Runner._process): its session root, the
# records (native_conversation.turn_records) that it holds and the revision of the instructions that it saw.
SESSIONS = 'coconut-sessions.json'
STOP_SECONDS = 15
# How often a turn on a harness with `steer` looks for a live message of the person (Runner._feed).
POLL_SECONDS_STEER = 1
# A stop of the service waits this long for the running processes to end after SIGTERM, then kills their groups.
CLOSE_SECONDS = 5
# The note for a turn with a working folder of its own, for a harness whose process works in its home (Runner.workdir).
FOLDER_TEXT = '\n\nThe working folder of this turn is {folder}. Run the commands of this turn there.'


def read_file(path: Path) -> str:
    """The text of a file, or empty."""
    try:
        return path.read_text(errors='replace')
    except OSError:
        return ''


def write_file(path: Path, text: str) -> None:
    """Write a file whole, so a reader never sees half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, prefix='.' + path.name + '-',
                                     delete=False) as handle:
        handle.write(text)
    os.replace(handle.name, path)


def _signal(pid: int, number) -> None:
    """Send a signal to the process group that `pid` leads and to the process itself, each if it still exists."""
    for send in (os.killpg, os.kill):
        try:
            send(pid, number)
        except (ProcessLookupError, PermissionError):
            pass


def _descendants(pids: list[int]) -> set[int]:
    """The processes below `pids`, by the parent of each process that `ps` lists."""
    try:
        rows = subprocess.run(['ps', '-axo', 'pid=,ppid='], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    children: dict[int, list[int]] = {}
    for line in rows.splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0].isdigit() and fields[1].isdigit():
            children.setdefault(int(fields[1]), []).append(int(fields[0]))
    found, pending = set(), list(pids)
    while pending:
        for child in children.get(pending.pop(), []):
            if child not in found:
                found.add(child)
                pending.append(child)
    return found


def turn_images(turn: dict) -> list[dict]:
    """The images of a turn (native_conversation.turn_images) that a harness can take: each with its content and a media
    type."""
    return [image for image in turn.get('images') or [] if isinstance(image, dict)
            and image.get('content_base64') and '/' in str(image.get('type'))]


# One Markdown image on a line of its own, as the phone shows a photo (TranscriptPresentation.photo): the caption and an
# address in angle brackets or without a space or a parenthesis. Four spaces or a tab before it make it code.
IMAGE_LINE = re.compile(r' {0,3}!\[((?:\\.|[^\]\\])*)\]\((?:<([^<>]+)>|([^\s<>()]+))\)[ \t]*')
# A line that opens or closes a fenced block of code: up to three spaces, then three or more ` or ~.
FENCE = re.compile(r' {0,3}(`{3,}|~{3,})(.*)')


def media_path(address: str) -> str | None:
    """The real path of a file that the harness delivers as media (gateway.platforms.base.validate_media_delivery_path), or
    None. Without the harness modules, no file is delivered."""
    try:
        from gateway.platforms.base import validate_media_delivery_path
    except ImportError:
        return None
    return validate_media_delivery_path(os.path.realpath(address))


STREAMING = 'streaming'  # the setting: whether a reply shows while the model writes it. On when the person set nothing.
DRAFT_SECONDS = 0.3  # the least time between two states of a growing message
DRAFT_START = 12  # the characters before a text shows: a silence marker is shorter


def streaming(service) -> bool:
    try:
        return service._setting(STREAMING, True) is not False
    except Exception:
        return True


def set_streaming(service, value) -> bool:
    from .service_base import ServiceError
    if not isinstance(value, bool):
        raise ServiceError(400, 'Choose true or false.')
    with service.transaction():
        service.db.execute('INSERT INTO settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET '
                           'value=excluded.value', (STREAMING, json.dumps(value)))
    return value


class Draft:
    """The text of the model call that runs now, which a harness gives in pieces (the event `text`). With the setting
    on, the chat shows it as one message that grows: the first state is a `send`, each later one an `edit` with the
    whole text so far, at most one each DRAFT_SECONDS. The complete message of the harness ends it, and a turn that fails
    without it takes the message back (Runner._turn). A text that may still be a silence marker does not show
    (silent_responses.is_silence_reply), and no text grows after a blocker."""

    def __init__(self, turn_id: str, on: bool):
        self.turn_id, self.on = turn_id, on
        self.count, self.id, self.text, self.at = 0, None, '', 0.0

    def add(self, piece: str, allowed=lambda: True) -> str | None:
        """Take a piece. The kind of the event to report now (`send` or `edit`), or None. `allowed` is asked only
        when a state is due."""
        from .silent_responses import is_silence_reply
        self.text += piece
        if not self.on or time.monotonic() - self.at < DRAFT_SECONDS:
            return None
        if self.id is None and (len(self.text.strip()) < DRAFT_START or is_silence_reply(self.text)):
            return None
        if not allowed():
            return None
        self.at = time.monotonic()
        if self.id is None:
            self.count += 1
            self.id = f'{self.turn_id}:draft:{self.count}'
            return 'send'
        return 'edit'

    def end(self) -> str | None:
        """The model call has its complete text. The ID of the message that grew, or None when none showed."""
        grown, self.id, self.text, self.at = self.id, None, '', 0.0
        return grown


def answer_parts(service, chat: str, text: str, running) -> list[str]:
    """The messages of one answer of a harness. Each line that is one Markdown image of a photo file on the Mac becomes
    a message of its own, `![caption](coconut-file://<id>)`, with the bytes kept as an attachment of the agent
    (gateway_chat.keep_bot_file). The photos come first, in the order of the answer, and the rest of the text is the
    last message: the last message of a turn is its final reply, which the notification, the task result, the return
    to an assigning agent and a blocker follow-up read, so it keeps the whole text. A path that is no photo file of at
    most 4 MB, or that the harness would not deliver (media_path), stays in the text as written, and so does each line once
    `running()` says that the turn stopped: the bridge then takes no message of it, so no photo is kept. An answer keeps
    at most 10 photos, and a line of a path that is already a photo of it is dropped. An answer without such a line,
    or that is silence by the rule of the bridge (silent_responses.is_silence_reply), is one message, as written."""
    from .silent_responses import is_silence_reply
    if '![' not in text or is_silence_reply(text):
        return [text]
    from .gateway_chat import chat_bot
    photos, words, fence, seen = [], [], '', set()
    for line in text.splitlines(keepends=True):
        bare = line.rstrip('\r\n')
        marker = FENCE.fullmatch(bare)
        if marker and not fence and not (marker[1][0] == '`' and '`' in marker[2]):
            fence = marker[1]
        elif marker and fence and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
            fence = ''
        match = None if fence or marker else IMAGE_LINE.fullmatch(bare)
        address = match and (match[2] or match[3])
        # A path that the harness would deliver as media from its adapter (validate_media_delivery_path), resolved.
        path = address and address.startswith('/') and media_path(address)
        photo = None
        if path in seen:
            continue
        if path and len(photos) < 10 and running():
            try:
                # Opened without a wait and checked as opened: a path that turned into a pipe or a device after the
                # check, a link, or a file of more than 4 MB, is not read.
                with open(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), 'rb') as file:
                    info = os.fstat(file.fileno())
                    if not stat.S_ISREG(info.st_mode) or info.st_size > 4 * 1024 * 1024:
                        raise ValueError('No photo file.')
                    content = file.read(4 * 1024 * 1024 + 1)
                kept = service.keep_bot_file(chat_bot(chat), os.path.basename(address), content)
                photo = f'![{match[1]}](coconut-file://{kept["id"]})'
            except Exception:
                # Not readable, no photo, too large, or an archived agent: the line stays text.
                pass
        if photo is None:
            words.append(line)
        else:
            photos.append(photo)
            seen.add(path)
    if not photos:
        return [text]
    # Only blank lines go at the start and the end, so an indented first line keeps its spaces.
    rest = re.sub(r'^\s*\n|\s*\n\s*$', '', ''.join(words))
    return photos + [rest] if rest.strip() else photos


class Feed:
    """The live messages of one turn that went to its process (Runner._feed), and whether the turn started. Its own lock
    guards the set, so the reader of the output never waits for a write to the input."""

    def __init__(self):
        self.lock = threading.Lock()
        self.sent: set[str] = set()
        self.started = threading.Event()

    def mark(self, identity: str) -> bool:
        """Mark a message as sent. False when it already went."""
        with self.lock:
            if identity in self.sent:
                return False
            self.sent.add(identity)
            return True

    def left(self, identity: str) -> None:
        """The process did not take the message, so it may go again."""
        with self.lock:
            self.sent.discard(identity)


class Runner:
    """The threads that take the turns of some homes from the bridge and run them in the processes of one harness."""

    # The name of the harness: in the names of threads, in logs, and as the folder of the runner in the data folder.
    name = ''
    # The text of a turn that is a harness command, and the detail of a turn that failed or stopped.
    command_text = failed = stopped = ''
    # The start of the text of a turn with a mode (gateway_bridge.submit_turn), for each mode.
    mode_text: dict[str, str] = {}
    # The note that names the working folder of a turn (FOLDER_TEXT), for a harness whose process works in its home.
    folder_text = ''
    # True for a harness that reads its whole input before it starts: the runner closes the input after the prompt.
    close_input = False

    def __init__(self, service):
        self.service = service
        self.bridge = service.gateway_bridge
        self.folder = self.bridge.folder.parent / self.name
        self.lock = threading.Lock()
        # The polling thread of each home, the home of each running turn, and the process of each chat.
        self.pollers: dict[str, threading.Thread] = {}
        self.active: dict[str, str] = {}
        self.running: dict[str, subprocess.Popen | None] = {}
        # The turns that the poller took and whose process has no prompt yet, with their chat, and those of them that
        # Coconut stopped (_stop). Such a turn ends as cancelled before its harness gets the prompt.
        self.starting: dict[str, str] = {}
        self.cancelled: set[str] = set()
        # True after close() began: the runner starts no process any more.
        self.closing = False

    # The hooks of a harness.

    def prepare_home(self, profile: Path) -> Path | None:
        """The home of the harness for the agent of a profile folder, ready for a turn (the prepare of its module). None
        when this Mac lacks the command of the harness, so the turns of the agent run on the harness."""
        from .runtimes import harness
        module = harness(self.name)
        if module.command() is None:
            LOG.warning('%s The agent of %s has no runner.', module.MISSING, profile)
            return None
        return module.prepare(profile)

    def command_line(self, home: Path, session: str | None, folder: str | None, turn: dict) -> tuple[list[str], dict]:
        """The command line of `turn` in `home` that continues `session` (None for a new session) and works in `folder`
        (None without a folder of its own), and the environment of its process. The runner adds the variables of the
        command `coconut`."""
        raise NotImplementedError

    def finish(self, turn: dict) -> None:
        """Remove what the harness made for one turn, at the end of the turn. By default nothing."""

    def after_turn(self, home: Path) -> None:
        """Keep what a turn changed in its home, after the turn and its usage, for example in git. By default
        nothing."""

    def notice(self, home: Path) -> str:
        """A note for the agent at the start of the text of a turn, which it passes on to the person, for example a
        conflict that waits in git. By default none."""
        return ''

    def usage_source(self, home: Path, session: str | None) -> dict:
        """The model and the provider of a turn, from the files of the harness, where its output does not name them.
        By default none."""
        return {}

    def workdir(self, home: Path, folder: str | None) -> str:
        """The working folder of the process: the home, for a harness that names the folder of the turn in its text
        (folder_text). Else the folder of the turn, or the home folder of the person."""
        return str(home) if self.folder_text else folder or str(Path.home())

    def prompt(self, text: str, turn: dict) -> dict | str:
        """The input that starts a turn: its text and the images of `turn`. A dict goes as one JSON line, a text as it
        is."""
        raise NotImplementedError

    def stop(self, process) -> None:
        """Stop the running turn of a process, for example with a line of input (_send)."""
        raise NotImplementedError

    def steer(self, message: dict) -> dict | str | None:
        """The input that gives a live message of the person ({id, text}) to the running turn, for a harness with the
        capability `steer`. The harness then reports ('taken', id). By default None: the message waits for the next
        turn."""
        return None

    def exit_outcome(self, process) -> str | None:
        """The outcome of a process that ended without a last step, for example after a stop. None: the turn failed. The
        runner asks once for each process, also after a last step, and then ignores the answer."""
        return None

    def events(self, line: str, said: set):
        """The events of one line of output, in order. `said` holds the keys of the messages that the turn sent.

        - ('note', text): what the harness reports in grey. The last note is the detail of a turn that failed.
        - ('session', id): the session of the chat.
        - ('taken', id): the turn took the live message `id` (steer). ('left', id): it did not.
        - ('tool', call, tool, args): a tool call, as a tool of the harness that turn_phase.tool_phase knows.
        - ('send', key, text): a complete message.
        - ('usage', fields): what the turn used, as fields of usage.TOKEN_FIELDS, `cost_usd`, `model`, `provider`,
          `models` (the same numbers for each model) and `total` (true when the numbers are the totals of the harness
          session, not of the turn: usage.record_turn_usage). A later value of a field replaces the earlier one.
        - ('display', patch): a change of the display of the session, as a merge patch of the display. The first one of a
          process holds the whole display (displays.py).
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
        The profile folder, the home of the harness, when the harness cannot take the turns."""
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
        while not self.bridge.closed and not stopping.is_set() and not self.closing:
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
                    self.starting[str(turn['id'])] = str(turn['chat_id'])
                threading.Thread(target=self._run, args=(home, turn), daemon=True, name=f'{self.name} turn').start()

    def _run(self, home: Path, turn: dict) -> None:
        turn_id, started = str(turn['id']), time.time()
        try:
            outcome, detail = self._turn(home, turn)
        except Exception:
            LOG.exception('A turn of %s failed.', self.name)
            outcome, detail = 'failed', self.failed
        # The phone shows the detail of a turn that did not succeed (gateway_bridge.TurnEvents).
        self._report(turn_id, 'done', outcome=outcome, **({'detail': detail} if detail and outcome != 'success' else {}))
        self.finish(turn)
        spent = turn.get('_usage')
        if spent:
            # After `done`, so the phone never waits for the usage.
            try:
                spent = {**self.usage_source(home, spent.get('session')), **spent}
            except Exception:
                LOG.exception('%s did not name the model of a turn.', self.name)
            self.service.record_turn_usage(turn_id, str(turn['chat_id']), self.name, spent, started,
                                           starter=str(turn.get('starter') or ''))
        try:
            self.after_turn(home)
        except Exception:
            LOG.exception('%s could not keep what a turn changed in %s.', self.name, home)
        with self.lock:
            self.active.pop(turn_id, None)
            self.starting.pop(turn_id, None)
            self.cancelled.discard(turn_id)

    def _turn(self, home: Path, turn: dict) -> tuple[str, str | None]:
        """Run one turn. Return its outcome and, for a turn that did not succeed, why."""
        turn_id, chat = str(turn['id']), str(turn['chat_id'])
        with self.lock:
            if turn_id in self.cancelled or self.closing:
                return 'cancelled', self.stopped
            if chat in self.running:
                # One process for each chat. The service runs the turn when the chat is free (GatewayBusy).
                return 'busy', None
            self.running[chat] = None
        try:
            return self._process(home, turn, turn_id, chat)
        finally:
            with self.lock:
                self.running.pop(chat, None)

    def _process(self, home: Path, turn: dict, turn_id: str, chat: str) -> tuple[str, str | None]:
        # Each session root of a chat has its session (native_conversation.session_root). Restart agents gives the chat a
        # new root, and the follow-up on an older blocker keeps the old one, so both chats resume. A turn without a
        # root keeps its session under the chat.
        root = turn.get('session_root') if isinstance(turn.get('session_root'), str) else None
        key = f'{chat} {root}' if root else chat
        sessions = self._sessions(home)
        entry, legacy = sessions.get(key), None
        if entry is None and root and isinstance(sessions.get(chat), dict) and not sessions[chat].get('root'):
            # The entry of an earlier Coconut has no root. It goes to the root of its next turn.
            entry, legacy = sessions[chat], chat
        entry = dict(entry or {})
        session = entry.get('session')
        if session and not self.session_file(home, session).is_file():
            session, entry = None, {}
        if root:
            entry['root'] = root
        # The harness keeps each prompt in its session, so a record goes to a session once, as the harness adds it once
        #.
        sent = set(entry.get('records') or [])
        records = [record for record in turn.get('records') or [] if isinstance(record, dict)
                   and isinstance(record.get('id'), str) and isinstance(record.get('text'), str)
                   and record.get('kind') not in ('instructions', 'handoff') and record['id'] not in sent]
        # A harness may have no hook that holds the tools of a turn with a mode, as the harness plugin does
        # (hooks.guard_tool). The service refuses the Coconut tools that such a turn may not call, and the note says
        # what the turn may do.
        text = self.mode_text.get(turn.get('mode'), '') + str(turn.get('text') or '')
        try:
            notice = self.notice(home)
        except Exception:
            LOG.exception('%s could not read the notice of %s.', self.name, home)
            notice = ''
        if notice:
            text = notice + '\n\n' + text
        folder = turn.get('folder')
        folder = folder if isinstance(folder, str) and os.path.isdir(folder) else None
        if folder and self.folder_text:
            text += self.folder_text.format(folder=folder)
        instructions = next((record for record in turn.get('records') or [] if isinstance(record, dict)
                             and record.get('kind') == 'instructions' and isinstance(record.get('text'), str)), None)
        if instructions is not None:
            if (not instructions.get('noted') and self._note_due(home, session, entry.get('instructions'), instructions)
                    and instructions['text'] not in text):
                text += '\n\n' + instructions['text']
        if records:
            # A record whose text is already the text of the turn (gateway_chat.harness_mail) goes to the session
            # without a second copy.
            from .native_conversation import records_text
            text += records_text([record for record in records if not record.get('in_text')])
        handoff = next((record for record in turn.get('records') or [] if isinstance(record, dict)
                        and record.get('kind') == 'handoff' and isinstance(record.get('text'), str)), None)
        if handoff and not session and not any(name == chat or name.startswith(chat + ' ') for name in sessions):
            # The first session of this chat on this harness: the chat so far, in a budget
            # (native_conversation.handoff_record). A chat with an earlier session here resumes that one.
            text = handoff['text'] + '\n\n' + text
        # The first line is ready before the process starts, so a bad turn starts no process.
        first = self.prompt(text, turn)
        pause = self.folder / 'turns' / f'{turn_id}.paused'
        pause.parent.mkdir(parents=True, exist_ok=True)
        args, env = self.command_line(home, session, folder, turn)
        with self.lock:
            if turn_id in self.cancelled or self.closing:
                return 'cancelled', self.stopped
        env.update(COCONUT_TURN=turn_id, COCONUT_BRIDGE=str(self.bridge.address_file), COCONUT_PAUSE=str(pause))
        env['PATH'] = f'{self._bin()}:{env["PATH"]}'
        log = open(self.folder / f'{self.name}.log', 'a')
        try:
            process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                       cwd=self.workdir(home, folder), env=env, text=True, bufsize=1,
                                       start_new_session=True)
        finally:
            log.close()
        with self.lock:
            # A process that starts after close() took its list never becomes the process of the chat (close).
            early = turn_id in self.cancelled or self.closing
            if not early:
                # The process gets the prompt as it becomes the process of the chat, so each stop comes after the prompt.
                # Known limit: the lock holds while the prompt goes in. A large prompt with images, to a harness that
                # stalls before it reads its input, can hold the polling of this harness until the pipe takes it.
                self.running[chat] = process
                self.starting.pop(turn_id, None)
                prompted = self._write(process, first)
        if early:
            # Coconut stopped the turn while it started. The process never had the prompt.
            self._close(process)
            process.kill()
            process.wait()
            return 'cancelled', self.stopped
        self._report(turn_id, 'typing')
        if prompted and instructions is not None:
            # The entry keeps the one revision that the session saw, once the harness has the prompt. The session event
            # saves it.
            entry['instructions'] = instructions.get('revision')
        if self.close_input:
            self._close(process)
        feed = Feed()
        if prompted and type(self).steer is not Runner.steer:
            # A harness that can take a live message (steer) gets the feed of the turn. It writes only while the command
            # of the harness has the capability `steer` (_feed).
            threading.Thread(target=self._feed, args=(process, turn_id, feed), daemon=True,
                             name=f'{self.name} steer').start()
        calls, said, outcome, paused, stopped, ended = set(), set(), 'failed', False, False, False
        shown = None
        # The text that the model writes now (`text` events), shown while it grows when the person's setting says so.
        draft = Draft(turn_id, streaming(self.service))
        # The usage events of the turn (events), which _run keeps.
        spent = turn.setdefault('_usage', {})
        # What the harness reports in grey. The error that ends a turn comes after the end of the turn.
        notes = collections.deque(maxlen=4)
        # A hand check of an adapter: with COCONUT_RECORD_TURNS (a folder) in the environment of the service, the raw
        # output of each turn goes to a file there, which backend/replay_turn.py replays through `events`.
        record, recording = os.environ.get('COCONUT_RECORD_TURNS'), None
        if record:
            # Only the person reads it, and a folder that fails costs the recording, never the turn.
            try:
                recording = os.fdopen(os.open(Path(record) / f'{self.name}-{turn_id}.jsonl',
                                              os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), 'a')
            except OSError:
                LOG.warning('%s could not record turn %s in %s.', self.name, turn_id, record)
        try:
            for line in process.stdout:
                if recording:
                    with contextlib.suppress(OSError):
                        recording.write(line)
                for event in self.events(line, said):
                    kind = event[0]
                    if kind == 'note':
                        notes.append(event[1])
                    elif kind == 'usage':
                        spent.update(event[1])
                    elif kind == 'display':
                        shown = displays.merge(shown, event[1])
                        try:
                            self.service.show_display(turn_id, shown)
                        except Exception as error:
                            LOG.warning('%s could not show the display of a turn: %s', self.name, error)
                    elif ended:
                        break
                    elif kind == 'taken':
                        # The message counts as taken, and accepted, only now (service.gateway_steering). A fault here
                        # costs the record, never the turn.
                        try:
                            self.service.gateway_steering({'turn_id': turn_id, 'message_ids': [event[1]]})
                        except Exception:
                            LOG.exception('%s could not record the live message %s as taken.', self.name, event[1])
                    elif kind == 'left':
                        # The process did not take the message: its turn had not started, or it ended. The feed gives
                        # it again while the turn runs, and else it waits for the next turn.
                        feed.left(event[1])
                    elif kind == 'session':
                        entry['session'] = event[1]
                        self._save_session(home, key, entry, legacy)
                    elif kind == 'tool' and event[1] not in calls:
                        # The first tool call shows that the turn runs and takes a message after its results (_feed).
                        feed.started.set()
                        calls.add(event[1])
                        if not self._report(turn_id, 'tool', tool=event[2], args=event[3]):
                            stopped = self._stop_process(process, stopped)
                    elif kind == 'text':
                        # After a blocker the service keeps the text of the turn as one message: no text grows then.
                        shown = draft.add(event[1], lambda: not pause.exists())
                        if shown and not self._report(turn_id, shown, message_id=draft.id, text=draft.text):
                            stopped = self._stop_process(process, stopped)
                    elif kind == 'send' and event[1] not in said:
                        said.add(event[1])
                        # An empty delta only asks the bridge whether the turn still runs. After a blocker the
                        # service keeps the text of the turn as one message (card_followup), so a line stays text.
                        running = lambda: not pause.exists() and self._report(turn_id, 'delta')
                        parts = answer_parts(self.service, chat, event[2], running)
                        grown = draft.end()
                        if grown and len(parts) == 1:
                            # The message that grew gets its complete text, and stays the same message.
                            if not self._report(turn_id, 'edit', message_id=grown, text=parts[0]):
                                stopped = self._stop_process(process, stopped)
                            continue
                        if grown:
                            # An answer with photos is several messages, photos first: the grown text goes.
                            self._report(turn_id, 'delete', message_id=grown)
                        for index, part in enumerate(parts):
                            suffix = f':{index}' if index else ''
                            if not self._report(turn_id, 'send', message_id=f'{turn_id}:{event[1]}{suffix}', text=part):
                                stopped = self._stop_process(process, stopped)
                                break
                    elif kind == 'step':
                        # The runner looks for the pause only at the end of a step, as for mote. A shell command that
                        # still runs after `coconut ask` delays the stop until its step ends. That is rare.
                        if not paused and pause.exists():
                            # A blocker or a recorded wait ended the turn (mote_tool.py).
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
            if recording:
                with contextlib.suppress(OSError):
                    recording.close()
            self._close(process)
            try:
                process.wait(timeout=STOP_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            pause.unlink(missing_ok=True)
        cut = draft.end()
        if cut:
            # The turn ended before the complete text of this message came: a text that is cut off does not stay in
            # the chat. After a stop of the person the bridge has no turn any more, so the text so far stays.
            self._report(turn_id, 'delete', message_id=cut)
        if ended:
            spent.update(session=entry.get('session'), resumed=bool(session))
        else:
            # A turn that the harness did not end has no usage that Coconut can trust.
            spent.clear()
        # A harness that a stop ends without a last event, such as Codex, says how the turn ended.
        end = self.exit_outcome(process)
        if end and not ended:
            outcome = 'success' if paused else end
        if records and entry.get('session'):
            entry['records'] = sorted(sent | {record['id'] for record in records})
            self._save_session(home, key, entry, legacy)
        if outcome == 'cancelled':
            return outcome, self.stopped
        if outcome != 'success':
            LOG.warning('%s did not finish a turn of the chat %s: %s', self.name, chat, ' | '.join(notes) or 'no note')
            return outcome, (self.failed[:-1] + ': ' + notes[-1])[:400] if notes else self.failed
        return outcome, None

    def _note_due(self, home: Path, session: str | None, seen: str | None, record: dict) -> bool:
        """Whether a session gets the note about changed instructions, by the rule of the harness plugin
        (hooks.instructions_note_due). mote writes the system prompt, with SOUL.md, at the start of a new session and
        reuses it when the session continues. Claude Code and Codex read a changed file of instructions again when a
        session continues, so for them the note only repeats the change. So a new session gets no note, and a continuing
        one gets it once for each change. A session without a revision on record gets it when it started before the
        change: the creation time of its session file (st_birthtime, which macOS has; without it, no note)."""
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

    def _feed(self, process, turn_id: str, feed: Feed) -> None:
        """Give each live message of the person to the running turn once, in order, while the process has its input.
        The feed starts at the first tool call of the turn, before which no turn takes a message, and writes only while the harness has the capability `steer`, so
        an older mote gets no such line. The service counts a message as taken only when the harness says so ('taken'),
        so one that the turn did not take leaves it queued for the next turn. A message that the harness left ('left')
        goes again while the turn runs."""
        from .runtimes import capable
        while process.poll() is None and not process.stdin.closed and not self.closing:
            time.sleep(POLL_SECONDS_STEER)
            if not feed.started.is_set() or not capable(self.name, 'steer'):
                continue
            try:
                messages = self.service.gateway_steering({'turn_id': turn_id}, peek=True)['messages']
            except Exception:
                LOG.exception('%s could not read the live messages of turn %s.', self.name, turn_id)
                continue
            for message in messages:
                # The mark comes before the write, so a `left` of this message always comes after it.
                if feed.mark(message['id']) and not self._send(process, self.steer(message)):
                    feed.left(message['id'])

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

    def _send(self, process, message: dict | str) -> bool:
        with self.lock:
            return self._write(process, message)

    @staticmethod
    def _write(process, message: dict | str) -> bool:
        """Write a message to the input of a process. The caller holds the lock."""
        try:
            process.stdin.write(message if isinstance(message, str) else json.dumps(message) + '\n')
            process.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def _stop_process(self, process, stopped: bool) -> bool:
        if not stopped:
            self.stop(process)
        return True

    def close(self) -> None:
        """Stop each running turn for a stop of the service: end the process group of each process, which holds the
        commands that the harness started, and reap it. The service ends the Kanban claims after this
        (gateway_chat._close_gateway_chat), so the recovery after the next start never queues a turn while a command of
        the old one still runs, except a command that left the process tree of the harness. A turn that the poller took
        and whose process has no prompt yet ends as cancelled.

        Known limits: the lock of the runner is held while a prompt goes in (_process), so a harness that stalls before
        it reads a very large prompt delays the stop, as it delays the polling. A command that left the process group of
        the harness and lost its parent before the stop is not below the harness any more: the scan misses it, and the
        recovery after the next start can run the turn while that command still runs."""
        with self.lock:
            # From here on, no turn starts a process (_turn, _process), so the list below is complete.
            self.closing = True
            processes = [process for process in self.running.values() if process is not None]
            self.cancelled.update(self.starting)
        if not processes:
            return
        # A harness can start a command in a group of its own, which the group of the harness does not hold. The
        # processes below the harness are known only while it runs.
        below = _descendants([process.pid for process in processes])
        for pid in [process.pid for process in processes] + sorted(below):
            # Each harness process leads its own group (start_new_session).
            _signal(pid, signal.SIGTERM)
        deadline = time.monotonic() + CLOSE_SECONDS
        for process in processes:
            try:
                process.wait(timeout=max(0.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                pass
        for pid in [process.pid for process in processes] + sorted(below):
            _signal(pid, signal.SIGKILL)
        for process in processes:
            process.wait()

    def _stop(self, chat: str) -> None:
        """Stop the running turn of a chat: Coconut cancelled it."""
        with self.lock:
            process = self.running.get(chat)
            # A turn of the chat that the poller took and whose process has no prompt yet ends as cancelled (_turn,
            # _process).
            self.cancelled.update(turn for turn, owner in self.starting.items() if owner == chat)
        if process is not None:
            self.stop(process)

    def _report(self, turn_id: str, kind: str, **fields) -> bool:
        """Report an event of a turn to the bridge. False when the turn no longer runs there."""
        try:
            return bool(self.bridge.event(dict(fields, turn_id=turn_id, kind=kind)).get('ok'))
        except Exception:
            LOG.exception('The bridge did not take a %s of a turn of %s.', kind, self.name)
            return False

    def _sessions(self, home: Path) -> dict:
        try:
            value = json.loads(read_file(home / SESSIONS) or '{}')
        except ValueError:
            value = {}
        return value if isinstance(value, dict) else {}

    def _save_session(self, home: Path, key: str, entry: dict, legacy: str | None = None) -> None:
        """Save the entry of a chat under its key. The entry of an earlier Coconut under `legacy` goes."""
        with self.lock:
            sessions = self._sessions(home)
            if legacy is not None:
                sessions.pop(legacy, None)
            sessions[key] = entry
            write_file(home / SESSIONS, json.dumps(sessions, indent=1) + '\n')

    def _bin(self) -> Path:
        """The folder of the command `coconut` (mote_tool.py), which the harness finds on its PATH."""
        folder = self.folder / 'bin'
        script = folder / 'coconut'
        tool = Path(__file__).with_name('mote_tool.py')
        text = f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(tool))} "$@"\n'
        if read_file(script) != text:
            write_file(script, text)
            script.chmod(0o755)
        return folder
