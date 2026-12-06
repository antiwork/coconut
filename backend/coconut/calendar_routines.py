"""Routines as files in mote's calendar format, which Coconut's clock runs on the harness of the agents, whatever it is.

Each routine is one file `<profile>/calendar/<name>.md` in the format of mote's `calendar/` folder
(https://github.com/slavingia/mote, mote/calendar.py); for an agent whose mote home is a folder of a git repository, a
file of that folder's calendar/ (mote_repo.routines_home):

    ---
    name: Morning summary       the name in the app; the file name is a fixed slug of the first name
    when: 0 9 * * 1-5           five cron fields, `every 15m` (h, d), or one time: 2026-12-01 09:00
    chat: <bot id>              the chat of the routine; without it, the first chat of the profile
    skills: a, b                optional: skills that the turn reads first
    folder: /path               optional: the working folder of the turn
    context: other-routine      optional: routines whose last result the turn gets first
    ---
    The prompt.

Coconut's clock never runs a program: each run is one turn of the agent. Coconut ignores every other key of a file, mote's
`run`, `to`, `fail`, `model` and `effort` too, and never executes one. A cheap check is a sentence of the prompt: run
the check first, and stop when it prints nothing. The model of the harness runs each routine, in the time zone of the
Mac. A one-time routine is removed when its turn starts. A paused routine is in `calendar/paused/`, which mote does
not read. The last start of a routine is its mark in
`calendar/.ran/`, or the last change of its file if that is later, as in mote: the times that the Mac missed while it
slept are one run, not many.

Known limit: a one-time time with a UTC offset becomes local time without the offset, so in the repeated hour at the
end of daylight saving time it can start an hour early.

Coconut runs a routine as a turn of its chat on the harness of the setting (NativeRoutines._start_calendar_routine):
live in the app, stoppable, and its blockers are checked and answered in the session of the chat.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import threading
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid5

FOLDER = 'calendar'
PAUSED = 'paused'
RAN = '.ran'
UNITS = {'m': 1, 'h': 60, 'd': 1440}
EVERY = re.compile(r'every\s+(\d+)\s*([mhd])\w*')
FILE_LIMIT = 1024 * 1024

_LOCK_FILE = None
_CACHE: dict = {}
_CACHE_LOCK = threading.Lock()


class CalendarError(ValueError):
    pass


# The schedule, as mote reads it (mote/calendar.py, field and following).

def _field(spec: str, low: int, high: int) -> set:
    out = set()
    for part in spec.split(','):
        span, _, step = part.partition('/')
        first, _, last = span.partition('-')
        start = low if first == '*' else int(first)
        end = high if first == '*' or (step and not last) else int(last or first)
        if not low <= start <= end <= high:
            raise ValueError(f'{part} is not in {low}-{high}')
        out.update(range(start, end + 1, int(step or 1)))
    return out


def following(when: str, after: datetime) -> datetime | None:
    """The first local time of `when` that is later than `after` (naive, local), or None. A bad `when` raises
    ValueError."""
    if m := EVERY.fullmatch(when):
        return after + timedelta(minutes=max(1, int(m[1])) * UNITS[m[2]])
    f = when.split()
    if len(f) != 5:
        at = datetime.fromisoformat(when)
        at = at.astimezone().replace(tzinfo=None) if at.tzinfo else at
        return at if at > after else None
    minute, hour, day, month, weekday = (_field(s, a, b) for s, (a, b) in
                                         zip(f, ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))))
    weekday = {d % 7 for d in weekday}

    def on(t):
        a, b = t.day in day, (t.weekday() + 1) % 7 in weekday
        return (a or b) if f[2] != '*' and f[4] != '*' else (a and b)

    t = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
    for _ in range(3000):
        if t.month not in month or not on(t):
            t = (t + timedelta(days=1)).replace(hour=0, minute=0)
        elif t.hour not in hour:
            t = (t + timedelta(hours=1)).replace(minute=0)
        elif t.minute not in minute:
            t += timedelta(minutes=1)
        else:
            return t
    return None


def one_time(when: str) -> bool:
    return bool(when) and not EVERY.fullmatch(when) and len(when.split()) != 5


# The files. Each path is checked from the profile folder down: no link, nothing outside the profile.

def parse(text: str) -> tuple[dict, str]:
    """(keys, prompt) of one file, as mote parses it."""
    m = re.match(r'---\n(.*?)\n---\n?(.*)', text, re.S)
    if not m:
        return {}, text.strip()
    pairs = (line.split(':', 1) for line in m.group(1).splitlines() if ':' in line and not line.startswith('#'))
    return {k.strip(): v.strip() for k, v in pairs}, m.group(2).strip()


def _root(profile) -> Path:
    """The folder whose calendar/ holds the routines of a profile: the mote home of the agent in a git repository once
    the routines moved there (mote_repo.routines_home), else the profile folder."""
    from .mote_repo import routines_home
    return routines_home(profile) or Path(profile)


def _folders(profile) -> tuple[Path, Path]:
    folder = _root(profile) / FOLDER
    return folder, folder / PAUSED


def _safe(path: Path, profile) -> None:
    """Refuse a path with a link in it, or outside the profile folder (profiles._safe raises ProfileError)."""
    from .profiles import _safe as safe
    safe(Path(path), Path(profile))


def _read(path: Path):
    """(keys, prompt, stat) of a file, cached by its change time and size."""
    stat = path.stat()
    key = (stat.st_mtime_ns, stat.st_size)
    with _CACHE_LOCK:
        hit = _CACHE.get(path)
        if hit and hit[0] == key:
            return hit[1], hit[2], stat
    if stat.st_size > FILE_LIMIT:
        raise CalendarError('The file is larger than 1 MiB.')
    keys, prompt = parse(path.read_text(errors='replace'))
    with _CACHE_LOCK:
        _CACHE[path] = (key, keys, prompt)
    return keys, prompt, stat


def entries(profile) -> list[dict]:
    """The routines of a profile folder: the files of `calendar/` and `calendar/paused/`. A name in both folders counts
    once, as active. A folder with a link on its way is not read."""
    from .profiles import ProfileError
    out, seen = [], set()
    for paused, base in zip((False, True), _folders(profile)):
        try:
            _safe(base, profile)
            if not base.is_dir():
                continue
            paths = sorted(path for path in base.glob('*.md') if path.is_file() and not path.is_symlink())
        except (OSError, ProfileError):
            continue
        for path in paths:
            if path.stem in seen:
                continue
            seen.add(path.stem)
            try:
                keys, prompt, stat = _read(path)
                error = None
            except (OSError, CalendarError) as problem:
                keys, prompt, stat, error = {}, '', None, f'Coconut cannot read {path}: {problem}'
            out.append(dict(stem=path.stem, path=path, paused=paused, keys=keys, prompt=prompt, stat=stat, error=error))
    return out


def find(profile, stem: str) -> dict | None:
    return next((entry for entry in entries(profile) if entry['stem'] == stem), None)


def _mark(profile, stem: str) -> Path:
    return _root(profile) / FOLDER / RAN / stem


def marked(profile, stem: str) -> float | None:
    try:
        return _mark(profile, stem).stat().st_mtime
    except OSError:
        return None


def mark(profile, stem: str, when: float) -> None:
    """Record the start of a routine at `when` (a timestamp): mote's mark of the last start."""
    path = _mark(profile, stem)
    _safe(path, profile)
    path.parent.mkdir(parents=True, exist_ok=True)
    _safe(path, profile)
    path.touch()
    os.utime(path, (when, when), follow_symlinks=False)


