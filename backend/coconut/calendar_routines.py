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
    hermes: <job id>            the Hermes job that this file came from
    moved: yes                  `--move` paused that job, and `--back` resumes it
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
live in the app, stoppable, and its cards are checked and answered in the session of the chat. A file whose Hermes job
is still active in Hermes cron runs on Hermes, not on the clock (merge), so a Mac that has not moved behaves as before.
The person moves the jobs once, with the Hermes gateway stopped (main): without a flag, the command lists what `--move`
does; `--move` writes the file of each Hermes job that maps (plan) and pauses the job; `--back` resumes those jobs and
puts their files in `paused/`.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid5

FOLDER = 'calendar'
PAUSED = 'paused'
RAN = '.ran'
UNITS = {'m': 1, 'h': 60, 'd': 1440}
EVERY = re.compile(r'every\s+(\d+)\s*([mhd])\w*')
FILE_LIMIT = 1024 * 1024
# The fields of a Hermes job that only Hermes runs. A job with one of them stays active on Hermes.
HERMES_ONLY = ('monitor_script', 'monitor_url', 'enabled_toolsets', 'base_url', 'attach_to_session')
# The days of the phrases that the app suggests ("weekdays at 8am", normalize_when), as cron weekdays.
DAYS = {'day': '*', 'daily': '*', 'weekday': '1-5', 'weekdays': '1-5', 'weekend': '0,6', 'weekends': '0,6',
        **{name: str(number) for number, names in enumerate((('sunday', 'sun'), ('monday', 'mon'), ('tuesday', 'tue'),
                                                             ('wednesday', 'wed'), ('thursday', 'thu'),
                                                             ('friday', 'fri'), ('saturday', 'sat')))
           for name in names}}
FORMS = ('Use five cron fields (0 8 * * 1-5), `every 30m` (h, d), `weekdays at 8am` (also daily, weekends, monday, '
         'mon and wed), or one date and time (2026-12-01 09:00).')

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


def normalize_when(text) -> str:
    """The schedule of the app in calendar syntax. The editor suggests Hermes's phrases: `[every] <days> [at] <time>`
    (weekdays at 8am, monday and wed 9:30pm) and `30m` for every 30 minutes. Other text stays as it is."""
    words = str(text or '').strip().lower().replace(',', ' ').split()
    if words[:1] == ['every']:
        words = words[1:]
    if len(words) == 1 and re.fullmatch(r'\d+\s*[mhd]', words[0]):
        return f'every {words[0]}'
    days = [DAYS[word] for word in words if word in DAYS]
    rest = [word for word in words if word not in DAYS and word not in ('and', 'at')]
    clock = re.fullmatch(r'(\d{1,2})(?::(\d{2}))?\s*(am|pm)?', ''.join(rest)) if days and rest else None
    if not clock:
        return str(text or '').strip()
    hour, minute = int(clock[1]) % (12 if clock[3] else 24) + (12 if clock[3] == 'pm' else 0), int(clock[2] or 0)
    if hour > 23 or minute > 59:
        raise CalendarError(FORMS)
    return f'{minute} {hour} * * {"*" if "*" in days else ",".join(dict.fromkeys(days))}'


def check_when(when) -> str:
    """`when` for a write from the app: a schedule that has a next time."""
    if not isinstance(when, str) or not when.strip() or len(when) > 160 or len(when.splitlines()) > 1:
        raise CalendarError(FORMS)
    when = when.strip()
    try:
        at = following(when, datetime.now())
    except (ValueError, OverflowError):
        raise CalendarError(FORMS) from None
    if at is None:
        raise CalendarError('This time has passed.')
    return when


# The files. Each path is checked from the profile folder down: no link, nothing outside the profile.

def parse(text: str) -> tuple[dict, str]:
    """(keys, prompt) of one file, as mote parses it."""
    m = re.match(r'---\n(.*?)\n---\n?(.*)', text, re.S)
    if not m:
        return {}, text.strip()
    pairs = (line.split(':', 1) for line in m.group(1).splitlines() if ':' in line and not line.startswith('#'))
    return {k.strip(): v.strip() for k, v in pairs}, m.group(2).strip()


def _line(value) -> str:
    """A value on one line: each line break that `parse` knows (str.splitlines) becomes a space, so no value adds a key.
    Inner spaces stay."""
    return ' '.join(str(value).splitlines()).strip()


