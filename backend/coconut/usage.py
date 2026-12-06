"""Usage of each agent by day, read from the session store that the harness keeps in the profile of the agent.

The harness records the turns, the model calls and the tool calls as messages with a time. It records the tokens and the
cost only as a total of each session, per model. So a day gets the share of a session's tokens and cost that equals its
share of the model calls of that session. A turn of a chat (a message of the person up to the next one) gets its share
in the same way (`chat_turns`). Coconut keeps no copy: each read comes from `state.db`, opened read-only.

A turn that a runner runs on another harness (runner.py) is not in `state.db`. At its end the runner writes one row of
TURN_USAGE with what the harness reported: the tokens, the model, and the cost when the harness gives one (an estimate).
A row without a cost gets an estimate from the price file (PRICES) when a report reads it. The reports add these rows
to the sessions of the harness. A turn is in one of the two places, never in both.
"""
from __future__ import annotations

from contextlib import closing
from datetime import date, datetime, timedelta
import json
import logging
import math
from pathlib import Path
import sqlite3
import threading
import time
import unicodedata
from urllib.parse import unquote

from .profiles import ProfileError, read_regular
from .runtimes import OWN
from .decide import MODEL_CALLS
from .team_usage import USAGE_DAYS, person_days

DEFAULT_DAYS = 30
MAX_DAYS = 90
# A read of every profile takes a moment on a large store. The app asks again when a page opens.
CACHE_SECONDS = 60
# The time between two messages counts as work when the agent wrote the later one. A longer gap is a pause, for
# example a message that a routine added to a quiet chat.
WORK_GAP_SECONDS = 30 * 60
TOKEN_FIELDS = ('input_tokens', 'output_tokens', 'cache_read_tokens', 'cache_write_tokens', 'reasoning_tokens')
# The turns of a chat that a report lists, the newest last.
TURNS = 80
COUNT_FIELDS = ('turns', 'model_calls', 'tool_calls', 'working_seconds')
# One row for each turn of the bridge that a runner ran. A NULL cost is a cost that the harness did not give. `totals`
# holds the totals of the harness session (`session`) after the turn, for a harness that reports those
# (record_turn_usage). `starter` is the member ID of the person whose message started the run, `system` for a run
# that no person started (a routine, a small model call of Coconut), and '' when it is unknown.
TURN_USAGE = '''
CREATE TABLE IF NOT EXISTS turn_usage (turn_id TEXT PRIMARY KEY, bot_id TEXT NOT NULL, chat_id TEXT NOT NULL,
    harness TEXT NOT NULL, model TEXT NOT NULL, provider TEXT NOT NULL, input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL, cache_read_tokens INTEGER NOT NULL, cache_write_tokens INTEGER NOT NULL,
    reasoning_tokens INTEGER NOT NULL, cost_usd REAL, started_at REAL NOT NULL, ended_at REAL NOT NULL, session TEXT,
    totals TEXT, starter TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS turn_usage_bot ON turn_usage (bot_id, started_at);
CREATE INDEX IF NOT EXISTS turn_usage_session ON turn_usage (harness, session) WHERE totals IS NOT NULL;
'''
LOG = logging.getLogger(__name__)
# The prices of a runner turn whose harness gave no cost, in US dollars per million tokens. The file next to this code
# is the default. A file of the same name in the data folder replaces its entries (an agent or the person edits it).
PRICES = Path(__file__).with_name('prices.json')
PRICE_NAMES = dict(input_tokens='input', output_tokens='output', cache_read_tokens='cache_read',
                   cache_write_tokens='cache_write')
_PRICES: dict = {}


def _rate(value) -> float:
    """A price of a million tokens: a number from 0 to 1,000,000. Anything else makes the file invalid."""
    rate = float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    if rate is None or not 0 <= rate <= 1_000_000:
        raise ValueError(f'Not a price: {value!r}')
    return rate


def _price_file(path: Path) -> dict:
    """The prices of each (model, provider) of a price file, read once for each change of the file. A missing file, a
    placeholder file and a file that cannot be read (a link, a special file, more than 1 MiB, a bad price) have no
    prices."""
    try:
        stat = path.stat(follow_symlinks=False)
    except OSError:
        return {}
    key, hit = (stat.st_mtime_ns, stat.st_size), _PRICES.get(path)
    if hit and hit[0] == key:
        return hit[1]
    try:
        data = json.loads(read_regular(path, path.name, 1024 * 1024, 'The price file'))
        prices = {} if data.get('placeholder') else {
            (str(entry['model']), str(entry['provider'])): dict(
                {field: _rate(entry[name]) for field, name in PRICE_NAMES.items()},
                reasoning_tokens=_rate(entry.get('reasoning', entry['output']))) for entry in data['models']}
    except (OSError, ValueError, OverflowError, KeyError, TypeError, AttributeError, ProfileError):
        LOG.warning('The price file %s cannot be read. Coconut uses the prices of the default file.', path)
        prices = {}
    _PRICES[path] = (key, prices)
    return prices


def priced(runs: list[dict], root) -> list[dict]:
    """The rows of turn_usage, each one without a cost with the cost of its tokens at the prices of today when its model
    has a price. The report marks that cost as an estimate. Coconut stores no such cost, so a new price changes the
    cost of past days too. A row without tokens (a turn that Coconut could not measure) keeps an unknown cost. The
    report of the projects keeps its answer CACHE_SECONDS, so a price edit shows there within one minute."""
    prices = {**_price_file(PRICES), **_price_file(Path(root) / PRICES.name)}
    for run in runs:
        price = prices.get((run['model'], run['provider'])) or prices.get((run['model'], '*'))
        if run['cost_usd'] is None and price and any(run[field] for field in TOKEN_FIELDS):
            run['cost_usd'] = sum(run[field] * price[field] for field in TOKEN_FIELDS) / 1_000_000
    return runs


def _columns(db, table):
    return {row[1] for row in db.execute(f'PRAGMA table_info({table})')}


def open_turn_usage(db) -> None:
    """Make TURN_USAGE, and add `starter` to the table of an older build."""
    db.executescript(TURN_USAGE)
    if 'starter' not in _columns(db, 'turn_usage'):
        db.execute("ALTER TABLE turn_usage ADD COLUMN starter TEXT NOT NULL DEFAULT ''")


