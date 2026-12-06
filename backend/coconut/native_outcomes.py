"""The outcome of work, kept apart from chat turns: a task with no card, or a card of an older build's board."""
import json
from uuid import UUID, uuid5

from .technical_lane import (RETAINED_PR_URL_LIMIT, parked as technical_lane_parked,
                             requested as technical_lane_request)


# The fingerprint of a delegate's answer to a block check covers the answer itself.
BLOCK_ANSWER_FIELDS = ('id', 'task_id', 'bot_id', 'status', 'revision', 'decided_by', 'decided_at',
                       'selected_option_id', 'selected_option_label', 'correction')


def outcome_owner_id(origin_id, native_id):
    return str(uuid5(UUID(origin_id), 'kanban:' + native_id))


WORK_INSTRUCTIONS = (
    'The native kanban task in the current message owns this outcome. Its comments and previous attempts are the work record. '
    'Use kanban_heartbeat for a short progress description at phase changes. '
    'Use kanban_complete only after verifying every accepted outcome. A reply or plan does not complete the task. '
    'A question about a decision does not complete its unfinished outcome. Answer it and retain the remaining work. '
    'If a decision is still needed, create an updated card with the concrete next action. '
    'Use coconut_ask when a human decision is required. Coconut connects the card to this same native task. '
    'Use coconut_wait for an existing agent result. Finish the turn only after the wait succeeds. '
    'Before repeating an action from an earlier attempt, check its receipt and destination. '
    'An absent result does not prove the action failed. Preserve approval limits and unresolved effects. '
    'Use a native dependency or scheduled check for a valid external wait. Do not create a recovery task. '
)



# The refusal when the owner's delegated PRs of one Work all finished and the call names none of them.
FINISHED_PRS_AMBIGUOUS = ('Choose one retained Work item for this native outcome. Its delegated PRs of the same Work '
                          'have all finished. Name one of them with retained_pr_url.')
SELECTION_REFUSED = ('retained_pr_url names no finished delegated PR that this continuation can choose. Use it only '
                     'when every delegated PR of the Work finished and the plain call asks for it.')

CLOSED_SOURCE_REFUSED = ('Coconut ended this work because every GitHub item that it works on closed. Repeat the call with '
                         'continue_closed_source: true only when this same work must still continue.')
NO_BOARD = ('This work has a card on the board that Coconut no longer has, so it cannot continue. '
            'Start it again as new work.')
# A chat turn and a status question are no work to continue (_native_continuation_owner).
NOT_WORK = 'This task is no work to continue. Continue a completed, failed or waiting task by its Coconut task ID.'
NO_TASK = 'No task has this ID. Continue a completed, failed or waiting task by its Coconut task ID.'


# These the harness tools run a local command as a process of the execution.
# A delegate_task call runs its children inside the worker's own process tree with the worker's
# COCONUT_WORKSPACE_OUTCOME, so the same proof ends it. A worker that stopped before the call returned leaves no
# result, and the harness marks that delegation abandoned. The receipt keeps its executing state and its unknown child
# effects for the owner's next turn. Only the writer guard reads the ended mark.
LOCAL_COMMAND_TOOLS = ('terminal', 'execute_code', 'delegate_task')
# The proposals of one task. decisions_task indexes this expression, so no lookup scans every blocker.
PROPOSAL_DECISIONS = ("SELECT data FROM decisions WHERE json_extract(data,'$.task_id')=? "
                      "AND json_extract(data,'$.inbox_kind')='proposal'")


