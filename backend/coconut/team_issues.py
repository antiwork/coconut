"""The GitHub issues of a member of a phone: the inbox (docs/issues.md).

An agent that waits on a person opens a GitHub issue, or assigns a pull request. The phone of the member shows those
items as they are on GitHub: title, body, task list, labels, comments. Coconut keeps no copy of its own and no word of
its own for them: an item is an issue or a pull request, a choice is a checkbox of its task list, an answer is a
comment, and a finished item is closed.

The setting is the file `issues.json` of the data folder. It names, for a space and a member, one GitHub search:

    {"<name of the space>": {"<name of the member>": "repo:<owner>/<repo> is:open assignee:<login>"}}

No repository and no login is in the code. Without the file, or without a line for the member, the member has no inbox
and nothing of this module runs. The search is the search of github.com, so the operator tries it there first.

The Mac reads GitHub with its own `gh` (the login of `gh auth status`), never with a token of the phone:

- `issues(key, search)` gives the items of the last read, at once. It never waits for GitHub.
- One thread reads the search of each member that asked in the last WATCH seconds, every EVERY seconds, with APART
  seconds between two searches. When the list
  of a member changed, it calls `tell`, and the long poll of the phone ends (TeamPhones._phone_updates).
- `comments(...)` reads the comments of one item of the member's list. An item that is not in the list is refused,
  so a phone reads only what its own search gives.

This module only reads. A fault of `gh` (not signed in, the limit, no network) keeps the last list and is in `fault`,
which the app shows in place of an empty inbox.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from .service_base import ServiceError

SETTING = 'issues.json'
EVERY = 60  # seconds between two reads of one search: the search of GitHub takes 30 reads a minute
APART = 3  # seconds between two searches of any members: at most 20 a minute, under the limit of GitHub
WATCH = 15 * 60  # a member whose phone did not ask for this long is not read
LIMIT = 50  # items of one inbox
BODY = 20000  # characters of one body or comment that go to the phone
TASK = re.compile(r'^(\s*)[-*+] \[([ xX])\] (.*)$')
ITEM = re.compile(r'https://api\.github\.com/repos/([^/]+/[^/]+)$')
PATHS = ('~/.local/bin/gh', '/opt/homebrew/bin/gh', '/usr/local/bin/gh')


def gh_path() -> str | None:
    """The `gh` of the operator: the one of PATH, else a usual place (the service of launchd has a short PATH)."""
    found = shutil.which('gh')
    if found:
        return found
    return next((path for path in map(os.path.expanduser, PATHS) if os.access(path, os.X_OK)), None)


def gh(*args: str) -> str:
    """One read of GitHub. Tests replace it."""
    path = gh_path()
    if not path:
        raise RuntimeError('This Mac has no gh. Install the GitHub CLI and run gh auth login.')
    done = subprocess.run([path, *args], capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise RuntimeError((done.stderr.strip() or 'gh failed.')[:300])
    return done.stdout


def searches(root) -> dict[str, dict[str, str]]:
    """The setting: {space name, lower case: {member name, lower case: search}}. A file that is no such JSON is no
    setting."""
    try:
        raw = json.loads((Path(root) / SETTING).read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {space.strip().lower(): {name.strip().lower(): query.strip() for name, query in members.items()
                                    if isinstance(name, str) and isinstance(query, str) and query.strip()}
            for space, members in raw.items() if isinstance(space, str) and isinstance(members, dict)}


def tasks(body: str) -> list[dict]:
    """The task list of a body: each checkbox, in order, with its number among the checkboxes, its words and whether
    it is ticked. A checkbox inside a code block is text, not a task, as on GitHub."""
    found, fenced = [], False
    for line in (body or '').splitlines():
        if line.lstrip().startswith(('```', '~~~')):
            fenced = not fenced
            continue
        match = None if fenced else TASK.match(line)
        if match:
            found.append({'index': len(found), 'text': match.group(3).strip(), 'checked': match.group(2) != ' '})
    return found


def item(raw: dict) -> dict | None:
    """One issue or pull request of a search, as the phone gets it."""
    repo = ITEM.match(raw.get('repository_url') or '')
    if not repo or not isinstance(raw.get('number'), int):
        return None
    body = (raw.get('body') or '')[:BODY]
    return {
        'id': f'{repo.group(1)}#{raw["number"]}', 'repo': repo.group(1), 'number': raw['number'],
        'url': raw.get('html_url') or '', 'pull_request': 'pull_request' in raw, 'title': raw.get('title') or '',
        'body': body, 'tasks': tasks(body), 'state': raw.get('state') or 'open',
        'labels': [label.get('name') or '' for label in raw.get('labels') or [] if isinstance(label, dict)],
        'assignees': [who.get('login') or '' for who in raw.get('assignees') or [] if isinstance(who, dict)],
        'author': (raw.get('user') or {}).get('login') or '', 'comments': raw.get('comments') or 0,
        'created_at': raw.get('created_at') or '', 'updated_at': raw.get('updated_at') or ''}


def comment(raw: dict) -> dict:
    return {'id': raw.get('id'), 'author': (raw.get('user') or {}).get('login') or '',
            'body': (raw.get('body') or '')[:BODY], 'url': raw.get('html_url') or '',
            'created_at': raw.get('created_at') or ''}


class Issues:
    """The inboxes of the members of the phones of one data folder. A key is the space and the member, as the caller
    names them. `tell(key)` is called from the reading thread when the list of the key changed."""

    def __init__(self, root, tell=None):
        self.root, self.tell = Path(root), tell
        self.lock = threading.Lock()
        self.lists: dict[tuple[str, str], dict] = {}  # {key: {search, items, fault, read, asked}}
        self.thread: threading.Thread | None = None

    def search(self, space: str, member: str) -> str:
        """The search of the setting for the names of a space and a member, or ''."""
        return searches(self.root).get(space.strip().lower(), {}).get(member.strip().lower(), '')

    def issues(self, key: tuple[str, str], search: str) -> dict | None:
        """{'items': [...], 'fault': '', 'loading': bool} of the last read, or None without a search. The first call
        of a key starts the read and gives an empty list with `loading`. A changed search starts again."""
        if not search:
            with self.lock:
                self.lists.pop(key, None)
            return None
        with self.lock:
            entry = self.lists.get(key)
            if entry is None or entry['search'] != search:
                entry = self.lists[key] = {'search': search, 'items': [], 'fault': '', 'read': 0.0}
            entry['asked'] = time.monotonic()
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._loop, name='coconut-issues', daemon=True)
                self.thread.start()
            return {'items': list(entry['items']), 'fault': entry['fault'], 'loading': not entry['read']}

    def comments(self, key: tuple[str, str], ref: str) -> list[dict]:
        """The comments of one item of the list of the key, oldest first. KeyError when the item is not in the list."""
        with self.lock:
            found = next((one for one in self.lists.get(key, {}).get('items', []) if one['id'] == ref), None)
        if found is None:
            raise KeyError(ref)
        # Each page of the comments (`--slurp` gives one list of the pages).
        pages = json.loads(gh('api', '--paginate', '--slurp',
                              f'repos/{found["repo"]}/issues/{found["number"]}/comments?per_page=100') or '[]')
        return [comment(one) for page in pages if isinstance(page, list) for one in page if isinstance(one, dict)]

    def read(self, key: tuple[str, str]) -> bool:
        """Read the search of the key once. True when the list or the fault changed."""
        with self.lock:
            query = self.lists.get(key, {}).get('search')
        if not query:
            return False
        try:
            raw = json.loads(gh('api', '-X', 'GET', 'search/issues', '-f', f'q={query}', '-f', 'sort=updated',
                                '-f', f'per_page={LIMIT}') or '{}')
            items, fault = [one for one in map(item, raw.get('items') or []) if one], ''
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
            items, fault = None, str(error)[:300] or 'GitHub did not answer.'
        with self.lock:
            entry = self.lists.get(key)
            if entry is None or entry['search'] != query:
                return False
            was = (entry['items'], entry['fault'], bool(entry['read']))
            if items is not None:
                entry['items'] = items
            entry['fault'], entry['read'] = fault, time.monotonic()
            return was != (entry['items'], entry['fault'], True)

    def _loop(self) -> None:
        while True:
            now = time.monotonic()
            with self.lock:
                for key in [key for key, entry in self.lists.items() if now - entry.get('asked', 0) > WATCH]:
                    del self.lists[key]
                due = [key for key, entry in self.lists.items() if not entry['read'] or now - entry['read'] >= EVERY]
                if not self.lists:
                    self.thread = None
                    return
            for key in due:
                if self.read(key) and self.tell:
                    try:
                        self.tell(key)
                    except Exception:  # a fault of the caller never stops the reads
                        pass
                time.sleep(APART)  # with many members each search is read less often, never faster than the limit
            time.sleep(2)


class TeamPhoneIssues:
    """The inbox routes of the phone of a member (TeamPhones.phone_request). `_phones_issues` is made with the phones."""

    def _phone_issues(self, space: str, member: str) -> dict | None:
        """The inbox of the member as `Issues.issues` gives it, or None when the setting has no search for the
        member. The caller does not hold the service lock."""
        with self.lock:
            room = self.team_store.room(space)
            name = self.db.execute('SELECT name FROM team_phones WHERE room=? AND member=?', (space, member)).fetchone()
        if room is None or name is None:
            return None
        return self._phones_issues.issues((space, member), self._phones_issues.search(room['name'], name[0]))

    def _phone_issue_comments(self, space: str, member: str, data: dict) -> dict:
        """GET /v1/issues/comments?id=<owner>/<repo>#<number>: the comments of one item of the inbox of the member."""
        ref = data.get('id')
        if not isinstance(ref, str) or self._phone_issues(space, member) is None:
            raise ServiceError(404, 'This issue is not in your inbox.')
        try:
            return {'id': ref, 'comments': self._phones_issues.comments((space, member), ref)}
        except KeyError:
            raise ServiceError(404, 'This issue is not in your inbox.')
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
            raise ServiceError(502, str(error)[:300] or 'GitHub did not answer.')
