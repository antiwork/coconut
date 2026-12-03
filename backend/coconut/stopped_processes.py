"""Tell an agent which of its background processes a shutdown of the Hermes gateway stopped.

The gateway shuts down when Coconut stops it (an update of Coconut, a new Hermes, a stop of the Mac) and when Hermes
restarts it. Then Hermes stops every background process of its turns (gateway/run_shutdown.py,
`process_registry.kill_all(source="gateway_shutdown")`), also a process that a turn started with notify_on_complete to
get its result in a later turn, such as the build of a PR or a long query. The completion notice of such a process stays
in the memory of the gateway that shuts down, and the next start replays none (it replays only the results of delegated
tasks). So the agent never learned that its process stopped, and its chat waited for a result that never came. Hermes
does keep a receipt of each process (`logs/process-results/<id>.json` of a Hermes home,
tools/process_registry_results.py).

The process poller reads these receipts (StoppedProcesses.report_stopped_processes). For each chat with a stopped
process that asked for its result, Coconut queues one turn of the chat. Its input names each process, when it stopped,
its command and its last output (`_stopped_processes`, turn_input), so the agent reruns what its work still needs or
tells the person. A process of a work session of the agent (the work of a card, a request of another agent) is named in
the agent's chat too. No person waits on that turn: it may end in silence. A message of the person never joins it: it is
its own turn, which runs first, and while the report waits behind a running turn, that turn takes the message, as for a
routine (Service._send, work_capacity.bot_input_turn). A line of the chat says what stopped.

Each receipt gets one report (REPORTED), only within a day of its stop (RECENT_SECONDS), and only while the gateway of
the chat's profile is connected, because that gateway runs the turn. A gateway that dies without its shutdown (a kill)
writes no receipt, and a Hermes that writes no such receipt gets no report. The fields of a receipt are those of Hermes
0.22.4.
"""
from __future__ import annotations

from datetime import datetime
import json
import logging
import os
from pathlib import Path
import posixpath
import re
import time

from .gateway_chat import chat_bot
from .process_notices import _label

LOG = logging.getLogger(__name__)
# The setting with the IDs of the receipts that Coconut reported, so that no scan and no restart reports one twice.
REPORTED = 'stopped_processes_reported'
REPORTED_LIMIT = 500
# Only a stop of the last day gets a turn.
RECENT_SECONDS = 24 * 3600
# The poller reads the receipts this often, and at once after a start of the service.
SCAN_SECONDS = 60
# Hermes keeps at most 64 receipts in a home, each with at most 200,000 characters of output. A larger file is no receipt.
RECEIPT_BYTES = 4 * 1024 * 1024
RECEIPT = re.compile(r'(proc_\w+)\.json')
# The parts of a receipt that the turn shows.
COMMAND_CHARS, OUTPUT_LINES, OUTPUT_CHARS = 500, 20, 2000
# The title of the task of such a turn.
TITLE = 'Checking background work that a restart stopped'
LEAD = ('The Hermes gateway shut down, because Coconut, Hermes or the Mac restarted, and it stopped these background '
        'processes of this chat before they finished. Hermes sends no completion notice for a process that it stopped, '
        'so nothing else tells you.')
WORK_SESSION = ('It ran in a work session of this agent, such as the work of a card or a request of another agent, so '
                'this conversation does not show it. Check the state of that work before you rerun anything.')
INSTRUCTIONS = ('Check what each process was for. Rerun a process whose result your work still needs, or tell the '
                'person what stopped and what that means for the work. Another turn may already have done this: check '
                'first, and never run a process twice.')
# Only a turn without a message of the person may end in silence (turn_input).
SILENCE = 'If nothing waits for these processes any more, return exactly [SILENT]. Do not explain the silence.'


def receipt_chat(key) -> tuple[str, str, bool] | None:
    """(profile, chat, work) for the session key of a receipt, or None for a session that is not a Coconut chat, such
    as a cron run or a terminal.

    Hermes builds the key as `agent:<profile>:coconut:dm:<chat>` (gateway/session.py, build_session_key). The default
    profile is `main` there, and a profile named main is `main~`. The chat is a bot ID, or `<bot>:work:<id>` and
    `<bot>:status:<id>` for a work session or a status question of that bot (gateway_chat.chat_bot): `work` is true for
    those."""
    parts = key.split(':', 4) if isinstance(key, str) else []
    if len(parts) != 5 or parts[0] != 'agent' or parts[2:4] != ['coconut', 'dm'] or not parts[4]:
        return None
    bot = chat_bot(parts[4])
    return {'main': 'default', 'main~': 'main'}.get(parts[1], parts[1]), bot, bot != parts[4]