class NativeOutcomes:
    def _requester_callback_foreground(self, caller, requester, tasks, snapshots):
        """Qualify only the authenticated caller's recorded requester continuation."""
        from .work_capacity import execution_key
        if (not caller or not requester or caller['id'] == requester['id']
                or not self._calling_native_turn(caller, snapshots)
                or any(caller.get(k) != requester.get(k) for k in
                       ('bot_id', 'session_id', 'thread_id', 'conversation_bot_id', '_conversation_epoch'))):
            return False
        # Execution identity alone is not return provenance. Follow reciprocal
        # continuation links, a person's answer to a proposal, or a callback's exact persisted delivery and route.
        current, execution, seen = caller, execution_key(caller), set()
        while current['id'] != requester['id']:
            if current['id'] in seen:
                return False
            seen.add(current['id'])
            previous = tasks.get(current.get('parent_task_id'))
            if previous and self._continued_work_task(previous, tasks) == current:
                current = previous
                continue
            if (previous and not current.get('_is_return') and execution == execution_key(current) == current['id']
                    and self._approved_proposal_execution(previous, current)):
                # The answer started a new execution from the proposing turn. That turn must lead to the requester.
                current, execution = previous, execution_key(previous)
                continue
            if not self._requester_return(current, requester, tasks):
                return False
            current = requester
        return execution == execution_key(requester)

    def _live_turn(self, task):
        """The task's current turn in the current chat of a live agent."""
        agent = self._get('bots', task['bot_id'])
        return not (task['status'] != 'working' or not task.get('_native_turn_id')
                    or agent.get('archived') or agent.get('_deleted')
                    or task.get('session_id') != agent.get('session_id')
                    or task.get('_conversation_epoch') != self._setting('conversation_epoch'))

    def _calling_native_turn(self, caller, snapshots):
        """The caller's current turn in the current chat, running on its own native claim, or a turn with no
        board task (a mail turn of the plain queue) that runs in its live worker."""
        from .work_capacity import chat_turn, mail_turn
        if not self._live_turn(caller):
            return False
        claim = caller.get('_kanban_claim') or {}
        board_task = snapshots.get(caller['id'], {})
        # Mail runs with no card. A card of mail in the snapshot is one of an older build.
        if not claim and (mail_turn(caller) or not (board_task or caller.get('_native_outcome_id'))):
            worker = self.running.get(caller['id'])
            return bool(worker and worker.is_alive()) and not chat_turn(caller)
        # A different native run (including a reviewer) is never our foreground.
        # The harness gives context only to the claim of a retained outcome. That claim must be the caller's own outcome,
        # holding the caller's current input.
        return bool(claim.get('native_id') and claim.get('run_id')
                    and claim.get('external_id') == caller['id']
                    and (not claim.get('context') or (caller.get('_native_outcome_id') == claim['native_id']
                         and claim.get('input') and board_task.get('input_id') == claim['input'] == caller['_native_turn_id']))
                    and caller.get('_native_outcome_id') in (None, claim['native_id'])
                    and board_task.get('id') == claim['native_id'] and board_task.get('status') == 'running'
                    and board_task.get('claim_source_status') != 'review'
                    and board_task.get('current_run_id') == claim['run_id']
                    and (not board_task.get('worker_pid') or board_task['worker_pid'] == claim.get('pid')))

    def _approved_proposal_execution(self, source, target):
        """The person's answer to the source task's proposal started the target task. See _proposal_work_links."""
        # The source's own blockers, through the decisions_task index. The predicate checks the target and the answer.
        rows = self.db.execute(PROPOSAL_DECISIONS, (source['id'],))
        return any(self._proposal_execution(json.loads(row[0]), source, target) for row in rows)

    def _requester_return(self, callback, requester, tasks):
        """A return callback of the requester, with its producer's exact persisted delivery and route."""
        producer = tasks.get(callback.get('source_task_id'))
        return bool(callback.get('_is_return') and callback.get('_assignment_task_id') == requester['id']
                    and producer and callback.get('source_bot_id') == producer['bot_id']
                    and producer.get('source_bot_id') == requester['bot_id']
                    and (producer.get('_reply_to_task_id') or producer.get('source_task_id')) == requester['id']
                    and callback.get('exchange_id') == producer.get('exchange_id')
                    and any(d.get('source_task_id') == producer['id']
                            and d.get('target_bot_id') == callback['bot_id']
                            and d.get('receipt', {}).get('task_id') == callback['id']
                            and d.get('receipt', {}).get('target_bot_id') == callback['bot_id']
                            and d.get('receipt', {}).get('thread_id') == callback['thread_id']
                            and d.get('receipt', {}).get('status') in ('queued', 'paused')
                            for d in self._all('deliveries')))

    def _requester_callback_root(self, owner, tasks):
        """The requester's coordinating root when the owner's source task is one of its return callbacks.

        The callback runs in the root's execution, and the owner's result goes to the root.
        """
        source = tasks.get(owner.get('source_task_id'))
        if not source:
            return None
        root = self._work_execution_owner(source, tasks)
        if (root['id'] == source['id'] or owner.get('_reply_to_task_id') != root['id']
                or owner.get('source_bot_id') != root['bot_id']
                or not self._requester_return(source, root, tasks)):
            return None
        return root

    def _linked_owner_report_coordinator(self, owner, item, peer, reporter, peers, tasks, get_deliveries):
        """Authenticate a completed activity report without transferring PR ownership."""
        if (item['kind'] != 'work' or item['task_id'] != owner['id']
                or owner.get('source_task_id') not in tasks
                or peer['kind'] != 'pr' or peer.get('work_outcome_id') != item['id']
                or peer['task_id'] != owner['id'] or peer.get('_review_task_id') != owner['id']
                or peer['bot_id'] != owner['bot_id'] or not peer.get('url')
                or reporter['bot_id'] != owner['bot_id'] or reporter['status'] != 'completed'
                or reporter.get('_is_return') or reporter.get('_assignment_task_id') not in (None, reporter['id'])):
            return None
        coordinator = tasks.get(reporter.get('source_task_id'))
        if (not coordinator or coordinator['id'] in (owner['id'], owner.get('source_task_id'))
                or coordinator['bot_id'] != owner.get('source_bot_id')
                or reporter.get('source_bot_id') != coordinator['bot_id']
                or reporter.get('_reply_to_task_id') != coordinator['id']
                or any(reporter.get(k) != coordinator.get(k) for k in
                       ('thread_id', 'conversation_bot_id', 'exchange_id'))):
            return None
        deliveries = get_deliveries()

        def delivered(sender, recipient):
            return [d for d in deliveries if not d.get('_progress_only') and d.get('text')
                    and d.get('source_task_id') == sender['id']
                    and d.get('target_bot_id') == recipient['bot_id']
                    and d.get('receipt', {}).get('task_id') == recipient['id']
                    and d.get('receipt', {}).get('target_bot_id') == recipient['bot_id']
                    and d.get('receipt', {}).get('thread_id') == recipient['thread_id']
                    and d.get('receipt', {}).get('status') in ('queued', 'paused')]

        if not delivered(coordinator, reporter):
            return None
        for other in peers:
            callback = tasks.get(other.get('_activity_task_id'))
            if (other['kind'] != 'pr' or other.get('work_outcome_id') != item['id']
                    or other['task_id'] != coordinator['id'] or other.get('_review_task_id') != coordinator['id']
                    or other['bot_id'] != coordinator['bot_id']
                    or not other.get('url') or other['url'].lower() != peer['url'].lower()
                    or not callback):
                continue
            # Native owners receive dependency results on themselves, not on a
            # separate _is_return callback. Authenticate that route separately;
            # the caller still guards the coordinator's full native/task chain.
            direct_native = (callback['id'] == coordinator['id'] and coordinator.get('_native_outcome_id')
                and not coordinator.get('_is_return')
                and coordinator.get('_assignment_task_id') in (None, coordinator['id'])
                and (coordinator.get('_kanban_claim') or {}).get('native_id') in
                    (None, coordinator['_native_outcome_id']))
            returned_callback = (callback.get('_is_return')
                and callback.get('_assignment_task_id') == coordinator['id']
                and callback.get('source_task_id') == reporter['id']
                and callback.get('source_bot_id') == reporter['bot_id']
                and all(callback.get(k) == coordinator.get(k) for k in
                        ('bot_id', 'session_id', 'thread_id', 'conversation_bot_id', 'exchange_id')))
            if not (direct_native or returned_callback):
                continue
            # Old direct-native messages have no per-report return identity.
            # Keep them blocked: text/audience (also rebuilt by transcript migration)
            # cannot distinguish two same-bot reports. Legacy callbacks above do
            # retain source_task_id and remain eligible without new message fields.
            if any(m.get('sender_bot_id') == reporter['bot_id'] and m.get('result_status') == 'completed'
                   and not m.get('progress_only') and m.get('text') == delivery['text']
                   and (not direct_native or (m.get('_returning') is True
                        and m.get('_return_source_task_id') == reporter['id']
                        and m.get('_return_delivery_id') == delivery['id']))
                   for delivery in delivered(reporter, callback) for m in callback.get('_bot_messages', [])):
                return coordinator
        return None

    def _completed_peer_continuation(self, previous, linked, tasks, snapshots, get_deliveries):
        """Qualify a failed historical peer, never its successor or other branches."""
        import json
        from .service import digest, encoded
        from .work_capacity import execution_key
        successor = self._continued_work_task(previous, tasks)
        if (previous['status'] != 'failed' or not successor or successor['id'] not in linked
                or successor['status'] != 'completed' or successor.get('parent_task_id') != previous['id']
                or successor.get('_is_return') or successor.get('_continued_task_id')
                or any(execution_key(t) == execution_key(previous) and t['id'] not in linked
                       for t in tasks.values())):
            return False
        # Reciprocal execution links alone do not prove an authorized continuation. Join the delivery to the service's
        # exact record of it: a message of coconut_message_bot, or the saved native envelope of a worker's relay.
        sender = tasks.get(successor.get('source_task_id'))
        relay = successor.get('_native_relay') or {}
        envelope = relay.get('envelope_id')
        if (not sender or (relay and (not envelope or relay.get('sender_bot_id') != sender['bot_id']))
                or successor.get('source_bot_id') != sender['bot_id']
                or not any((not relay or d['id'] == digest(encoded([sender['id'], envelope])))
                    and d.get('source_task_id') == sender['id']
                    and d.get('target_bot_id') == successor['bot_id'] and not d.get('_progress_only')
                    and d.get('receipt', {}).get('task_id') == successor['id']
                    and d.get('receipt', {}).get('target_bot_id') == successor['bot_id']
                    and d.get('receipt', {}).get('thread_id') == successor['thread_id']
                    and d.get('receipt', {}).get('status') == 'queued' for d in get_deliveries())):
            return False
        # The card of mail that an older build archived and unbound is history, not a binding.
        card_of = lambda t: {} if not (t.get('_kanban_claim') or t.get('_native_outcome_id')) and snapshots.get(
            t['id'], {}).get('status') == 'archived' else snapshots.get(t['id'], {})
        for task in (previous, successor):
            claim = task.get('_kanban_claim') or {}
            bound = task.get('_native_outcome_id') or claim.get('native_id')
            board_task = card_of(task)
            worker = self.running.get(task['id'])
            # A turn with no board task has no binding to check, only its live signals.
            if ((bound or board_task) and (board_task.get('id') != bound or claim.get('native_id') != bound
                    or claim.get('external_id') != task['id']
                    or board_task.get('status') not in ('done', 'archived', 'blocked')
                    or board_task.get('block_kind') or board_task.get('current_run_id') or board_task.get('worker_pid'))
                    or (worker and worker.is_alive()) or self._background_pending(task['id'])
                    or any(task.get(key) for key in ('_waiting_on', '_return_pending',
                        '_steering', '_live_messages', '_blocked_followup'))):
                return False
        claim = successor.get('_kanban_claim') or {}
        board_task = card_of(successor)
        turn = successor.get('_native_turn_id')
        # A turn with no board task has no kanban_complete receipt. _prepare_return stamps its completed turn instead.
        completed = bool(turn) and not (claim or board_task) and successor.get('_native_return_prepared') == [successor['id'], turn]
        if not completed and (not turn or not claim.get('run_id') or board_task.get('status') != 'done'
                or board_task.get('input_id') != turn or claim.get('input') != turn
                or successor.get('_native_return_prepared') != [board_task['id'], turn]):
            return False
        # A current done board task and a successful receipt must identify the same
        # producing turn/run. A prior success cannot qualify a resumed input.
        for receipt in (() if completed else self._native_task_receipts(successor['id'], turn_id=turn, state='completed')):
            if (receipt.get('action') or {}).get('name') != 'kanban_complete':
                continue
            try:
                result = json.loads(receipt.get('result', ''))
            except (ValueError, TypeError):
                continue
            if (isinstance(result, dict) and result.get('ok') is True
                    and result.get('task_id') == board_task['id'] and result.get('run_id') == claim['run_id']):
                completed = True
                break
        if not completed:
            return False
        # Preserve unknown reads as unknown. Only the exact read intents carried
        # into this successful recovery cease to be independent writer fences.
        saved = {r['id']: r for r in (successor.get('_self_recovery') or {}).get('unknown_tools', [])}
        for receipt in self._native_task_receipts(previous['id'], state='executing'):
            if ((receipt.get('action') or {}).get('name') not in ('search_files', 'read_file')
                    or receipt['id'] not in saved or any(receipt.get(key) != saved[receipt['id']].get(key)
                        for key in ('task_id', 'turn_id', 'action', 'created_at'))):
                return False
        return True

    def _retain_native_work(self, owner, native, snapshot_missing=None, snapshots=None, caller=None, selected_pr=None,
                            held_pause=None):
        from .service import ServiceError, now
        from .work_capacity import execution_key
        snapshots = {} if snapshots is None else snapshots
        # A task with no board task is its own outcome (_native_continuation_owner). Its Work item is tied to the task:
        # it names no native outcome, only _follows_task_id. An older build ignores that key and reads a tracked Work item.
        plain = native['id'] == owner['id']
        if owner.get('_work_context_id'):
            items = [self._get('artifacts', owner['_work_context_id'])]
        else:
            items = [a for a in self._all('artifacts') if a['kind'] in ('work', 'pr') and a['task_id'] == owner['id']]
        linked_parent = None
        audited_parent = None
        registered_parent = None
        retained = []
        source = self._get('tasks', owner['source_task_id']) if owner.get('source_task_id') else None
        pending_decisions = {d['task_id'] for d in self._all('decisions') if d['status'] == 'pending'}
        contexts = self._all('contexts')
        open_contexts = {c['task_id'] for c in contexts if c['status'] in ('queued', 'working')}
        deliveries = None

        def get_deliveries():
            nonlocal deliveries
            if deliveries is None:
                deliveries = self._all('deliveries')
            return deliveries

        def running_tool(task):
            # A tool call without a result blocks while its task can still run it. The process poller marks a local
            # command ended after every process of its execution is gone (see _mark_ended_tool_calls). Its unknown
            # effect stays in the receipt for the owner's next turn. A wait or a relay ends with a delivery instead.
            receipts = self._native_task_receipts(task['id'], state='executing')
            if not receipts:
                return False
            worker = self.running.get(task['id'])
            card = snapshots.get(task['id']) or {}
            return bool((worker and worker.is_alive()) or card.get('current_run_id') or card.get('worker_pid')
                        or any((r.get('action') or {}).get('name') not in LOCAL_COMMAND_TOOLS
                               or not r.get('_process_ended_at') for r in receipts))

        def quiet(task):
            # Every live signal that the writer guard reads. A failed task can still hold a running tool.
            worker = self.running.get(task['id'])
            bound = task.get('_native_outcome_id') or (task.get('_kanban_claim') or {}).get('native_id')
            card = snapshots.get(task['id'])
            # Only a done, archived, or plainly blocked board task cannot start a writer by itself. A block check restarts a
            # capability or input block, and the harness resumes a dependency or transient block, so a block kind is live.
            # A missing board task counts as live. A live branch stays in the guard, which requests its missing board task in one batch.
            native_live = bool(bound) and (card is None or card.get('id') != bound
                                           or card.get('status') not in ('done', 'archived', 'blocked')
                                           or (card.get('status') == 'blocked' and card.get('block_kind'))
                                           or card.get('current_run_id') or card.get('worker_pid'))
            return not (task.get('_waiting_on') or task.get('_return_pending') or (worker and worker.is_alive())
                        or self._background_pending(task['id']) or running_tool(task)
                        or native_live or task['id'] in pending_decisions or task['id'] in open_contexts)

        def live(task):
            return (task['status'] in self.ACTIVE or not quiet(task)
                    or (task['status'] == 'completed' and self._unfinished_work(task)))

        def audit_finished():
            # The audit path skips the audit's own writer checks, so the audit must have finished.
            # Coconut reads the audit's board task only for an audited delegation.
            if (snapshot_missing and source['id'] not in snapshots
                    and (source.get('_native_outcome_id') or (source.get('_kanban_claim') or {}).get('native_id'))):
                snapshot_missing([source['id']])
            # A failed or cancelled audit is terminal. Its unfinished work items are expected, as for a branch.
            return quiet(source) and (source['status'] in ('failed', 'cancelled') or (
                source['status'] == 'completed' and not self._unfinished_work(source)))

        def delegate_report(candidate, root):
            # The delegate's own hidden report of the requester's Work. _sync_delegated_work saved each link,
            # and _register_work saved the reporting task. A missing or different link is not this report.
            if not (candidate['kind'] == 'work' and candidate.get('_hidden') and root['kind'] == 'work'
                    and candidate['bot_id'] == owner['bot_id'] and candidate['task_id'] == owner['id']
                    and candidate.get('_work_report_task_id') == owner['id']
                    and candidate.get('_work_parent_id') == root['id']
                    and candidate.get('_same_outcome_as') in (None, root['id'])
                    and candidate.get('_native_outcome_id') in (None, native['id'])
                    and root['bot_id'] != owner['bot_id'] and root['bot_id'] == owner.get('source_bot_id')):
                return False
            row = self.db.execute('SELECT data FROM tasks WHERE id=?', (root['task_id'],)).fetchone()
            parent = json.loads(row[0]) if row else None
            return bool(parent and candidate.get('_work_parent_task_id') ==
                        (parent.get('_assignment_task_id') or parent['id']))

        def tool_results(task, name):
            # Successful results that the service saved for the task's own turns. A context job is not its turn.
            jobs = {c['id'] for c in contexts if c['task_id'] == task['id']}
            for receipt in self._native_task_receipts(task['id'], state='completed'):
                action = receipt.get('action') or {}
                arguments = action.get('arguments') or {}
                if action.get('name') != name or receipt.get('turn_id') in jobs or arguments.get('board'):
                    continue
                try:
                    result = json.loads(receipt.get('result', ''))
                except (ValueError, TypeError):
                    continue
                if isinstance(result, dict) and result.get('ok') is True:
                    yield arguments, result

        def registered_delegation(root):
            # The Work's own task made its native outcome wait for a native run of this exact owner.
            # kanban_complete names the board task of the owner's own run, and kanban_link names the edge that the Work's
            # task added. A shared PR URL, agent, comment, or ancestor does not prove that the Work waits for this owner.
            identity = root.get('_native_outcome_id')
            row = self.db.execute('SELECT data FROM tasks WHERE id=?', (root['task_id'],)).fetchone()
            work = json.loads(row[0]) if row else None
            if not (identity and work and work['bot_id'] == root['bot_id']
                    and work.get('_native_outcome_id') == identity and work.get('_work_context_id') == root['id']):
                return False
            # The harness completes an implicit board task only for a claimed worker, and that board task is the worker's own. A turn
            # without a claim can complete any board task that it names, so a named board task is not proof of the owner's run.
            runs = {native['id']} | {result['task_id'] for arguments, result in tool_results(owner, 'kanban_complete')
                                     if result.get('task_id') and 'task_id' not in arguments}
            parents = {result['parent_id'] for arguments, result in tool_results(work, 'kanban_link')
                       if result.get('child_id') == arguments.get('child_id') == identity
                       and result.get('parent_id') == arguments.get('parent_id') and result['parent_id'] in runs}
            if not parents:
                return False
            # An unlink removed the edge from the board, so only the Work's current card proved the edge. Coconut has no
            # board to read it from, so snapshot_missing refuses (continue_native_work).
            if snapshot_missing:
                snapshot_missing([work['id'], source['id']])
            card = snapshots.get(work['id']) or {}
            return card.get('id') == identity and bool(parents & set(card.get('parent_ids') or ()))

        reports = []
        for candidate in items:
            root = self._work_outcome_artifact(candidate)
            if delegate_report(candidate, root):
                reports.append(root)
                continue
            # A requester's source audit can delegate for an existing Work outcome of that requester.
            # _source_native_ids lists the native outcomes that the audit commented on. That alone does not
            # prove a delegation, so the Work's own task must also make this call.
            audited = bool(source and caller and caller['id'] == root['task_id'] and root.get('_native_outcome_id')
                           and root['_native_outcome_id'] in (source.get('_source_native_ids') or ())
                           and root['task_id'] != source['id'] and audit_finished())
            delegated_pr = (root['bot_id'] != owner['bot_id'] and candidate['kind'] == 'pr'
                    and candidate['bot_id'] == owner['bot_id'] and candidate['task_id'] == owner['id']
                    and candidate.get('work_outcome_id') == root['id'] and root['kind'] == 'work'
                    and root['bot_id'] == owner.get('source_bot_id'))
            # Another task of the requester can own the Work. Its registered wait for this owner links the two,
            # once the audit that delegated has finished. Every requester branch stays guarded below.
            registered = bool(delegated_pr and source and not audited and root['task_id'] != source['id']
                              and registered_delegation(root) and audit_finished())
            if delegated_pr and (root['task_id'] == owner.get('source_task_id') or audited or registered):
                # A delegated PR shares the requester's Work presentation, not its execution.
                linked_parent = root
                if audited:
                    audited_parent = root
                if registered:
                    registered_parent = root
                retained.append(candidate)
            else:
                retained.append(root)
        # A merged or closed delegated PR of the same Work is an earlier finished step of this owner. With exactly
        # one open delegated PR left, that PR is the outcome under continuation. Any other mix stays ambiguous.
        prs = [a for a in retained if linked_parent and a['kind'] == 'pr' and a.get('work_outcome_id') == linked_parent['id']]
        finished = [a for a in prs if a.get('pr_state') in ('merged', 'closed')]
        if finished and len(prs) - len(finished) == 1:
            retained = [a for a in retained if a not in finished]
        # Two or more delegated PRs of the same authenticated Work, all finished, and nothing else: no PR is the
        # outcome by itself, and Coconut chooses none. The caller can name one with retained_pr_url. That keeps the
        # existing PR artifact and approves nothing. A report of another Work stays in `reports` and keeps the refusal.
        all_finished = (len(finished) > 1 and len(finished) == len(prs) and all(a in prs for a in retained)
                        and all(root['id'] == linked_parent['id'] for root in reports))
        if selected_pr is not None:
            chosen = [a for a in finished if all_finished and a.get('url') and a['url'].lower() == selected_pr.lower()]
            if len(chosen) != 1:
                raise ServiceError(409, SELECTION_REFUSED)
            retained = chosen
        # The report and the one delegated PR of the same Work describe one execution and one outcome.
        # Two PRs, another Work, or no authenticated PR keep the report's Work, so the choice stays ambiguous.
        delegated = {a['id'] for a in retained if linked_parent and a['kind'] == 'pr'
                     and a.get('work_outcome_id') == linked_parent['id']}
        retained.extend(root for root in reports if not (len(delegated) == 1 and root['id'] == linked_parent['id']))
        items = list({a['id']: a for a in retained}.values())
        # Two or more open delegated PRs of the same authenticated Work, with distinct URLs and nothing else: this one
        # execution works on all of them for that Work. No PR is the outcome by itself, and Coconut chooses none. The
        # owner retains every PR and keeps no single Work item. A finished PR, a report, or another item stays ambiguous.
        members = {a['url'].lower(): a for a in items if a['kind'] == 'pr' and a.get('url')}
        grouped = (len(items) > 1 and len(members) == len(items) and not reports
                   and all(a['id'] in delegated and a.get('pr_state') not in ('merged', 'closed') for a in items))
        if len(items) > 1 and not grouped:
            raise ServiceError(409, FINISHED_PRS_AMBIGUOUS if all_finished else 'Choose one retained Work item for this native outcome.')
        if items:
            if any(a['kind'] not in ('work', 'pr') or a['bot_id'] != owner['bot_id']
                   or a.get('_native_outcome_id') not in (None, native['id']) for a in items):
                raise ServiceError(409, 'The retained Work item belongs to another native outcome.')
            # Grouped PRs all link to the same Work, so they share its peers, pause, and cancellation.
            item = items[0]
            peers = self._work_pause_peers(item)
            pause = self._work_pause(item, peers=peers)
            # Only a held-merge lane passes, and only under the exact hold that its own gate checked as the sole pause.
            if self._setting('work.cancelled.' + self._work_identity(item)) or (pause and pause['id'] != held_pause):
                raise ServiceError(409, 'This work is paused or cancelled.')
            tasks = {t['id']: t for t in self._all('tasks')}
            records = self._pending_completion_receipts()
            peer_chains = []
            finished_roots = {}
            linked_activities = set()
            # The requester's coordinating task can differ from the task that delegated this work.
            requesters = {owner.get('source_task_id')} | ({linked_parent['task_id']} if linked_parent else set())
            requesters.discard(None)
            # A return callback source reports and calls for its root. Its other live branches stay guarded.
            requester_root = self._requester_callback_root(owner, tasks)
            requester_roots = {requester_root['id']} if requester_root else set()
            # Only the caller is not a competing writer. When the coordinator calls for its audit, the audit stays guarded.
            callers = ({linked_parent['task_id']} if linked_parent and linked_parent['task_id'] != owner.get('source_task_id')
                       else {owner.get('source_task_id')})
            # A registered Work can be continued by the owner or a requester callback. The audit and the Work's
            # task stay guarded unless one of them makes this call. A requester's return callback can be the foreground.
            foregrounds = set(requester_roots)
            if registered_parent:
                callers = {caller['id']} & requesters if caller else set()
                foregrounds |= requesters
            foregrounds |= callers
            if audited_parent or registered_parent:
                # PR report fields are optional. Check the audited requester branches
                # even when every report points back to the owner under continuation.
                linked = {}
                for identity in requesters:
                    linked.update({key: value for key, value in self._work_chain(
                        tasks[identity], tasks, records, include_continuations=True).items()
                        if value[0]['status'] in self.ACTIVE or not quiet(value[0])
                        or (value[0]['status'] == 'completed' and self._unfinished_work(value[0]))})
                for identity in (*callers, owner['id']):
                    linked.pop(identity, None)
                native_tasks = [t for t, _ in linked.values()
                                if t.get('_native_outcome_id') or t.get('_kanban_claim')]
                peer_chains.append((item, source, linked, native_tasks, True, False))
            for peer in peers:
                if linked_parent and peer['id'] == linked_parent['id']:
                    # The coordinating Work may remain active while its delegated PR resumes.
                    # Other PRs linked to it remain independent writer/review peers.
                    continue
                # A peer of a grouped PR's URL is checked against that PR, exactly as for a single retained PR. A peer of
                # any other URL matches no grouped PR, so it stays a writer for every one of them.
                item = members.get((peer.get('url') or '').lower(), items[0])
                requester_report = (item['kind'] == 'pr' and not item.get('work_outcome_id')
                    and peer['kind'] == 'pr' and peer['bot_id'] == owner.get('source_bot_id')
                    and peer['task_id'] == owner.get('source_task_id')
                    and peer.get('url') and item.get('url')
                    and peer['url'].lower() == item['url'].lower())
                for field in ('_review_task_id', '_activity_task_id'):
                    if not peer.get(field):
                        continue
                    if (field == '_review_task_id' and peer['kind'] == 'pr'
                            and ((linked_parent and peer['bot_id'] == linked_parent['bot_id']
                                  and peer.get('work_outcome_id') == linked_parent['id']
                                  and peer.get('url') and item.get('url')
                                  and peer['url'].lower() == item['url'].lower()
                                  and peer['task_id'] == linked_parent['task_id']
                                  and peer[field] == linked_parent['task_id'])
                                 or (requester_report and peer[field] == owner['source_task_id']))):
                        # The requester's own same-PR report is not a second writer.
                        continue
                    # The guarded requester's report of a merged or closed PR of the same Work. That PR has no writer
                    # left. The requester is the direct requester, or the proven caller of an audited or registered
                    # delegation. Only that requester's own run state is exempt below; its blockers, unknown tools,
                    # returns, and every other branch stay in the guard.
                    guarded_requester = linked_parent and (linked_parent['task_id'] == owner.get('source_task_id') or (
                        (audited_parent or registered_parent) and linked_parent['task_id'] in callers))
                    finished_report = bool(field == '_review_task_id' and peer['kind'] == 'pr' and guarded_requester
                        and peer.get('pr_state') in ('merged', 'closed') and peer['bot_id'] == linked_parent['bot_id']
                        and peer.get('work_outcome_id') == linked_parent['id'] and peer['task_id'] == linked_parent['task_id']
                        and peer[field] == linked_parent['task_id'])
                    reporter = tasks[peer[field]]
                    if execution_key(reporter) == execution_key(owner):
                        continue
                    requester_activity = (requester_report and self._work_execution_owner(reporter, tasks)['id']
                        in {owner.get('source_task_id'), *requester_roots})
                    # The direct requester's own activity on this delegated PR of its Work, or the requester's record of
                    # that PR that Coconut tracks for a source with no task (_track_source_pr), whose review owner is
                    # the Work's own task. The requester stays in the guard. Only its own calling turn can be the
                    # foreground below.
                    linked_activity = bool(linked_parent and item['kind'] == 'pr'
                        and ((field == '_activity_task_id' and peer['task_id'] == linked_parent['task_id'])
                             or (field == '_review_task_id' and peer['task_id'] is None
                                 and peer[field] == linked_parent['task_id']))
                        and linked_parent['task_id'] == owner.get('source_task_id')
                        and item.get('work_outcome_id') == peer.get('work_outcome_id') == linked_parent['id']
                        and peer['kind'] == 'pr' and peer['bot_id'] == linked_parent['bot_id']
                        and peer.get('url') and item.get('url') and peer['url'].lower() == item['url'].lower()
                        and self._work_execution_owner(reporter, tasks)['id'] == owner['source_task_id'])
                    if linked_activity:
                        linked_activities.add((peer['id'], reporter['id']))
                    reporter_source = tasks.get(reporter.get('source_task_id'))
                    owner_report = (peer['id'] == item['id'] and peer['task_id'] == owner['id']
                        and reporter['bot_id'] == owner['bot_id']
                        and reporter.get('_reply_to_task_id') in requesters
                        and reporter_source is not None
                        and self._work_execution_owner(reporter_source, tasks)['id'] in requesters)
                    passive_report = ((field == '_activity_task_id' or linked_activity) and peer['kind'] == 'pr'
                        and peer.get('url') and item.get('url')
                        and peer['url'].lower() == item['url'].lower()
                        and (requester_activity or owner_report or linked_activity))
                    report_coordinator = (self._linked_owner_report_coordinator(
                        owner, item, peer, reporter, peers, tasks, get_deliveries) if field == '_activity_task_id' else None)
                    # A passive same-PR report belongs to the original
                    # requester, not to an independent writer. Keep all of
                    # that requester's other branches in the guard.
                    root = tasks[owner['source_task_id']] if passive_report else self._work_execution_owner(reporter, tasks)
                    linked = self._work_chain(root, tasks, records, include_continuations=True)
                    if passive_report:
                        # The coordinating requester task has its own branches. Keep its live ones in the guard too.
                        # A failed or cancelled branch with no live signal cannot write. Its unfinished work items
                        # are expected. A completed branch with unfinished work items stays guarded.
                        for identity in (requesters | requester_roots) - {root['id']}:
                            if identity in tasks:
                                linked.update({key: value for key, value in self._work_chain(
                                    tasks[identity], tasks, records, include_continuations=True).items()
                                    if value[0]['status'] in self.ACTIVE or not quiet(value[0])
                                    or (value[0]['status'] == 'completed' and self._unfinished_work(value[0]))})
                    linked[root['id']] = (root, 0)
                    linked[reporter['id']] = (reporter, 0)
                    if finished_report and root['id'] == reporter['id']:
                        linked.pop(owner['id'], None)
                        finished_roots[(peer['id'], reporter['id'])] = root['id']
                    if owner_report and reporter_source and reporter_source['id'] not in (owner['id'], *requesters):
                        linked[reporter_source['id']] = (reporter_source, 0)
                    if passive_report:
                        # The coordinator and the owner under continuation
                        # are not competing writers. Their other descendants
                        # still need terminal claims, returns, and blockers.
                        for identity in (*callers, owner['id']):
                            value = linked.pop(identity, None)
                            if requester_roots and identity == source['id'] and value and live(value[0]):
                                # A root's source callback is an earlier turn, not the caller. It stays guarded while live.
                                linked[identity] = value
                            elif linked_activity and value and identity != owner['id']:
                                # The requester reported this activity itself, so it is not exempt as a caller.
                                linked[identity] = value
                            elif (value and identity != owner['id'] and caller and caller['id'] in linked
                                    and caller['bot_id'] == value[0]['bot_id']
                                    and execution_key(caller) != execution_key(value[0])):
                                # The requester's task in another execution, such as an approved proposal, makes this
                                # call. The requester is not calling, so its own blockers, tools, and returns still apply.
                                linked[identity] = value
                        if audited_parent:
                            # The same quiet-terminal rule applies to the audit's
                            # own chain, whether or not a passive report exists.
                            linked = {key: value for key, value in linked.items()
                                      if value[0]['status'] in self.ACTIVE or not quiet(value[0])
                                      or (value[0]['status'] == 'completed' and self._unfinished_work(value[0]))}
                    if report_coordinator:
                        requester_chain = self._work_chain(source, tasks, records, include_continuations=True)
                        requester_chain.pop(owner['id'], None)
                        # The original requester can still be active when another
                        # task invokes continuation. Only its own call is exempt.
                        if caller and caller['id'] in callers:
                            requester_chain.pop(caller['id'], None)
                        linked.update({key: value for key, value in requester_chain.items()
                                       if value[0]['status'] not in ('failed', 'cancelled') or not quiet(value[0])})
                        # Unlike the original requester, this coordinator and its
                        # callbacks must finish too. Do not exempt the caller.
                        linked.update(self._work_chain(report_coordinator, tasks, records, include_continuations=True))
                        linked[report_coordinator['id']] = (report_coordinator, 0)
                    native_tasks = [t for t, _ in linked.values()
                                    if t.get('_native_outcome_id') or t.get('_kanban_claim')]
                    peer_chains.append((peer, reporter, linked, native_tasks, passive_report, bool(report_coordinator)))
            for _, _, linked, native_tasks, _, _ in peer_chains:
                # Failed execution roots do not own their siblings in _work_chain.
                # Before qualifying their history, guard every sibling and its
                # branches too, including input with no callback/wait edge.
                recovering = {execution_key(t) for t, _ in linked.values()
                              if t['status'] == 'failed' and self._continued_work_task(t, tasks)}
                for sibling in tasks.values():
                    if execution_key(sibling) in recovering:
                        linked.update(self._work_chain(sibling, tasks, records, include_continuations=True))
                        linked.setdefault(sibling['id'], (sibling, 0))
                native_tasks[:] = [t for t, _ in linked.values()
                                   if t.get('_native_outcome_id') or t.get('_kanban_claim')]
            missing = sorted({t['id'] for _, _, _, native_tasks, _, _ in peer_chains for t in native_tasks
                              if t['id'] not in snapshots})
            if missing and snapshot_missing:
                snapshot_missing(missing)
            for peer, reporter, linked, native_tasks, passive_report, linked_report in peer_chains:
                foreground = (caller['id'] if passive_report and caller and caller['id'] in linked
                    and any(self._requester_callback_foreground(caller, tasks.get(identity), tasks, snapshots)
                            for identity in foregrounds) else None)
                finished_root = finished_roots.get((peer['id'], reporter['id']))
                foreground = foreground or finished_root
                if ((peer['id'], reporter['id']) in linked_activities and not foreground and caller
                        and caller['id'] == owner['source_task_id'] and caller['id'] in linked
                        and self._calling_native_turn(caller, snapshots)):
                    # The direct requester's own native turn makes this call. Its waits, returns,
                    # blockers, unknown tools, and other branches stay in the guard.
                    foreground = caller['id']
                historical = {t['id'] for t, _ in linked.values() if self._completed_peer_continuation(
                    t, linked, tasks, snapshots, get_deliveries)}
                # A delivered result starts the caller's own turn (_resume_process_task) and stays its
                # _background_completion while that turn runs. That input is not pending work. Undelivered waits, relays,
                # and processes of the caller, and every other turn of its assignment, still count.
                own_turn = (foreground if caller and foreground == caller['id']
                            and self._calling_native_turn(caller, snapshots) else None)
                native_pending = any(
                    (snapshot := snapshots.get(t['id'], {})).get('status') != 'done'
                    or snapshot.get('id') != (t.get('_native_outcome_id') or t['_kanban_claim'].get('native_id'))
                    or snapshot.get('current_run_id') or snapshot.get('worker_pid')
                    for t in native_tasks if t['id'] != foreground and t['id'] not in historical)
                if (native_pending or peer['kind'] != 'pr'
                        or ((peer['bot_id'] == owner['bot_id'] or reporter['bot_id'] == owner['bot_id'])
                            and not (passive_report or linked_report))
                        or any((t['status'] != 'completed' and t['id'] != foreground and t['id'] not in historical)
                               or [i for i in t.get('_waiting_on') or [] if not (t['id'] == finished_root and i == owner['id'])]
                               or t.get('_return_pending')
                               or self._task_paused(t) or self._get('exchanges', t['exchange_id']).get('cancelled')
                               or (self._background_pending(t['id'], finishing_task_id=own_turn) if t['id'] == own_turn
                                   else self._background_pending(t['id']))
                               # The to-dos of a failed task with no card stay pending after its successor finished.
                               or (self._unfinished_work(t) and (t['id'] not in historical or t.get('_kanban_claim')))
                               or (t['id'] != foreground and self.running.get(t['id']) and self.running[t['id']].is_alive())
                               or (t['id'] not in historical and running_tool(t))
                               or ((t['id'] == foreground or historical) and (self._task_work_is_paused(t)
                                   or t.get('_steering') or t.get('_live_messages') or t.get('_blocked_followup')))
                               for t, _ in linked.values())
                        or any(d['status'] == 'pending' and d['task_id'] in linked for d in self._all('decisions'))
                        or any(c['status'] in ('queued', 'working') and c['task_id'] in linked
                               for c in self._all('contexts'))):
                    raise ServiceError(409, 'This Work item has another execution. Continue its current owner.')
            for member in items:
                member.update({'_follows_task_id': owner['id']} if plain else {'_native_outcome_id': native['id']})
        else:
            title = native.get('title') or owner['title']
            item = dict(id=str(uuid5(UUID(owner['id']), 'work')), bot_id=owner['bot_id'],
                task_id=owner['id'], kind='work', title=title, status='queued', activity='Queued',
                preview='', url=None, created_at=now(), observed_at=now(),
                _work_key='native-' + native['id'], completion_condition=title,
                **({'_follows_task_id': owner['id']} if plain else {'_native_outcome_id': native['id']}))
        # Grouped PRs keep their own task links. Messages about them reach their Work, and a reply to the finished owner
        # finds no single item to ask about, so it refuses rather than picking one (_native_continuation_item).
        if not grouped:
            owner['_work_context_id'] = item['id']
        for member in items or [item]:
            self._put('artifacts', member)
            self._event('artifact.updated' if items else 'artifact.created', self._public(member), owner['bot_id'], owner['id'])

    def _native_continuation_owner(self, identity, snapshot_missing=None, snapshots=None):
        """Resolve the caller's native ID through Coconut's durable owner mapping."""
        from .service import ServiceError
        from .work_capacity import chat_turn
        row = self.db.execute('SELECT data FROM tasks WHERE id=?', (identity,)).fetchone()
        if row:
            # A task that never had a board task is its own outcome. Its Work item is tied to the task.
            owner = json.loads(row[0])
            board_tasks = snapshots if snapshots is not None else {}
            if (owner.get('_kanban_claim') or owner.get('_native_outcome_id') or owner.get('_work_status_only')
                    or chat_turn(owner) or board_tasks.get(identity, {}).get('status', 'archived') != 'archived'):
                # An archived card no longer runs this task: mail of an older build runs as a plain turn (_start_contexts).
                if owner.get('_kanban_claim') or owner.get('_native_outcome_id'):
                    raise ServiceError(409, NO_BOARD)
                raise ServiceError(409, NOT_WORK)
            if owner['status'] not in ('completed', 'failed', 'waiting'):
                raise ServiceError(409, 'Wait for this task and its existing dependencies.')
            if owner.get('_continued_task_id'):
                raise ServiceError(409, 'This work continues in a later task. Continue that task.')
            status = {'completed': 'done', 'failed': 'blocked', 'waiting': 'scheduled'}[owner['status']]
            return owner, dict(id=owner['id'], status=status)
        # Only a task is an outcome now: Coconut has no board whose card could name one.
        raise ServiceError(409, NO_TASK)

    def _native_continuation_item(self, task):
        from .service import ServiceError
        if task.get('_work_context_id'):
            return self._get('artifacts', task['_work_context_id'])
        # An older build moved the artifact to each question about it and kept its ownership history; native
        # reconciliation then replaced its native ID with the successor's ID. Neither mutable ID alone can resolve a
        # reply to the original owner.
        tasks = {t['id']: t for t in self._all('tasks')}
        candidates = []
        for item in self._all('artifacts'):
            if item['kind'] not in ('work', 'pr') or item['bot_id'] != task['bot_id']:
                continue
            if item['task_id'] == task['id']:
                if item.get('_native_outcome_id') == task['_native_outcome_id']:
                    candidates.append(item)
                continue
            owner = tasks.get(item['task_id'], {})
            history = [item.get('_work_origin_task_id'), *item.get('_work_previous_task_ids', [])]
            if (task['id'] in history and owner.get('_work_context_id') == item['id']
                    and owner.get('bot_id') == task['bot_id']
                    and owner.get('conversation_bot_id') == task['conversation_bot_id']
                    and owner.get('_execution_session_id') == (task.get('_execution_session_id') or task['id'])
                    and item.get('_native_outcome_id')
                    and owner.get('_native_outcome_id') == item['_native_outcome_id']):
                candidates.append(item)
        if len(candidates) != 1:
            raise ServiceError(409, 'The native outcome needs one unambiguous retained Work or PR owner.')
        return candidates[0]

    def _restore_native_work_owner(self, owner):
        """An older progress report could replace the visible owner without moving its execution."""
        from .service import ServiceError
        from .work_capacity import execution_key
        if not owner.get('_work_context_id'):
            return
        item = self._get('artifacts', owner['_work_context_id'])
        if item['task_id'] == owner['id']:
            return
        reporter = self._get('tasks', item['task_id'])
        related = [t for t in self._all('tasks')
                   if t.get('session_id') == reporter.get('session_id')
                   and (t.get('_conversation_epoch') == reporter.get('_conversation_epoch')
                        or (t['status'] == 'queued' and '_conversation_epoch' not in t))
                   and (execution_key(t) == execution_key(reporter) or t.get('_assignment_task_id') == reporter['id'])]
        # A saved wait observes another task. It does not own this execution.
        executing = any(t['status'] in ('queued', 'working', 'needs_you', 'paused') for t in related)
        executing = executing or any(r['state'] == 'executing'
            or (not r.get('_process_delivery') and r.get('_wait_decision_id')
                and self._blocker_wait_pending(self._get('decisions', r['_wait_decision_id'])))
            for t in related for r in self._native_task_receipts(t['id']))
        history = [item.get('_work_origin_task_id'), *item.get('_work_previous_task_ids', [])]
        if (item['kind'] != 'work' or item['bot_id'] != owner['bot_id'] or owner['id'] not in history
                or reporter.get('_native_outcome_id') or reporter.get('_work_context_id') == item['id']
                or any(reporter.get(k) != owner.get(k) for k in ('bot_id', 'session_id', 'conversation_bot_id', '_conversation_epoch'))
                or reporter['status'] not in ('completed', 'failed', 'waiting')
                or executing
                or any(d['task_id'] == reporter['id'] and d['status'] == 'pending' for d in self._all('decisions'))):
            raise ServiceError(409, 'This Work item has another execution. Continue its current owner.')
        self._carry_work_history(item, dict(item))
        item['task_id'] = owner['id']
        if owner.get('_native_outcome_id'):
            item['_native_outcome_id'] = owner['_native_outcome_id']
        self._put('artifacts', item)
        self._event('artifact.updated', self._public(item), item['bot_id'], owner['id'])

    def continue_native_work(self, source_id, payload):
        from .service import ServiceError
        with self.lock:
            source = self._get('tasks', source_id)
            invocation = (source.get('_native_turn_id'), source.get('_kanban_claim'))

        def snapshot_missing(identities):
            # Only the card of an older build's board had a snapshot to read.
            if identities:
                raise ServiceError(409, NO_BOARD)

        # Coconut has no board, so no card is cached and no card has a completion.
        return self._continue_native_work(source_id, payload, snapshot_missing, {}, invocation, lambda identity: {})

    def _execution_tasks(self, key):
        """Return the tasks with this execution key (see execution_key), in row order.

        A key is an execution session, an agent, or a status task. Indexes find the candidates, so a continuation does not
        parse the whole task table under the service lock.
        """
        from .work_capacity import execution_key
        rows = self.db.execute(
            "SELECT data FROM tasks WHERE json_extract(data,'$._execution_session_id')=? OR json_extract(data,'$.bot_id')=? "
            "OR id=? ORDER BY rowid", (key, key, key))
        return [task for task in (json.loads(row[0]) for row in rows) if execution_key(task) == key]

    def _continue_native_work(self, source_id, payload, snapshot_missing, snapshots, invocation, completion):
        from .service import ServiceError, now, uid, digest, encoded, require_text
        from .work_capacity import execution_key
        with self.transaction():
            source = self._get('tasks', source_id)
            if (source.get('_native_turn_id'), source.get('_kanban_claim')) != invocation:
                raise ServiceError(409, 'The calling turn changed while checking this work. Read its current activity and retry.')
            if source['status'] != 'working' or self._task_paused(source):
                raise ServiceError(409, 'This task cannot continue work now.')
            identity = require_text(payload, 'task_id', 100)
            text = require_text(payload, 'message', 16000)
            lane = technical_lane_request(payload)
            parked = technical_lane_parked(lane)
            held_merge = bool(lane and lane.get('held_merge_pr_url'))
            selected_pr = require_text(payload, 'retained_pr_url', RETAINED_PR_URL_LIMIT) if 'retained_pr_url' in payload else None
            reopen = payload.get('continue_closed_source', False)
            if type(reopen) is not bool:
                raise ServiceError(400, 'continue_closed_source must be true or false.')
            key = digest(encoded(['continue_work', source_id, source.get('_native_turn_id'), identity, text] + ([lane] if lane else [])
                                 + ([{'retained_pr_url': selected_pr}] if selected_pr is not None else [])
                                 + ([{'continue_closed_source': True}] if reopen else [])))
            previous = self.db.execute('SELECT data FROM deliveries WHERE id=?', (key,)).fetchone()
            if previous:
                return json.loads(previous[0])['receipt']
            owner, native = self._native_continuation_owner(identity, snapshot_missing, snapshots)
            identity = native['id']
            # A task with no board task is its own outcome. It has no native merge question or review for a technical lane.
            plain = identity == owner['id']
            if plain and lane:
                raise ServiceError(409, 'Independent technical work continues only an outcome with a native card.')
            worker = self.running.get(source_id)
            if plain and not (self._live_turn(source) and worker and worker.is_alive()
                              and owner.get('_conversation_epoch') == source.get('_conversation_epoch')):
                # Only a live turn of the current chat continues a task with no board task.
                raise ServiceError(409, 'This task cannot continue work now.')
            if plain and self._outside_space(source) and self._outside_space(source) != self._outside_space(owner):
                # Mail of another Mac's agent keeps its trust limits: it continues only work that mail of its space started.
                raise ServiceError(403, 'Mail from another Mac continues only work that mail of its team started.')
            if source['bot_id'] not in (owner['bot_id'], owner.get('source_bot_id')):
                raise ServiceError(403, 'Only the owner or its requesting agent can continue this work.')
            # New input to another agent's work is work that one agent starts for another (AgentFuse). Its delivery row
            # counts it (`_agent_started`). A refusal is an answer and not an error, so the blocker of the gate is saved.
            cross_agent = source['bot_id'] != owner['bot_id']
            gate = self.agent_fuse_gate() if cross_agent else None
            if gate:
                return dict(task_id=None, native_task_id=identity, status='not_sent', note=self.agent_fuse_refusal(gate))
            if owner.get('_native_job') and not owner.get('_native_job_finished'):
                raise ServiceError(409, 'Wait for the original routine occurrence to finish reconciling with the harness.')
            agent = self._get('bots', owner['bot_id'])
            if (self._task_paused(owner) or owner['session_id'] != agent['session_id']
                    or owner.get('_conversation_epoch') != self._setting('conversation_epoch')
                    or self._continuation_blocked(owner)
                    or self._get('exchanges', owner['exchange_id']).get('cancelled')
                    or (self._task_work_is_paused(owner) and not parked)):
                # Only an explicit declined- or held-merge lane reads past a pause, and its own gate below checks it.
                raise ServiceError(409, 'This work is paused, cancelled, or belongs to an earlier chat.')
            scheduled = native.get('status') == 'scheduled'
            review = native.get('status') == 'review'
            # The board of an older build kept a scheduled card for a queued owner while Coconut held its dispatch.
            queued = native.get('status') in ('ready', 'scheduled') and owner['status'] == 'queued'
            # The assignment pass ends idle work whose sources closed, and that stays the rule. Only the owner or its
            # requesting agent can still ask for that same work, and only explicitly. Its archive comes first, so no
            # other archive check continues that work without the explicit choice.
            closed = (native.get('status') == 'archived'
                      and self.settled_closed_source(owner, native, lambda: completion(identity)))
            # Coconut archives the task of a failed request itself. Its routine occurrence still continues, and so does
            # a failed ordinary request. So does the scheduled board task of a continuation of a successful occurrence or a
            # completed ordinary request, the original board task of a completed relayed request that its worker scheduled,
            # and the migrated board task of a Work item that a continuation scheduled. The settle pass archives those too.
            settled = native.get('status') == 'archived' and not closed and (
                self.settled_failed_occurrence(owner, native, lambda: completion(identity))
                or self.settled_failed_request(owner, native, lambda: completion(identity))
                or self.settled_scheduled_continuation(owner, native, lambda: completion(identity)))
            if closed and not reopen:
                raise ServiceError(409, CLOSED_SOURCE_REFUSED)
            if reopen and not closed:
                raise ServiceError(409, 'continue_closed_source applies only to work that Coconut ended because its sources closed.')
            settled = settled or closed
            # A later audit of the same source item may still wait for the person. Its answer comes first.
            if settled and self.pending_source_decision(owner):
                raise ServiceError(409, 'A decision about the same source is pending. It must be answered before this work continues.')
            if native.get('status') not in ('triage', 'blocked', 'done', 'scheduled', 'review') and not queued and not settled:
                raise ServiceError(409, 'This native outcome is not blocked or completed or quiescent queued/review work. Read its current result or activity.')
            if review:
                snapshot_missing([owner['id']])
            if queued and native.get('dispatch_blocker') not in (None, 'active_pr'):
                raise ServiceError(409, 'This native outcome is guarded. Wait for its current activity.')
            related = self._execution_tasks(execution_key(owner))
            related_ids = {t['id'] for t in related}
            # Only an explicit lane may leave one exact question pending, or work under one declined or held merge.
            # See technical_lane.py.
            gate = self._technical_lane_gate(owner, native, lane, related) if lane and not parked else None
            held = ((self._held_merge_gate if held_merge else self._declined_merge_gate)(owner, native, lane, related)
                    if parked else None)
            if (owner['status'] not in ('completed', 'failed', 'waiting') and not
                    (scheduled and owner['status'] == 'scheduled') and not queued and not gate and not closed) or owner.get('_waiting_on'):
                raise ServiceError(409, 'Wait for this task and its existing dependencies.')
            if owner.get('_return_pending'):
                raise ServiceError(409, 'Wait for the previous result to be delivered before continuing this work.')
            if any(d['status'] == 'pending' and d['task_id'] in {t['id'] for t in related} and d['id'] != (gate or {}).get('id')
                   for d in self._all('decisions')):
                raise ServiceError(409, 'The existing decision must be answered before work continues.')
            worker = self.running.get(owner['id'])
            active_worker = bool(worker and worker.is_alive())
            # Review can hold a reviewer claim or a human pause. Only fresh input
            # to a quiescent execution may reopen it; blockers remain gated below.
            if ((scheduled or queued or review) and (native.get('current_run_id') or native.get('worker_pid') or active_worker)) or any(
                    (t['id'] != owner['id'] and t['status'] in self.ACTIVE)
                    or self._background_pending(t['id']) for t in related):
                raise ServiceError(409, 'This execution has active work. Wait for its result.')
            if queued and scheduled:
                # Coconut also holds it while a callback runs or still owes it a result (see _owed_helper_return).
                if any(c['task_id'] in related_ids and c['status'] in ('queued', 'working') for c in self._all('contexts')) or any(
                        t.get('_reply_to_task_id') in related_ids and (t['status'] in self.ACTIVE or t.get('_return_pending'))
                        for t in self._all('tasks')):
                    raise ServiceError(409, 'This execution has active work. Wait for its result.')
                # Advancing the input would drop an answer or review that the held turn has not read yet. A process
                # result is held by _background_pending above. Fresh input replaces an automatic resume.
                if owner.get('_resume_decision') or owner.get('_pr_review'):
                    raise ServiceError(409, 'Wait for this task to start its queued decision or review before continuing this work.')
            if not owner.get('_native_outcome_id'):
                self._retain_native_work(owner, native, snapshot_missing, snapshots, caller=source, selected_pr=selected_pr,
                                         held_pause=held['id'] if held_merge else None)
            elif selected_pr is not None:
                # The owner already retains its Work item. A selection cannot replace it.
                raise ServiceError(409, SELECTION_REFUSED)
            if not plain:
                owner['_native_outcome_id'] = identity
            self._restore_native_work_owner(owner)
            previous_lane = owner.pop('_technical_lane', None)
            if gate or held:
                owner['_technical_lane'] = dict(lane, native_task_id=identity, requester_task_id=source_id,
                                                requester_bot_id=source['bot_id'], admitted_at=now(),
                                                **self._technical_checkpoint(owner, previous_lane))
            recovery = owner.setdefault('_self_recovery', {})
            recovery.pop('from_block_check', None)
            recovery['previous_task_id'] = owner['id']
            unknown = [r for identity in related_ids for r in self._native_task_receipts(identity, state='executing')]
            recovery['unknown_tools'] = list({r['id']: r for r in recovery.get('unknown_tools', []) + unknown}.values())
            blockers = [self._public(d) for d in self._all('decisions') if d['task_id'] in related_ids]
            recovery['decisions'] = list({d['id']: d for d in recovery.get('decisions', []) + blockers}.values())
            completed = []
            if owner['status'] == 'failed':
                completed = owner.get('_continuation_receipt_ids', []) + [r['id'] for r in
                    self._native_task_receipts(owner['id'], state='completed') if r.get('turn_id') == owner.get('_native_turn_id')]
            pending = owner.pop('_blocked_followup', None)
            if pending:
                for field, source_key in (('_preference_source_ids', 'source_ids'), ('_attachment_ids', 'attachment_ids')):
                    owner[field] = list(dict.fromkeys(owner.get(field, []) + pending[source_key]))
                owner.update(_steering=[], steering_status='continued')
            # A failed provider may never have received the selected human input.
            retry_input = {field: owner[field] for field in
                ('_preference_source_ids', '_background_completion', '_pr_review') if field in owner}
            if owner['status'] == 'failed' or pending:
                retry_input['_input_after_message_id'] = owner.get('_input_after_message_id')
            else:
                retry_input = {}
            self._advance_input(owner)
            if gate or held:
                self._technical_turn_advanced(owner)
            owner.update(retry_input)
            owner['_continuation_receipt_ids'] = list(dict.fromkeys(completed))
            owner.setdefault('_bot_messages', []).append(dict(sender_bot_id=source['bot_id'],
                sender_name=self._get('bots', source['bot_id'])['name'], text=text,
                result_status=None, progress_only=False))
            requester_id = source.get('parent_task_id')
            if requester_id and requester_id in (owner.get('_reply_to_task_id'), owner.get('source_task_id')):
                requester = self._get('tasks', requester_id)
                if (requester['status'] == 'failed' and source['bot_id'] == owner.get('source_bot_id')
                        and all(source.get(k) == requester.get(k) for k in
                                ('bot_id', 'session_id', 'thread_id', 'conversation_bot_id'))
                        and execution_key(source) == execution_key(requester)):
                    # A direct retry receives the result; the failed turn remains historical.
                    owner['_reply_to_task_id'] = source['id']
            owner.update(status='queued', summary='Continuing with the new information.', updated_at=now(),
                _background_return_after=now(), _background_return_id=uid())
            self._put('tasks', owner)
            receipt = dict(task_id=owner['id'], native_task_id=identity, status='queued')
            self._put('deliveries', dict(id=key, source_task_id=source_id, target_bot_id=owner['bot_id'],
                text=text, receipt=receipt, turn_id=owner['_native_turn_id'], created_at=now(),
                **({'_agent_started': True} if cross_agent else {})))
            self._event('task.updated', self._public(owner), owner['bot_id'], owner['id'])
            self._refresh_bot(owner['bot_id'])
            return receipt

    @staticmethod
    def _work_history_key(item):
        from .service import digest, encoded
        return digest(encoded({k: v for k, v in item.items() if k != '_completed_history'}))

    def _retained_terminal_work(self, item):
        if self._setting('work.cancelled.' + self._work_identity(item)) or item['status'] == 'cancelled':
            return dict(work_state='cancelled', activity_state='cancelled', activity='Stopped')
        if item['kind'] == 'pr' and (item['status'] == 'merged' or item.get('pr_state') in ('merged', 'closed')):
            return dict(work_state='completed', activity_state='completed', activity='Completed',
                completion_evidence='Pull request ' + (item.get('pr_state') or 'merged') + '.')
        history = item.get('_completed_history') or {}
        if history.get('report') == self._work_history_key(item):
            return dict(work_state='completed', activity_state='completed', activity='Completed',
                completion_evidence=history['evidence'])
        return None

    def _plain_work_state(self, item):
        """The Work item of a task with no board task follows that task (_retain_native_work). None for any other item.
        An item that waits for an outside job keeps its own state until that job's check reports."""
        row = item.get('_follows_task_id') and not item.get('external_wait') and self.db.execute(
            'SELECT data FROM tasks WHERE id=?', (item['_follows_task_id'],)).fetchone()
        if not row:
            return None
        task = json.loads(row[0])
        if self._reported_outcome(item, task):  # Ready, blocked or waiting: the item shows that report.
            return dict(work_state=item['status'], activity_state=item['status'], activity=item['activity'])
        state = {'queued': 'queued', 'working': 'working', 'completed': 'completed', 'cancelled': 'cancelled'}.get(
            task['status'], 'waiting')
        activity = {'queued': 'Queued', 'working': 'In progress', 'completed': 'Completed', 'cancelled': 'Stopped'}.get(
            state, 'Waiting for a result')
        # A completed report of the task's own turn keeps its evidence (coconut_track_work).
        reported = item.get('completion_evidence') if item.get('_work_report_turn') == task.get('_native_turn_id') else None
        evidence = {'completion_evidence': reported or task.get('summary') or 'Completed.'} if state == 'completed' else {}
        return dict(work_state=state, activity_state=state, activity=activity, **evidence)

    @staticmethod
    def _outside_space(task):
        """The space of the other Mac's mail that started this work, True for work from before spaces were kept."""
        return (task.get('_agent_mail') or {}).get('room') or task.get('_outside_origin')

    @staticmethod
    def _reported_outcome(item, task):
        """The task's current turn reported an outcome other than progress or completion (coconut_track_work).
        The end of its reply does not replace that outcome: the item reads as an item that follows no task."""
        return bool(item.get('_work_report_turn')) and item['_work_report_turn'] == task.get('_native_turn_id') and (
            item['status'] not in ('working', 'completed'))

    @staticmethod
    def _end_block_context(task):
        recovery = task.get('_self_recovery') or {}
        recovery.pop('blocked', None)
        if recovery.pop('from_block_check', None):
            recovery.pop('failure', None)
            # Keep tool calls without a result, so a later turn does not repeat an unknown write.
            if not recovery.get('unknown_tools'):
                task.pop('_self_recovery', None)

    def _block_check_related(self, task):
        # Without an execution session, execution_key falls back to the agent. Keep the check to this outcome.
        session = task.get('_execution_session_id')
        return {t['id'] for t in self._all('tasks') if session and t.get('_execution_session_id') == session} | {task['id']}

    def _block_check_delegates(self, task, blocker, related):
        # Map each delegate execution this outcome waits for to the tasks whose human direction ends its pause.
        # This outcome's own execution added a native edge to the delegate's outcome, the board still has that edge,
        # and the service delivered the delegate's request from this agent through an audited native relay, to the
        # outcome's owner or to the intake whose kanban_create made it (see _block_check_relay_lineage).
        # An ancestor, sibling, comment, or agent report does not prove that this outcome waits for that delegate.
        identity = task.get('_native_outcome_id')
        parents = set(blocker.get('parent_ids') or ()) if blocker and identity and blocker.get('id') == identity else set()
        if not parents:
            return {}
        tasks = {t['id']: t for t in self._all('tasks')}
        jobs = {c['id'] for c in self._all('contexts') if c['task_id'] in related}
        linked = set()
        for owner in related:
            if tasks.get(owner, {}).get('bot_id') != task['bot_id']:
                continue
            for receipt in self._native_task_receipts(owner, state='completed'):
                action = receipt.get('action') or {}
                arguments = action.get('arguments') or {}
                if action.get('name') != 'kanban_link' or receipt.get('turn_id') in jobs or arguments.get('board'):
                    continue
                try:
                    result = json.loads(receipt.get('result', ''))
                except (ValueError, TypeError):
                    continue
                if (isinstance(result, dict) and result.get('ok') is True
                        and result.get('child_id') == arguments.get('child_id') == identity
                        and result.get('parent_id') == arguments.get('parent_id') and result['parent_id'] in parents):
                    linked.add(result['parent_id'])
        delegates = {}
        for parent in linked:
            owners = [t for t in tasks.values() if t.get('_native_outcome_id') == parent]
            delegate = owners[0] if len(owners) == 1 else {}
            if not (delegate and delegate['bot_id'] != task['bot_id'] and delegate.get('_execution_session_id') == delegate['id']):
                continue
            lineage = self._block_check_relay_lineage(task, delegate, tasks)
            if not lineage:
                continue
            intake = lineage[-1]
            source = tasks[intake['source_task_id']]
            # The answers stay those of the outcome's own execution. Human direction counts from that execution, the
            # tasks that created it, the intake that received the relay, and the requester that sent it.
            execution = {t['id'] for t in tasks.values()
                         if t.get('_execution_session_id') == delegate['id'] and t['bot_id'] == delegate['bot_id']}
            sessions = {(t.get('_execution_session_id') or t['id'], t['bot_id']) for t in lineage[1:] + [source]}
            direction = {t['id'] for t in tasks.values() if (t.get('_execution_session_id') or t['id'], t['bot_id']) in sessions}
            delegates[delegate['id']] = dict(bot_id=delegate['bot_id'], tasks=execution | {delegate['id']},
                                             direction=execution | {delegate['id']} | direction
                                             | {t['id'] for t in lineage} | {source['id']})
        return delegates

    def _block_check_relay_lineage(self, task, owner, tasks, depth=0):
        # Return [owner, ..., intake] when the intake received an audited message from this agent: a message of
        # coconut_message_bot that the service delivered (_block_check_message_intake), or the native relay of an
        # earlier worker. An owner that holds the message is its own intake. Otherwise an older build made the owner for
        # an outcome that its parent task created: the owner ID derives from that parent and the outcome
        # (outcome_owner_id), the parent's own kanban_create receipt returned that outcome, and the callback owner that
        # the build copied is the parent's verified intake.
        from .service import digest, encoded
        if depth > 8:
            return None
        relay = owner.get('_native_relay') or {}
        if relay:
            source = tasks.get(owner.get('source_task_id'), {})
            if not (owner['bot_id'] != task['bot_id'] and not owner.get('_is_return') and relay.get('envelope_id')
                    and owner.get('source_bot_id') == relay.get('sender_bot_id') == task['bot_id']
                    and source.get('bot_id') == task['bot_id'] and source.get('session_id') == task.get('session_id')):
                return None
            row = self._read_one('SELECT data FROM bots WHERE id=?', (owner['bot_id'],))
            agent = json.loads(row[0]) if row else {}
            row = self._read_one('SELECT data FROM deliveries WHERE id=?', (digest(encoded([source['id'], relay['envelope_id']])),))
            delivery = json.loads(row[0]) if row else {}
            if (not agent or agent.get('_deleted') or owner.get('session_id') != agent.get('session_id')
                    or delivery.get('source_task_id') != source['id'] or delivery.get('target_bot_id') != owner['bot_id']
                    or (delivery.get('receipt') or {}).get('task_id') != owner['id']):
                return None
            # The sender's own relay call returned this intake for this envelope.
            for result in self._block_check_results(source['id'], 'message_agent'):
                if result.get('task_id') == owner['id'] and result.get('delivery_id') == relay['envelope_id']:
                    return [owner]
            return None
        origin = tasks.get(owner.get('parent_task_id'), {})
        native = owner.get('_native_outcome_id')
        try:
            derived = bool(origin and native) and owner['id'] == outcome_owner_id(origin['id'], native)
        except ValueError:
            derived = False
        if not (derived and owner.get('_execution_session_id') == owner['id'] and origin['bot_id'] == owner['bot_id']
                and origin.get('session_id') == owner.get('session_id') and origin.get('source_bot_id') == task['bot_id']
                and owner.get('source_bot_id') == task['bot_id']):
            return self._block_check_message_intake(task, owner, tasks)
        created = False
        for receipt in self._native_task_receipts(origin['id'], state='completed'):
            arguments = (receipt.get('action') or {}).get('arguments') or {}
            if ((receipt.get('action') or {}).get('name') != 'kanban_create' or arguments.get('session_id') != origin['id']
                    or arguments.get('tenant') != origin['bot_id']
                    or not str(arguments.get('idempotency_key', '')).startswith('coconut:' + origin['id'] + ':')):
                continue
            try:
                result = json.loads(receipt.get('result', ''))
            except (ValueError, TypeError):
                continue
            if isinstance(result, dict) and result.get('ok') is True and result.get('task_id') == native:
                created = True
                break
        lineage = self._block_check_relay_lineage(task, origin, tasks, depth + 1) if created else None
        callback = (origin.get('_relay_callback_owner') or origin['id']) if lineage else None
        if not lineage or callback != lineage[-1]['id'] or owner.get('_relay_callback_owner') != callback:
            return None
        return [owner] + lineage

    def _block_check_message_intake(self, task, owner, tasks):
        """[owner] when the owner is the intake of a message of coconut_message_bot from this agent, else None.

        The task of this agent that sent the message is in the session of the task, and the service recorded the delivery
        of exactly this message to the owner (`deliveries`). The service records a delivery only for the tool call of
        the sending turn, so the record is the proof, as the receipt of a relay call was for a worker."""
        source = tasks.get(owner.get('source_task_id'), {})
        if not (owner['bot_id'] != task['bot_id'] and not owner.get('_is_return')
                and owner.get('source_bot_id') == task['bot_id'] and source.get('bot_id') == task['bot_id']
                and source.get('session_id') == task.get('session_id')):
            return None
        row = self._read_one('SELECT data FROM bots WHERE id=?', (owner['bot_id'],))
        agent = json.loads(row[0]) if row else {}
        if not agent or agent.get('_deleted') or owner.get('session_id') != agent.get('session_id'):
            return None
        deliveries = (json.loads(raw) for raw, in self.db.execute(
            "SELECT data FROM deliveries WHERE json_extract(data,'$.receipt.task_id')=?", (owner['id'],)))
        if any(d.get('source_task_id') == source['id'] and d.get('target_bot_id') == owner['bot_id']
               and not d.get('_progress_only') and (d.get('receipt') or {}).get('task_id') == owner['id']
               for d in deliveries):
            return [owner]
        return None

    def _block_check_results(self, task_id, name):
        for receipt in self._native_task_receipts(task_id, state='completed'):
            if (receipt.get('action') or {}).get('name') != name:
                continue
            try:
                result = json.loads(receipt.get('result', ''))
            except (ValueError, TypeError):
                continue
            if isinstance(result, dict):
                yield result

    @staticmethod
    def _block_answer_fingerprint(blocker):
        from .service import digest, encoded
        return digest(encoded({key: blocker.get(key) for key in BLOCK_ANSWER_FIELDS}))

    def _delegated_block_answers(self, task, blocker, related):
        # Answered blockers of the delegates this outcome waits for, while no later human direction from this
        # execution, the delegate, or its requester overrides them. The check, its record, and its later
        # revalidation all use this one rule. A pending blocker of another agent stays with that agent.
        delegates = self._block_check_delegates(task, blocker, related)
        owners = {identity: delegate for delegate in delegates.values() for identity in delegate['tasks']}
        answers = {}
        for decision in self._all('decisions'):
            delegate = owners.get(decision['task_id'])
            # _block_pause_holds accepts only a person's answer.
            if (delegate and decision.get('bot_id') == delegate['bot_id']
                    and not decision.get('_hidden') and not decision.get('_deleted')
                    and self._block_pause_holds(decision, related | delegate['direction'])):
                answers[decision['id']] = decision
        return answers

    def _block_pause_holds(self, blocker, related):
        # Any later message or approval from the person, including one sent during the check, is new direction.
        from .work_status import PAUSE_DECISION_STATES
        return bool(blocker and blocker.get('decided_by') and blocker['status'] in PAUSE_DECISION_STATES
                    and not self._human_direction_after(related, blocker.get('decided_at') or blocker['created_at'], blocker))

    def record_block_pause(self, task_id, payload):
        from .service import ServiceError, YieldForDecision, require_text
        from .work_recovery import BLOCK_PAUSE_FIELDS
        from .work_status import PAUSE_DECISION_STATES
        identity = require_text(payload, 'decision_id', 100)
        with self.transaction():
            task = self._get('tasks', task_id)
            if task['status'] != 'working' or self.stopping.is_set():
                raise YieldForDecision('This task no longer accepts provider output.')
            recovery = task.get('_self_recovery') or {}
            turn = task.get('_native_turn_id')
            check = task.get('_block_check')
            if not check or not turn or (recovery.get('blocked') or {}).get('turn') != turn:
                raise ServiceError(409, 'Only the check of a blocked task can record this pause.')
            # The check context lists the blockers of this outcome. An unrelated blocker cannot pause it.
            offered = {d.get('id'): d for d in recovery.get('decisions', [])}
            row = self._read_one('SELECT data FROM decisions WHERE id=?', (identity,)) if identity in offered else None
            blocker = json.loads(row[0]) if row else None
            if not blocker or not blocker.get('decided_by') or blocker['status'] not in PAUSE_DECISION_STATES:
                raise ServiceError(409, 'Choose an answered human decision from this check context.')
            related = self._block_check_related(task)
            fingerprint = offered[identity].get('answer_fingerprint')
            if fingerprint:
                # The check offered this answer of a delegate. Its provenance and the exact answer must still hold.
                current = self._delegated_block_answers(task, None, related).get(identity)
                if not current or self._block_answer_fingerprint(current) != fingerprint:
                    raise ServiceError(409, 'This answer changed, no longer belongs to work this outcome waits for, '
                                            'or the person gave new direction after it. Follow the current state instead of pausing.')
            elif not self._block_pause_holds(blocker, related):
                raise ServiceError(409, 'The person gave new direction after this answer. Follow it instead of pausing.')
            pause = dict(paused_by_decision_id=identity, pause_turn=turn, pause_fingerprint=fingerprint)
            if any(check.get(key) != value for key, value in pause.items()):
                task['_block_check'] = dict({k: v for k, v in check.items() if k not in BLOCK_PAUSE_FIELDS},
                                            **{key: value for key, value in pause.items() if value})
                self._put('tasks', task)
        return dict(status='recorded', decision_id=identity)

    def _native_work_view(self, artifacts):
        groups = {}
        pending_decisions = None
        for item in artifacts:
            if item['kind'] not in ('work', 'pr'):
                continue
            root = self._work_outcome_artifact(item)
            if root['id'] != item['id'] or item.get('work_outcome_id'):
                item['work_outcome_id'] = root['id']
            if not root.get('_native_outcome_id'):
                plain = self._plain_work_state(root if root.get('_follows_task_id') else item)
                terminal = (plain if plain['work_state'] in ('completed', 'cancelled') else None) if plain else (
                    self._retained_terminal_work(root))
                if terminal:
                    item.update(terminal, work_decision_id=None, work_next_step=None)
                    if root['id'] != item['id'] or item.get('work_outcome_id'):
                        item['work_outcome_id'] = root['id']
                    if item['kind'] == 'work':
                        item['status'] = terminal['activity_state']
                else:
                    item.update(work_state="waiting", activity_state="waiting", activity="Status unavailable",
                        work_decision_id=None, work_next_step=None, work_dependencies=[], work_attempts=[])
                    if plain:
                        item.update(plain)
                        if item['kind'] == 'work':
                            item['status'] = plain['activity_state']
                    if pending_decisions is None:
                        pending_decisions = [json.loads(row[0]) for row in self.db.execute(
                            "SELECT data FROM decisions WHERE json_extract(data,'$.status')='pending' "
                            "AND NOT coalesce(json_extract(data,'$._hidden'),0) AND NOT coalesce(json_extract(data,'$._deleted'),0)")]
                    pending = next((d for d in pending_decisions if d['task_id'] == root['task_id'] or any(
                        p['kind'] == 'pr' and p.get('url') and d.get('merge_pr_url') == p['url']
                        for p in (root, item))), None)
                    if pending:
                        item.update(work_state='needs_decision', activity='Waiting for your decision',
                            work_decision_id=pending['id'], work_next_step='Review decision')
                    elif root.get('paused_by_decision_id'):
                        pause = self._get('decisions', root['paused_by_decision_id'])
                        if self._work_pause(root, decisions=[pause], peers=[root]):
                            item['activity'] = 'Paused by your decision'
                continue
            if root['id'] != item['id'] or item.get('work_outcome_id'):
                item['work_outcome_id'] = root['id']
            groups.setdefault(root['id'], (root, []))[1].append(item)
        if groups:
            identities = {root['task_id'] for root, _ in groups.values()} - {None}
            # The projection reads the root tasks.
            tasks = {row[0]: json.loads(row[1]) for row in self.db.execute(
                "SELECT id,data FROM tasks WHERE id IN (SELECT value FROM json_each(?))",
                (json.dumps(sorted(identities)),))}
            blockers = [json.loads(row[0]) for row in self.db.execute(
                "SELECT data FROM decisions WHERE json_extract(data,'$.status')='pending' "
                "AND NOT coalesce(json_extract(data,'$._hidden'),0) AND NOT coalesce(json_extract(data,'$._deleted'),0)")]
            reports, roots = {}, {}
            # Most pull requests belong to other outcomes. Read the links of each row first, as _work_outcome_artifact
            # follows them, and decode the rows of these outcomes. Many rows share one work_outcome_id.
            for row in self.db.execute(
                    "SELECT id,json_extract(data,'$.work_outcome_id','$._work_replaced_by','$._same_outcome_as',"
                    "'$._hidden','$._work_parent_id'),data FROM artifacts WHERE json_extract(data,'$.kind')='pr' "
                    "AND NOT coalesce(json_extract(data,'$._hidden'),0)"):
                target, replaced, same, hidden, parent = json.loads(row[1])
                linked = None
                if target:
                    if target not in roots:
                        roots[target] = self._work_outcome_artifact({'work_outcome_id': target})['id']
                    root_id = roots[target]
                elif not replaced and not same and not (hidden and parent):
                    root_id = row[0]
                else:
                    linked = json.loads(row[2])
                    root_id = self._work_outcome_artifact(linked)['id']
                if root_id in groups:
                    reports.setdefault(root_id, []).append(linked or json.loads(row[2]))
            # Index the attempts of each outcome once. A search of the list for each outcome took 1.2 s of a 1.9 s state
            # read with 3,000 outcomes.
            owners = {}
            for task in tasks.values():
                if task.get('_native_outcome_id'):
                    owners.setdefault(task['_native_outcome_id'], set()).add(task['id'])
            for root, peers in groups.values():
                outcome = self._native_outcome_projection(root, tasks, blockers,
                    peers + reports.get(root['id'], []), owners=owners)
                for item in peers:
                    item.update(outcome)
                    if item['kind'] == 'work':
                        item['status'] = outcome['activity_state']
        return artifacts

    def _native_outcome_projection(self, item, tasks, blockers, peers=None, *, owners=None):
        """owners maps each outcome to the IDs of its tasks. A caller that projects many outcomes builds it once (see
        _native_work_view).
        """
        identity = item['_native_outcome_id']
        if owners is None:
            owners = {identity: {t['id'] for t in tasks.values() if t.get('_native_outcome_id') == identity}}
        native = None  # The card of the outcome. Coconut has no board, so it has none.
        owner = tasks.get(item.get('task_id'), {})
        peers = peers or [item]
        owners = set(owners.get(identity, ()))
        owners.add(item.get('task_id'))
        pending = [d for d in blockers if d['status'] == 'pending' and (d['task_id'] in owners or any(
            p['kind'] == 'pr' and d.get('merge_pr_url') == p.get('url') for p in peers))]
        status = native['status'] if native else None
        state = {'ready': 'queued', 'running': 'working', 'done': 'completed', 'archived': 'cancelled'}.get(status, 'waiting')
        activity = {'queued': 'Queued', 'working': 'In progress', 'completed': 'Completed', 'cancelled': 'Stopped'}.get(state, 'Waiting for a result')
        if native is None:
            activity = 'Status unavailable'
        terminal = state in ('completed', 'cancelled')
        if pending and not terminal:
            state, activity = 'needs_decision', 'Waiting for your decision'
        if self._setting('work.cancelled.' + self._work_identity(item)):
            state, activity = 'cancelled', 'Stopped'
        dependencies = native.get('dependencies', []) if native else []
        if native and state == 'waiting':
            if dependencies:
                activity = 'Waiting for ' + dependencies[0]['title']
                if len(dependencies) > 1:
                    activity += ' and ' + str(len(dependencies) - 1) + ' other tasks'
            else:
                activity = {'review': 'Waiting for review', 'scheduled': 'Waiting for a scheduled check',
                    'triage': 'Paused: the next step needs clarification',
                    'blocked': 'Blocked: the next step cannot run'}.get(status, activity)
                if status in ('blocked', 'triage'):
                    activity = {'needs_input': 'Paused: input needed',
                        'capability': 'Blocked: a required resource is unavailable',
                        'dependency': 'Waiting for a dependency',
                        'transient': 'Waiting to retry'}.get(native.get('block_kind'), activity)
        if native and state == 'working':
            activity = native.get('progress_note') or 'Waiting for worker output'
        if state == 'queued' and (owner.get('_respawn_guard') or {}).get('notice'):
            # An older build saved this notice when the harness had held the ready work for an hour.
            activity = owner['_respawn_guard']['notice']
        return dict(title=native['title'] if native else item['title'],
            work_state=state, activity=activity, work_next_step='Review decision' if state == 'needs_decision' else None,
            work_decision_id=pending[0]['id'] if state == 'needs_decision' else None,
            completion_condition=item.get('completion_condition') or item['title'],
            completion_evidence=native.get('outcome_summary') if native and state == 'completed' else None,
            work_attempts=[dict(id=identity, state=tasks[identity]['status']) for identity in sorted(owners) if identity in tasks],
            work_dependencies=[dict(id=parent['id'], title=parent['title'], state=parent['status']) for parent in dependencies],
            activity_bot_id=owner.get('bot_id', item['bot_id']),
            activity_state={'needs_decision': 'waiting', 'queued': 'waiting'}.get(state, state))
