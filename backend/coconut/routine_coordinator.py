"""Dispatch native schedules while Coconut owns their durable chat tasks."""
from datetime import datetime, timezone
import logging
import os
import time
import json
from uuid import UUID, uuid5

from .native_failure import TRANSIENT_ERROR_CODES
from .service_base import instant
from .work_sources import ANSWERED, STALE_NOTE, source_origin


LOG = logging.getLogger(__name__)
# Statements of the routine pass. Each needs an index and no scan.

ROUTINE_EVENTS = 'SELECT type,data,created_at FROM events WHERE task_id=? AND bot_id=? ORDER BY seq'
COMPLETION_EVENTS = 'SELECT type,data FROM events WHERE task_id=? AND bot_id=? ORDER BY seq'
REQUEST_EVENTS = 'SELECT bot_id,type,data FROM events WHERE task_id=? ORDER BY seq'
REQUEST_EVENT_TIMES = 'SELECT bot_id,type,data,created_at FROM events WHERE task_id=? ORDER BY seq'
# The state of every work source. The key range uses the primary key, so the few rows need no scan.
WORK_SOURCE_STATES = "SELECT value FROM settings WHERE key > 'work-source:' AND key < 'work-source;'"
ROUTINE_DELIVERIES = "SELECT data FROM deliveries WHERE json_extract(data,'$.receipt.task_id')=? ORDER BY rowid DESC"
# The first delivery that names a request. The creation of a relayed request saves it.
CREATION_DELIVERY = "SELECT data FROM deliveries WHERE json_extract(data,'$.receipt.task_id')=? ORDER BY rowid LIMIT 1"
# Open intake of a waiting occurrence. Any of these means that the occurrence still works or has input to take.
OPEN_INTAKE = ('_steering', '_live_messages', '_blocked_followup', '_return_pending',
               '_resume_decision', '_background_completion', '_pr_review', '_work_resume', '_routine_pending_bot_result')
# A waiting card without a harness event for this long was idle, and the board of an older build archived it.
IDLE_AGE = 7 * 86400
# The harness outcomes of a run that ended without success. A completed run, or one that an archive reclaimed, is not one.
# An archive reclaims only the current run, so an earlier reclaimed run comes from a restart.
FAILED_RUN_OUTCOMES = ('blocked', 'crashed', 'gave_up', 'spawn_failed', 'stale', 'timed_out', 'worker_failed')
# Inputs that a failed turn selected but may never have received. continue_native_work hands them to the retry.
FAILED_TURN_INPUT = ('_background_completion', '_pr_review')
# Records that only a routine occurrence has. A request that has any of them, even an empty one, follows the routine
# rules alone. Only the routine code writes them, so an ordinary request never has one.
ROUTINE_PROVENANCE = ('routine_id', 'routine_occurrence_id', '_native_job', '_native_job_finished', '_native_finish_unconfirmed',
                      '_native_job_completion_receipt', '_native_job_completion', '_native_occurrence')
# The pending blockers of an agent. Their tasks lead to the source items that the blockers ask about.
PENDING_DECISIONS = ("SELECT json_extract(data,'$.task_id') FROM decisions WHERE json_extract(data,'$.status')='pending' "
                     "AND json_extract(data,'$.bot_id')=?")
# A routine task that has not finished its native job. The partial index tasks_routine_open holds these tasks.
OPEN_ROUTINE_TASK = "json_type(data,'$.routine_id') IS NOT NULL AND json_type(data,'$._native_job_finished') IS NOT 'true'"
# The tasks that can keep a routine busy: open routine tasks, and queued or working ones that can continue.
OPEN_ROUTINE_TASKS = 'SELECT rowid, data FROM tasks WHERE ' + OPEN_ROUTINE_TASK
RUNNING_ROUTINE_TASKS = ("SELECT rowid, data FROM tasks WHERE json_extract(data,'$.status') IN ('queued','working') "
                         "AND json_type(data,'$.routine_id') IS NOT NULL")
# The tasks that these tasks started. The index tasks_source finds them.
CHILD_TASKS = "SELECT rowid, data FROM tasks WHERE json_extract(data,'$.source_task_id') IN (SELECT value FROM json_each(?))"
# An answered proposal of a parent task that the child task carries out. See work_sources.source_origin.
EXECUTED_PROPOSAL = ("SELECT 1 FROM decisions WHERE json_extract(data,'$.task_id')=? "
                     "AND json_extract(data,'$._execution_task_id')=? AND json_extract(data,'$.inbox_kind')='proposal' "
                     "AND json_extract(data,'$.bot_id')=? "
                     "AND json_extract(data,'$.status') IN (" + ','.join('?' * len(ANSWERED)) + ") LIMIT 1")

