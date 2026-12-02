"""Save and read the limits of parallel work. Hermes config holds each one (work_limits)."""
import hmac
import json
import time

from .work_limits import board_limits, validate_limit

# The state key of each limit of Coconut's board.
LIMIT_KEYS = {'per_agent': 'agent_limit'}


class ParallelWorkUpdates:
    def _work_limits(self):
        """The per-agent limit. The Hermes config of Coconut's board holds it, and each pass of the board reads it
        (kanban_runtime.Board.limits). Parallel work has no total limit."""
        return getattr(self.kanban, 'limits', None) or board_limits({})

    def _work_limit_state(self):
        """The limit, and each agent's queue: its cards on the board and its card follow-ups, which have no card."""
        queues = {agent: dict(lanes) for agent, lanes in (getattr(self.kanban, 'queues', None) or {}).items()}
        midnight = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.mktime(time.localtime()[:3] + (0,) * 5 + (-1,))))
        for agent, lane, count in self.db.execute(
                "SELECT json_extract(data,'$.bot_id'),json_extract(data,'$.status'),COUNT(*) FROM contexts WHERE "
                "json_extract(data,'$.status') IN ('queued','working') OR json_extract(data,'$.status')='completed' "
                "AND json_extract(data,'$._finished_at')>=? GROUP BY 1,2", (midnight,)) if self.kanban else ():
            lanes = queues.setdefault(agent, dict.fromkeys(('running', 'waiting', 'needs_you', 'done_today'), 0))
            lanes[{'queued': 'waiting', 'working': 'running'}.get(lane, 'done_today')] += count
        from .work_capacity import mail_turn
        lane_of = {'queued': 'waiting', 'scheduled': 'waiting', 'waiting': 'waiting', 'paused': 'waiting',
                   'working': 'running', 'needs_you': 'needs_you', 'completed': 'done_today'}
        for task in (json.loads(row[0]) for row in (self.db.execute(
                "SELECT data FROM tasks WHERE (json_extract(data,'$.source_task_id') IS NOT NULL OR json_extract(data,'$._is_return')) "
                "AND (json_extract(data,'$.status') IN ('queued','scheduled','waiting','paused','working','needs_you') OR json_extract(data,'$.updated_at')>=?)",
                (midnight,)) if self.kanban else ())):
            # Mail runs with no card (kanban_scheduler._start_contexts). Mail that still holds the claim of a card of an
            # older build counts on the board.
            if mail_turn(task) and task['status'] in lane_of and not task.get('_kanban_claim'):
                queues.setdefault(task['bot_id'], dict.fromkeys(('running', 'waiting', 'needs_you', 'done_today'), 0))[lane_of[task['status']]] += 1
        return {'agent_limit': self._work_limits()['per_agent'], 'queues': queues}

    def mutate_board_limit(self, name, data, key, fingerprint):
        """Save the per-agent limit in the Hermes config of Coconut's board."""
        from .service import ServiceError, encoded
        if not isinstance(data, dict) or set(data) != {'limit'}:
            raise ServiceError(400, 'Specify a limit, or null for Automatic.')
        try:
            validate_limit(data['limit'])
        except ValueError as error:
            raise ServiceError(400, str(error)) from None
        with self.transaction():
            previous = self.db.execute('SELECT fingerprint,response FROM requests WHERE key=?', (key,)).fetchone()
            if previous:
                if not hmac.compare_digest(previous[0], fingerprint):
                    raise ServiceError(409, 'This idempotency key belongs to a different request.')
                return json.loads(previous[1])
        # The same value saves again on a retry, so a lost response needs no pending record.
        try:
            limits = self.kanban.call({'op': 'set_limit', 'name': name, 'limit': data['limit']})['limits']
        except Exception:
            raise ServiceError(503, 'The Mac could not confirm the limit. Retry with the same request key.') from None
        self.kanban.limits = limits
        result = limits[name]
        with self.transaction():
            self.db.execute('INSERT OR IGNORE INTO requests(key,fingerprint,response) VALUES (?,?,?)',
                            (key, fingerprint, encoded(result)))
            self._event('settings.updated', {LIMIT_KEYS[name]: result})
        return result

    def mutate_parallel_work(self, data, key, fingerprint):
        from .service import ServiceError, encoded
        if not isinstance(data, dict) or set(data) != {'limit'}:
            raise ServiceError(400, 'Specify a worker limit, or null for Automatic.')
        try:
            validate_limit(data['limit'])
        except ValueError as error:
            raise ServiceError(400, str(error)) from None
        with self.model_settings_lock:
            current = self.provider.native_settings()['parallel_work']
            with self.transaction():
                for pending_key, raw in self.db.execute("SELECT key,response FROM requests WHERE response LIKE '%\"_parallel_pending\"%'").fetchall():
                    pending = json.loads(raw)
                    if set(pending) != {'_parallel_pending'}:
                        continue
                    result = current if current['limit'] == pending['_parallel_pending'] else {'_parallel_error': 'The Mac could not confirm the worker limit. Check the current setting.'}
                    self.db.execute('UPDATE requests SET response=? WHERE key=?', (encoded(result), pending_key))
                previous = self.db.execute('SELECT fingerprint,response FROM requests WHERE key=?', (key,)).fetchone()
                if previous:
                    if not hmac.compare_digest(previous[0], fingerprint):
                        raise ServiceError(409, 'This idempotency key belongs to a different request.')
                    result = json.loads(previous[1])
                    if result.get('_parallel_error'):
                        raise ServiceError(409, result['_parallel_error'])
                    return result
                self.db.execute('INSERT INTO requests VALUES (?,?,?)', (key, fingerprint, encoded({'_parallel_pending': data['limit']})))
            try:
                result = self.provider.native_settings('set_parallel_work', limit=data['limit'])
            except Exception:
                raise ServiceError(503, 'The Mac could not confirm the worker limit. Retry with the same request key.') from None
            with self.transaction():
                self.db.execute('UPDATE requests SET response=? WHERE key=?', (encoded(result), key))
                self._event('settings.updated', {'parallel_work': result})
            return result