def _day(timestamp):
    return datetime.fromtimestamp(timestamp).date()


def _empty_day(day):
    return dict(day=day.isoformat(), cost_usd=0.0, **{field: 0 for field in COUNT_FIELDS + TOKEN_FIELDS})


def _session_usage(db):
    """The tokens and the cost of each session, per model. The per-model table also has the calls of side tasks."""
    usage = {}
    sessions = _columns(db, 'sessions')
    if 'started_at' not in sessions:
        return usage, {}
    models = _columns(db, 'session_model_usage')
    seen = set()
    if models:
        fields = [field for field in TOKEN_FIELDS if field in models]
        cost = [name for name in ('actual_cost_usd', 'estimated_cost_usd', 'cost_status') if name in models]
        query = ('SELECT session_id, model, ' + ('billing_provider' if 'billing_provider' in models else "''")
                 + ''.join(', ' + field for field in fields + cost) + ' FROM session_model_usage')
        for row in db.execute(query):
            values = dict(zip(fields + cost, row[3:]))
            usage.setdefault(row[0], []).append(_usage_row(row[1], row[2], values))
            seen.add(row[0])
    # A session from before the per-model table has only its own totals.
    fields = [field for field in TOKEN_FIELDS if field in sessions]
    cost = [name for name in ('actual_cost_usd', 'estimated_cost_usd', 'cost_status') if name in sessions]
    provider = 'billing_provider' if 'billing_provider' in sessions else "''"
    model = 'model' if 'model' in sessions else "''"
    query = f'SELECT id, {model}, {provider}, started_at' + ''.join(', ' + field for field in fields + cost) + ' FROM sessions'
    started = {}
    for row in db.execute(query):
        started[row[0]] = row[3]
        if row[0] not in seen:
            usage.setdefault(row[0], []).append(_usage_row(row[1], row[2], dict(zip(fields + cost, row[4:]))))
    return usage, started


def _usage_row(model, provider, values):
    status, actual, estimated = values.get('cost_status'), values.get('actual_cost_usd') or 0, values.get('estimated_cost_usd')
    # The harness stores a cost of 0 for a call without a price: with the status `unknown`, or with no status (an
    # auxiliary call, or a row from before the status).
    if not actual and not estimated and status in (None, '', 'unknown'):
        estimated = None
    # The harness knows the real cost of a few providers. For the others it estimates from its price list, or knows none.
    cost, known, exact = (actual, True, True) if actual else (estimated or 0, estimated is not None, False)
    tokens = {field: int(values.get(field) or 0) for field in TOKEN_FIELDS}
    # Usage included in a plan (a sign-in subscription) has no cost for each turn: the harness stores 0 with `included`.
    plan = not cost and status == 'included'
    return dict(model=model or '', provider=provider or '', cost_usd=float(cost), cost_known=known, cost_exact=exact,
                plan=bool(plan), **tokens)


def chat_sessions(db, chat_id):
    """The sessions of one chat of Coconut, or of several chats for a list: those that the gateway started for the
    chat, and the sessions that they started in turn (subagents and compressions name their parent)."""
    columns = _columns(db, 'sessions')
    if not {'chat_id', 'source'} <= columns:
        return set()
    chat_ids = (chat_id,) if isinstance(chat_id, str) else tuple(chat_id)
    marks = ','.join('?' * len(chat_ids))
    found = {row[0] for row in db.execute(f"SELECT id FROM sessions WHERE source='coconut' AND chat_id IN ({marks})",
                                          chat_ids)} if chat_ids else set()
    if 'parent_session_id' in columns:
        frontier = set(found)
        while frontier:
            marks = ','.join('?' * len(frontier))
            children = {row[0] for row in db.execute(
                f'SELECT id FROM sessions WHERE parent_session_id IN ({marks})', tuple(frontier))} - found
            found |= children
            frontier = children
    return found


def session_chats(db):
    """The chat of each session: its own `chat_id`, or the chat of the session that started it (a subagent or a
    compression). A session of a cron run or of a terminal has no chat and maps to an empty name."""
    columns = _columns(db, 'sessions')
    if 'chat_id' not in columns:
        return {}
    parent = 'parent_session_id' if 'parent_session_id' in columns else 'NULL'
    source = 'source' if 'source' in columns else "''"
    rows = {row[0]: row[1:] for row in db.execute(f'SELECT id, chat_id, {parent}, {source} FROM sessions')}
    chats = {}
    for session_id in rows:
        current, seen = session_id, set()
        while current in rows and current not in seen:
            seen.add(current)
            chat, up, kind = rows[current]
            if chat and kind == 'coconut':
                chats[session_id] = str(chat)
                break
            current = up
        else:
            chats.setdefault(session_id, '')
    return chats


def _read_store(path, result, chat_id):
    """The sessions of the harness store at `path`, of the chats `chat_id` when it is given, and the counts of each day
    in `result`. None without a store or without the times of its messages."""
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        return None
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
        if 'timestamp' not in _columns(db, 'messages'):
            return None
        usage, started = _session_usage(db)
        chat = chat_sessions(db, chat_id) if chat_id is not None else None
        if chat is not None:
            usage = {key: rows for key, rows in usage.items() if key in chat}
        # The share of each day in the model calls of a session, and the counts of each day.
        owners = session_chats(db)
        calls, session, previous = {}, None, None
        # The turns of a chat: each message of the person starts one. Its model calls are counted per turn.
        spans, begun = {}, {}
        for session_id, role, timestamp in db.execute(
                'SELECT session_id, role, timestamp FROM messages ORDER BY session_id, timestamp, id'):
            if timestamp is None or (chat is not None and session_id not in chat):
                continue
            if chat is not None:
                begun.setdefault(session_id, timestamp)
                if role == 'user':
                    spans.setdefault(session_id, []).append(dict(started_at=timestamp, ended_at=timestamp, calls=0))
                elif spans.get(session_id) and role in ('assistant', 'tool'):
                    spans[session_id][-1]['ended_at'] = timestamp
                    spans[session_id][-1]['calls'] += role == 'assistant'
            if session_id != session:
                session, previous = session_id, None
            day = _day(timestamp)
            entry = result.get(day)
            if role == 'assistant':
                per_day = calls.setdefault(session_id, {})
                per_day[day] = per_day.get(day, 0) + 1
            if entry is not None:
                if role == 'user':
                    entry['turns'] += 1
                elif role == 'assistant':
                    entry['model_calls'] += 1
                elif role == 'tool':
                    entry['tool_calls'] += 1
                if role in ('assistant', 'tool') and previous is not None and 0 < timestamp - previous <= WORK_GAP_SECONDS:
                    entry['working_seconds'] += timestamp - previous
            previous = timestamp
    return usage, started, owners, calls, chat, spans, begun


