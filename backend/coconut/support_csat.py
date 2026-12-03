"""How Support's customers felt, on the Support dashboard instead of in a message.

Gumclaw's CSAT lane (the `csat` cron of the Mac) measures every closed conversation of the support mailbox and keeps
one row per day in the Mac's agent folder, and writes the day's read of that measurement beside it. This reads both,
so the dashboard shows the score, its move and the reasons, and the person asks for the work from the same page.

    GET /v1/support/csat

Nothing is measured twice here: the score of a day is the row the lane wrote, and this only places its numbers (the
move against yesterday, the week and the month, the fourteen days of the sparkline, the low and the high). The digest
is what the lane wrote in words: a headline, the reasons with their counts, and the notes.

Only Gumclaw's Mac has the two files, so every other Mac of the team reads Gumclaw's copy of them instead: a team page
(PAGE_KEY) that dashboards/coconut-pages.py of antiwork/gumroad-private saves at each publish, with the newest days of the
history and the digest. The answer from the copy has `source` "gumclaw". The Library does not list the page
(TeamStore.library), and a Mac with neither the files nor the page answers with no measured day.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime
from pathlib import Path


# The two files of the CSAT lane, in the agent folder of the Mac.
HISTORY = 'cache/csat_sentiment_history.json'
DIGEST = 'cache/csat_digest.json'
# The key of the team page of Gumclaw's copy of the two files (see the top of this file).
PAGE_KEY = 'support-csat-copy'
# The copy is the JSON of a fenced block of the page: the history by day, as the file holds it, and the digest or null.
COPY = re.compile(r'```json\n(.*)\n```', re.S)
# The days of the sparkline and of the low and the high.
SERIES_DAYS = 14
# A history row older than this many days makes the dashboard say how old it is instead of calling it today.
STALE_DAYS = 1


def _home() -> Path:
    # The CSAT lane of Gumclaw still writes its files in this folder.
    return Path(os.environ.get('HERMES_HOME') or Path.home() / '.hermes').expanduser()


def history_path() -> Path:
    return Path(os.environ.get('COCONUT_CSAT_HISTORY') or _home() / HISTORY).expanduser()


def digest_path() -> Path:
    return Path(os.environ.get('COCONUT_CSAT_DIGEST') or _home() / DIGEST).expanduser()


def _read(path: Path, default):
    try:
        with open(path, encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def _day(value):
    """The date of a history key or of a digest, as a day, or None."""
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _round(value):
    return None if value is None else round(value, 1)


def rows(history=None) -> list:
    """The days that the lane measured, oldest first: a row with a date and a score."""
    raw = history if history is not None else _read(history_path(), {})
    if not isinstance(raw, dict):
        return []
    out = []
    for key, row in raw.items():
        if not isinstance(row, dict):
            continue
        when = _day(row.get('date') or key)
        score = _number(row.get('csat_score'))
        if when is None or score is None:
            continue
        out.append(dict(row, date=when.isoformat(), csat_score=score))
    return sorted(out, key=lambda row: row['date'])


GRADES = ('amazing', 'great', 'good', 'bad')


def _today(row) -> dict:
    counts = row.get('counts') if isinstance(row.get('counts'), dict) else {}
    pcts = row.get('pcts') if isinstance(row.get('pcts'), dict) else {}
    # A grade without a share is left out rather than sent as null: the app reads the four as numbers.
    shares = {}
    for name in GRADES:
        share = _round(_number(pcts.get(name)))
        if share is not None:
            shares[name] = share
    return dict(date=row['date'],
                score=_round(row['csat_score']),
                happy_pct=_round(_number(row.get('happy_pct'))),
                classified=int(_number(row.get('classified_interactions')) or 0),
                counts={name: int(_number(counts.get(name)) or 0) for name in GRADES},
                pcts=shares,
                generated_at=row.get('generated_at'))


def _average(days: list):
    return sum(day['csat_score'] for day in days) / len(days) if days else None


def _digest(written=None, as_of=None) -> dict | None:
    """The read that the lane wrote in words, or None when it wrote none."""
    raw = written if written is not None else _read(digest_path(), {})
    if not isinstance(raw, dict) or not isinstance(raw.get('headline'), str):
        return None
    drivers = []
    for item in raw.get('drivers') or []:
        if isinstance(item, dict) and isinstance(item.get('name'), str) and item.get('name').strip():
            drivers.append(dict(name=item['name'].strip()[:60], count=int(_number(item.get('count')) or 0)))
    body = raw.get('body') if isinstance(raw.get('body'), str) else ''
    weekly = raw.get('weekly') if isinstance(raw.get('weekly'), str) else ''
    monthly = raw.get('monthly') if isinstance(raw.get('monthly'), str) else ''
    written_at = raw.get('written_at') if isinstance(raw.get('written_at'), str) else None
    return dict(date=raw.get('date') if isinstance(raw.get('date'), str) else None,
                headline=str(raw['headline']).strip()[:200],
                body=body.strip()[:4000],
                drivers=drivers[:5],
                weekly=weekly.strip()[:2000] or None,
                monthly=monthly.strip()[:2000] or None,
                written_at=written_at)


def csat(history=None, written=None, today=None) -> dict:
    """The mood of Support's customers: the newest measured day, its move, the series and the lane's own read.

    `history` and `written` replace the two files, and `today` the day of the Mac, for a check by hand.
    """
    days = rows(history)
    now = today or date.today()
    as_of = days[-1]['date'] if days else None
    series = [dict(date=day['date'], score=_round(day['csat_score'])) for day in days[-SERIES_DAYS:]]
    block = None
    moves = dict(yesterday=None, week=None, month=None)
    span = dict(days=SERIES_DAYS, low=None, low_date=None, high=None, high_date=None)
    if days:
        score = days[-1]['csat_score']
        block = _today(days[-1])
        if len(days) >= 2:
            moves['yesterday'] = _round(score - days[-2]['csat_score'])
        week = _average([day for day in days[-8:-1]])
        if week is not None:
            moves['week'] = _round(score - week)
        month = _average([day for day in days[-31:-1]])
        if month is not None:
            moves['month'] = _round(score - month)
        window = days[-SERIES_DAYS:]
        lowest = min(window, key=lambda day: day['csat_score'])
        highest = max(window, key=lambda day: day['csat_score'])
        span.update(days=len(window), low=_round(lowest['csat_score']), low_date=lowest['date'],
                    high=_round(highest['csat_score']), high_date=highest['date'])
    age = None
    measured = _day(as_of) if as_of else None
    if measured is not None:
        age = (now - measured).days
    return dict(as_of=as_of,
                fresh=age is not None and age <= STALE_DAYS,
                age_days=age,
                today=block,
                deltas=moves,
                series=series,
                range=span,
                digest=_digest(written, as_of) if written is not None else _digest(),
                read_at=datetime.now().astimezone().isoformat(timespec='seconds'))


def shared(root) -> tuple[dict, dict] | None:
    """Gumclaw's copy of the two files (see the top of this file): the history by day and the digest, or None when no
    team of this Mac has the page or the page holds no copy. The newest valid page of an active team has it, from any
    bot: the room's members are trusted as the Library trusts them."""
    import contextlib
    import sqlite3
    from .service_base import now
    from .team_store import TeamStore
    try:
        with contextlib.closing(sqlite3.connect((Path(root) / 'coconut.sqlite3').as_uri() + '?mode=ro', uri=True)) as db:
            store = TeamStore(db)
            row = store.keyed_page(PAGE_KEY, now())
            content = store.content(row['room'], row['entry']) if row else ''
    except sqlite3.Error:
        return None
    found = COPY.search(content or '')
    try:
        data = json.loads(found.group(1)) if found else None
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get('history'), dict):
        return None
    # A copy without a digest has none: an empty one, so that `csat` never reads the digest file of this Mac instead.
    return data['history'], data['digest'] if isinstance(data.get('digest'), dict) else {}


def read(root=None, today=None) -> dict:
    """GET /v1/support/csat: the two files when the lane runs on this Mac, else Gumclaw's copy of them, else no measured
    day. `root` is the data folder of the service, which holds the team pages."""
    if root is not None and not history_path().exists():
        copy = shared(root)
        if copy is not None:
            return dict(csat(*copy, today=today), source='gumclaw')
    return csat(today=today)
