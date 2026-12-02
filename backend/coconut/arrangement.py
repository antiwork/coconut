"""The person's layout of the app: one plain file, `layout.json`, in the folder of the Coconut agent.

The person owns the Coconut agent and its folder, so the file is theirs, and the agent can change it with its own file
tools: that is how "say it to Coconut" works (skills/coconut/references/layout.md has the format). The file was
`arrangement.json` before: while `layout.json` is missing, Coconut reads that one. A write goes to `layout.json`, and
the old file stays as it is, never moved or deleted, so an older Coconut still reads it. The routes keep their name,
and their answer is the same, byte for byte, so that an older app works with this Mac and this app with an older Mac.
The app reads it with GET /v1/arrangement and writes it whole with PUT /v1/arrangement. Coconut checks that it is a JSON object of at
most 16 KB with at most four tabs and tab names of at most ten characters; the app reads each field it knows, keeps
its default for the rest and shows a longer name (one an agent or a person wrote in the file) by its first words. No other Mac sees the file.

A Mac without these routes answers 404, and the app keeps the arrangement on the phone.
"""
from __future__ import annotations

import json
from pathlib import Path

NAME = 'layout.json'
OLD_NAME = 'arrangement.json'
LIMIT = 16 * 1024
MOST_TABS = 4
NAME_MOST = 10


def _home(bots: list[dict], profiles) -> Path:
    from .service_base import ServiceError
    coconut = next((b for b in bots if b.get('coconut_chat') and not b.get('chat_of') and not b.get('_deleted')), None)
    if coconut is None:
        raise ServiceError(409, 'This Mac has no Coconut agent to keep the arrangement.')
    return profiles.existing_home(coconut)


def read(service) -> dict:
    """GET /v1/arrangement: the file as an object, or null when there is none or it is no JSON object."""
    with service._read_view() as view:
        home = _home(view._all('bots'), service.profiles)
    # `layout.json`, else the older `arrangement.json`; a link or another odd thing named `layout.json` counts as there.
    path = home / NAME
    if not path.exists() and not path.is_symlink():
        path = home / OLD_NAME
    # Only a regular file of at most LIMIT bytes in the folder itself: no link, no pipe.
    if not path.exists() and not path.is_symlink():
        return {'arrangement': None}
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > LIMIT:
            raise ValueError(path.name)
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'arrangement': None, 'error': f'{path.name} is not a JSON object.'}
    return {'arrangement': value if isinstance(value, dict) else None}


def write(service, data: dict) -> dict:
    """PUT /v1/arrangement with `arrangement`: the whole file, written so that a reader never sees half of it."""
    from .runner import write_file
    from .service_base import ServiceError
    value = data.get('arrangement')
    text = json.dumps(value, indent=2, ensure_ascii=False) + '\n'
    if not isinstance(value, dict) or len(text.encode()) > LIMIT:
        raise ServiceError(400, f'Send the arrangement as one JSON object of at most {LIMIT // 1024} KB.')
    # The tab bar holds at most four tabs and Search, and a name of at most ten characters fits it on every iPhone.
    tabs = value.get('tabs')
    if isinstance(tabs, list):
        if len(tabs) > MOST_TABS:
            raise ServiceError(400, f'The tab bar holds at most {MOST_TABS} tabs and Search.')
        for tab in tabs:
            name = tab.get('name') if isinstance(tab, dict) else None
            if isinstance(name, str) and len(name.strip()) > NAME_MOST:
                raise ServiceError(400, f'A tab name has at most {NAME_MOST} characters: {name.strip()[:40]!r}.')
    write_file(_home(service._all('bots'), service.profiles) / NAME, text)
    return {'arrangement': value}
