"""Work-hours schedule for push timing. Code enforces it; an agent only marks a blocker that needs attention now."""
from __future__ import annotations

from datetime import datetime, time as clock, timedelta
import re
from zoneinfo import ZoneInfo

# The window is [start, end) in the zone's local time, on the chosen ISO weekdays (1 Monday ... 7 Sunday).
# `outside` says what notifies outside the window: 'urgent' blockers at once, or 'nothing' until the window opens. A schedule
# that is not enabled has no outside: every time is work hours. Rows from before `outside` mean 'urgent'.
DEFAULT_SCHEDULE = {'enabled': True, 'start': '09:00', 'end': '18:00', 'timezone': 'America/New_York',
                    'weekdays': [1, 2, 3, 4, 5, 6, 7], 'outside': 'urgent'}
OUTSIDE = ('urgent', 'nothing')
# Older apps still send this field. It no longer has an effect.
RETIRED_FIELDS = ('honor_routine',)
# Inside work hours, the first item after a quiet period waits SETTLE seconds, so a burst from one agent run becomes one
# notification. After a notification, the phone waits INTERVAL seconds before the next one. Ten minutes keeps a busy
# day to at most six notifications an hour; a blocker that needs attention now never waits.
SETTLE = {'every': 2, 'grouped': 30}
INTERVAL = {'every': 0, 'grouped': 600}
# A device with no stored schedule has not registered with an app that knows work hours.
# It keeps the old behavior, every alert at once, until the updated app registers its window.
LEGACY_SCHEDULE = dict(DEFAULT_SCHEDULE, enabled=False)
def _minutes(value):
    match = re.fullmatch(r'([01]\d|2[0-3]):([0-5]\d)', value) if isinstance(value, str) else None
    return int(match[1]) * 60 + int(match[2]) if match else None


def _zone(name):
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_+\-]+(/[A-Za-z0-9_+\-]+)*', name):
        return None
    try:
        return ZoneInfo(name)
    except (OSError, ValueError, KeyError):
        return None


def _weekdays(value):
    """Sorted unique ISO weekdays, or None. Only real integers 1...7 count; booleans do not."""
    if not isinstance(value, list) or not value or any(type(day) is not int or not 1 <= day <= 7 for day in value):
        return None
    return sorted(set(value))


def validate(data):
    """Return a complete normalized schedule, or None when the values are unusable.

    Older clients omit the fields they do not know; those take the defaults. Retired fields are dropped."""
    if not isinstance(data, dict):
        return None
    data = {key: value for key, value in data.items() if key not in RETIRED_FIELDS}
    if set(data) - set(DEFAULT_SCHEDULE):
        return None
    schedule = dict(DEFAULT_SCHEDULE, **data)
    if type(schedule['enabled']) is not bool or _zone(schedule['timezone']) is None or schedule['outside'] not in OUTSIDE:
        return None
    schedule['weekdays'] = _weekdays(schedule['weekdays'])
    start, end = _minutes(schedule['start']), _minutes(schedule['end'])
    if schedule['weekdays'] is None or start is None or end is None or start >= end:
        return None
    return schedule


def merge(current, data):
    """Apply a client's schedule over the stored one, or None when it is unusable.

    Fields the client omits keep their stored values. Turning the schedule off always works,
    even when the other draft fields are invalid."""
    if not isinstance(data, dict):
        return None
    if data.get('enabled') is False:
        return dict(current, enabled=False)
    return validate(dict(current, **data))


def stored(data):
    """A schedule read from the database, tolerant of rows written before newer fields existed."""
    return validate(data) or dict(LEGACY_SCHEDULE)


def of_device(db, device_id):
    """The legacy schedule for every device: every time is work hours. A schedule that an older app saved in
    `push_schedules` no longer counts: the phone's own settings manage notifications (the owner, 2026-12-09), and the
    app has no screen that changes the work hours. The rows stay, and a PUT /v1/device/push of an older app still
    writes one, to no effect."""
    return dict(LEGACY_SCHEDULE)