def render(keys: dict, prompt: str, comments=()) -> str:
    lines = ['---', *(f'# {_line(comment)}' for comment in comments)]
    lines += [f'{key}: {_line(value)}' for key, value in keys.items() if value not in (None, '')]
    return '\n'.join(lines + ['---']) + '\n' + (prompt.strip() + '\n' if prompt and prompt.strip() else '')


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
    """A routine of a file, with the fields of a Hermes routine (native_routines.view)."""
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
                _calendar=entry['stem'], _hermes_job=keys.get('hermes'), _skills=names(keys.get('skills')),
                _folder=keys.get('folder') or None, _context=names(keys.get('context')), error=error, one_time=once,
                state='completed' if once and at is None and not error else None,
                run_at=_utc(datetime.fromisoformat(when)) if once and not error else None)


def merge(routines: list, bots: list, home_of) -> list:
    """The routines of every bot: the Hermes jobs that have no file in the profile, then the routines of the files.
    Several chats share one profile, and a file belongs to its `chat`, else to the first chat of the profile (as
    native_routines.worker). A file whose Hermes job is still active runs on Hermes: the job shows, and the file is no
    routine of the clock. So a Mac that has not moved its jobs behaves as before."""
    by_home: dict[str, list] = {}
    for bot in bots:
        try:
            by_home.setdefault(os.path.realpath(home_of(bot)), []).append(bot['id'])
        except Exception:
            continue
    homes = {identity: home for home, ids in by_home.items() for identity in ids}
    active = {(homes.get(routine['bot_id']), routine.get('_native_id')) for routine in routines
              if routine.get('_job') and routine.get('enabled')}
    zone, moved, added = local_zone(), set(), []
    for home, ids in by_home.items():
        for entry in entries(home):
            job = entry['keys'].get('hermes')
            if job and (home, job) in active:
                continue
            if job:
                moved.add((home, job))
            chat = entry['keys'].get('chat')
            added.append(view(chat if chat in ids else ids[0], home, entry, zone))
    return [routine for routine in routines
            if (homes.get(routine['bot_id']), routine.get('_native_id')) not in moved] + added


def slug(name: str, taken: set) -> str:
    """A file name for `name` that no file of the folder has, also on a volume that ignores case (`taken` is lower
    case)."""
    base = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:60] or 'routine'
    stem, number = base, 2
    while stem in taken:
        stem, number = f'{base}-{number}', number + 1
    return stem


def save(profile, stem: str, keys: dict, prompt: str, paused: bool, comments=()) -> Path:
    """Write the file of a routine in its folder, and remove a copy in the other folder."""
    from .runner import write_file
    active, inactive = _folders(profile)
    folder, other = (inactive, active) if paused else (active, inactive)
    path = folder / f'{stem}.md'
    _safe(path, profile)
    write_file(path, render(keys, prompt, comments))
    _safe(other / f'{stem}.md', profile)
    (other / f'{stem}.md').unlink(missing_ok=True)
    return path


def create(profile, bot_id: str, name: str, prompt: str, when: str, enabled: bool, request: str = '') -> str:
    stem = slug(name, {entry['stem'].lower() for entry in entries(profile)})
    save(profile, stem, {'name': name, 'when': when, 'chat': bot_id, 'request': request}, prompt, not enabled)
    return stem


def update(profile, stem: str, changes: dict) -> None:
    """Change the name, prompt, schedule or pause of a routine. A change of the file restarts its count from now, and so
    does a resume, as for a new routine."""
    entry = find(profile, stem)
    if entry is None:
        raise CalendarError('This routine was removed.')
    keys = dict(entry['keys'], **{key: changes[field] for field, key in (('name', 'name'), ('cron', 'when'))
                                  if field in changes})
    prompt = changes.get('prompt', entry['prompt'])
    paused = not changes['enabled'] if 'enabled' in changes else entry['paused']
    save(profile, stem, keys, prompt, paused)


def delete(profile, stem: str) -> None:
    for path in (*(folder / f'{stem}.md' for folder in _folders(profile)), _mark(profile, stem)):
        _safe(path, profile)
        path.unlink(missing_ok=True)


def skill_file(profile, name: str) -> Path | None:
    """The SKILL.md of the skill `name` in the profile folder, at any depth of `skills/`, where Hermes keeps it in a
    category, else the one of Coconut (profiles.SKILLS), as Hermes prefers a local skill to an external one."""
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


# The move of Hermes jobs, once, by the person (main).