def read_usage(path, days=DEFAULT_DAYS, now=None, chat_id=None, runs=()):
    """The usage of one profile for the last `days` days in the time of the Mac, the oldest day first. With `chat_id`,
    only the sessions of that chat count, and the report has the totals of the chat since its start in `total`. `runs`
    are the rows of turn_usage of the same chats (runs_of). A store that cannot be read raises, unless there are runs."""
    now = time.time() if now is None else now
    today = _day(now)
    window = [today - timedelta(days=offset) for offset in range(days - 1, -1, -1)]
    result = {day: _empty_day(day) for day in window}
    models, cost_known, cost_exact = {}, False, True
    rows_by = {}
    try:
        store = _read_store(path, result, chat_id)
    except (OSError, sqlite3.Error, ValueError):
        if not runs:
            raise
        store, result = None, {day: _empty_day(day) for day in window}
    if store is None and not runs:
        return _report(result, models, False, False)
    usage, started, owners, calls, chat, spans, begun = store or ({}, {}, {}, {}, None, {}, {})
    # A turn that a runner ran counts as a session of its own with one model call on the day that it started.
    for run in runs:
        key, day = 'run ' + run['turn_id'], _day(run['started_at'])
        # A runner turn is never on a plan: a cost of 0 is a price of 0, and no price is an unknown cost.
        usage[key] = [_usage_row(run['model'], run['provider'], dict(run, estimated_cost_usd=run['cost_usd'], cost_status='runner'))]
        calls[key], owners[key] = {day: 1}, run['chat_id']
        if chat_id is not None:
            spans[key] = [dict(started_at=run['started_at'], ended_at=run['ended_at'], calls=1)]
        if day in result:
            result[day]['turns'] += 1
            result[day]['model_calls'] += 1
            result[day]['working_seconds'] += max(0, run['ended_at'] - run['started_at'])
    for session_id, rows in usage.items():
        per_day = calls.get(session_id)
        if not per_day:
            # A session without a model call in the store, for example after a prune of its messages.
            if started.get(session_id) is None:
                continue
            per_day = {_day(started[session_id]): 1}
        total = sum(per_day.values())
        for day, count in per_day.items():
            entry = result.get(day)
            if entry is None:
                continue
            share = count / total
            for row in rows:
                for field in TOKEN_FIELDS:
                    entry[field] += row[field] * share
                entry['cost_usd'] += row['cost_usd'] * share
                spent = rows_by.setdefault((owners.get(session_id, ''), row['model'], day.isoformat()),
                                           dict(cost_usd=0.0, tokens=0.0, free=0.0, costs=set()))
                # How the cost of the row is known: exact, estimate, none (the harness has no price) or runner (no price in
                # the price file). A record without tokens and without a cost has no tag.
                if row['cost_usd'] or any(row[field] for field in TOKEN_FIELDS):
                    spent['costs'].add('plan' if row.get('plan') else ('exact' if row['cost_exact'] else 'estimate') if row['cost_known']
                                       else 'runner' if session_id.startswith('run ') else 'none')
                spent['cost_usd'] += row['cost_usd'] * share
                tokens = sum(row[field] for field in TOKEN_FIELDS if field != 'reasoning_tokens') * share
                spent['tokens'] += tokens
                # Tokens without a cost, for example of a sign-in plan of the harness.
                spent['free'] += 0 if row['cost_known'] and not row.get('plan') else tokens
                cost_known = cost_known or row['cost_known']
                cost_exact = cost_exact and row['cost_exact']
                model = models.setdefault((row['model'], row['provider']), dict(
                    model=row['model'], provider=row['provider'], cost_usd=0.0, **{field: 0 for field in TOKEN_FIELDS}))
                for field in TOKEN_FIELDS:
                    model[field] += row[field] * share
                model['cost_usd'] += row['cost_usd'] * share
    report = _report(result, models, cost_known, cost_known and cost_exact)
    if chat_id is not None:
        report['total'] = _total(usage)
        report['turns'] = _chat_turns(spans, usage, begun)
    report['rows'] = [dict(chat=key[0], model=key[1], day=key[2], cost_usd=round(value['cost_usd'], 4),
                           tokens=round(value['tokens']), costs=sorted(value['costs']),
                           no_cost_tokens=round(value['free']))
                      for key, value in sorted(rows_by.items()) if value['cost_usd'] > 0 or value['tokens'] >= 1]
    return report


def _chat_turns(spans, usage, begun):
    """The turns of a chat with their share of the tokens and the cost of their session: the share of the model
    calls. The model of a turn is the model that cost the session most. A session without a message of the person (a
    subagent) counts whole for the turn that was running when it began. The newest TURNS turns, oldest first."""
    result = []

    def weigh(rows, share):
        return (sum(row[field] * share for row in rows for field in TOKEN_FIELDS if field != 'reasoning_tokens'),
                sum(row['cost_usd'] for row in rows) * share)

    for session_id, listed in spans.items():
        rows = usage.get(session_id) or []
        calls = sum(span['calls'] for span in listed)
        if not rows or not calls:
            continue
        top = max(rows, key=lambda row: (row['cost_usd'], sum(row[field] for field in TOKEN_FIELDS)))
        for span in listed:
            if not span['calls']:
                continue
            tokens, cost = weigh(rows, span['calls'] / calls)
            result.append(dict(
                started_at=span['started_at'], ended_at=span['ended_at'], model=top['model'], provider=top['provider'],
                model_calls=span['calls'], tokens=tokens, cost_usd=cost,
                cost_known=any(row['cost_known'] for row in rows), cost_estimated=not all(row['cost_exact'] for row in rows)))
    result.sort(key=lambda turn: turn['started_at'])
    for session_id, rows in usage.items():
        if session_id in spans or session_id not in begun:
            continue
        running = [turn for turn in result if turn['started_at'] <= begun[session_id]]
        if running:
            tokens, cost = weigh(rows, 1)
            running[-1]['tokens'] += tokens
            running[-1]['cost_usd'] += cost
            running[-1]['cost_known'] = running[-1]['cost_known'] or any(row['cost_known'] for row in rows)
            running[-1]['cost_estimated'] = running[-1]['cost_estimated'] or not all(row['cost_exact'] for row in rows)
    for turn in result:
        turn.update(started_at=round(turn['started_at'], 3), ended_at=round(turn['ended_at'], 3),
                    tokens=round(turn['tokens']), cost_usd=round(turn['cost_usd'], 4))
    return result[-TURNS:]


