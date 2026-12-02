"""Adapt Coconut requests to the installed Hermes dispatcher."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import contextlib
import logging
import os
import queue
import time
from pathlib import Path
import subprocess
import threading

from .kanban_runtime import IDLE_STATUSES



# The time from the start of one dispatcher pass to the next when nothing wakes it, and the longest rest inside it.
KANBAN_PASS_SECONDS = 1.0
KANBAN_PASS_REST_SECONDS = 1.0
# A finished Coconut request whose native task still waits is settled after this time. The retries of Coconut act sooner.
SETTLE_SECONDS = 24 * 60 * 60
# A plain request has no retry or block check. Its native task only carried one turn.
SETTLE_PLAIN_SECONDS = 15 * 60
SETTLE_BATCH = 25
# A native task that the settle pass still has not archived this long after its due time counts as a disagreement.
# The pass only skips a task through a slow start or a bounded batch, so a task this late points at a defect.
ORPHAN_ALERT_SLACK_SECONDS = 60 * 60
ORPHAN_ALERT_EVERY_SECONDS = 10 * 60


class KanbanRequestError(RuntimeError):
    pass


class KanbanScheduler:
    def __init__(self, provider, root):
        self.provider, self.root = provider, Path(root)
        self.lock = threading.Lock()
        self.process = None
        self.tasks = {}
        # The limits and the queue of each agent that the board reported last (kanban_runtime.Board.limits, queues).
        self.limits, self.queues = None, {}
        self.log = None
        self.closed = False
        self.frames = None

    def call(self, request, spawn=None):
        with self.lock:
            if self.closed:
                raise RuntimeError('The Hermes Kanban adapter is closed.')
            if self.process is None or self.process.poll() is not None:
                if self.process is not None:
                    for pipe in (self.process.stdin, self.process.stdout):
                        if pipe and not pipe.closed:
                            with contextlib.suppress(OSError):
                                pipe.close()
                home = self.root / 'kanban'
                home.mkdir(exist_ok=True, mode=0o700)
                from .hermes_runtime import NO_LAZY_INSTALLS
                env = dict(os.environ, PYTHONPATH=str(self.provider.hermes_root), PYTHONUNBUFFERED='1',
                           HERMES_DISABLE_TELEMETRY='1', **NO_LAZY_INSTALLS)
                if self.log:
                    self.log.close()
                self.log = (home / 'adapter.log').open('a')
                self.process = subprocess.Popen(
                    [self.provider.python, str(Path(__file__).with_name('kanban_runtime.py')), str(home)],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log,
                    text=True, env=env, start_new_session=True)
                self.frames = queue.Queue()
                threading.Thread(target=self._read, args=(self.process, self.frames), daemon=True,
                                 name='kanban-events').start()
            self.process.stdin.write(json.dumps(request) + '\n')
            self.process.stdin.flush()
            while True:
                try:
                    frame = self.frames.get(timeout=30)
                except queue.Empty:
                    self.process.terminate()
                    raise RuntimeError('The Hermes Kanban adapter did not respond.')
                if isinstance(frame, BaseException):
                    raise frame
                if 'spawn' in frame:
                    try:
                        response = {'pid': spawn(frame['spawn'])}
                    except Exception as error:
                        response = {'error': str(error)}
                    self.process.stdin.write(json.dumps(response) + '\n')
                    self.process.stdin.flush()
                    continue
                if 'error' in frame:
                    raise KanbanRequestError(frame['error'])
                result = frame['result']
                if 'tasks' in result:
                    self.tasks = {t['external_id']: t for t in result['tasks']}
                if 'limits' in result:
                    self.limits = result['limits']
                if 'queues' in result:
                    self.queues = result['queues']
                return result

    @staticmethod
    def _read(process, frames):
        try:
            for line in process.stdout:
                frames.put(json.loads(line))
        except Exception as error:
            frames.put(error)
        finally:
            frames.put(RuntimeError('The Hermes Kanban adapter stopped.'))

    def close(self):
        with self.lock:
            self.closed = True
            if self.process and self.process.poll() is None:
                self.process.stdin.close()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.terminate()
                    self.process.wait(timeout=5)
            if self.process:
                for pipe in (self.process.stdin, self.process.stdout):
                    if pipe and not pipe.closed:
                        with contextlib.suppress(OSError):
                            pipe.close()
            if self.log:
                self.log.close()


def native_state(status):
    return {'queued': 'ready', 'scheduled': 'scheduled', 'waiting': 'scheduled', 'paused': 'scheduled', 'working': 'running',
            'completed': 'done', 'cancelled': 'archived', 'needs_you': 'review'}.get(status, 'blocked')


# A respawn guard that holds this long is shown in the task and its Work item (_note_respawn_guards).
RESPAWN_GUARD_NOTICE_SECONDS = 3600


def interrupted_claim(claim, native):
    """Whether the run of a claim ended without a result and its process is gone, for example after a restart of the
    service. The task then recovers: its next run continues the same input, also past the `active_pr` guard. This holds
    for each task on the board: an adopted outcome, and a task that Coconut put on the board (its binding).

    The board task of the claim is `ready` and runs nothing now, or runs another run, so no run of the claim is alive.
    The process of the claim is gone too, so no worker of it still writes. Then a new run is no duplicate.
    """
    if (not claim.get('run_id') or native.get('status') != 'ready' or native.get('current_run_id') == claim['run_id']
            or claim.get('native_id') != native.get('id')):
        return False
    pid = claim.get('pid')
    if not isinstance(pid, int) or pid <= 0:
        # Each spawn records the process of its claim. Without one, nothing proves that the run was cut off.
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


def held_block(native):
    """Whether an input or capability block still holds this native task.

    Hermes keeps `block_kind` after an unblock, to count a block that comes back. A ready task with no run was unblocked
    and promoted, so its old block holds nothing (see Board.archive_settled).
    """
    return native.get('block_kind') in ('capability', 'needs_input') and native['status'] != 'ready'


from .native_outcomes import NativeOutcomes


class NativeKanban(NativeOutcomes):
    def _init_kanban(self):
        self._kanban_visible = None
        # A Kanban runtime of the person's Hermes runs the board (HermesProvider.native_board). Fixture mode has none.
        self.kanban = KanbanScheduler(self.provider, self.root) if getattr(self.provider, 'native_board', False) else None

    def _start_contexts(self):
        """Start queued card follow-ups, checks and mail (work_capacity.mail_turn) as plain turns, with no card. One turn
        per conversation, one check at a time, and the per-agent limit over cards, follow-ups and mail. Return the held
        conversations and the running plain turns of each agent."""
        from collections import Counter
        from .work_capacity import chat_turn, execution_key, mail_turn
        self.context_threads = {k: v for k, v in self.context_threads.items() if v.is_alive()}
        live = {identity: self._get('contexts', identity) for identity in self.context_threads}
        held = {execution_key(self._get('tasks', identity)) for identity in self.running}
        held.update(execution_key(self._get('tasks', c['task_id'])) for c in live.values())
        refresh_active = any(c.get('_decision_refresh') for c in live.values())
        limit = self._work_limits()['per_agent']['effective_limit']
        plain = Counter([c['bot_id'] for c in live.values()] + [t['bot_id'] for t in (self._get('tasks', i) for i in self.running) if mail_turn(t)])
        busy = plain + Counter(t.get('tenant') for t in (self.kanban.tasks.values() if self.kanban else ())
                               if t['status'] == 'running')
        for context in (json.loads(row[0]) for row in self.db.execute(
                "SELECT data FROM contexts WHERE json_extract(data,'$.status')='queued' ORDER BY rowid")):
            task = self._get('tasks', context['task_id'])
            if (context['id'] in self.context_threads or context.get('_decision_refresh') and refresh_active
                    or self._task_paused(task) or self._store_held(task) or task['status'] == 'cancelled'):
                continue
            self._ensure_execution_session(task)
            key = execution_key(task)
            if key in held:
                continue
            held.add(key)
            if busy[task['bot_id']] >= limit:
                continue
            busy[task['bot_id']] += 1
            plain[task['bot_id']] += 1
            refresh_active = refresh_active or bool(context.get('_decision_refresh'))
            self._start_context(context['id'], completed=self._kanban_finished)
        mail = [json.loads(row[0]) for row in self.db.execute(
            "SELECT data FROM tasks WHERE json_extract(data,'$.status') IN ('queued','scheduled') AND "
            "(json_extract(data,'$.source_task_id') IS NOT NULL OR json_extract(data,'$._is_return') OR "
            "json_extract(data,'$._resume_decision') IS NOT NULL OR "
            "json_extract(data,'$._background_completion[0]') IS NOT NULL) ORDER BY rowid")]
        first = Counter()  # The approved decisions and background results of each agent that wait on the board.
        for task in self._dispatch_order([t for t in mail if t['id'] not in self.running]):
            bot = self._get('bots', task['bot_id'])
            if bot['archived'] or bot.get('_deleted') or not self._dispatch_eligible(task, time.time()):
                continue
            if not mail_turn(task):
                if not (chat_turn(task) or task.get('_work_status_only')):
                    first[task['bot_id']] += 1  # Its board row goes before a request, 20 to 10 (_kanban_rows_shared).
                continue
            if busy[task['bot_id']] + (0 if task.get('_is_return') else first[task['bot_id']]) >= limit:
                continue
            self._ensure_execution_session(task)
            if execution_key(task) in held:
                continue
            held.add(execution_key(task))
            if busy[task['bot_id']] >= limit:
                continue
            busy[task['bot_id']] += 1
            plain[task['bot_id']] += 1
            if task.pop('_kanban_claim', None):
                self._put('tasks', task)  # The claim of a card of an older build (_archive_context_cards).
            def run(identity=task['id']):
                try:
                    self._run_task(identity)
                finally:
                    self._kanban_finished()
            self.running[task['id']] = threading.Thread(target=run, daemon=True, name='mail-' + task['id'][:8])
            self.running[task['id']].start()
        return held, dict(plain)

    def _archive_context_cards(self):
        """Archive the open cards of follow-ups and mail that an older build made. _start_contexts then runs each one once."""
        from .work_capacity import mail_turn
        open_cards = {identity: native['id'] for identity, native in self.kanban.tasks.items()
                      if native['status'] not in ('done', 'archived') and not native.get('unbound')}
        if not open_cards:
            return
        with self.lock:
            contexts = [row[0] for row in self.db.execute(
                'SELECT id FROM contexts WHERE id IN (SELECT value FROM json_each(?))', (json.dumps(sorted(open_cards)),))]
            contexts += [t['id'] for t in (json.loads(row[0]) for row in self.db.execute(
                'SELECT data FROM tasks WHERE id IN (SELECT value FROM json_each(?))', (json.dumps(sorted(open_cards)),))) if mail_turn(t)]
        for identity in contexts:
            self.kanban.call({'op': 'archive', 'id': open_cards[identity]})

    def _kanban_rows(self, held):
        # The pause checks of many tasks read the same tables. One shared read decodes each table once.
        with self._shared_reads():
            return self._kanban_rows_shared(held)

    def _kanban_rows_shared(self, held):
        """The board rows of the tasks. A task of a `held` conversation (_start_contexts) waits."""
        from .work_capacity import chat_turn, execution_key, mail_turn
        known = self.kanban.tasks
        retained = json.dumps([i for i, task in known.items() if task.get('status') not in ('done', 'archived')])
        tasks = [json.loads(row[0]) for row in self.db.execute(
            "SELECT data FROM tasks WHERE rowid IN ("
            "SELECT rowid FROM tasks WHERE json_extract(data,'$.status') IN (SELECT value FROM json_each(?)) "
            "UNION SELECT rowid FROM tasks WHERE id IN (SELECT value FROM json_each(?))) ORDER BY rowid", (json.dumps(sorted(self.ACTIVE)), retained))]
        selected = set(held)
        cards = []  # One card index per pass, built when an outcome first needs it (see _owed_helper_return).
        rows = []
        for task in self._dispatch_order(tasks):
            if task.get('_work_status_only') or chat_turn(task) or mail_turn(task):
                continue
            if task['status'] not in self.ACTIVE and known.get(task['id'], {}).get('status', 'done') in ('done', 'archived'):
                continue
            self._ensure_execution_session(task)
            if task.get('_native_outcome_id') and not task.get('_native_turn_id'):
                from .service import uid
                task['_native_turn_id'] = uid()
                self._put('tasks', task)
            if task.get('_technical_lane'):
                self._leave_technical_turn(task)
            key = execution_key(task)
            state = native_state(task['status'])
            if task['status'] in ('queued', 'scheduled'):
                state = ('ready' if self._dispatch_eligible(task, time.time()) and key not in selected
                         and not self._owed_helper_return(task, known, cards) else 'scheduled')
                if state == 'ready':
                    selected.add(key)
            priority = 20 if task.get('_resume_decision') or task.get('_is_return') or task.get('_background_completion') else 10
            assignment = self._assignment(task)
            if assignment.get('_source_audit_prompt') and priority < 20:
                from .work_sources import audit_priority
                priority = audit_priority(assignment)
            rows.append(self._kanban_row(task, state, priority))
        return rows

    def _owed_helper_return(self, task, known, index=None):
        """Whether a helper that this native outcome waits for still owes it a Coconut result.

        The outcome's card waits for the helper's card. Hermes can complete that card while the helper's turn is still
        running, before the helper's final reply exists. If the outcome started then, it would see only the native
        summary, and the reply would arrive later as steering. So the outcome waits until the helper's turn has
        finished and its return has been delivered. Then the reply is part of the outcome's next input.

        The helper is the Coconut task that owns a parent card of the outcome's card. A helper whose turn ends with a
        follow-up gets a successor card, so the parent can be an earlier card of the same helper (see _card_owner).
        Only a helper whose result goes to this outcome counts. `index` holds the snapshot's card index for the whole
        dispatch pass, so each outcome does not scan the snapshot again.
        """
        card = known.get(task['id'])
        if not task.get('_native_outcome_id') or not card or not card.get('parent_ids'):
            return False
        index = [] if index is None else index
        if not index:
            index.append(self._card_index(known))
        cards, bound = index[0]
        for parent in card['parent_ids']:
            helper = self._card_owner(parent, cards.get(parent), bound.get(parent))
            if (helper and helper['id'] != task['id'] and helper.get('_reply_to_task_id') == task['id']
                    and (helper['status'] in self.ACTIVE or helper.get('_return_pending'))):
                return True
        return False

    @staticmethod
    def _card_index(known):
        """Every snapshot card by native id, and the request currently bound to each card."""
        cards, bound = {}, {}
        for identity, native in known.items():
            if native.get('id'):
                cards[native['id']] = native
                if not identity.startswith(('outcome:', 'native:')):
                    bound[native['id']] = identity
        return cards, bound

    def _card_owner(self, identity, native, bound):
        """The Coconut task that owns a native card.

        A card's current binding names its request. An earlier card of a request that moved to a successor has no
        binding, so its own creation record names the request: Board creates every card of a request with created_by
        'coconut', the request's bot as tenant, and an idempotency key `coconut:<id>`, `coconut:<id>:<input>`, or
        `coconut-followup:<id>:<input>` for the successor of a done card. A worker's own kanban_create card has another
        creator and names no owner. The snapshot keeps every unbound and outcome card. Only a bound card that finished
        long ago can be missing, and its request still names it in its claim or outcome.
        """
        if bound:
            row = self.db.execute('SELECT data FROM tasks WHERE id=?', (bound,)).fetchone()
            return json.loads(row[0]) if row else None
        if native is None:
            rows = self.db.execute("SELECT data FROM tasks WHERE json_extract(data,'$._kanban_claim.native_id')=? "
                                   "OR json_extract(data,'$._native_outcome_id')=? LIMIT 2", (identity, identity)).fetchall()
            return json.loads(rows[0][0]) if len(rows) == 1 else None
        key = native.get('idempotency_key') or ''
        prefix = next((p for p in ('coconut-followup:', 'coconut:') if key.startswith(p)), None)
        if native.get('created_by') != 'coconut' or not prefix:
            return None
        row = self.db.execute('SELECT data FROM tasks WHERE id=?', (key[len(prefix):].split(':', 1)[0],)).fetchone()
        owner = json.loads(row[0]) if row else None
        return owner if owner and owner['bot_id'] == native.get('tenant') else None

    def _dispatch_status_request(self):
        from .work_capacity import chat_turn
        # A read-only progress question keeps its own bounded session when work capacity is full.
        if any(self._get('tasks', identity).get('_work_status_only') or chat_turn(self._get('tasks', identity)) for identity in self.running):
            return
        for task in self._marked_tasks('_work_status_only'):
            if not self._dispatch_eligible(task, time.time()):
                continue
            self._ensure_execution_session(task)
            worker = threading.Thread(target=self._run_task, args=(task['id'],), daemon=True, name='work-status')
            self.running[task['id']] = worker
            worker.start()
            return

    def _turn_folder(self, task):
        """The folder of a turn of this task: the folder of its outcome card, or the folder of its conversation. Return
        the folder, whether the conversation moved to another folder, and the card."""
        from .work_capacity import execution_key
        from .work_workspace import preferred
        # Read a path hint here. The provider verifies Git outside the service lock before execution.
        workspace = preferred(self.root / 'workspaces', execution_key(task), verify=False)
        changed = workspace != self.root / 'workspaces' / execution_key(task)
        native = self.kanban.tasks.get(task['id']) or next((n for n in self.kanban.tasks.values()
            if n['id'] == task.get('_native_outcome_id')), {})
        if task.get('_native_outcome_id') and native.get('workspace_path') and not changed:
            workspace = Path(native['workspace_path'])
        return workspace, changed, native

    def _kanban_row(self, task, state, priority):
        from .work_capacity import execution_key
        workspace, changed, native = self._turn_folder(task)
        claim = task.get('_kanban_claim') or {}
        return dict(id=task['id'], bot_id=task['bot_id'], title=task['title'], state=state,
                    input=str(task.get('_native_turn_id') or task.get('_message_id') or task['id']),
                    previous_input=claim.get('input'),
                    recovering=bool(task.get('_native_outcome_id')
                                    and (task.get('_self_recovery') or interrupted_claim(claim, native))),
                    # The board task of a claim whose run ended without a result, for each task that the board runs:
                    # an adopted outcome or a task that Coconut put on the board. Its next run recovers the same input.
                    interrupted=claim.get('native_id') if interrupted_claim(claim, native) else None,
                    interrupted_run=claim.get('run_id'),
                    workspace=str(workspace), workspace_changed=changed, priority=priority, summary=task.get('summary', ''),
                    execution_id=execution_key(task), native_id=task.get('_native_outcome_id'),
                    created_at=task.get('created_at', ''))

    def _dispatch_kanban(self):
        from .work_capacity import execution_key
        self._kanban_pass_started = time.monotonic()
        if self.restart_pending or self.stopping.is_set():
            # Finish committed turns, but neither adopt work nor claim/start any
            # new turn while the operator drain owns the dispatch gate.
            self.kanban.call({'op': 'snapshot'})
            self._reconcile_kanban()
            with self.changed:
                self._kanban_dispatch_uncertain = False
            return
        self.finish_inbox_swipes()
        self._drain_returns()
        # Read committed claims first. A lost adapter response cannot create another turn.
        self.kanban.call({'op': 'snapshot'})
        with self.transaction():
            self._migrate_native_work()
        self._adopt_native_outcomes()
        self._reconcile_kanban()
        self._archive_context_cards()
        with self.changed:
            self._kanban_dispatch_uncertain = False
            if self.restart_pending or self.stopping.is_set():
                return
            self._cancel_stale_decision_refreshes()
            self.running = {k: v for k, v in self.running.items() if v.is_alive()}
            self._dispatch_status_request()
            self._dispatch_chat()
            held, busy = self._start_contexts()
            rows = self._kanban_rows(held)
            by_id = {r['id']: r for r in rows}
            # READY continuation must not change input between row capture and
            # native claim/spawn. Never wait for the adapter under the service lock.
            self._kanban_claiming += 1
            # Retirement keeps the worktrees of these outcomes while the claim runs.
            self._kanban_claim_outcomes = {row['execution_id'] for row in rows if row['state'] == 'ready'}
            self._kanban_claim_bots = {row['bot_id'] for row in rows if row['state'] == 'ready'}
            # A lost response stays fenced until a later snapshot is reconciled.
            self._kanban_dispatch_uncertain = True
        def spawn(claim):
            row = by_id.get(claim['external_id'])
            if row is None or row['state'] != 'ready':
                raise ValueError('This request is no longer ready.')
            with self.lock:
                task = self._get('tasks', row['id'])
                if (self._task_paused(task) or self._store_held(task) or self.restart_pending or self.stopping.is_set()
                        or task['status'] not in ('queued', 'scheduled') or row['id'] in self.running):
                    raise ValueError('This request stopped before dispatch.')
                bot = self._get('bots', task['bot_id'])
            # The claim holds a placeholder process. The gateway runs the turn, or the provider in fixture mode.
            pid = self.kanban_worker_pid(row['id'], execution_key(task))
            with self.transaction():
                item = self._get('tasks', row['id'])
                item['_kanban_claim'] = dict(claim, pid=pid, input=row['input'], generation=self.generation)
                self._put('tasks', item)
            return pid
        try:
            self.kanban.call({'op': 'tick', 'rows': rows, 'busy': busy}, spawn)
            self._reconcile_kanban()
            self._note_respawn_guards()
            with self.lock:
                self._kanban_dispatch_uncertain = False
        finally:
            with self.lock:
                self._kanban_claiming -= 1
                if not self._kanban_claiming:
                    self._kanban_claim_outcomes = set()
                    self._kanban_claim_bots = set()
        self._publish_kanban_changes()

    def _idle_kanban(self):
        if self.restart_pending or self.stopping.is_set():
            with self.changed:
                self.changed.wait(.2)
            return
        # Every commit wakes the wait below, and a busy store commits several times a second. Passes would then
        # run back to back and keep the service at full CPU. The pass rests for twice its own time, so a pass of
        # 0.5 s or less uses at most a third of the time, and a longer pass rests for the longest rest. The time is
        # wall-clock time. The dispatch gate is free here, and _dispatch_conversations admits chat messages at once.
        rest = min(KANBAN_PASS_REST_SECONDS, 2 * (time.monotonic() - getattr(self, '_kanban_pass_started', time.monotonic())))
        self.stopping.wait(rest)
        with self.changed:
            self.changed.wait(max(0.0, KANBAN_PASS_SECONDS - rest))

    def _publish_kanban_changes(self):
        # A heartbeat without a note changes only last_heartbeat_at, which the phone does not show.
        # A heartbeat with a note changes progress_at, so it still publishes.
        # The phone reads the last activity only of a waiting task, which has few events.
        visible = {t['id']: tuple(t.get(key) for key in ('status', 'priority', 'current_run_id', 'title',
            'progress_note', 'progress_at', 'outcome_summary', 'last_failure_error', 'dispatch_blocker', 'block_kind', 'dependencies',
            'diagnostics')) + ((t.get('last_activity_at'),) if t.get('status') in IDLE_STATUSES else ())
            for t in self.kanban.tasks.values()}
        with self.changed:
            if visible != self._kanban_visible:
                previous = self._kanban_visible or {}
                affected = {identity for identity in visible.keys() | previous.keys()
                            if visible.get(identity) != previous.get(identity)}
                # A changed claim or priority can change every ready task's queue position.
                affected.update(t['id'] for t in self.kanban.tasks.values() if t['status'] == 'ready')
                self._kanban_visible = visible
                self._event('work.updated', {'native_task_ids': sorted(affected)})

    def _note_respawn_guards(self, current=None):
        """Show a native outcome that Hermes has not started for an hour because of a respawn guard.

        Hermes refuses to start a ready task again, for example while a recent comment names a PR (`active_pr`). Coconut
        saves when each guard began. After RESPAWN_GUARD_NOTICE_SECONDS it logs a warning once and shows the guard in the
        status of the task and of its Work item (guard_notice), so a task that never starts does not stay silent. The
        record and its notice go when the guard ends or changes.

        The guarded tasks come by their IDs and the saved records by a partial index (service.MARKS), so a pass with no
        guard reads no task.
        """
        from .service import now
        current = time.time() if current is None else current
        guarded = {identity: native['dispatch_blocker'] for identity, native in self.kanban.tasks.items()
                   if native.get('status') == 'ready' and native.get('dispatch_blocker')}
        with self.transaction():
            records = {task['id']: task for task in self._marked_tasks('_respawn_guard')}
            records.update((task['id'], task) for task in (json.loads(row[0]) for row in self.db.execute(
                'SELECT data FROM tasks WHERE id IN (SELECT value FROM json_each(?))', (json.dumps(sorted(guarded)),)))
                if task['id'] not in records)
            for task in records.values():
                reason = guarded.get(task['id'])
                saved = task.get('_respawn_guard')
                if saved and saved.get('reason') == reason:
                    if saved.get('notice') or current - saved['since'] < RESPAWN_GUARD_NOTICE_SECONDS:
                        continue
                    since = datetime.fromtimestamp(saved['since'], timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
                    notice = f'Hermes has not started this work since {since}: its respawn guard is {reason}.'
                    logging.getLogger(__name__).warning('Native outcome %s of task %s is respawn-guarded (%s) since %s.',
                                                        self.kanban.tasks[task['id']].get('id'), task['id'], reason, since)
                    task['_respawn_guard'] = dict(saved, notice=notice, summary=task.get('summary'))
                    task.update(summary=notice, updated_at=now())
                elif saved or reason:
                    # The guard ended or changed. Its notice goes, unless newer progress replaced it.
                    if saved and saved.get('notice') and task.get('summary') == saved['notice']:
                        task.update(summary=saved.get('summary') or 'Queued', updated_at=now())
                    task.pop('_respawn_guard', None)
                    if reason:
                        task['_respawn_guard'] = dict(reason=reason, since=current)
                else:
                    continue
                self._put('tasks', task)
                self._event('task.updated', self._public(task), task['bot_id'], task['id'])
                # The Work item shows the notice too (native_outcomes._native_outcome_projection).
                self._event('work.updated', {'native_task_ids': [task['id']]})

    def _reconcile_kanban(self):
        from .service import now
        finishes = []
        with self.changed:
            records = {item['id']: item for item in (json.loads(row[0]) for row in self.db.execute(
                'SELECT data FROM tasks WHERE id IN (SELECT value FROM json_each(?))',
                (json.dumps(list(self.kanban.tasks)),)))}
            for identity, native in self.kanban.tasks.items():
                if identity in self.running and self.running[identity].is_alive():
                    continue
                item = records.get(identity)
                if item is None:
                    continue
                claim = item.get('_kanban_claim')
                if self.restart_pending:
                    # Only finish our own already-started, completed turn.
                    # Do not reclaim preparations/orphans during maintenance.
                    if (not claim or claim.get('generation') != self.generation
                            or item.get('_kanban_started') != claim.get('run_id')
                            or item['status'] == 'working'):
                        continue
                if item.get('_native_outcome_id'):
                    if item['_native_outcome_id'] != native['id']:
                        lane = item.get('_technical_lane')
                        if lane and lane.get('native_task_id') == item['_native_outcome_id']:
                            # New input on a done card owns its linked successor. The lane's own task follows it
                            # before the lane turn starts, so its notes land on the card that the turn runs.
                            lane['native_task_id'] = native['id']
                        item['_native_outcome_id'] = native['id']
                        self._put('tasks', item)
                        for artifact in self._all('artifacts'):
                            if artifact.get('_native_outcome_id') and artifact.get('task_id') == identity:
                                artifact['_native_outcome_id'] = native['id']
                                self._put('artifacts', artifact)
                                self._event('artifact.updated', self._public(artifact), artifact['bot_id'], identity)
                    accepted = str(item.get('_native_turn_id') or item.get('_message_id') or item['id'])
                    # The settle pass archives a failed request too. A settled routine failure is not a Stop.
                    if (native['status'] in ('done', 'archived') and native.get('input_id') == accepted
                            and item['status'] not in ('completed', 'cancelled')
                            and not self.keeps_settled_failure(item, native)):
                        if native['status'] == 'done' and item.get('_steering'):
                            self._advance_input(item)
                            item.update(status='queued', summary='Applying your follow-up')
                        else:
                            item.update(status='completed' if native['status'] == 'done' else 'cancelled',
                                summary=native.get('outcome_summary') or 'Completed')
                        item['updated_at'] = now()
                        self._put('tasks', item)
                        self._event('task.updated', self._public(item), item['bot_id'], identity)
                        self._refresh_bot(item['bot_id'])
                    if (native['status'] == 'done' and native.get('input_id') == accepted
                            and item['status'] == 'completed' and not item.get('_steering')):
                        self._prepare_return(item, native.get('outcome_summary') or item['summary'], 'completed')
                        self._put('tasks', item)
                    self._native_retry(item, native)
                    self._native_block_check(item, native)
                refused = native.get('dispatch_blocker') == 'blocker_auth'
                failed = native['status'] in ('blocked', 'triage') and native.get('consecutive_failures', 0)
                if not item.get('_native_outcome_id') and (refused or failed) and item['status'] in ('queued', 'scheduled'):
                    item.update(status='failed', summary='The worker could not start. Coconut will check the saved task before retrying.', error_code='native_dispatch_failed')
                    self._finish_assignment_turn(item, 'Task failed: ' + item['summary'], 'failed')
                    self._put('tasks', item)
                    self._event('task.updated', self._public(item), item['bot_id'], identity)
                    self._refresh_bot(item['bot_id'])
                if native.get('claim_source_status') == 'review':
                    continue
                if (native['status'] == 'running' and not native.get('worker_pid')
                        and item['status'] != 'working'):
                    # No turn starts before the native PID commit. Reclaim an interrupted claim.
                    self.stop_gateway_holder(identity)
                    finishes.append(dict(op='finish', id=native['id'], run_id=native['current_run_id'],
                                         state=self._technical_native_state(item) or native_state(item['status']),
                                         summary='Worker preparation stopped before dispatch.'))
                    continue
                if not claim or native['current_run_id'] != claim['run_id'] or native['status'] != 'running':
                    continue
                same_process = claim.get('generation') == self.generation
                pending_start = (item.get('_kanban_started') != claim['run_id'] and same_process
                                 and native.get('worker_pid') == claim.get('pid'))
                status = item['status']
                if pending_start and self._store_held(item):
                    # A store rewrite holds the bot. The claim starts its turn on a later tick, after the hold.
                    continue
                if pending_start and status in ('queued', 'scheduled') and not self.stopping.is_set() and not self.restart_pending:
                    item['_kanban_started'] = claim['run_id']
                    self._put('tasks', item)
                    def run(identity=identity):
                        try:
                            self._run_task(identity)
                        finally:
                            self._kanban_finished()
                    worker = threading.Thread(target=run, daemon=True, name='kanban-task-' + identity[:8])
                    self.running[identity] = worker
                    worker.start()
                else:
                    self.stop_gateway_holder(identity)
                    # A finished declined-merge lane turn parks its card. See technical_lane.py.
                    state = self._technical_native_state(item) or native_state(status)
                    if state == 'running':
                        state = 'blocked'
                    finishes.append(dict(op='finish', id=claim['native_id'], run_id=claim['run_id'], state=state,
                                         summary=item.get('summary') or 'The turn stopped.', error_code=item.get('error_code')))
        # The durable Coconut result is the outbox. Retry a lost finish acknowledgement on the next tick.
        for request in finishes:
            self.kanban.call(request)
        self._settle_native_orphans()
        self._report_native_disagreements()
        if finishes:
            self.kanban.call({'op': 'snapshot'})
            with self.transaction():
                for identity, native in self.kanban.tasks.items():
                    row = self.db.execute('SELECT data FROM tasks WHERE id=?', (identity,)).fetchone()
                    if native['status'] == 'ready' and row:
                        task = json.loads(row[0])
                        if task.get('_native_outcome_id'):
                            self._native_retry(task, native)

    def _native_orphans(self, slack=0):
        """Return the native tasks of finished requests that still wait, each with its native task.

        A request is finished when it is completed, cancelled or failed. On the mini, 311 failed tasks kept a blocked
        native task for good, and the snapshot of every dispatcher pass read each of them. (A card follow-up has no card
        any more: _archive_context_cards.)

        This is the one rule that the settle pass and the disagreement report both read. `slack` moves the due time
        back, so the report names only the tasks that the settle pass should already have archived.

        A request that Coconut finished (completed, cancelled or failed) can leave its native task in ready, todo, triage or
        blocked, for example when the worker ended a run without a terminal call and Hermes gave up after two
        failures. Hermes then keeps the task for ever, and every dependent task waits for it.

        These states have their own owners, and the task stays with them:
        - A native retry requeues a ready task that has a native outcome, unless a card or a pause holds it.
        - The block check owns a task that a capability or an input blocks, and it keeps a `_block_check` record.
        - A pending card or a pause holds the work.
        A task with an open parent waits for that parent, and it is settled in a later pass when the parent goes.

        An input or capability block is someone's hold and stays, until an unblock makes the task ready again.
        """
        waiting = {identity: native for identity, native in self.kanban.tasks.items()
                   if native['status'] in ('ready', 'todo', 'triage', 'blocked', 'scheduled') and not native.get('unbound')
                   and not native.get('dependencies') and not held_block(native)}
        if not waiting:
            return []
        with self.lock:
            rows = [json.loads(row[0]) for row in self.db.execute(
                'SELECT data FROM tasks WHERE id IN (SELECT value FROM json_each(?))', (json.dumps(list(waiting)),))]
        now = datetime.now(timezone.utc).timestamp()
        cutoff, plain_cutoff = now - SETTLE_SECONDS - slack, now - SETTLE_PLAIN_SECONDS - slack
        candidates = []
        for task in rows:
            if (task['status'] not in ('completed', 'cancelled', 'failed') or task['id'] in self.running
                    or task.get('_block_check')
                    or (task.get('_native_outcome_id') and waiting[task['id']]['status'] == 'ready')):
                continue
            try:
                finished = datetime.fromisoformat((task.get('updated_at') or task['created_at']).replace('Z', '+00:00')).timestamp()
            except (KeyError, TypeError, AttributeError, ValueError):
                continue
            if finished <= (plain_cutoff if not task.get('_native_outcome_id') else cutoff):
                candidates.append(task)
        if not candidates:
            return []
        with self.lock:
            held = {row[0] for row in self.db.execute(
                "SELECT json_extract(data,'$.task_id') FROM decisions WHERE json_extract(data,'$.status')='pending' "
                "AND json_extract(data,'$.task_id') IN (SELECT value FROM json_each(?))",
                (json.dumps([task['id'] for task in candidates]),))}
            blocked = [task['id'] for task in candidates
                       if waiting[task['id']].get('block_kind') in ('capability', 'needs_input')]
            if blocked:
                # A tool call without a result may still have an effect. A released block stays.
                held |= {row[0] for row in self.db.execute(
                    "SELECT json_extract(data,'$.task_id') FROM native_receipts WHERE json_extract(data,'$.state')='executing' "
                    "AND json_extract(data,'$.task_id') IN (SELECT value FROM json_each(?))", (json.dumps(blocked),))}
            return [(task, waiting[task['id']]) for task in candidates if task['id'] not in held
                    and not (self._task_paused(task) or self._automatic_work_is_paused(task))]

    def _settle_native_orphans(self):
        """Archive the native tasks that wait although Coconut finished their request. See `_native_orphans`."""
        # A cancelled or failed request may have a summary too, but its work did not succeed, so only a completed one passes its result.
        for task, native in self._native_orphans()[:SETTLE_BATCH]:
            self.kanban.call({'op': 'archive_settled', 'id': native['id'],
                              'summary': (task.get('summary') or None) if task['status'] == 'completed' else None})

    def _report_native_disagreements(self):
        """Log the tasks on which Coconut and Hermes disagree, at most once in ORPHAN_ALERT_EVERY_SECONDS.

        A finished request whose native task the settle pass should already have archived is a defect in one of the
        two lifecycles. So is a native task that has no binding to any request, and a task that adoption skips on
        purpose stays on the list, because nothing else owns it. A task must stay on the list through
        two reports in a row. The snapshot can still show a task that the settle pass just archived, or one that
        adoption has not bound yet, and the next report no longer lists it. A health check of the person's bots can read the line.
        """
        if time.monotonic() < getattr(self, '_orphan_report_after', 0):
            return
        self._orphan_report_after = time.monotonic() + ORPHAN_ALERT_EVERY_SECONDS
        try:
            late = {native['id'] for _, native in self._native_orphans(ORPHAN_ALERT_SLACK_SECONDS)}
            unbound = {native['id'] for native in list(self.kanban.tasks.values())
                       if native.get('unbound') and native['status'] not in ('done', 'archived')}
            listed, self._orphan_listed = getattr(self, '_orphan_listed', (set(), set())), (late, unbound)
            late, unbound = sorted(late & listed[0]), sorted(unbound & listed[1])
        except Exception:
            # The report only observes. A failed read must not stop the dispatcher pass around it.
            logging.getLogger(__name__).exception('The disagreement report failed; the next report retries.')
            return
        if late or unbound:
            logging.getLogger(__name__).warning(
                'Coconut and Hermes disagree: %d finished requests keep a waiting native task (%s), %d native tasks have no request (%s).',
                len(late), ', '.join(late[:5]), len(unbound), ', '.join(unbound[:5]))

    def _kanban_finished(self):
        with self.changed:
            self.changed.notify_all()