def registered(current, data):
    """The schedule that a PUT /v1/device/push body sets over `current` (`schedule` and `outside_work_hours`), None
    when it sets none, or 400. Apps before the Outside work hours choice do not send it, and Macs before it ignore it, so
    it is not in the schedule."""
    from .service_base import ServiceError
    schedule = data.get('schedule')
    if schedule is not None:
        schedule = merge(current, schedule)
        if schedule is None:
            raise ServiceError(400, 'Supply start before end as HH:MM, an IANA timezone, at least one weekday from 1 to 7, and true or false for enabled.')
    outside = data.get('outside_work_hours')
    if outside is not None:
        if outside not in OUTSIDE:
            raise ServiceError(400, 'Supply urgent or nothing for outside_work_hours.')
        schedule = dict(schedule or current, outside=outside)
    return schedule


def _local(schedule, at):
    return datetime.fromtimestamp(at, _zone(schedule['timezone']))


def holds_urgent(schedule, at):
    """Whether an urgent blocker that arrives at `at` waits for the window, because nothing notifies outside it."""
    return schedule['enabled'] and schedule['outside'] == 'nothing' and not in_window(schedule, at)


def in_window(schedule, at):
    """Half-open: the start minute is inside, the end minute is outside. Only on the chosen weekdays."""
    local = _local(schedule, at)
    if local.isoweekday() not in schedule['weekdays']:
        return False
    seconds = local.hour * 3600 + local.minute * 60 + local.second + local.microsecond / 1e6
    return _minutes(schedule['start']) * 60 <= seconds < _minutes(schedule['end']) * 60


def _starts(schedule, day, minutes):
    """Every instant on `day` at which the local clock reads the start time.

    A repeated hour yields both passes. A time skipped by spring-forward yields the instant the clock jumps past it."""
    zone = _zone(schedule['timezone'])
    wall = datetime.combine(day, clock(minutes // 60, minutes % 60))
    found = set()
    for fold in (0, 1):
        stamp = int(wall.replace(tzinfo=zone, fold=fold).timestamp())
        if datetime.fromtimestamp(stamp, zone).replace(tzinfo=None) == wall:
            found.add(stamp)
        else:
            low, high = stamp - 6 * 3600, stamp + 6 * 3600
            while high - low > 1:
                middle = (low + high) // 2
                low, high = (middle, high) if _local(schedule, middle).replace(tzinfo=None) < wall else (low, middle)
            found.add(high)
    return found


def _shifts(schedule, day):
    """Every instant on `day` at which the zone's UTC offset changes.

    A fall-back change can put the local clock inside a window that began before the repeated hour."""
    zone = _zone(schedule['timezone'])
    low = int(datetime.combine(day, clock(0)).replace(tzinfo=zone).timestamp())
    high = low + 26 * 3600
    offset = lambda stamp: datetime.fromtimestamp(stamp, zone).utcoffset()
    before = offset(low)
    if offset(high) == before:
        return set()
    while high - low > 1:
        middle = (low + high) // 2
        low, high = (middle, high) if offset(middle) == before else (low, middle)
    return {high} if _local(schedule, high).date() == day else set()


def next_opening(schedule, at):
    """The first instant at or after `at` that is inside the window.

    Never earlier than `at`. A window that never opens within the search (inside a skipped hour) waits an hour.
    The search covers more than a week, so any chosen weekday is found."""
    if not schedule['enabled'] or in_window(schedule, at):
        return at
    first = _local(schedule, at).date()
    start = _minutes(schedule['start'])
    for ahead in range(9):
        day = first + timedelta(days=ahead)
        if day.isoweekday() not in schedule['weekdays']:
            continue
        openings = [stamp for stamp in _starts(schedule, day, start) | _shifts(schedule, day) if stamp >= at and in_window(schedule, stamp)]
        if openings:
            return min(openings)
    return at + 3600


def due(schedule, level, first, last, at):
    """When the items that wait for a phone may notify together, or None when they never do. Never earlier than `at`.

    `first` is when the oldest waiting item arrived and `last` is the phone's last delivered notification. Outside the
    window, everything waits for the next opening and then notifies once."""
    if level not in SETTLE:
        return None
    return next_opening(schedule, max(first + SETTLE[level], last + INTERVAL[level], at))