def own_delivery(value, profile, origin, chats) -> bool:
    """Whether every target of a Hermes `deliver` or `failure_deliver` is the agent's own Coconut chat, which a routine
    run already is: `local`, `origin` when the origin is a Coconut chat of this profile, and the Bot Chat of its own
    profile (`bot-chat` or `bot-chat:<own profile>`, Hermes cron/scheduler_delivery.parse_bot_chat_deliver_token)."""
    own_origin = (origin or {}).get('platform') == 'coconut' and str((origin or {}).get('chat_id')) in chats
    for part in (str(part).strip().lower() for part in (value if isinstance(value, list) else str(value or '').split(','))):
        if part and part not in ('local', 'bot-chat', f'bot-chat:{Path(profile).name.lower()}') and not (
                part == 'origin' and own_origin):
            return False
    return True


def job_skills(job: dict) -> list:
    skills = job.get('skills') or []
    skills = [skills] if isinstance(skills, str) else list(skills)
    return list(dict.fromkeys(str(name).strip() for name in [job.get('skill'), *skills] if str(name or '').strip()))


def hermes_when(job: dict) -> str | None:
    schedule = job.get('schedule') or {}
    kind = schedule.get('kind')
    if kind == 'interval' and schedule.get('minutes'):
        return f'every {int(schedule["minutes"])}m'
    return schedule.get('expr') if kind == 'cron' else schedule.get('run_at') if kind == 'once' else None


def script_sentence(job: dict, profile, python: str) -> str:
    """The start of the prompt of a job with a script: the agent runs the script itself, as a turn. Coconut runs no
    program. The script stays where Hermes keeps it, and runs from its folder, as Hermes runs it."""
    script = Path(str(job['script'])).expanduser()
    script = script if script.is_absolute() else Path(profile) / 'scripts' / script
    interpreter = ('bash' if script.suffix.lower() in ('.sh', '.bash')
                   else str(Path(job['interpreter']).expanduser()) if job.get('interpreter') else python)
    folder = job.get('workdir') if job.get('workdir') and os.path.isdir(os.path.expanduser(job['workdir'])) else None
    command = f'`{shlex.join([interpreter, str(script)])}` in `{folder or script.parent}`'
    quiet = (f'{command}, before you write anything. If it prints nothing, or its last line is {{"wakeAgent": false}}, '
             'stop now and write nothing.')
    return ('Run ' + quiet + ' Otherwise report only what needs the person.' if job.get('no_agent')
            else 'First run ' + quiet + ' Otherwise use its output for this task:')


def plan(job: dict, profile, python: str, chats, stems: dict) -> dict:
    """What `--move` does with one Hermes job: `move` (with the file), `stay` (it stays active on Hermes) or `drop`.
    `stems` maps each job ID of the profile to the name of its file. `_run` checks that the routines of
    `context_from` move too."""
    name = _line(job.get('name') or 'Routine')[:160] or 'Routine'
    result = dict(job_id=job.get('id'), name=name, notes=[])
    schedule = job.get('schedule') or {}
    if job.get('state') == 'completed':
        return dict(result, action='drop', reason='a job that ran its last run')
    present = [field for field in HERMES_ONLY if job.get(field)]
    present += [f'{field} {job[field]}' for field in ('deliver', 'failure_deliver')
                if not own_delivery(job.get(field), profile, job.get('origin'), chats)]
    if (job.get('repeat') or {}).get('times') and schedule.get('kind') != 'once':
        present.append('a limit of runs')
    if present:
        return dict(result, action='stay', reason='only Hermes has ' + ', '.join(present))
    when = hermes_when(job)
    try:
        upcoming = following(when, datetime.now()) if when else None
    except (ValueError, OverflowError) as error:
        return dict(result, action='stay', reason=f'Coconut cannot read its schedule: {error}')
    if upcoming is None:
        return dict(result, action='stay' if not when else 'drop', reason='no next run')
    comments = []
    if job.get('model') or job.get('provider'):
        comments.append(f'On Hermes this routine used the model {job.get("model") or job.get("provider")}. Here the '
                        'model of the harness runs it.')
        result['notes'].append('model dropped')
    prompt = '' if job.get('no_agent') else str(job.get('prompt') or '')
    if job.get('script'):
        prompt = script_sentence(job, profile, python) + ('\n\n' + prompt if prompt else '')
        result['notes'].append('script run by the agent')
    context = job.get('context_from') or []
    context = [job.get('id') if str(source).strip().lower() == 'self' else source
               for source in ([context] if isinstance(context, str) else context)]
    keys = {'name': name, 'when': when, 'chat': str((job.get('origin') or {}).get('chat_id') or ''),
            'skills': ', '.join(job_skills(job)), 'folder': job.get('workdir') or '',
            'context': ', '.join(stems.get(identity, '') for identity in context), 'hermes': job.get('id')}
    paused = not (job.get('enabled', True) and not job.get('paused_at'))
    return dict(result, action='move', stem=stems[job.get('id')], keys=keys, prompt=prompt, paused=paused,
                comments=comments, context=context)