def _total(usage):
    """The tokens and the cost of sessions since their start, by model and together."""
    total = dict(cost_usd=0.0, **{field: 0 for field in TOKEN_FIELDS})
    known, exact, models = False, True, {}
    for rows in usage.values():
        for row in rows:
            for field in TOKEN_FIELDS:
                total[field] += row[field]
            total['cost_usd'] += row['cost_usd']
            known, exact = known or row['cost_known'], exact and row['cost_exact']
            model = models.setdefault((row['model'], row['provider']), dict(
                model=row['model'], provider=row['provider'], cost_usd=0.0, **{field: 0 for field in TOKEN_FIELDS}))
            for field in TOKEN_FIELDS:
                model[field] += row[field]
            model['cost_usd'] += row['cost_usd']
    rows = sorted(models.values(), key=lambda model: (-model['cost_usd'], model['model']))
    total['cost_usd'] = round(total['cost_usd'], 4)
    for model in rows:
        model['cost_usd'] = round(model['cost_usd'], 4)
    return dict(total, models=[model for model in rows if model['model']], cost_known=known,
                cost_estimated=known and not exact)


def _report(result, models, cost_known, cost_exact):
    def rounded(entry):
        return {key: round(value, 4) if key == 'cost_usd' else round(value) if isinstance(value, float) else value
                for key, value in entry.items()}
    rows = sorted(models.values(), key=lambda model: (-model['cost_usd'], -model['input_tokens'] - model['output_tokens'], model['model']))
    return dict(days=[rounded(entry) for _, entry in sorted(result.items())],
                models=[rounded(model) for model in rows if model['model']],
                cost_known=cost_known, cost_estimated=cost_known and not cost_exact)


def runs_of(db, bot_id, chat_id=None, since=0.0) -> list[dict]:
    """The rows of turn_usage of an agent, or of one chat of it, that started at `since` or later."""
    query, values = 'SELECT * FROM turn_usage WHERE bot_id=? AND started_at>=?', (bot_id, since)
    if chat_id is not None:
        query, values = query + ' AND chat_id=?', values + (chat_id,)
    cursor = db.execute(query, values)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor]


def member_names(db) -> dict:
    """The name of each member ID that the spaces of this Mac show (team_names), and of each phone member (team_phones,
    only on a Mac with the phones of the members). A member ID with two names, in two spaces, gets one of them. Two
    member IDs of one person stay two."""
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN "
                                           "('team_names', 'team_phones')")}
    names = dict(db.execute('SELECT member, name FROM team_phones')) if 'team_phones' in tables else {}
    if 'team_names' in tables:
        names.update(db.execute("SELECT member, name FROM team_names WHERE kind='member'"))
    return names


def _numbers(values: dict) -> dict:
    """The tokens and the cost of a usage event of a runner (runner.py), with the same numbers for each model."""
    return dict({field: int(values.get(field) or 0) for field in TOKEN_FIELDS}, cost_usd=values.get('cost_usd'),
                models={name: _numbers(model) for name, model in (values.get('models') or {}).items()})


def _less(now: dict, before: dict) -> dict:
    """What a turn added to the totals of its session: `now` less `before`, never below zero."""
    cost, earlier = now['cost_usd'], before.get('cost_usd')
    return dict({field: max(0, now[field] - int(before.get(field) or 0)) for field in TOKEN_FIELDS},
                cost_usd=None if cost is None else max(0.0, cost - (earlier or 0)),
                models={name: _less(model, (before.get('models') or {}).get(name) or {})
                        for name, model in now['models'].items()})


# The fields of the `usage` of a `done` event of the gateway (record_gateway_usage).
# The bounds of one report: far above one turn, low enough that the sums of a report stay exact.
MAX_TOKENS, MAX_COST = 10 ** 12, 1_000_000
GATEWAY_USAGE = {'harness', 'model', 'provider', 'session', 'total', 'resumed', 'cost_usd', *TOKEN_FIELDS}


def checked_usage(data, known: set) -> dict:
    """The token counts of a usage report from outside Coconut, with only the fields `known`. Each name is null or
    has at most 200 characters, a cost is null or a number from 0 to MAX_COST, and a token count is a whole number
    from 0 to MAX_TOKENS. Raises ValueError with the reason."""
    if not isinstance(data, dict) or set(data) - known:
        raise ValueError('Send only ' + ', '.join(sorted(known)) + '.')
    tokens = {field: data.get(field, 0) for field in TOKEN_FIELDS}
    if any(isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_TOKENS
           for value in tokens.values()):
        raise ValueError(f'Each token count must be a whole number from 0 to {MAX_TOKENS:,}.')
    if any(data.get(name) is not None and not (isinstance(data[name], str) and len(data[name]) <= 200)
           for name in ('run', 'harness', 'model', 'provider', 'session')):
        raise ValueError('run, harness, model, provider and session must each be text of at most 200 characters.')
    if any(not isinstance(data.get(name, False), bool) for name in ('total', 'resumed')) or (
            data.get('total') and not data.get('session')):
        raise ValueError('total and resumed must be true or false, and total true needs a session.')
    cost = data.get('cost_usd')
    if cost is not None and (isinstance(cost, bool) or not isinstance(cost, (int, float)) or not 0 <= cost <= MAX_COST):
        raise ValueError(f'cost_usd must be a number from 0 to {MAX_COST:,}.')
    return tokens


