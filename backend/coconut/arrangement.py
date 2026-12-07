"""The person's layout of the app: one plain file, `layout.json`, in the folder of the Coconut agent.

The person owns the Coconut agent and its folder, so the file is theirs, and the agent can change it with its own file
tools: that is how "say it to Coconut" works (skills/coconut/references/layout.md has the format). The file was
`arrangement.json` before: while `layout.json` is missing, Coconut reads that one. A write goes to `layout.json`, and
the old file stays as it is, never moved or deleted, so an older Coconut still reads it. The routes keep their name,
and their answer is the same, byte for byte, so that an older app works with this Mac and this app with an older Mac.
The app reads it with GET /v1/arrangement and writes it whole with PUT /v1/arrangement. Coconut checks that it is a JSON object of at
most 16 KB; the app reads each field it knows and keeps its default for the rest. No other Mac sees the file.

A Mac without these routes answers 404, and the app keeps the arrangement on the phone.

A phone member of a space has the same routes, with the same answers, for its own file `<data>/members/<member>/layout.json`
(team_phone_files.py). Both services use `read` and `checked`.
"""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path

NAME = 'layout.json'
OLD_NAME = 'arrangement.json'
LIMIT = 16 * 1024


def _home(agents: list[dict], profiles) -> Path:
    from .service_base import ServiceError
    coconut = next((b for b in agents if b.get('coconut_chat') and not b.get('chat_of') and not b.get('_deleted')), None)
    if coconut is None:
        raise ServiceError(409, 'This Mac has no Coconut agent to keep the arrangement.')
    return profiles.existing_home(coconut)


def read(path: Path) -> dict:
    """GET /v1/arrangement for the file at `path`: the file as an object, or null when there is none or it is no JSON
    object. Only a regular file of at most LIMIT bytes counts: a link, a folder or a pipe at `path` is an error."""
    try:
        # `open` owns the descriptor of the opener, so it closes it also when it refuses a folder.
        with open(path, 'rb', opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError(path.name)
            content = stream.read(LIMIT + 1)
        if len(content) > LIMIT:
            raise ValueError(path.name)
        value = json.loads(content.decode('utf-8'))
    except FileNotFoundError:
        return {'arrangement': None}
    except (OSError, ValueError, RecursionError):
        return {'arrangement': None, 'error': f'{path.name} is not a JSON object.'}
    return {'arrangement': value if isinstance(value, dict) else None}


def checked(data: dict) -> tuple[dict, str]:
    """The object of a PUT /v1/arrangement and the text of its file, or 400."""
    from .service_base import ServiceError
    value = data.get('arrangement')
    refused = ServiceError(400, f'Send the arrangement as one JSON object of at most {LIMIT // 1024} KB.')
    if not isinstance(value, dict):
        raise refused
    try:
        # The compact text first: the indented text of a large or deep body is many times larger.
        if len(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()) > LIMIT:
            raise refused
        text = json.dumps(value, indent=2, ensure_ascii=False) + '\n'
    except RecursionError:
        raise refused
    if len(text.encode()) > LIMIT:
        raise refused
    return value, text


def read_coconut(service) -> dict:
    """GET /v1/arrangement of the full service: `layout.json` of the Coconut agent, else the older `arrangement.json`.
    A link or another odd thing named `layout.json` counts as there."""
    with service._read_view() as view:
        home = _home(view._all('bots'), service.profiles)
    path = home / NAME
    return read(path if os.path.lexists(path) else home / OLD_NAME)


def write_coconut(service, data: dict) -> dict:
    """PUT /v1/arrangement of the full service: the whole file, written so that a reader never sees half of it."""
    from .page_files import write_file
    value, text = checked(data)
    write_file(_home(service._all('bots'), service.profiles) / NAME, text)
    return {'arrangement': value}