HERMES = """import json, sys
from datetime import datetime, timezone
sys.path.insert(1, sys.argv[1])
from hermes_constants import set_hermes_home_override
set_hermes_home_override(sys.argv[2])
from cron import jobs
result = {}
for identity in json.loads(sys.argv[4]):
    try:
        if sys.argv[3] == 'pause':
            jobs.pause_job(identity)
            result[identity] = 'paused'
            continue
        job = next(j for j in jobs.list_jobs(include_disabled=True) if j['id'] == identity)
        upcoming = jobs.compute_next_run(job['schedule'])
        if not upcoming or datetime.fromisoformat(upcoming).astimezone(timezone.utc) <= datetime.now(timezone.utc):
            result[identity] = 'no future run; it stays disabled'
            continue
        # One write: enabled with a future next run, so no time that the calendar ran runs again.
        jobs.update_job(identity, {'enabled': True, 'state': 'scheduled', 'paused_at': None, 'paused_reason': None,
                                   'next_run_at': upcoming})
        result[identity] = 'resumed'
    except Exception as error:
        result[identity] = f'FAILED {type(error).__name__}: {error}'
print(json.dumps(result))
"""


def _hermes(hermes: dict, home: str, action: str, ids: list) -> dict:
    """Pause or resume Hermes jobs of a profile with Hermes's own cron calls. Return {job id: what happened}."""
    if not ids:
        return {}
    from .hermes_runtime import NO_LAZY_INSTALLS
    try:
        result = subprocess.run([hermes['python'], '-c', HERMES, hermes['root'], home, action, json.dumps(ids)],
                                capture_output=True, text=True, timeout=300,
                                env=dict(os.environ, HERMES_HOME=home, **NO_LAZY_INSTALLS))
        return json.loads(result.stdout.strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError) as error:
        return {identity: f'FAILED Hermes did not answer: {error}' for identity in ids}


def _back(hermes: dict, home: str) -> list:
    """`--back` for one profile. Each moved file goes to `paused/` first, so the clock stops it before Hermes can run
    its job, and keeps `moved` until Hermes confirms. A one-time routine that the calendar ran keeps its job disabled."""
    lines, resume = [], []
    for entry in entries(home):
        keys = entry['keys']
        if not keys.get('hermes'):
            lines.append(f'  stays {entry["stem"]}: a calendar file, not in Hermes')
        elif keys.get('moved'):
            save(home, entry['stem'], keys, entry['prompt'], True)
            when = keys.get('when', '')
            if one_time(when) and (marked(home, entry['stem']) is not None or following(when, datetime.now()) is None):
                save(home, entry['stem'], {k: v for k, v in keys.items() if k != 'moved'}, entry['prompt'], True)
                lines.append(f'  back  {entry["stem"]}: a one-time routine that ran or passed; its job stays disabled')
            else:
                resume.append(entry)
    done = _hermes(hermes, home, 'resume', [entry['keys']['hermes'] for entry in resume])
    for entry in resume:
        outcome = done.get(entry['keys']['hermes'], 'FAILED')
        if not outcome.startswith('FAILED'):
            save(home, entry['stem'], {k: v for k, v in entry['keys'].items() if k != 'moved'}, entry['prompt'], True)
        lines.append(f'  back  {entry["stem"]}: {outcome}')
    return lines


def run(data_dir, action=None) -> str:
    try:
        return _run(data_dir, action)
    finally:
        if _LOCK_FILE is not None:
            _LOCK_FILE.close()  # the lock of the service goes with it