class UsageRecord:
    """The rows of turn_usage: `record_turn_usage`, `record_gateway_usage` and `record_outside_run`. A team-only
    service (team_only.py) keeps no row for a model call of Coconut (decide.record)."""

    def record_turn_usage(self, turn_id: str, chat_id: str, harness: str, spent: dict, started_at: float,
                          ended_at: float | None = None, starter: str = '') -> bool:
        """Keep the usage of one turn that a runner or a plugin of a harness ran (runner.py, gateway_bridge.py), once
        for each turn of the bridge. A turn without tokens and without a cost writes nothing. A fault here never stops a
        turn. `starter` is the starter of the run (TURN_USAGE).

        With `total`, the harness reported the totals of its session `session`, not of the turn. The row then keeps
        those totals, and its numbers are the change since the last row of that session. A session that Coconut started
        has no earlier usage. A resumed session without such a row began before Coconut kept its usage, so what its turn
        added is unknown: the row keeps the totals as the base of the next turn and counts no tokens and no cost. A
        total below the last one (a session that lost its totals) counts zero and becomes the new base. The model of the
        turn is the model that added the most cost, then the most tokens, in the turn. True when this call wrote the row."""
        now = _numbers(spent)
        if not any(now[field] for field in TOKEN_FIELDS) and now['cost_usd'] is None:
            return False
        try:
            with self.transaction():
                # The chat of a work session is `<bot>:work:<session>` (gateway_chat.work_chat), and a chat of a space
                # is `<bot>:team:...` (team_turns.chat_id). An ID of an agent has no `:`.
                chat = self._get('bots', chat_id.split(':', 1)[0])
                bot_id, part, totals = chat.get('chat_of') or chat['id'], now, None
                if spent.get('total'):
                    totals = json.dumps(now)
                    # The base is the highest stored totals, not the newest row: the counters of a session only grow,
                    # and a turn can commit after a later turn. A turn below a stored total so counts zero. Two agents,
                    # or two chats of one agent, can have a session of one name, so the base is of this chat.
                    stored = [json.loads(row[0]) for row in self.db.execute(
                        'SELECT totals FROM turn_usage WHERE harness=? AND session=? AND bot_id=? AND chat_id=? '
                        'AND totals IS NOT NULL', (harness, spent.get('session'), bot_id, chat_id))]
                    before = (max(stored, key=lambda totals: (sum(totals[field] for field in TOKEN_FIELDS),
                                                              totals['cost_usd'] or 0)) if stored
                              else None if spent.get('resumed') else {})
                    part = _numbers({}) if before is None else _less(now, before)
                added = {name: model for name, model in part['models'].items()
                         if model['cost_usd'] or any(model[field] for field in TOKEN_FIELDS)}
                model = max(added, default=spent.get('model') or '', key=lambda name: (
                    added[name]['cost_usd'] or 0, sum(added[name][field] for field in TOKEN_FIELDS)))
                wrote = self.db.execute(
                    'INSERT OR IGNORE INTO turn_usage (turn_id, bot_id, chat_id, harness, model, provider, '
                    + ', '.join(TOKEN_FIELDS) + ', cost_usd, started_at, ended_at, session, totals, starter) VALUES ('
                    + ','.join('?' * 17) + ')',
                    (turn_id, bot_id, chat_id, harness, str(model),
                     str(spent.get('provider') or ''), *[part[field] for field in TOKEN_FIELDS],
                     None if part['cost_usd'] is None else float(part['cost_usd']), started_at,
                     time.time() if ended_at is None else ended_at,
                     spent.get('session'), totals, starter)).rowcount == 1
            if wrote:
                self.usage_wrote()
            return wrote
        except Exception:
            LOG.exception('The usage of a %s turn was not kept.', harness)
            return False

    def usage_wrote(self) -> None:
        """A row of turn_usage was written: the next report reads it, and a report that read before it stores no
        cache (_usage_state)."""
        with self.lock:
            self._usage_writes = getattr(self, '_usage_writes', 0) + 1
            self.__dict__.pop('_usage_cache', None)

    def record_gateway_usage(self, turn_id: str, chat_id: str, starter: str, data, started_at: float) -> None:
        """The `usage` of a `done` event of the gateway (gateway_bridge.GatewayBridge.event), with the fields of
        GATEWAY_USAGE, as a runner passes them to record_turn_usage. `harness` names the harness. A bad object loses
        the row, never the turn."""
        try:
            checked_usage(data, GATEWAY_USAGE)
            if not isinstance(data.get('harness'), str) or not data['harness'].strip():
                raise ValueError('Name the harness.')
        except ValueError as error:
            LOG.warning('The usage of gateway turn %s was not kept: %s', turn_id, error)
            return
        self.record_turn_usage(turn_id, chat_id, data['harness'], data, started_at, starter=starter)

    def _usage_agent(self, ref: str) -> tuple[str, str]:
        """The ID and the name of the agent that a path names: by ID, else by name, as `coconut agent` shows it (case and
        canonical form of the text do not matter). Several agents can have one name, for example a deleted one and a
        new one: the tool does not guess, it asks for the ID. An archived agent counts."""
        from .coconut_chat import NAME
        from .service_base import ServiceError

        def named(bot):
            # The Coconut agent is always called Coconut (coconut_chat.view). Here no agent is a further chat.
            return NAME if bot.get('coconut_chat') else bot['name']

        def same(text):
            return unicodedata.normalize('NFC', unicodedata.normalize('NFC', text).casefold())
        with self.lock:
            try:
                bot = self._get('bots', ref)
            except ServiceError:
                bot = None
            if bot and not (bot.get('_deleted') or bot.get('chat_of')):
                return bot['id'], named(bot)
            found = [(bot['id'], name) for bot in self._all('bots') if not bot.get('_deleted') and not bot.get('chat_of')
                     for name in [named(bot)] if same(name) == same(ref)]
        if len(found) > 1:
            raise ServiceError(409, f'More than one agent of this Mac has the name {ref}. Nothing changed. Run '
                               'coconut usage record --agent <ID> with one of these IDs: '
                               + ', '.join(agent[0] for agent in found) + '.')
        if not found:
            raise ServiceError(404, f'No agent of this Mac has the name or ID {ref}. Run '
                               + getattr(self, 'agents_command', 'coconut agent') + ' to see them.')
        return found[0]

    def record_outside_run(self, ref: str, data) -> dict:
        """`POST /v1/agents/<name or ID>/usage` (`coconut usage record`): the usage of one run that Coconut did not
        start, for example a helper `mote` that a script of the agent starts. It is a bridge: when Coconut starts helpers through
        its runner, the runner records them, and this route goes.

        The row goes through record_turn_usage, so the prices, the report and coconut_read_usage count it as any turn.
        Its chat is `<agent>:work:helper-<run>`, or `helper-<session>` with `total`, so a resumed session finds its
        base (record_turn_usage): it counts under the agent, and in no chat of the app. Its numbers are
        those of the run alone, so it keeps no `totals`, unless `total` is true: then they are the counters of the whole
        session `session`, as mote keeps them, and the row counts what they added since the last row of that session (a
        session that a script resumed). `run` is the key: the same run a second time changes nothing, and the same run
        with other numbers or another agent is a conflict. A script, not a person, starts the run, so its starter is
        `system`. A row of an earlier build keeps '', and a repeat compares no starter."""
        from .gateway_chat import WORK_CHAT
        from .service_base import ServiceError
        try:
            tokens = checked_usage(data, {'harness', 'model', 'provider', 'run', 'session', 'total', 'started_at',
                                          'ended_at', *TOKEN_FIELDS})
        except ValueError as error:
            raise ServiceError(400, str(error)) from None
        run, harness, model = (data.get(name) for name in ('run', 'harness', 'model'))
        if not all(isinstance(value, str) and value.strip() for value in (run, harness, model)):
            raise ServiceError(400, 'run, harness and model must each have 1 to 200 characters.')
        times = [data.get('started_at'), data.get('ended_at')]
        # From 2001 to a day from now: a time in milliseconds, or far ahead, would break the days of the report.
        if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
               or not 1e9 <= value <= time.time() + 86400 for value in times) or times[1] < times[0]:
            raise ServiceError(400, 'started_at and ended_at must be Unix seconds (not milliseconds), not in the '
                               'future, and the end not before the start.')
        if not any(tokens.values()):
            raise ServiceError(400, 'This run has no tokens, so there is nothing to record.')
        bot_id, agent = self._usage_agent(unquote(ref))
        turn_id = 'outside:' + run
        place = data.get('session') if data.get('total') else run
        if self.record_turn_usage(turn_id, f'{bot_id}{WORK_CHAT}helper-{place}', harness,
                                  dict(tokens, model=model, provider=data.get('provider') or '',
                                       session=data.get('session'), total=data.get('total', False)),
                                  float(times[0]), float(times[1]), starter='system'):
            return dict(recorded=True, run=run, agent=bot_id, name=agent)
        with self.lock:
            row = self.db.execute('SELECT bot_id, model, provider, started_at, ended_at, harness, session, totals, '
                                 + ', '.join(TOKEN_FIELDS) + ' FROM turn_usage WHERE turn_id=?', (turn_id,)).fetchone()
        if row is None:
            raise ServiceError(503, 'Coconut could not keep the usage of this run. Try again with the same run.')
        stored = json.loads(row[7]) if row[7] else dict(zip(TOKEN_FIELDS, row[8:]))
        if (tuple(row[:7]) != (bot_id, model, data.get('provider') or '', float(times[0]), float(times[1]), harness,
                               data.get('session')) or bool(row[7]) != bool(data.get('total'))
                or any(int(stored.get(field) or 0) != tokens[field] for field in TOKEN_FIELDS)):
            raise ServiceError(409, f'The run {run} is recorded already, with other numbers or for another agent. '
                               'Give each run its own --run.')
        return dict(recorded=False, run=run, agent=bot_id, name=agent)