def _read(path: str, identity: str, info, current: float, reported) -> dict | None:
    """The receipt of a stopped process that Coconut reports, or None: a process that asked for its result
    (notify_on_complete), that the shutdown of the gateway stopped within RECENT_SECONDS, of a turn of a Coconut chat
    and not of a subagent of the turn, which Hermes leaves to the subagent's result
    (tools/process_registry_notifications.py, is_child_process_notification)."""
    if identity in reported or current - info.st_mtime > RECENT_SECONDS or info.st_size > RECEIPT_BYTES:
        return None
    try:
        with open(path, encoding='utf-8-sig') as handle:
            record = json.load(handle)
    except (OSError, ValueError):
        return None
    if (not isinstance(record, dict) or record.get('id') != identity
            or record.get('termination_source') != 'gateway_shutdown' or record.get('notify_on_complete') is not True
            or str(record.get('owner_task_id') or record.get('task_id') or '').startswith('sa-')):
        return None
    chat = receipt_chat(record.get('session_key'))
    if chat is None:
        return None
    started = record.get('started_at')
    if not isinstance(started, (int, float)) or isinstance(started, bool):
        started = info.st_mtime
    # Hermes writes the receipt when it stops the process, so the time of the file is the time of the stop.
    return dict(id=identity, path=path, mark=(info.st_mtime_ns, info.st_size), profile=chat[0], bot_id=chat[1],
                work=chat[2], command=str(record.get('command') or ''), cwd=str(record.get('cwd') or ''),
                output=str(record.get('output') or ''), started_at=float(started), stopped_at=info.st_mtime)


def stopped_receipts(homes, current: float, reported, seen: dict) -> list[dict]:
    """The receipts of the Hermes homes `homes` that Coconut reports (_read) and has not reported yet.

    `seen` holds the files that need no second read, by path, with their time and size. A file that _read refuses goes
    into it. The caller adds a receipt that it reported or dropped, and leaves out one that waits for its gateway."""
    found, present = [], set()
    for home in sorted(set(homes)):
        try:
            entries = list(os.scandir(Path(home) / 'logs' / 'process-results'))
        except OSError:
            continue
        for entry in entries:
            match = RECEIPT.fullmatch(entry.name)
            if not match:
                continue
            try:
                info = entry.stat()
            except OSError:
                continue
            present.add(entry.path)
            mark = (info.st_mtime_ns, info.st_size)
            if seen.get(entry.path) == mark:
                continue
            receipt = _read(entry.path, match[1], info, current, reported)
            if receipt is None:
                seen[entry.path] = mark
            else:
                found.append(receipt)
    # Hermes deletes old receipts, so the marks of files that are gone go too.
    for path in [path for path in seen if path not in present]:
        del seen[path]
    return found


def _clock(seconds: float) -> str:
    return datetime.fromtimestamp(seconds).astimezone().strftime('%Y-%m-%d %H:%M %Z')


def _duration(seconds: float) -> str:
    """A run time as Hermes writes it in its notices: 12s, 5m 26s, 1h 5m."""
    hours, rest = divmod(max(0, int(seconds)), 3600)
    minutes, seconds = divmod(rest, 60)
    return f'{hours}h {minutes}m' if hours else f'{minutes}m {seconds}s' if minutes else f'{seconds}s'


def _fenced(text: str) -> str:
    """A code block whose fence is longer than each run of backticks in the text, so the text cannot close it."""
    fence = '`' * max(3, max((len(run) for run in re.findall(r'`+', text)), default=0) + 1)
    return f'{fence}\n{text}\n{fence}'


def turn_text(receipts) -> str:
    """The stopped processes of a chat for its turn (`_stopped_processes`): when each stopped, its command and its last
    output, then what to do. Hermes already took secrets out of the command and the output of a receipt."""
    parts = [LEAD]
    for number, receipt in enumerate(sorted(receipts, key=lambda item: item['started_at']), 1):
        command = receipt['command']
        if len(command) > COMMAND_CHARS:
            command = command[:COMMAND_CHARS] + '…'
        lines = [f'{number}. Stopped at {_clock(receipt["stopped_at"])} after '
                 f'{_duration(receipt["stopped_at"] - receipt["started_at"])}'
                 + (f', in {receipt["cwd"]}' if receipt['cwd'] else '') + ':', _fenced(command)]
        if receipt['work']:
            lines.append(WORK_SESSION)
        output = '\n'.join(receipt['output'].rstrip().splitlines()[-OUTPUT_LINES:])[-OUTPUT_CHARS:]
        lines += ['Last output:', _fenced(output)] if output.strip() else ['It wrote no output.']
        parts.append('\n'.join(lines))
    parts.append(INSTRUCTIONS)
    return '\n\n'.join(parts)