def _run(data_dir, action=None) -> str:
    """The move of every agent's Hermes jobs, read from the store and each profile's cron/jobs.json. Without `action`,
    list what `--move` does. `--move` and `--back` refuse while a Hermes gateway runs for a profile (Hermes's identity
    check of its process, else its pid file and a live process: gateway_chat.live_gateway_pid), so no gateway runs a job
    during the move. `move`: for each job that maps, write its file and pause the job; a rerun finishes a half move.
    `back`: enable each job that `--move` paused, with a future next run, and put its file in `paused/`."""
    from . import hermes_runtime, profile_registry
    from .gateway_chat import live_gateway_pid
    rows = profile_registry._query(Path(data_dir).expanduser(),
                                   "SELECT name, home, bot_id FROM profiles WHERE state!='removed' ORDER BY rowid")
    profiles: dict = {}
    for name, home, bot_id in rows:
        profiles.setdefault(os.path.realpath(home), (name, set()))[1].add(bot_id)
    hermes = {'python': '<Hermes python>'}
    if action:
        # The lock of the service (service_base.take_data_folder) stays taken for the whole command, so the service,
        # which can start a gateway again, cannot start meanwhile.
        global _LOCK_FILE
        _LOCK_FILE = open(Path(data_dir).expanduser() / 'service.lock', 'a')
        try:
            fcntl.flock(_LOCK_FILE.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return ('Quit Coconut on this Mac first (its service runs for this data folder), and stop the Hermes gateway '
                    'with `hermes gateway stop`. Run this again, then open Coconut.')
        hermes = hermes_runtime.status(data_dir)
        if hermes.get('status') != 'ok':
            return f'Hermes is not ready: {hermes.get("reason")}'
        running = [home for home in [*profiles, hermes.get('home')] if home and live_gateway_pid(home)]
        if running:
            return ('Stop the Hermes gateway first with `hermes gateway stop`. It runs for ' + ', '.join(running)
                    + '.')
    lines = []
    for home, (name, chats) in profiles.items():
        if action == 'back':
            lines += [f'{name} ({home}):', *_back(hermes, home)]
            continue
        path = Path(home) / 'cron' / 'jobs.json'
        try:
            data = json.loads(path.read_text()) if path.is_file() else {'jobs': []}
        except (OSError, ValueError) as error:
            lines.append(f'{name}: cannot read {path}: {error}')
            continue
        jobs = [job for job in (data.get('jobs', []) if isinstance(data, dict) else data) if isinstance(job, dict)]
        lines.append(f'{name} ({home}): {len(jobs)} Hermes jobs')
        existing = entries(home)
        files = {entry['keys']['hermes']: entry for entry in existing if entry['keys'].get('hermes')}
        stems, taken = {}, {entry['stem'].lower() for entry in existing}
        for job in jobs:
            stems[job.get('id')] = files[job['id']]['stem'] if job.get('id') in files else slug(job.get('name') or '', taken)
            taken.add(stems[job.get('id')])
        steps = {job.get('id'): plan(job, home, hermes['python'], chats, stems) for job in jobs}
        changed = True
        while changed:  # a routine with context moves only when each of its sources moves
            changed = False
            for step in steps.values():
                if step['action'] == 'move' and any(steps.get(source, {}).get('action') != 'move'
                                                    for source in step['context']):
                    step.update(action='stay', reason='context_from a job that does not move')
                    changed = True
        pause = {}
        for job in jobs:
            step = steps[job.get('id')]
            if step['action'] != 'move':
                lines.append(f'  {step["action"]:5} {step["name"]}: {step["reason"]}')
                continue
            keys = step['keys']
            detail = '; '.join([f'{key}: {keys[key]}' for key in ('skills', 'folder', 'context') if keys.get(key)]
                               + step['notes'])
            if not action and step['paused'] and files.get(job['id'], {}).get('keys', {}).get('moved'):
                folder = 'paused/' * files[job['id']]['paused']
                lines.append(f'  moved {step["name"]}: calendar/{folder}{step["stem"]}.md')
                continue
            if action == 'move' and step['paused'] and job['id'] in files:
                lines.append(f'  skip  {step["name"]}: paused in Hermes, and its file exists')
                continue
            if action == 'move':
                # An active job is the truth: its file is written again, also after a half move or a --back.
                save(home, step['stem'], dict(keys, moved='' if step['paused'] else 'yes'), step['prompt'],
                     step['paused'], step['comments'])
                if not step['paused']:
                    pause[job['id']] = step['stem']
            lines.append(f'  move  {step["name"]}: -> calendar/{"paused/" if step["paused"] else ""}{step["stem"]}.md'
                         + (f'; {detail}' if detail else ''))
        for identity, outcome in _hermes(hermes, home, 'pause', list(pause)).items():
            if outcome.startswith('FAILED'):
                # The job stays active on Hermes, so its file does not run (merge). A rerun tries the pause again.
                lines.append(f'  {outcome}: {pause[identity]} stays on Hermes')
    return '\n'.join(lines) or 'No profiles.'


def main(arguments=None) -> int:
    parser = argparse.ArgumentParser(prog='python -m coconut.calendar_routines',
                                     description="Move the Hermes routines of every agent to Coconut's calendar files "
                                                 'and back, with the Hermes gateway stopped. Without a flag, list what '
                                                 '--move does.')
    parser.add_argument('--data-dir', required=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--move', action='store_const', const='move', dest='action')
    group.add_argument('--back', action='store_const', const='back', dest='action')
    args = parser.parse_args(arguments)
    print(run(args.data_dir, args.action))
    return 0


if __name__ == '__main__':
    sys.exit(main())