class NativeRoutines:
    def _routine_continuation_input(self, task, job, owner):
        # The immutable native outcome is checked in the worker. Here require
        # the exact later delivery from the authenticated continuation route.
        if (task.get('status') not in ('queued', 'working', 'completed')
                or not task.get('_native_outcome_id') or not task.get('_native_turn_id')
                or task.get('_self_recovery', {}).get('previous_task_id') != task['id']):
            return {}
        triggered, failed_at = False, None
        for kind, raw, stamp in self.db.execute(ROUTINE_EVENTS, (task['id'], task['bot_id'])):
            data = json.loads(raw)
            if kind == 'routine.triggered':
                if triggered or data != dict(routine_id=task['routine_id'], task_id=task['id']):
                    return {}
                triggered = True
                failed_at = stamp
            if kind == 'task.updated' and triggered:
                status = data.get('status')
                if status == 'cancelled':
                    return {}
                if status == 'failed':
                    failed_at = stamp
        if not triggered or not failed_at:
            return {}
        rows = self.db.execute(ROUTINE_DELIVERIES, (task['id'],))
        for row in rows:
            delivery = json.loads(row[0])
            expected = dict(task_id=task['id'], native_task_id=task['_native_outcome_id'], status='queued')
            receipt = delivery.get('receipt') or {}
            # Old deliveries without an input binding require a new explicit
            # continuation. Recovery metadata alone cannot authorize a new turn.
            if (receipt != expected or delivery.get('target_bot_id') != task['bot_id']
                    or delivery.get('turn_id') != task['_native_turn_id']
                    or delivery.get('created_at', '') <= failed_at):
                continue
            if not self._delivered(task, delivery):
                continue
            return dict(job_id=job['id'], owner=owner,
                        continuation=dict(task_id=task['id'], turn_id=task['_native_turn_id'],
                                          native_task_id=task['_native_outcome_id'], delivery_id=delivery['id']))
        return {}

    def _delivered(self, task, delivery):
        """Whether the owner or its requesting agent sent this delivery, and the task holds its message."""
        source = self.db.execute('SELECT data FROM tasks WHERE id=?', (delivery.get('source_task_id'),)).fetchone()
        if not source:
            return False
        source = json.loads(source[0])
        return (source['bot_id'] in (task['bot_id'], task.get('source_bot_id'))
                and any(m.get('sender_bot_id') == source['bot_id'] and m.get('text') == delivery.get('text')
                        for m in task.get('_bot_messages', [])))

    def _continuation_turns(self, task, native_id=None):
        """The turns that an authenticated coconut_continue_work delivery gave this task, on the board task `native_id` if given."""
        turns = set()
        for row in self.db.execute(ROUTINE_DELIVERIES, (task['id'],)):
            delivery = json.loads(row[0])
            receipt = delivery.get('receipt') or {}
            if (isinstance(receipt.get('native_task_id'), str) and isinstance(delivery.get('turn_id'), str)
                    and native_id in (None, receipt['native_task_id'])
                    and receipt == dict(task_id=task['id'], native_task_id=receipt['native_task_id'], status='queued')
                    and delivery.get('target_bot_id') == task['bot_id'] and self._delivered(task, delivery)):
                turns.add(delivery['turn_id'])
        return turns

    def settled_failed_occurrence(self, task, card, completion):
        """Whether Coconut's own settle pass archived the native task of this failed routine occurrence.

        The settle pass of an older build archived the waiting task of a failed request after a few minutes. A person's
        Stop cancels the request instead, and an old idle archive takes only a task that waited for IDLE_AGE. The harness
        must have confirmed the failure of this exact job and owner, and the occurrence must hold no input, blocker, or
        tool call. The archived task must be the one that Coconut created for this request, ended by the run of its
        claim without success, with no run or worker left. completion() reads that board task from the adapter. A continuation
        that failed again has its successor archived the same way. That board task is the successor of the claim's input.
        Anything else stays final.
        """
        if not self._settled_failure(task, card):
            return False
        claim = task.get('_kanban_claim') or {}
        native = completion()
        runs = native.get('runs')
        return bool(native.get('id') == card['id'] and native.get('tenant') == task['bot_id']
                    and native.get('idempotency_key') == card['idempotency_key'] and native.get('status') == 'archived'
                    and not native.get('current_run_id') and not native.get('worker_pid')
                    and isinstance(runs, list) and runs
                    and all(isinstance(r, dict) and r.get('ended') and r.get('outcome') != 'completed' for r in runs)
                    and runs[-1].get('outcome') in FAILED_RUN_OUTCOMES and runs[-1].get('id') == claim.get('run_id'))

    def settled_scheduled_continuation(self, task, card, completion):
        """Whether Coconut's settle pass archived the scheduled board task of a continuation that a finished request still owns.

        A continuation of a finished request runs in a successor board task. Its worker can park that board task with
        kanban_schedule to check again later. The harness then ends the run as scheduled, nothing re-gates the board task, the task
        completes, and the settle pass archives the board task a day later. The work is unfinished, though.
        For a routine, the harness must have confirmed the success of this exact job and owner, and the original board task of the
        occurrence stays as it is. An ordinary request has no routine record at all; its completed input proves nothing
        more. Either way the archived card must be the successor that Board.sync made for an authenticated
        continuation of this task, holding the current input, also authenticated. The worker of an ordinary request
        that another agent relayed can park the original board task too, before any continuation. _settled_original_board_task proves
        that board task and its current input instead. Migration gives a retained Work item its own board task, and a continuation
        of that board task reuses it until it is done or archived. _settled_migrated_board_task proves that board task and its current
        input instead. Its last run must be the run of the claim of that input, ended as
        scheduled. No run may have completed, and no run or worker may be left. The guards of settled_failed_occurrence
        hold too. completion() reads the board task from the adapter. Anything else stays final.
        """
        claim = task.get('_kanban_claim') or {}
        turn = task.get('_native_turn_id')
        key = card.get('idempotency_key')
        prefix = 'coconut-followup:' + task['id'] + ':'
        routine = any(field in task for field in ROUTINE_PROVENANCE)
        original = not routine and key == 'coconut:' + task['id']
        work = task.get('_work_context_id')
        migrated = not routine and isinstance(work, str) and bool(work) and key == 'coconut-outcome:' + work
        if (not turn or claim.get('input') != turn or type(claim.get('run_id')) is not int
                or task.get('_kanban_started') != claim['run_id'] or card.get('input_id') != turn
                or task.get('_native_outcome_id') != card.get('id')
                or (routine and (task.get('_native_occurrence') or {}).get('native_id') in (None, card.get('id')))
                or not isinstance(key, str) or not (key.startswith(prefix) or original or migrated)
                or (task.get('_self_recovery') or {}).get('unknown_tools')
                or not (self._settled_occurrence(task, card, success=True) if routine
                        else self._settled_request(task, card))
                or not (self._settled_original_board_task(task, card) if original
                        else self._settled_migrated_board_task(task, card) if migrated
                        else {turn, key[len(prefix):]} <= self._continuation_turns(task))):
            return False
        native = completion()
        runs = native.get('runs')
        return bool(native.get('id') == card['id'] and native.get('tenant') == task['bot_id']
                    and native.get('idempotency_key') == key and native.get('status') == 'archived'
                    and native.get('input_id') == turn and not native.get('current_run_id') and not native.get('worker_pid')
                    and isinstance(runs, list) and runs
                    and all(isinstance(r, dict) and r.get('ended') and r.get('outcome') != 'completed' for r in runs)
                    and runs[-1].get('outcome') == 'scheduled' and runs[-1].get('id') == claim['run_id'])

    def settled_failed_request(self, task, card, completion):
        """Whether Coconut's settle pass archived the native task of this failed ordinary request.

        The settle pass of an older build archived the triage or blocked task of a failed request after a few minutes.
        Before that archive, the owner or its requesting agent could continue the request. This keeps that continuation,
        and nothing else. The checks of _settled_request_failure hold. The harness must also report the same task: no run or
        worker left, no completed run, and the last run is the claim's run, ended without success. completion() reads
        that board task from the adapter. A continuation that failed again has its successor archived the same way, and that
        successor continues the same way.
        """
        if not self._settled_request_failure(task, card):
            return False
        claim = task['_kanban_claim']
        native = completion()
        runs = native.get('runs')
        return bool(native.get('id') == card['id'] and native.get('tenant') == task['bot_id']
                    and native.get('idempotency_key') == card['idempotency_key'] and native.get('status') == 'archived'
                    and native.get('input_id') in (None, task['_native_turn_id'])
                    and not native.get('current_run_id') and not native.get('worker_pid')
                    and isinstance(runs, list) and runs
                    and all(isinstance(r, dict) and r.get('ended') and r.get('outcome') != 'completed' for r in runs)
                    and runs[-1].get('outcome') in FAILED_RUN_OUTCOMES and runs[-1].get('id') == claim['run_id']
                    and (runs[-1].get('outcome') == 'blocked' or not self._provider_successor(task, card)))

    @staticmethod
    def _provider_successor(task, board_task):
        """Whether the card is the successor that Board.sync made for the current input of a request without a retained
        native outcome, and the model provider stopped that input's turn for a while.

        Board.sync gives new input to such a request a card under the key coconut:<id>:<input>. When the provider stops a
        turn for a while (TRANSIENT_ERROR_CODES), the harness retries a card that Coconut owns (Board.finish). This card is
        not owned, so the stop blocked it, the request failed, and the settle pass archived the board task. Only that stop
        continues. Any other failure of such a board task stays final.
        """
        claim = task.get('_kanban_claim') or {}
        return bool(not task.get('_native_outcome_id') and claim.get('input') and task.get('error_code') in TRANSIENT_ERROR_CODES
                    and board_task.get('idempotency_key') == 'coconut:' + task['id'] + ':' + claim['input'])

    def _settled_request_failure(self, task, board_task):
        """The checks of settled_failed_request that read only Coconut's records and the snapshot board task.

        The request has no routine record, and no person stopped it. Coconut created the request once. Its claim names
        the archived task and the current input, and Coconut started the run of that claim. No tool call is unknown.
        Its only open input is the input that the failed turn never received, which the continuation hands to the
        retry. The checks of _settled_board_task hold too, so an old idle archive is not it. The board task is the request's
        original board task, the successor of its retained outcome for the claim's input, or the successor that a provider
        stop ended (_provider_successor).
        """
        claim = task.get('_kanban_claim') or {}
        turn = task.get('_native_turn_id')
        keys = {'coconut:' + task['id']}
        if task.get('_native_outcome_id') == board_task.get('id') and claim.get('input'):
            keys.add('coconut-followup:' + task['id'] + ':' + claim['input'])
        if self._provider_successor(task, board_task):
            keys.add(board_task['idempotency_key'])
        if (task['status'] != 'failed' or any(field in task for field in ROUTINE_PROVENANCE)
                or task.get('_native_outcome_id') not in (None, board_task.get('id')) or board_task.get('idempotency_key') not in keys
                or not turn or claim.get('input') != turn or type(claim.get('run_id')) is not int
                or task.get('_kanban_started') != claim['run_id']
                or (task.get('_self_recovery') or {}).get('unknown_tools')
                or not self._settled_board_task(task, board_task, carried=FAILED_TURN_INPUT)):
            return False
        return self._created_once(task)

    def _created_once(self, task):
        """Whether Coconut created this request once, and no routine or person ever triggered or stopped it."""
        # A relay records the creation under the requesting agent, so read the events of every agent.
        created = []
        for agent, kind, raw in self.db.execute(REQUEST_EVENTS, (task['id'],)):
            if kind == 'routine.triggered' or (kind == 'task.updated' and json.loads(raw).get('status') == 'cancelled'):
                return False
            if kind == 'task.created':
                created.append(agent)
        return created in ([task['bot_id']], [task.get('conversation_bot_id')])

    def settled_closed_source(self, task, card, completion):
        """Whether the assignment pass ended this request because every source that it works on closed.

        In an older build, the board's assignment pass picked an idle card, archived it with the comment STALE_NOTE,
        and the reconciler then cancelled the request of the archived input. The request can still continue, but only
        when its owner or requesting agent asks for it explicitly (continue_work's continue_closed_source).

        The checks read Coconut's records and the snapshot board task first. The request has no routine record. The board task is
        its retained outcome, which is the only kind that the reconciler cancels. Its claim names the board task, Coconut
        started the run of that claim, and the board task holds the request's current input. The Coconut board task in its tenant
        has no run, worker, or open parent. The request has no worker, unknown tool call, or open input, no archive
        closed any of its board tasks, and no person cancelled or dismissed its Work. The turn's PR or process check is the
        only input that may stay, and the continuation replaces it. completion() then reads the board task from the adapter:
        the same card and input, no completed run, the claim's run last and ended without success, and STALE_NOTE as
        the next event after the latest archive, with only comments after it. Coconut created the request once, no Stop
        or routine touched it, and its last cancellation came after that archive. Every source that links the board task or
        the request is still closed, left before the archive, and has no open blocker. Anything else stays final.

        The worker can also park the board task with kanban_schedule. The harness then ends the claim's run as scheduled and the
        request completes, so the reconciler has nothing to cancel after the archive. The work is unfinished, though
        (see settled_scheduled_continuation). That completed request continues the same way: its claim's run ended as
        scheduled, and no person or routine touched it, nothing cancelled it, and it completed before the archive.
        """
        claim = task.get('_kanban_claim') or {}
        turn = task.get('_native_turn_id')
        parked = task['status'] == 'completed'
        if (task['status'] not in ('cancelled', 'completed') or any(field in task for field in ROUTINE_PROVENANCE)
                or not card.get('id') or task.get('_native_outcome_id') != card['id']
                or claim.get('native_id') != card.get('id') or claim.get('external_id') != task['id']
                or not turn or card.get('input_id') != turn
                or type(claim.get('run_id')) is not int or task.get('_kanban_started') != claim['run_id']
                or (task.get('_self_recovery') or {}).get('unknown_tools')
                or any(task.get(key) for key in OPEN_INTAKE if key not in FAILED_TURN_INPUT)
                or card.get('status') != 'archived' or card.get('tenant') != task['bot_id']
                or card.get('created_by') != 'coconut' or card.get('current_run_id') or card.get('worker_pid')
                or card.get('dependencies')):
            return False
        worker = self.running.get(task['id'])
        if (worker and worker.is_alive()) or self._native_task_receipts(task['id'], state='executing') or self.db.execute(
                "SELECT 1 FROM decisions WHERE ? IN (json_extract(data,'$.task_id'), json_extract(data,'$._execution_task_id')) "
                "AND json_extract(data,'$.decided_by')='archive' LIMIT 1", (task['id'],)).fetchone():
            return False
        # A person who cancelled or dismissed the request's Work after the archive ended it too.
        items = [a for a in self._all('artifacts') if a['kind'] in ('work', 'pr')
                 and (a['task_id'] == task['id'] or a['id'] == task.get('_work_context_id'))]
        if any(self._setting(prefix + self._work_identity(item)) for item in items
               for prefix in ('work.cancelled.', 'work.dismissed.')):
            return False
        native = completion()
        runs = native.get('runs')
        archive = native.get('archive')
        if not (native.get('id') == card['id'] and native.get('tenant') == task['bot_id']
                and native.get('idempotency_key') == card.get('idempotency_key') and native.get('status') == 'archived'
                and native.get('input_id') == turn and not native.get('current_run_id') and not native.get('worker_pid')
                and isinstance(runs, list) and runs
                and all(isinstance(r, dict) and r.get('ended') and r.get('outcome') != 'completed' for r in runs)
                and (runs[-1].get('outcome') == 'scheduled' if parked else runs[-1].get('outcome') in FAILED_RUN_OUTCOMES)
                and runs[-1].get('id') == claim['run_id']
                and isinstance(archive, dict) and archive.get('author') == 'coconut' and archive.get('note') == STALE_NOTE
                and archive.get('run_id') is None and type(archive.get('at')) is int
                and isinstance(archive.get('later'), list) and set(archive['later']) <= {'commented'}):
            return False
        ended = self._completed_before_archive if parked else self._cancelled_by_archive
        return ended(task, archive['at']) and self._sources_closed(task, card, archive['at'])

    def _cancelled_by_archive(self, task, archived_at):
        """Whether Coconut created the request once, no person stopped it or routine triggered it, and its last
        cancellation came after the archive at `archived_at`. A Stop records task.cancelled; the reconciler does not."""
        created, cancelled = [], None
        for agent, kind, raw, stamp in self.db.execute(REQUEST_EVENT_TIMES, (task['id'],)):
            if kind in ('routine.triggered', 'task.cancelled'):
                return False
            if kind == 'task.created':
                created.append(agent)
            if kind == 'task.updated' and json.loads(raw).get('status') == 'cancelled':
                cancelled = stamp
        try:
            after = datetime.fromisoformat(cancelled.replace('Z', '+00:00')).timestamp() >= archived_at
        except (AttributeError, ValueError):
            return False
        return after and created in ([task['bot_id']], [task.get('conversation_bot_id')])

    def _completed_before_archive(self, task, archived_at):
        """Whether Coconut created the request once, no person stopped it or routine triggered it, nothing ever
        cancelled it, and its last update completed it no later than the archive at `archived_at`."""
        created, completed = [], None
        for agent, kind, raw, stamp in self.db.execute(REQUEST_EVENT_TIMES, (task['id'],)):
            if kind in ('routine.triggered', 'task.cancelled'):
                return False
            if kind == 'task.created':
                created.append(agent)
            if kind == 'task.updated':
                status = json.loads(raw).get('status')
                if status == 'cancelled':
                    return False
                completed = stamp if status == 'completed' else None
        try:
            before = int(datetime.fromisoformat(completed.replace('Z', '+00:00')).timestamp()) <= archived_at
        except (AttributeError, ValueError):
            return False
        return before and created in ([task['bot_id']], [task.get('conversation_bot_id')])

    def _sources_closed(self, task, board_task, archived_at):
        """Whether every source item that links the board task or the request is still closed and left before the archive.

        Each work source saves its links and the time each linked item left its open list (work_sources.source_left).
        An item that opened again has no such time. At least one link must exist, and no blocker that it names may wait.
        """
        linked = False
        for (raw,) in self.db.execute(WORK_SOURCE_STATES):
            state = json.loads(raw)
            links = state.get('native_links') if isinstance(state, dict) else None
            left = state.get('source_left') if isinstance(state, dict) else None
            for item, binding in (links.items() if isinstance(links, dict) else ()):
                names = binding.get('task_ids') if isinstance(binding, dict) else None
                if not isinstance(names, list) or not any(name in (board_task['id'], task['id']) for name in names):
                    continue
                when = left.get(item) if isinstance(left, dict) else None
                blockers = binding.get('decision_ids', [])
                if not isinstance(when, (int, float)) or int(when) > archived_at or not isinstance(blockers, list):
                    return False
                for key in blockers:
                    row = self.db.execute('SELECT data FROM decisions WHERE id=?', (key,)).fetchone() if isinstance(key, str) else None
                    if row and json.loads(row[0]).get('status') in ('pending', 'approved'):
                        return False
                linked = True
        return linked

    def _settled_failure(self, task, board_task):
        """The checks of settled_failed_occurrence that read only Coconut's records and the snapshot board task."""
        claim = task.get('_kanban_claim') or {}
        keys = {'coconut:' + task['id']}
        if task.get('_native_outcome_id') == board_task.get('id') and claim.get('input'):
            keys.add('coconut-followup:' + task['id'] + ':' + claim['input'])
        return (task.get('_native_outcome_id') in (None, board_task.get('id')) and board_task.get('idempotency_key') in keys
                and self._settled_occurrence(task, board_task, success=False))

    def _settled_occurrence(self, task, board_task, success):
        """Whether the settle pass archived the board task of this finished occurrence, from Coconut's records and the snapshot.

        The harness confirmed the outcome of this job and owner, and no person stopped the occurrence. See _settled_board_task.
        """
        job = task.get('_native_job') or {}
        owner = (job.get('fire_claim') or {}).get('by')
        if (task['status'] != ('completed' if success else 'failed') or not owner or not job.get('id')
                or not task.get('_native_job_finished') or task.get('_native_finish_unconfirmed')
                or task.get('routine_id') != str(uuid5(UUID(task['bot_id']), 'cron:' + job['id']))
                or task.get('_native_job_completion_receipt') != dict(job_id=job['id'], owner=owner, success=success)
                or not self._settled_board_task(task, board_task)):
            return False
        triggered = False
        for kind, raw in self.db.execute(COMPLETION_EVENTS, (task['id'], task['bot_id'])):
            data = json.loads(raw)
            if kind == 'routine.triggered':
                if triggered or data != dict(routine_id=task['routine_id'], task_id=task['id']):
                    return False
                triggered = True
            if kind == 'task.updated' and triggered and data.get('status') == 'cancelled':
                return False
        return triggered

    def _settled_request(self, task, board_task):
        """Whether the settle pass archived the board task of this completed ordinary request.

        The request has no routine record, and no person ever stopped it. See _settled_board_task.
        """
        if task['status'] != 'completed' or any(field in task for field in ROUTINE_PROVENANCE) or not self._settled_board_task(task, board_task):
            return False
        return not any(kind == 'routine.triggered' or (kind == 'task.updated' and json.loads(raw).get('status') == 'cancelled')
                       for kind, raw in self.db.execute(COMPLETION_EVENTS, (task['id'], task['bot_id'])))

    def _settled_original_board_task(self, task, board_task):
        """Whether the archived board task is the original board task of this relayed request, and its worker parked it on this input.

        Board.sync makes one card for a request, under the key coconut:<id>, and later input reuses that card until it is
        done or archived. The key proves nothing more, so Coconut's own records must prove the rest. Another agent sent the
        request with coconut_message_bot, or an earlier worker relayed it through its native envelope (then the task holds
        that agent's envelope). That agent's message comes first.
        Coconut created the task once, and its first delivery is that message, from the requesting task to this agent.
        A return callback is no such request. The current input has its own proof: in this turn, while the task worked,
        the bridge saved a completed kanban_schedule call on this board task, and the harness reported that the run of the claim
        scheduled it. A board task that someone else scheduled has no such receipt.
        """
        source = task.get('source_task_id')
        relay = task.get('_native_relay') or {}
        first = (task.get('_bot_messages') or [None])[0] or {}
        if (task.get('_is_return') or task.get('_native_intake') is not True
                or not isinstance(source, str) or not source or task.get('parent_task_id') != source
                or not task.get('source_bot_id') or task['source_bot_id'] == task['bot_id']
                or (relay and (relay.get('sender_bot_id') != task['source_bot_id']
                               or not isinstance(relay.get('envelope_id'), str) or not relay['envelope_id']))
                or first.get('sender_bot_id') != task['source_bot_id']):
            return False
        requester = self.db.execute('SELECT data FROM tasks WHERE id=?', (source,)).fetchone()
        delivery = self.db.execute(CREATION_DELIVERY, (task['id'],)).fetchone()
        if not requester or not delivery or json.loads(requester[0]).get('bot_id') != task['source_bot_id']:
            return False
        delivery = json.loads(delivery[0])
        receipt = delivery.get('receipt') or {}
        if (delivery.get('source_task_id') != source or delivery.get('target_bot_id') != task['bot_id']
                or delivery.get('turn_id') is not None or delivery.get('text') != first.get('text')
                or receipt.get('task_id') != task['id'] or receipt.get('target_bot_id') != task['bot_id']
                or not self._created_once(task)):
            return False
        return self._scheduled_by_claim(task, board_task)

    def _settled_migrated_board_task(self, task, board_task):
        """Whether the archived board task is the board task that migration made for this request's Work, parked on this input.

        Board.promote makes that card under the key coconut-outcome:<Work id>, and the request and its Work item both
        name it. The Work item belongs to this request and agent, and no person hid, merged, cancelled, or dismissed it.
        The key proves nothing more. The current input must come from an authenticated continuation of this board task, and
        the claim's run must have scheduled the board task in that turn (_scheduled_by_claim).
        """
        row = self.db.execute('SELECT data FROM artifacts WHERE id=?', (task['_work_context_id'],)).fetchone()
        item = json.loads(row[0]) if row else {}
        if (item.get('kind') != 'work' or item.get('task_id') != task['id'] or item.get('bot_id') != task['bot_id']
                or item.get('_native_outcome_id') != board_task['id'] or item.get('status') == 'cancelled'
                or item.get('_hidden') or item.get('_deleted') or item.get('_same_outcome_as')
                or any(self._setting(prefix + self._work_identity(item)) for prefix in ('work.cancelled.', 'work.dismissed.'))
                or task['_native_turn_id'] not in self._continuation_turns(task, board_task['id'])):
            return False
        return self._scheduled_by_claim(task, board_task)

    def _scheduled_by_claim(self, task, board_task):
        """Whether the bridge saved a completed kanban_schedule call on the board task in the current turn, made by the claim's run."""
        run = task['_kanban_claim']['run_id']
        for record in self._native_task_receipts(task['id'], turn_id=task['_native_turn_id'], state='completed'):
            action = record.get('action') or {}
            try:
                result = json.loads(record.get('result'))
            except (TypeError, ValueError):
                continue
            if (action.get('name') == 'kanban_schedule' and (action.get('arguments') or {}).get('task_id') == board_task['id']
                    and isinstance(result, dict) and result.get('ok') is True and result.get('task_id') == board_task['id']
                    and result.get('status') == 'scheduled' and result.get('run_id') == run):
                return True
        return False

    def pending_source_decision(self, task):
        """Whether a blocker about the work source item of this ordinary request is still pending.

        The work source audit records the item that it gives a task in _source_assignment. A later audit of the same
        item runs in a separate execution, and its blocker about that item can wait while the request's own board task is
        archived. So can a blocker of a turn that carries out an answered proposal of that audit, or of a task that the
        audit assigned. Continuing the request then would judge the same item again before the person answers. So any
        pending blocker of this agent whose task leads to the same source and item holds it. The request and each blocker's
        task resolve their item the same way, through work_sources.source_origin, and the nearest assignment wins.
        A request with no source item has no such blocker. A malformed source assignment of the request holds it.
        A blocker whose item has no source, as in the oldest audit prompts, holds it when the item matches.
        Routine occurrences keep their own rules.
        """
        if any(field in task for field in ROUTINE_PROVENANCE):
            return False
        agent = task['bot_id']

        def read(identity):
            if identity == task['id']:
                return task
            row = self.db.execute('SELECT data FROM tasks WHERE id=?', (identity,)).fetchone()
            return json.loads(row[0]) if row else None

        def executed(child, parent):
            return bool(self.db.execute(EXECUTED_PROPOSAL, (parent, child, agent, *ANSWERED)).fetchone())

        if '_source_assignment' in task:
            item = task['_source_assignment']
        else:
            item = source_origin(task['id'], agent, read, executed)
            if not item:
                return False
        if (not isinstance(item, dict) or not isinstance(item.get('id'), str) or not item['id']
                or not isinstance(item.get('source_id'), str) or not item['source_id']):
            return True
        for (identity,) in self.db.execute(PENDING_DECISIONS, (agent,)).fetchall():
            origin = source_origin(identity, agent, read, executed)
            if origin.get('id') == item['id'] and origin.get('source_id') in (item['source_id'], None):
                return True
        return False

    def _settled_board_task(self, task, board_task, carried=()):
        """The checks of a settled archive that hold for every finished request.

        The claim names the board task, which Coconut created in this tenant, and which has no run or worker left. Its last
        activity is within IDLE_AGE, so an old idle archive is not it. The request has no open input, worker,
        or unknown tool call, and no idle archive closed any of its board tasks. `carried` names open input that the caller
        hands to the continuation.
        """
        claim = task.get('_kanban_claim') or {}
        last = board_task.get('last_activity_at')
        if (claim.get('native_id') != board_task.get('id') or claim.get('external_id') != task['id']
                or any(task.get(key) for key in OPEN_INTAKE if key not in carried)
                or board_task.get('status') != 'archived' or board_task.get('tenant') != task['bot_id']
                or board_task.get('created_by') != 'coconut'
                or board_task.get('current_run_id') or board_task.get('worker_pid')
                or not isinstance(last, (int, float)) or time.time() - last >= IDLE_AGE):
            return False
        worker = self.running.get(task['id'])
        if worker and worker.is_alive():
            return False
        return not (self._native_task_receipts(task['id'], state='executing')
                    or self.db.execute("SELECT 1 FROM decisions WHERE ? IN (json_extract(data,'$.task_id'), "
                                       "json_extract(data,'$._execution_task_id')) AND json_extract(data,'$.decided_by')='archive' "
                                       "LIMIT 1", (task['id'],)).fetchone())

    def native_routine_completion_input(self, task):
        completion = self._native_routine_completion_input(task)
        job = task.get('_native_job') or {}
        owner = (job.get('fire_claim') or {}).get('by')
        if (not owner or not job.get('id') or not task.get('_native_job_finished')
                or task.get('routine_id') != str(uuid5(UUID(task['bot_id']), 'cron:' + job['id']))):
            return completion
        continuation = self._routine_continuation_input(task, job, owner)
        if not continuation:
            return completion
        if task.get('_native_job_completion_receipt') == dict(job_id=job['id'], owner=owner, success=False):
            completion = dict(job_id=job['id'], owner=owner, success=False, native_confirmed=True)
        return dict(continuation, completion=completion)

    def _native_routine_completion_input(self, task):
        job = task.get('_native_job') or {}
        owner = (job.get('fire_claim') or {}).get('by')
        if (not owner or not job.get('id') or not task.get('_native_job_finished')
                or task.get('status') in ('failed', 'cancelled')):
            return {}
        routine_id = str(uuid5(UUID(task['bot_id']), 'cron:' + job['id']))
        if task.get('routine_id') != routine_id:
            return {}
        expected = dict(job_id=job['id'], owner=owner, success=True)
        if task.get('_native_job_completion_receipt') == expected:
            return dict(expected, native_confirmed=True)
        triggered, succeeded = False, False
        rows = self.db.execute(COMPLETION_EVENTS, (task['id'], task['bot_id']))
        for kind, raw in rows:
            data = json.loads(raw)
            if kind == 'routine.triggered':
                if data.get('routine_id') != routine_id or data.get('task_id') != task['id'] or triggered:
                    return {}
                triggered = True
            if kind == 'task.updated' and triggered:
                # Reject ambiguous histories: a later successful turn cannot
                # establish that an earlier native finish was successful.
                if data.get('status') in ('failed', 'cancelled'):
                    return {}
                if data.get('status') == 'completed':
                    if data.get('routine_id') != routine_id or data.get('id') != task['id']:
                        return {}
                    succeeded = True
        return dict(job_id=job['id'], owner=owner, success=True) if triggered and succeeded else {}

    def _migrate_native_routine_prompts(self):
        # Only a visible user text of a routine task with a native job can change. SQLite joins them, so the start
        # parses neither whole table. The selection is wider than the check below, which decides as before.
        rows = self.db.execute(
            "SELECT m.rowid, m.data, t.data FROM messages m JOIN tasks t ON t.id = json_extract(m.data,'$.task_id') "
            "WHERE json_extract(m.data,'$.role')='user' AND json_extract(m.data,'$.kind')='text' "
            "AND coalesce(json_extract(t.data,'$.routine_id'),'') NOT IN ('', 0) "
            "AND coalesce(json_extract(t.data,'$._native_job'),'') NOT IN ('', 0)").fetchall()
        for message, task in ((json.loads(data), json.loads(task)) for _, data, task in sorted(rows)):
            task = task if task.get('routine_id') and task.get('_native_job') else None
            if (task and message['role'] == 'user' and message['kind'] == 'text'
                    and not message.get('_human_device_id') and not message.get('_hidden')
                    and message['text'] == task['_native_job'].get('prompt')):
                message['_hidden'] = True
                self._put('messages', message)

    def refresh_native_routines(self):
        if not hasattr(self.provider, 'native_settings'):
            return
        with self.lock:
            agents = [b for b in self._all('bots') if not b.get('_deleted')]
            legacy = [r for r in self._all('routines') if not r.get('_native_id') and not r.get('_deleted')]
        for routine in legacy:
            agent = next((b for b in agents if b['id'] == routine['bot_id']), None)
            if agent:
                self.provider.native_settings('routine_create', [agent], bot_id=agent['id'], changes=routine, request_key=routine['id'])
        read = getattr(self.provider, 'native_routines', None)
        snapshot = read(agents) if read else self.provider.native_settings('routines_read', agents)
        native = snapshot['routines']
        with self.transaction():
            from .service import encoded
            stored = [row[0] for row in self.db.execute('SELECT data FROM routines ORDER BY rowid')]
            previous = {r['id']: r for r in map(json.loads, stored)}
            for routine in native:
                routine['last_task_id'] = previous.get(routine['id'], {}).get('last_task_id')
            for routine in native:
                if routine.get('error') != previous.get(routine['id'], {}).get('error') and routine['id'] in previous:
                    self._event('routine.updated', self._public(routine), routine['bot_id'])
            # Most passes find the same routines. Then the table already holds them, in the same order.
            if [encoded(routine) for routine in native] != stored:
                self.db.execute('DELETE FROM routines')
                for routine in native:
                    self._put('routines', routine)


    def tick_native_routines(self):
        """Read the routines and start each routine of a calendar file that is due (calendar_routines.py)."""
        if time.monotonic() < getattr(self, '_native_cron_next', 0):
            return
        self._native_cron_next = time.monotonic() + 15
        try:
            self.refresh_native_routines()
            with self.transaction():
                marks = self._tick_calendar()
        except Exception:
            with self.transaction():
                self._event('routines.unavailable', {'message': 'The routines could not be read. The Mac will retry.'})
            return
        # After the commit: no mark for a start that a stop of the service rolled back. One failed mark stops no other.
        for mark in marks:
            try:
                mark()
            except Exception:
                LOG.exception('A routine mark was not written. The next tick writes it.')

    # Routines on Coconut's clock: the calendar files of the profiles (calendar_routines.py).

    def _tick_calendar(self):
        """Start each routine of a calendar file that is due, and return what runs after the commit: its mark, or for a
        one-time routine the removal of its file (the turn holds the prompt). The caller holds the transaction.

        The occurrence of a time has an ID of that time, so it starts once, also across a restart. Its mark is written
        after the commit with the stored start; a start whose mark a stop of the service lost gets it at the next tick."""
        from . import calendar_routines as calendar
        current, marks = datetime.now(timezone.utc), []
        for routine in self._all('routines'):
            if (self.stopping.is_set() or not routine.get('_calendar') or not routine.get('enabled')
                    or routine.get('error') or not routine.get('next_run_at')):
                continue
            scheduled = instant(routine['next_run_at'])
            if scheduled is None or scheduled > current:
                continue
            occurrence = str(uuid5(UUID(routine['id']), self._utc_string(scheduled)))
            try:
                agent = self._get('bots', routine['bot_id'])
                home = self.profiles.home(agent)
                stored = self.db.execute('SELECT data FROM routine_occurrences WHERE id=?', (occurrence,)).fetchone()
                if stored:
                    at = instant(json.loads(stored[0])['started_at']).timestamp()
                elif agent['archived'] or agent.get('_deleted') or self._calendar_busy(routine):
                    continue
                elif self._start_calendar_routine(routine, agent, occurrence):
                    at = time.time()
                else:
                    continue
                once = calendar.one_time(routine.get('cron') or '')
                marks.append(lambda home=home, stem=routine['_calendar'], at=at, once=once:
                             calendar.delete(home, stem) if once else calendar.mark(home, stem, at))
            except Exception:
                LOG.exception('The routine %s did not start.', routine['name'])
        return marks

    def _calendar_busy(self, routine):
        """The task of the routine that still runs, else None."""
        try:
            task = self._get('tasks', routine['last_task_id']) if routine.get('last_task_id') else None
        except Exception:
            return None
        return task if task and task['status'] in self.ACTIVE else None

    def _start_calendar_routine(self, routine, agent, occurrence=None):
        """Start one run of a routine of a calendar file, and return its public task, or None when the file is no longer
        due. Without `occurrence`, the person runs it now. The caller holds the transaction.

        The file is read again here, under the lock of the app's writes: the refresh read it earlier, and the person may
        have paused, deleted or changed it since."""
        from . import calendar_routines as calendar
        from .service import ServiceError, now
        from .service_base import uid
        home = self.profiles.home(agent)
        entry = calendar.find(home, routine['_calendar'])
        if entry is None:
            raise ServiceError(404, 'This routine was removed.')
        if occurrence:
            try:
                at = calendar.following(entry['keys'].get('when', ''), calendar.last_start(home, entry))
            except (ValueError, OverflowError):
                at = None
            if entry['paused'] or at is None or at > datetime.now():
                return None
        manual, occurrence = not occurrence, occurrence or uid()
        # The occurrence comes after its task: a start that fails stores none, so no later tick takes it as a run.
        task = self._calendar_task(routine, agent, occurrence, entry['prompt'])
        self._put('routine_occurrences', dict(id=occurrence, routine_id=routine['id'], task_id=task['id'],
                                              scheduled_at=routine.get('next_run_at') or now(), started_at=now(),
                                              manual=manual))
        routine.update(last_run_at=now(), next_run_at=None, last_task_id=task['id'])
        self._put('routines', routine)
        self._event('routine.updated', self._public(routine), agent['id'], task['id'])
        return task

    def _calendar_task(self, routine, agent, occurrence, text):
        """The run of a routine as a turn of its chat on the harness of the agents: a chat turn (`_chat_session`)
        without a message of the person, whose text is `_routine_text` (gateway_chat.gateway_turn_text). It runs live in
        the app, a stop stops it, it may end in silence, and a message of the person runs first (work_capacity.
        bot_input_turn). Its blockers are checked and answered in the session of the chat. The caller holds the
        transaction."""
        from . import calendar_routines as calendar
        from .service import now
        home = self.profiles.home(agent)
        text, folder = calendar.turn_text(home, routine.get('_skills') or [], routine.get('_folder'),
                                          self._calendar_context(home, routine.get('_context') or []), text)
        task = self._get('tasks', self._send(agent, {'text': routine['name'], 'mode': 'queue'}, record_message=False,
                                             human_authored=False)['id'])
        task.update(title=routine['name'][:72], routine_id=routine['id'], routine_occurrence_id=occurrence,
                    _native_job_finished=True, _chat_session=True, _routine_text=text, updated_at=now())
        # The working folder of the turn, as the harness's workdir of the job (gateway_chat.run_gateway_chat).
        if folder:
            task['_routine_folder'] = folder
        self._put('tasks', task)
        self._message(agent['id'], f'Routine: {routine["name"]}', task_id=task['id'], role='system', kind='activity')
        self._event('routine.triggered', {'routine_id': routine['id'], 'occurrence_id': occurrence,
                                          'task_id': task['id']}, agent['id'], task['id'])
        self._event('task.updated', self._public(task), agent['id'], task['id'])
        return self._public(task)

    def _calendar_context(self, home, stems):
        """[(name, text)]: the latest answer of a finished run of each routine of the profile folder `home` that `stems`
        names (the harness's context_from). The caller holds the lock."""
        home, found = os.path.realpath(home), []
        for routine in self._all('routines'):
            if routine.get('_calendar') not in stems:
                continue
            last = self.db.execute("SELECT json_extract(data,'$.id') FROM tasks WHERE json_extract(data,'$.routine_id')=? "
                                   "AND json_extract(data,'$.status')='completed' ORDER BY rowid DESC LIMIT 1",
                                   (routine['id'],)).fetchone()
            if not last:
                continue
            try:
                if os.path.realpath(self.profiles.home(self._get('bots', routine['bot_id']))) != home:
                    continue
            except Exception:
                continue
            answers = [m['text'] for m in self._task_messages(last[0])
                       if m['role'] == 'assistant' and m.get('kind', 'text') == 'text' and m.get('text', '').strip()]
            if answers:
                found.append((routine['name'], answers[-1]))
        return found