class Usage(UsageRecord):
    """`GET /v1/usage`: the usage of each agent of this Mac, and of each person of its spaces."""

    def usage(self, days=DEFAULT_DAYS, now=None) -> dict:
        """The report of the agents (usage_report), and `teams`: the people of each space of this Mac with their days,
        for the leaderboard of the Usage page (team_usage.py). The person of this Mac has the sum of the agents. The
        part of the spaces reads the space store at each call, so a new entry of another member shows at once."""
        report = self.usage_report(days, now)
        own, known = person_days(report)
        teams = self.team_usage_view(own, known, report['days'], report['today']) if hasattr(self, 'team_store') else []
        return dict(report, teams=teams)

    def usage_report(self, days=DEFAULT_DAYS, now=None) -> dict:
        return self._usage_state(days, now)[0]

    def _usage_state(self, days, now=None) -> tuple[dict, list]:
        """The report, and each row of turn_usage of its days (priced), from one read of the database: a summary
        takes its harnesses and starters from the same rows as its total. They are cached together."""
        days = max(1, min(int(days), MAX_DAYS))
        current = time.time() if now is None else now
        guard = self.__dict__.setdefault('_usage_guard', threading.Lock())
        with guard:
            cached = getattr(self, '_usage_cache', None)
            if cached and cached[0] == days and now is None and current - cached[1] < CACHE_SECONDS:
                return cached[2:]
            writes = getattr(self, '_usage_writes', 0)
            # The list of the agents comes from a read view, so the read of the stores holds no service lock.
            with self._read_view() as view, view._read_transaction():
                # A project has the usage of its chats.
                every = [agent for agent in view._all('bots') if not agent.get('_deleted')]
                # The turns that a runner ran (turn_usage), from a day before the window, as a day is local time.
                bots = [dict(id=agent['id'], chats=[agent['id']] + [chat['id'] for chat in every if chat.get('chat_of') == agent['id']],
                             runs=priced(runs_of(view.db, agent['id'], since=current - (days + 1) * 86400), self.root))
                        for agent in every if not agent.get('chat_of')]
                # A model call of Coconut (the Decisions call, a chat title) is no turn of an agent. The rows of
                # each kind of call count as one agent.
                calls = {call: priced(runs_of(view.db, call, since=current - (days + 1) * 86400), self.root)
                         for call in MODEL_CALLS}
                cursor = view.db.execute('SELECT * FROM turn_usage WHERE started_at>=?', (current - (days + 1) * 86400,))
                names = [column[0] for column in cursor.description]
                rows = priced([dict(zip(names, row)) for row in cursor], self.root)
            homes = {}
            for agent in bots:
                try:
                    agent['home'] = self.profiles.home(agent)
                except ProfileError:
                    continue
                homes.setdefault(agent['home'], []).append(agent['id'])
            agents = {}
            for agent in bots:
                # An agent without a home that Coconut reads, for example one that a harness outside Coconut runs,
                # counts only its rows (TURN_USAGE). A folder is no store.
                if 'home' not in agent and not agent['runs']:
                    continue
                # Projects on one profile share its store, so each counts only the sessions of its own chats. A project
                # alone on a profile of an earlier release also counts the sessions of its routines.
                shared = 'home' in agent and len(homes[agent['home']]) > 1
                try:
                    report = read_usage(agent['home'] / 'state.db' if 'home' in agent else self.root, days, current,
                                        chat_id=agent['chats'] if shared else None, runs=agent['runs'])
                except (OSError, sqlite3.Error, ValueError):
                    # A store that the harness rewrites now shows no usage.
                    continue
                report.pop('turns', None)
                report.pop('total', None)
                agents[agent['id']] = report
            for call, runs in calls.items():
                # A folder is no store, so only the rows count.
                if runs:
                    agents[call] = {key: value for key, value in read_usage(self.root, days, current, runs=runs)
                                    .items() if key not in ('turns', 'total')}
            report = dict(days=days, today=date.fromtimestamp(current).isoformat(), agents=agents)
            with self.lock:
                if now is None and getattr(self, '_usage_writes', 0) == writes:
                    self._usage_cache = (days, current, report, rows)
            return report, rows

    def usage_summary(self, days=7) -> dict:
        """coconut_read_usage and `coconut usage read` (GET /v1/agents/usage): the spend of the last `days` days. The
        tool reads the usage and does the sums; the guide (skills/coconut/references/spend-page.md) says what a Spend
        page shows. Any agent can use it, for example to answer a question in a chat. Each row of `starters` has
        `name`: the name of the member with that ID (member_names), else None. It slices the report of the app
        (USAGE_DAYS), so it shares its cache.
        The cost of the total, an agent or a model is "exact", "estimate", "partial" (only the known part: some tokens
        have no cost, for example on a sign-in plan), "plan" or "unknown" (cost_usd None for both). `change` is the percent against the
        `days` days before, only when both periods have a cost for every token. An agent or a model under one cent and
        under 1% of the tokens has `small` true. `price_file` names the file that prices a runner
        turn without a price."""
        from .service_base import ServiceError
        try:
            days = max(1, min(int(days or 7), USAGE_DAYS // 2))
        except (TypeError, ValueError):
            raise ServiceError(400, 'days must be a whole number.') from None
        report, recorded = self._usage_state(USAGE_DAYS)
        with self._read_view() as view, view._read_transaction():
            names = {bot['id']: bot['name'] for bot in view._all('bots')}
            people = member_names(view.db)

        def status(costs):
            known, unknown = costs & {'exact', 'estimate'}, costs & {'none', 'runner', 'plan'}
            if not known and unknown:
                return 'plan' if unknown == {'plan'} else 'unknown'
            return 'partial' if unknown else 'estimate' if 'estimate' in known else 'exact'

        def change(cost, before, priced):
            return round(100 * (cost - before) / before) if before and priced else None

        agents, models, costs, free_before = [], {}, set(), 0
        for bot_id, usage in report['agents'].items():
            now, before = usage['days'][-days:], usage['days'][-2 * days:-days]
            # A runner turn whose model the harness did not name counts under "unknown model".
            rows = [dict(row, model=row['model'] or 'unknown model') for row in usage.get('rows', ())
                    if row['day'] >= before[0]['day']]
            current = [row for row in rows if row['day'] >= now[0]['day']]
            cost, turns = sum(day['cost_usd'] for day in now), sum(day['turns'] for day in now)
            earlier = sum(day['cost_usd'] for day in before)
            free = sum(row['no_cost_tokens'] for row in current)
            earlier_free = sum(row['no_cost_tokens'] for row in rows) - free
            free_before += earlier_free
            if not (cost or turns or earlier or current):
                continue
            agent = dict(agent=names.get(bot_id, bot_id), cost_usd=round(cost, 4), before_usd=round(earlier, 4),
                         change=change(cost, earlier, not free and not earlier_free), turns=turns,
                         turn_cost_usd=round(cost / turns, 4) if turns else None,
                         cost=status(set().union(*(row['costs'] for row in current))),
                         tokens=sum(row['tokens'] for row in current), no_cost_tokens=free, days=now)
            agents.append(agent)
            for row in current:
                model = models.setdefault(row['model'], dict(model=row['model'], cost_usd=0.0, tokens=0,
                                                             no_cost_tokens=0, cost=set()))
                for field in ('cost_usd', 'tokens', 'no_cost_tokens'):
                    model[field] += row[field]
                model['cost'] |= set(row['costs'])
                costs |= set(row['costs'])
        cost, before = sum(agent['cost_usd'] for agent in agents), sum(agent['before_usd'] for agent in agents)
        tokens, free = sum(agent['tokens'] for agent in agents), sum(agent['no_cost_tokens'] for agent in agents)
        runner = any('runner' in model['cost'] for model in models.values())
        for item in agents + list(models.values()):
            item['cost'] = status(item['cost']) if isinstance(item['cost'], set) else item['cost']
            if item['cost'] in ('unknown', 'plan'):
                item.update({key: None for key in ('cost_usd', 'before_usd', 'change', 'turn_cost_usd') if key in item})
            elif 'model' in item:
                item['cost_usd'] = round(item['cost_usd'], 4)

        for item in agents + list(models.values()):
            item['small'] = item['cost_usd'] is not None and item['cost_usd'] < 0.01 and item['tokens'] < tokens / 100
        listed = sorted(agents, key=lambda agent: (-(agent['cost_usd'] or 0), -agent['tokens']))
        ranked = sorted(models.values(), key=lambda model: (-(model['cost_usd'] or 0), -model['tokens']))
        daily = [dict(day=day['day'], agent=agent['agent'], cost_usd=round(day['cost_usd'], 4))
                 for agent in listed if agent['cost_usd'] is not None for day in agent['days']]
        for agent in agents:
            del agent['days']
        last = date.fromisoformat(report['today'])
        first = last - timedelta(days=days - 1)
        harnesses, starters = self._harness_usage(recorded, first, last, cost, tokens,
                                                  sum(agent['turns'] for agent in agents),
                                                  set(names) | set(MODEL_CALLS), set(report['agents']))
        return dict(
            start=first.isoformat(), end=report['today'],
            total=dict(**({'cost_usd': None, 'before_usd': None} if status(costs) in ('unknown', 'plan') else
                          {'cost_usd': round(cost, 4), 'before_usd': round(before, 4)}),
                       change=change(cost, before, not free and not free_before), turns=sum(a['turns'] for a in agents),
                       cost=status(costs), tokens=tokens, no_cost_tokens=free,
                       no_cost_share=100 * free // tokens if tokens else None),
            agents=listed, models=ranked, daily=daily, harnesses=harnesses,
            starters=[dict(by, name=people.get(by['starter'])) for by in starters],
            **({'price_file': str(Path(self.root) / PRICES.name)} if runner else {}))

    def _harness_usage(self, rows: list, first: date, last: date, cost: float, tokens: int, turns: int, agents: set,
                       counted: set) -> tuple[list, list]:
        """The spend of each harness from the day `first` to the day `last`, for usage_summary: the turns of each
        harness that a runner ran (`rows` of the report, _usage_state), with their tokens by kind, and the
        harness for the rest of the total, whose tokens the harness counts only as a total. Only the turns of the chats
        of the report count. Then the rows of the agents of the report (`counted`) by `starter` (`starter`,
        `cost_usd`, `turns`, `tokens`, `no_cost_turns`): only recorded turns, so they need not add up to the total.
        A starter whose turns have no price has `cost_usd` None."""
        since, until = (datetime.combine(day, datetime.min.time()).timestamp() for day in (first, last + timedelta(1)))
        runs = [run for run in rows if since <= run['started_at'] < until]
        found, starters = {}, {}
        for run in runs:
            if run['bot_id'] not in agents:
                continue
            spent = sum(run[field] or 0 for field in TOKEN_FIELDS if field != 'reasoning_tokens')
            if run['bot_id'] in counted:
                by = starters.setdefault(run['starter'], dict(starter=run['starter'], cost_usd=None, turns=0, tokens=0,
                                                              no_cost_turns=0))
                by['turns'], by['tokens'] = by['turns'] + 1, by['tokens'] + spent
                if run['cost_usd'] is None:
                    by['no_cost_turns'] += 1
                else:
                    by['cost_usd'] = (by['cost_usd'] or 0) + run['cost_usd']
            item = found.setdefault(run['harness'], dict(harness=run['harness'], cost_usd=0.0, turns=0, tokens=0,
                                                         no_cost_turns=0, seconds=0.0,
                                                         **{field: 0 for field in TOKEN_FIELDS}))
            item['turns'] += 1
            item['seconds'] += max(0.0, run['ended_at'] - run['started_at'])
            item['tokens'] += spent
            for field in TOKEN_FIELDS:
                item[field] += run[field] or 0
            if run['cost_usd'] is None:
                item['no_cost_turns'] += 1
            else:
                item['cost_usd'] += run['cost_usd']
        other = dict(harness=OWN, cost_usd=max(0.0, cost - sum(item['cost_usd'] for item in found.values())),
                      turns=max(0, turns - sum(item['turns'] for item in found.values())),
                      tokens=max(0, tokens - sum(item['tokens'] for item in found.values())))
        result = [other] + sorted(found.values(), key=lambda item: -item['turns'])
        for item in result:
            # A harness whose turns have no price has an unknown cost, never $0 (price_file).
            known = item['turns'] - item.get('no_cost_turns', 0)
            item['cost_usd'] = round(item['cost_usd'], 4) if known or not item['turns'] else None
            item['turn_cost_usd'] = round(item['cost_usd'] / known, 4) if known and item['cost_usd'] is not None \
                else None
            item['turn_tokens'] = round(item['tokens'] / item['turns']) if item['turns'] else None
            if 'seconds' in item:
                item['turn_seconds'] = round(item.pop('seconds') / item['turns']) if item['turns'] else None
        return ([item for item in result if item['turns'] or item['cost_usd']],
                sorted((dict(by, cost_usd=None if by['cost_usd'] is None else round(by['cost_usd'], 4))
                        for by in starters.values()), key=lambda by: (-(by['cost_usd'] or 0), -by['tokens'])))

    def chat_usage(self, bot_id, days=DEFAULT_DAYS, now=None) -> dict:
        """`GET /v1/bots/<id>/usage`: the tokens and the cost of one chat, since its start and by day. A new chat of an
        agent uses the profile of the agent, and the harness names the chat in its sessions."""
        days = max(1, min(int(days), MAX_DAYS))
        current = time.time() if now is None else now
        with self._read_view() as view, view._read_transaction():
            bot = view._get('bots', bot_id)
            agent = view._get('bots', bot['chat_of']) if bot.get('chat_of') else bot
            runs = priced(runs_of(view.db, agent['id'], bot_id), self.root)
        try:
            report = read_usage(self.profiles.home(agent) / 'state.db', days, current, chat_id=bot_id, runs=runs)
        except (OSError, sqlite3.Error, ValueError, ProfileError):
            report = _report({}, {}, False, False)
            report['total'] = _total({})
        # A chat without a store, or a store without its sessions, has nothing yet.
        report.setdefault('total', _total({}))
        report.setdefault('turns', [])
        return dict(report, bot_id=bot_id, today=date.fromtimestamp(current).isoformat())