def turn_input(task: dict, messages_text: str, own: bool = False) -> str:
    """The input of a turn with stopped processes, and a message of the person that the task already holds, for
    example one that the person steered into it on purpose, as native_conversation.background_results_prompt gives the
    results of background processes. Without such a message no person waits, so the turn may end in silence (SILENCE).
    Hermes saves the turn's own text (`own`) without that rule (gateway_chat.gateway_turn_own)."""
    if messages_text.strip():
        return task['_stopped_processes'] + '\n\nNew message from the person:\n' + messages_text
    return task['_stopped_processes'] + ('' if own else ' ' + SILENCE)


def activity_line(receipts) -> str:
    """The line of the chat that says what stopped: the command without its leading `cd` (process_notices), with each
    absolute path as its last part, so `/Users/ada/venv/bin/python -u /Users/ada/proxy.py` reads `python -u proxy.py`.
    The turn keeps the whole command."""
    if len(receipts) != 1:
        return f'A Hermes restart stopped {len(receipts)} background processes.'
    words = _label(' '.join(receipts[0]['command'].split()))['label'].split(' ')
    label = ' '.join(posixpath.basename(word.rstrip('/')) or word if word.startswith(('/', '~/')) else word
                     for word in words)
    return 'A Hermes restart stopped a background process: ' + (label if len(label) <= 80 else label[:80] + '…')


class StoppedProcesses:
    def report_stopped_processes(self) -> list[str]:
        """Queue a turn in each chat whose background processes a shutdown of the Hermes gateway stopped, and return
        the IDs of the new tasks. The process poller calls this each second under the dispatch gate, and never while a
        restart waits. It reads the receipts every SCAN_SECONDS. A failure logs its kind, at most once a scan."""
        if not self.gateway_enabled() or time.monotonic() < getattr(self, '_stopped_scan_at', 0.0):
            return []
        self._stopped_scan_at = time.monotonic() + SCAN_SECONDS
        try:
            return self._report_stopped(time.time())
        except Exception as error:
            LOG.warning('Coconut could not report the background processes that a restart stopped (%s).',
                        type(error).__name__)
            return []

    def _report_stopped(self, current: float) -> list[str]:
        rows = {bot_id: row for bot_id, row in list((self.profiles.rows or {}).items()) if row.get('state') == 'active'}
        # The sweep of a shutdown writes its receipts in the home of the gateway, the default home. A process that ends
        # by itself writes into the home of its profile. So every home is read.
        homes = {os.path.realpath(self.agents_home), *(os.path.realpath(row['home']) for row in rows.values())}
        seen = self.__dict__.setdefault('_stopped_seen', {})
        chats: dict[str, list] = {}
        for receipt in stopped_receipts(homes, current, set(self._setting(REPORTED, []) or []), seen):
            row = rows.get(receipt['bot_id'])
            if row is None or row.get('name') != receipt['profile']:
                # No chat of that profile has this ID, for example after the chat was deleted.
                seen[receipt['path']] = receipt['mark']
            elif self.gateway_bridge.connected(row['home']):
                chats.setdefault(receipt['bot_id'], []).append(receipt)
            # Otherwise the gateway of the profile is not connected yet, and a later scan reports the receipt.
        created = []
        if not chats:
            return created
        with self.transaction():
            reported = list(self._setting(REPORTED, []) or [])
            for bot_id, receipts in chats.items():
                receipts = [receipt for receipt in receipts if receipt['id'] not in reported]
                if not receipts:
                    continue
                row = self.db.execute('SELECT data FROM bots WHERE id=?', (bot_id,)).fetchone()
                bot = json.loads(row[0]) if row else None
                # An archived chat runs no turn, and a message of the person brings it back. It gets no report.
                if bot and not bot['archived'] and not bot.get('_deleted'):
                    created.append(self._queue_stopped_turn(bot, receipts))
                reported.extend(receipt['id'] for receipt in receipts)
            self.db.execute('INSERT INTO settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                            (REPORTED, json.dumps(reported[-REPORTED_LIMIT:])))
        for receipts in chats.values():
            for receipt in receipts:
                seen[receipt['path']] = receipt['mark']
        return created

    def _queue_stopped_turn(self, bot: dict, receipts: list[dict]) -> str:
        """Queue the turn of a chat for its stopped processes, as the run that Hermes starts by itself in a chat
        (gateway_chat.gateway_hermes_run): a turn of the chat without a message of the person. The caller holds the
        transaction."""
        from .service import now
        task = self._get('tasks', self._send(bot, {'text': TITLE, 'mode': 'queue'}, record_message=False,
                                             human_authored=False)['id'])
        task.update(title=TITLE, _chat_session=True, _stopped_processes=turn_text(receipts), updated_at=now())
        self._put('tasks', task)
        self._message(bot['id'], activity_line(receipts), task_id=task['id'], role='system', kind='activity')
        self._event('task.updated', self._public(task), bot['id'], task['id'])
        self._refresh_bot(bot['id'])
        return task['id']
