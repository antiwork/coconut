"""Start blocker follow-ups, checks and mail as plain turns. Each starts at once: no agent has a limit, and the person
stops any turn from its chat (POST /v1/tasks/<id>/cancel)."""
import json
import threading
import time

from .native_outcomes import NativeOutcomes


class PlainTurns(NativeOutcomes):
    def _start_contexts(self):
        """Start queued blocker follow-ups, checks and mail (work_capacity.mail_turn) as plain turns. A chat runs
        one turn at a time. Checks of blockers (_decision_refresh) run one at a time too: no person sees or stops them, and
        they end with the blockers. Return the chats that hold a turn."""
        from .work_capacity import execution_key, mail_turn
        self.context_threads = {k: v for k, v in self.context_threads.items() if v.is_alive()}
        live = {identity: self._get('contexts', identity) for identity in self.context_threads}
        held = {execution_key(self._get('tasks', identity)) for identity in self.running}
        held.update(execution_key(self._get('tasks', c['task_id'])) for c in live.values())
        refresh_active = any(c.get('_decision_refresh') for c in live.values())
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
            refresh_active = refresh_active or bool(context.get('_decision_refresh'))
            self._start_context(context['id'], completed=self._plain_turn_finished)
        mail = [json.loads(row[0]) for row in self.db.execute(
            "SELECT data FROM tasks WHERE json_extract(data,'$.status') IN ('queued','scheduled') AND "
            "(json_extract(data,'$.source_task_id') IS NOT NULL OR json_extract(data,'$._is_return')) ORDER BY rowid")]
        for task in self._dispatch_order([t for t in mail if t['id'] not in self.running]):
            agent = self._get('bots', task['bot_id'])
            if (agent['archived'] or agent.get('_deleted') or not mail_turn(task)
                    or not self._dispatch_eligible(task, time.time())):
                continue
            self._ensure_execution_session(task)
            if execution_key(task) in held:
                continue
            held.add(execution_key(task))
            if task.pop('_kanban_claim', None):
                self._put('tasks', task)  # The claim of a blocker of an older build, which had a board.
            def run(identity=task['id']):
                try:
                    self._run_task(identity)
                finally:
                    self._plain_turn_finished()
            self.running[task['id']] = threading.Thread(target=run, daemon=True, name='mail-' + task['id'][:8])
            self.running[task['id']].start()
        return held

    def _plain_turn_finished(self):
        with self.changed:
            self.changed.notify_all()