def last_start(profile, entry: dict, started=False) -> datetime:
    """The later of the file's change and its mark. `started` is the mark when the caller read it already."""
    times = [entry['stat'].st_mtime] if entry['stat'] else []
    started = marked(profile, entry['stem']) if started is False else started
    if started is not None:
        times.append(started)
    return datetime.fromtimestamp(max(times)) if times else datetime.now()


def local_zone() -> str:
    """The IANA name of the time zone of this Mac, else UTC."""
    if os.environ.get('TZ', '').strip(':'):
        return os.environ['TZ'].strip(':')
    target = os.path.realpath('/etc/localtime')
    return target.split('zoneinfo/', 1)[1] if 'zoneinfo/' in target else 'UTC'


def _utc(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        value = datetime.fromtimestamp(value, timezone.utc)
    elif value.tzinfo is None:
        value = value.astimezone()
    return value.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


def routine_id(bot_id: str, stem: str) -> str:
    return str(uuid5(UUID(bot_id), 'calendar:' + stem))


def names(text) -> list:
    return [name.strip() for name in str(text or '').split(',') if name.strip()]


def view(bot_id: str, profile, entry: dict, zone: str) -> dict:
    """A routine of a file, as the app shows it."""
    keys, stat = entry['keys'], entry['stat']
    when = keys.get('when', '')
    error, at, started = entry['error'], None, marked(profile, entry['stem'])
    if not error:
        try:
            at = following(when, last_start(profile, entry, started))
        except (ValueError, OverflowError) as problem:
            error = f'The schedule `{when}` of {entry["path"]} is not valid: {problem}'
    once = one_time(when)
    return dict(id=routine_id(bot_id, entry['stem']), bot_id=bot_id, name=keys.get('name') or entry['stem'],
                prompt=entry['prompt'], script=None, script_check=None, cron=when, timezone=zone,
                enabled=not entry['paused'], next_run_at=_utc(at) if at and not entry['paused'] and not error else None,
                last_run_at=_utc(started), last_task_id=None,
                created_at=_utc(getattr(stat, 'st_birthtime', stat.st_mtime)) if stat else '',
                updated_at=_utc(stat.st_mtime) if stat else '', _native_id='calendar:' + entry['stem'],
                _calendar=entry['stem'], _skills=names(keys.get('skills')),
                _folder=keys.get('folder') or None, _context=names(keys.get('context')), error=error, one_time=once,
                state='completed' if once and at is None and not error else None,
                run_at=_utc(datetime.fromisoformat(when)) if once and not error else None)


def merge(routines: list, bots: list, home_of) -> list:
    """`routines`, then the routines of the files of every agent. Several chats share one profile, and a file belongs
    to its `chat`, else to the first chat of the profile."""
    by_home: dict[str, list] = {}
    for agent in bots:
        try:
            by_home.setdefault(os.path.realpath(home_of(agent)), []).append(agent['id'])
        except Exception:
            continue
    zone, added = local_zone(), []
    for home, ids in by_home.items():
        for entry in entries(home):
            chat = entry['keys'].get('chat')
            added.append(view(chat if chat in ids else ids[0], home, entry, zone))
    return list(routines) + added


def delete(profile, stem: str) -> None:
    for path in (*(folder / f'{stem}.md' for folder in _folders(profile)), _mark(profile, stem)):
        _safe(path, profile)
        path.unlink(missing_ok=True)


def skill_file(profile, name: str) -> Path | None:
    """The SKILL.md of the skill `name` in the profile folder, at any depth of `skills/`, where the harness keeps it in a
    category, else the one of Coconut (profiles.SKILLS), as the harness prefers a local skill to an external one."""
    from .profiles import SKILLS
    from .runtimes import coconut_skills
    try:
        found = next((path for path in sorted((Path(profile) / 'skills').rglob('SKILL.md'))
                      if path.parent.name == name and not path.is_symlink()), None)
    except OSError:
        found = None
    return found or (SKILLS / name / 'SKILL.md' if name in coconut_skills() else None)


def turn_text(profile, skills: list, folder, context: list, body: str) -> tuple:
    """The text of a routine turn and its working folder. First the skills, by the absolute path of their SKILL.md
    (skill_file), which every harness can read, then the last results of the routines of `context` [(name, text)]. A
    folder that is missing leaves the turn in its default folder, and the text says so."""
    lines = []
    if skills:
        found = [f'{name} ({skill_file(profile, name) or "not found"})' for name in skills]
        lines.append('Before you start, read and follow these skills of this routine: ' + '; '.join(found) + '.')
    lines += [f'The last result of the routine {name}:\n{text}' for name, text in context]
    path = Path(folder).expanduser() if folder else None
    if path is not None and not path.is_dir():
        lines.append(f'The working folder of this routine, {path}, is missing, so this turn runs in the default '
                     'folder.')
        path = None
    return '\n\n'.join(lines + [body]), (str(path) if path else None)
