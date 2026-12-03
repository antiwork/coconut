"""The to-dos of Coconut: the open issues of one GitHub repository, in three lists by label.

The person keeps every to-do of the business as an issue of antiwork/gumroad-private, which the team and the agents
work in, and nothing else: no other repository and no store of Coconut holds a to-do. Its label names its list:
`finance`, `support` or `product`, the lists of the tabs Grow, Support and Product of the iPhone, each with its own
count. An issue with two of the labels is in both lists, and an issue with none of them is a to-do of Product, the list
of the repository's issues before the split. COCONUT_TODO_REPOSITORY names another repository of the owner.

The Mac reads and writes with its GitHub login (github_access.py), so a move in Coconut is a label on GitHub, and a
change on GitHub shows at the next read. A Mac whose login cannot read the repository, or that has none, reads Gumclaw's
copy of the list instead: a team page (PAGE_PREFIX and the name of the repository) that dashboards/coconut-pages.py of
that repository shares at each publish. Nobody connects GitHub in Coconut, so the lists show on every Mac of the
team (the person, 2026-11-28). The copy is read only: its answer has `source` "gumclaw", and a move needs a GitHub login.
The Library does not list the page (TeamStore.library).

    GET   /v1/todos[?fresh=1]         the open to-dos, newest activity first, and `people`: the name of each assignee
                                      whose GitHub profile has one, which a row shows in place of the login
    PATCH /v1/todos {number, area}    moves a to-do to another list: the label of the new list replaces the old one
    PATCH /v1/todos {file, sha, reason}
                                      Mark as done (`completed`) or Won't do (`not_planned`) on the row of a blocker
                                      file (below): the answer of the person at the end of the file

The number travels in the body, so the request log keeps the route without it.

The agents of the team keep what they cannot finish as blocker files in their homes in the repository,
AGENTS/<home>/blockers/<YYYY-MM-DD>-<name>.md (blockers.py, docs/blockers.md), and those files are to-dos too
(GitHubTodos._blockers). A file that names an open issue of the repository on its line `Issue:` takes the row of that
issue, a file whose issue is closed is done, and a file without an issue is a row of Product of its own, for the person
of its line `For:`, as is a second file of one issue. While the last part of a file is the answer of a person
(blockers.answered), it waits for its agent, and so does its issue, with no row. The folders of the agents of this Mac
are left out: their files are cards of its Inbox.

An answer is a commit of the Mac's GitHub login to the file, made only while the file is the version that the person
read (`sha`). The agent finishes the work and deletes the file. Until the team moves off GitHub issues (the person,
2026-12-02: "for now until we move off GitHub issues"), the issue of the file gets the answer too, as a comment that
names its author, the agent, which wakes it. The files are the path that replaces the issues of the agents: the move
off GitHub issues deletes the issues of the list and that comment.

Coconut creates no to-do. The person removed to-do creation from Coconut (2026-11-26): "Remove todo creation from
coconut. Agent does that only as part of getting blocked on doing something". An agent files a to-do on GitHub only when
the work that it does cannot go on until someone acts (the hint of the Coconut platform, hermes_plugin/coconut, HINT),
so no route, button or sheet of Coconut makes one, and POST /v1/todos answers 410 to older builds that still have a +.
Do not add a way to create one back.
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import json
import logging
import re
import threading
import time
from urllib.parse import quote, urlencode

from . import blockers
from .business import work_repository
from .service_base import ServiceError, encoded

LOG = logging.getLogger(__name__)

AREAS = ('finance', 'support', 'product')
# An issue without the label of a list.
DEFAULT_AREA = 'product'
# The labels that a move, a decision of a review (risk_reviews) or a handoff of Support (support_handoffs) adds when the
# repository lacks them.
LABELS = {'finance': ('1A7F37', 'Coconut to-do list Grow: money, payouts, risk, tax, accounting, marketing'),
          'support': ('0969DA', 'Coconut to-do list Support: customers, sellers, privacy requests, content gaps'),
          'product': ('8250DF', 'Coconut to-do list Product: bugs, features and the app (the default)')}
# Each device reads the list on its own, every few minutes and at each start, and a write drops it.
LIST_SECONDS = 15
MAX_TODOS = 300
PAGE = 50
NUMBER = re.compile(r'[1-9][0-9]{0,9}')
# The key of the team page of Gumclaw's copy of the list is this and the name of the repository.
PAGE_PREFIX = 'todos-'
# The copy is the JSON of a fenced block of the page: the repository and its open issues as GitHub lists them, cut to
# the fields that `summary` reads.
COPY = re.compile(r'```json\n(.*)\n```', re.S)
# The answer to a device that asks Coconut for a new to-do (see the top of this file).
NO_CREATION = 'Coconut no longer creates to-dos. An agent files one on GitHub when it gets blocked.'
# The folder of the homes of the agents in the repository, each with its blocker files (see the top of this file). At
# most MAX_HOMES homes and blockers.MAX_FILES files are read, each of at most MAX_BYTES.
AGENTS = 'agents'
MAX_HOMES = 20
MAX_BYTES = 100_000
# The texts of the files by their blob, which never changes.
MAX_TEXTS = 200
PART = r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}'
FILE = re.compile(rf'{AGENTS}/{PART}/{blockers.FOLDER}/{PART}\.md')
SHA = re.compile(r'[0-9a-f]{40}(?:[0-9a-f]{24})?')
ISSUE = re.compile(r'^Issue:[ \t]*(?:https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/issues/|#)'
                   r'([1-9][0-9]{0,9})[ \t]*$', re.M | re.I)
FOR = re.compile(r'^For:[ \t]*(\S[^\n]{0,99}?)[ \t]*$', re.M | re.I)
DAY = re.compile(r'([0-9]{4}-[0-9]{2}-[0-9]{2})-')
# The answers of the hold menu of a row of a file.
ANSWERS = {'completed': blockers.UNBLOCKED, 'not_planned': blockers.WONT_DO}
CHANGED = 'The agent changed this blocker since you read it.'


def areas_of(labels) -> list[str]:
    """The lists of an issue, from its label names: each list whose label it has, else Product."""
    names = {name.lower() for name in labels}
    return [area for area in AREAS if area in names] or [DEFAULT_AREA]


def _names(issue) -> list[str]:
    return [label['name'] for label in issue.get('labels') or [] if isinstance(label, dict) and isinstance(label.get('name'), str)]


def _color(value) -> str | None:
    return value.lower() if isinstance(value, str) and re.fullmatch(r'[0-9a-fA-F]{6}', value) else None


def summary(issue: dict, login: str | None) -> dict:
    """The fields of a to-do that a row shows. `mine`: the issue is assigned to the connected account."""
    labels = [dict(name=label['name'][:50], color=_color(label.get('color')))
              for label in issue.get('labels') or [] if isinstance(label, dict) and isinstance(label.get('name'), str)]
    assignees = [person['login'] for person in issue.get('assignees') or [] if isinstance(person, dict) and isinstance(person.get('login'), str)]
    own = (login or '').lower()
    title = issue.get('title') if isinstance(issue.get('title'), str) else ''
    return dict(number=issue['number'], title=title[:1000], areas=areas_of(_names(issue)), labels=labels,
                assignees=assignees, author=(issue.get('user') or {}).get('login'),
                comments=issue.get('comments') if isinstance(issue.get('comments'), int) else 0,
                created_at=issue.get('created_at'), updated_at=issue.get('updated_at'), url=issue.get('html_url'),
                mine=bool(own) and own in (name.lower() for name in assignees))


def blocker_of(path: str, text: str, repository: str) -> dict:
    """What a row reads of a blocker file: its title (the first line), its person (`For:`), the number of its issue in
    the repository (`Issue:`), and whether its last part is the answer of a person."""
    text = text.replace('\r\n', '\n')
    lines = text.strip().splitlines()
    title = next((line.lstrip('# ').strip() for line in lines if line.strip()), '') or path.rsplit('/', 1)[-1][:-3]
    person = FOR.search(text)
    number = next((int(found.group(2)) for found in ISSUE.finditer(text)
                   if found.group(1) is None or found.group(1).lower() == repository.lower()), None)
    return dict(title=title[:1000], person=person.group(1) if person else '', number=number,
                answered=blockers.answered(text))


def repeated(text: str, who: str, answer: str) -> bool:
    """Whether a blocker ends with this answer of this person (blockers.ANSWER) already."""
    _, heading, last = text.replace('\r\n', '\n').rstrip('\n').rpartition('\n\n## Answer of ')
    return bool(heading) and re.fullmatch(re.escape(who) + r', [0-9]{4}-[0-9]{2}-[0-9]{2}\n\n' + re.escape(answer),
                                          last) is not None


def _area(data) -> str:
    area = data.get('area')
    if area not in AREAS:
        raise ServiceError(400, 'Choose Grow, Support or Ship.')
    return area


def _number(value) -> int:
    value = str(value) if isinstance(value, int) and not isinstance(value, bool) else value
    if not isinstance(value, str) or not NUMBER.fullmatch(value) or int(value) >= 2**31:
        raise ServiceError(400, 'Choose a to-do by its number.')
    return int(value)


class GitHubTodos:
    def __init__(self, business, root=None, local=None):
        self.business = business
        # The data folder of the Mac, whose database holds Gumclaw's copy of the list.
        self.root = root
        # The blocker folders of the agents of this Mac in a repository (Blockers.blocker_folders).
        self.local = local
        self.lock = threading.Lock()
        self.cache = {}
        self.texts = {}

    @property
    def repository(self) -> str:
        return f'{self.business.owner}/{work_repository()}'

    def _path(self) -> str:
        return 'repos/' + self.repository

    def login(self) -> str | None:
        return self.business.connection.account().get('login')

    def list(self, fresh: bool = False) -> dict:
        try:
            identity = hashlib.sha256(self.business._token().encode()).hexdigest()
        except ServiceError as error:
            if error.status != 409:
                raise
            return self._shared(error)
        with self.lock:
            cached = self.cache.get(identity)
            if not fresh and cached and cached[0] > time.monotonic():
                return cached[1]
        login, items, page = self.login(), [], 1
        try:
            while len(items) < MAX_TODOS:
                values = self.business._call('GET', self._path() + '/issues?' + urlencode(
                    dict(state='open', sort='updated', direction='desc', per_page=PAGE, page=page)))
                if not isinstance(values, list):
                    raise ServiceError(502, 'GitHub returned an invalid list.')
                # GitHub's list of issues has the pull requests too.
                items += [summary(issue, login) for issue in values if isinstance(issue, dict) and 'pull_request' not in issue]
                if len(values) < PAGE:
                    break
                page += 1
        except ServiceError as error:
            # GitHub refused the login (409), the login has no access to the repository (404), or its rate limit ran
            # out (403).
            if error.status not in (403, 404, 409):
                raise
            return self._shared(error, login)
        items = items[:MAX_TODOS]
        try:
            items = self._blockers(login, items)
        except ServiceError as error:
            # Without the files, the issues are the to-dos.
            LOG.warning('Coconut could not read the blocker files of %s: %s', self.repository, error)
        except Exception:
            LOG.exception('Coconut could not read the blocker files of %s.', self.repository)
        # A row names its assignee by name, as a tool for to-dos does (GitHubBusiness.names).
        names = self.business.names(person for item in items for person in item['assignees'])
        result = dict(repository=self.repository, login=login, items=items,
                      people=[dict(login=person, name=name) for person, name in sorted(names.items())])
        with self.lock:
            self.cache = {identity: (time.monotonic() + LIST_SECONDS, result)}
        return result

    def _shared(self, error: ServiceError, login: str | None = None) -> dict:
        """Gumclaw's copy of the list (see the top of this file), with the rows of a read of GitHub. Without a copy, the
        error of the read stands. The newest valid page of an active team has it, from any bot: the room's members are
        trusted as the Library trusts them."""
        import contextlib
        import sqlite3
        from .service_base import now
        from .team_store import TeamStore
        content = ''
        if self.root is not None:
            with contextlib.closing(sqlite3.connect((self.root / 'coconut.sqlite3').as_uri() + '?mode=ro', uri=True)) as db:
                store = TeamStore(db)
                row = store.keyed_page(PAGE_PREFIX + work_repository().lower(), now())
                content = store.content(row['room'], row['entry']) if row else ''
        found = COPY.search(content or '')
        try:
            data = json.loads(found.group(1)) if found else None
        except ValueError:
            data = None
        issues = data.get('issues') if isinstance(data, dict) else None
        if not isinstance(issues, list) or str(data.get('repository') or '').lower() != self.repository.lower():
            raise error
        items = [summary(issue, login) for issue in issues
                 if isinstance(issue, dict) and type(issue.get('number')) is int and 'pull_request' not in issue]
        return dict(repository=self.repository, login=login, items=items[:MAX_TODOS], source='gumclaw')

    def _blockers(self, login: str | None, items: list[dict]) -> list[dict]:
        """The to-dos with the blocker files of the agents of the team (see the top of this file): a file that names an
        open issue takes its row, and one without an issue comes first, newest first."""
        local = self.local(self.repository) if self.local else set()
        homes = [entry for entry in self._folder(AGENTS) if entry.get('type') == 'dir'][:MAX_HOMES]
        files = []
        for home in homes:
            folder = f"{home.get('path')}/{blockers.FOLDER}"
            if folder.lower() in local:
                continue
            files += [entry for entry in self._folder(folder) if entry.get('type') == 'file'
                      and isinstance(entry.get('path'), str) and FILE.fullmatch(entry['path'])
                      and entry['path'].rsplit('/', 1)[1].lower() != 'readme.md'
                      and isinstance(entry.get('sha'), str) and SHA.fullmatch(entry['sha'])
                      and type(entry.get('size')) is int and entry['size'] <= MAX_BYTES]
        numbers = {item['number']: index for index, item in enumerate(items)}
        # A list cut at MAX_TODOS can leave out an open issue.
        full = len(items) >= MAX_TODOS
        taken, answered, own, me = {}, set(), [], None
        for entry in files[:blockers.MAX_FILES]:
            found = blocker_of(entry['path'], self._text(entry['sha']), self.repository)
            fields = {'file': entry['path'], 'sha': entry['sha'], 'title': found['title'], 'for': found['person']}
            number = found['number']
            if found['answered']:
                # Its issue waits for the agent with no row, unless another file of the issue waits for the person.
                answered.add(number)
                continue
            if number is not None and number not in numbers:
                if not full:
                    # An issue that is not open is closed: the person answered there.
                    continue
                number = None
            if number is not None and number not in taken:
                taken[number] = {**items[numbers[number]], **fields}
                continue
            # A file without an issue in the list, or the second file of an issue, is a row of its own.
            if me is None:
                name = self.business.names([login]).get(login, '') if login else ''
                me = {value.lower() for value in (login, name, name.split(' ')[0]) if value}
            own.append(self._row(entry, fields, me))
        kept = [taken.get(item['number'], item) for item in items
                if item['number'] in taken or item['number'] not in answered]
        return sorted(own, key=lambda row: row['file'].rsplit('/', 1)[1], reverse=True) + kept

    def _row(self, entry: dict, fields: dict, me: set) -> dict:
        """The row of a blocker file without an issue. Its number is below zero, so it is never the number of an issue."""
        day = DAY.match(entry['path'].rsplit('/', 1)[1])
        try:
            created = datetime.date.fromisoformat(day.group(1)).isoformat() + 'T12:00:00Z' if day else None
        except ValueError:
            created = None
        return dict(number=-1 - int(hashlib.sha256(entry['path'].encode()).hexdigest()[:8], 16) % (2**31 - 1),
                    areas=[DEFAULT_AREA], labels=[], assignees=[], author=None, comments=0, created_at=created,
                    updated_at=created, url=self._url(entry['path']), mine=fields['for'].lower() in me, **fields)

    def _url(self, path: str) -> str:
        return f'https://github.com/{self.repository}/blob/HEAD/{quote(path)}'

    def _folder(self, path: str) -> list[dict]:
        """The entries of a folder of the repository, none without it."""
        try:
            entries = self.business._call('GET', self._path() + '/contents/' + quote(path))
        except ServiceError as error:
            if error.status != 404:
                raise
            return []
        return [entry for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else []

    def _text(self, sha: str) -> str:
        with self.lock:
            text = self.texts.get(sha)
        if text is None:
            blob = self.business._call('GET', self._path() + '/git/blobs/' + sha)
            content = blob.get('content') if isinstance(blob, dict) and blob.get('encoding') == 'base64' else None
            if not isinstance(content, str):
                raise ServiceError(502, 'GitHub returned an invalid file.')
            text = base64.b64decode(content).decode('utf-8', 'replace')
            with self.lock:
                if len(self.texts) >= MAX_TEXTS:
                    self.texts = {}
                self.texts[sha] = text
        return text

    def answer(self, data: dict) -> dict:
        """Mark as done or Won't do on the row of a blocker file (see the top of this file): blockers.ANSWER at the end of
        the file, a commit of the Mac's GitHub login, while the file is the version `sha` that the person read."""
        from .service_base import now
        if set(data) != {'file', 'sha', 'reason'}:
            raise ServiceError(400, 'Send the file of the to-do, the version that you read and the answer.')
        path, sha, reason = data['file'], data['sha'], data['reason']
        if not isinstance(path, str) or not FILE.fullmatch(path) or path.rsplit('/', 1)[1].lower() == 'readme.md':
            raise ServiceError(400, 'Choose the blocker file of an agent.')
        if not isinstance(sha, str) or not SHA.fullmatch(sha):
            raise ServiceError(400, 'Send the version of the file that you read.')
        if reason not in ANSWERS:
            raise ServiceError(400, "Choose Mark as done or Won't do.")
        if path.rsplit('/', 1)[0].lower() in (self.local(self.repository) if self.local else set()):
            raise ServiceError(409, 'This blocker is a card of this Mac. Answer it in the Inbox.')
        target = self._path() + '/contents/' + quote(path)
        try:
            current = self.business._call('GET', target)
        except ServiceError as error:
            if error.status != 404:
                raise
            current = None
        if not isinstance(current, dict) or current.get('type') != 'file':
            raise ServiceError(409, 'The agent removed this blocker. Nothing waits for you here.')
        try:
            if current.get('encoding') != 'base64' or not isinstance(current.get('content'), str):
                raise ValueError
            text = base64.b64decode(current['content']).decode()
        except ValueError:
            raise ServiceError(502, 'GitHub returned an invalid file.') from None
        login = self.login()
        who = (self.business.names([login]).get(login) if login else None) or login or 'The person'
        answer = ANSWERS[reason]
        if current.get('sha') == sha:
            content = text.rstrip('\n') + blockers.ANSWER.format(who=who, day=now()[:10], text=answer)
            written = self.business._call('PUT', target, dict(message=f'{path}: answer of {who} [skip ci]', sha=sha,
                                                              content=base64.b64encode(content.encode()).decode()))
            new = written.get('content') if isinstance(written, dict) else None
            version = new.get('sha') if isinstance(new, dict) else None
        elif repeated(text, who, answer):
            # A repeat: GitHub made the write but its confirmation was lost, or the row was tapped again before it went.
            # The answer stands, and the issue hears of it.
            version = current.get('sha')
        else:
            raise ServiceError(409, CHANGED)
        self.forget()
        self._tell_issue(path, text, answer, login)
        return dict(file=path, sha=version, reason=reason)

    def _tell_issue(self, path: str, text: str, answer: str, login: str | None) -> None:
        """The answer as a comment on the open issue of the file, which names the author of the issue, the agent, so it
        wakes. The answer is in the file already, so a comment that fails is only logged."""
        number = blocker_of(path, text, self.repository)['number']
        if number is None:
            return
        issue_path = self._path() + f'/issues/{number}'
        try:
            issue = self.business._call('GET', issue_path)
            if not isinstance(issue, dict) or 'pull_request' in issue or issue.get('state') != 'open':
                return
            user = issue.get('user')
            author = user.get('login') if isinstance(user, dict) else None
            mention = f'@{author} ' if isinstance(author, str) and author.lower() != (login or '').lower() else ''
            self.business._call('POST', issue_path + '/comments', dict(
                body=f'{mention}{answer}\n\nThis answer is at the end of [{path}]({self._url(path)}) too.'))
        except ServiceError as error:
            LOG.warning('Coconut wrote the answer at the end of %s, but not in issue #%s: %s', path, number, error)
        except Exception:
            LOG.exception('Coconut wrote the answer at the end of %s, but not in issue #%s.', path, number)

    def forget(self) -> None:
        with self.lock:
            self.cache = {}

    def move(self, data: dict) -> dict:
        if set(data) != {'number', 'area'}:
            raise ServiceError(400, 'Send the number of the to-do and its new list.')
        number, area = _number(data['number']), _area(data)
        path = self._path() + f'/issues/{number}'
        issue = self.business._call('GET', path)
        if not isinstance(issue, dict) or 'pull_request' in issue:
            raise ServiceError(400, 'This is a pull request, not a to-do.')
        names = _names(issue)
        others = [name for name in names if name.lower() in AREAS and name.lower() != area]
        if area not in (name.lower() for name in names):
            self.business.ensure_label(area, *LABELS[area])
            # One label at a time, so a label that someone adds meanwhile stays.
            self.business._call('POST', path + '/labels', dict(labels=[area]))
        for name in others:
            try:
                self.business._call('DELETE', path + '/labels/' + quote(name, safe=''))
            except ServiceError as error:
                if error.status != 404:
                    raise
        self.forget()
        return summary(self.business._call('GET', path), self.login())


def mutate_todos(service, method, data, request_key, fingerprint):
    """A move or the answer of a blocker file from a device. A repeat with the same key gets the saved answer, which is
    saved only after GitHub confirmed the write (business.mutate_business). Coconut creates no to-do (see the top of this
    file)."""
    if method == 'POST':
        raise ServiceError(410, NO_CREATION)
    if not isinstance(data, dict):
        raise ServiceError(400, 'Send a JSON object for this to-do.')
    todos = service.todos
    fingerprint = hashlib.sha256((fingerprint + str(todos.login())).encode()).hexdigest()
    with service.business.write_lock:
        with service._read_view() as view:
            receipt = view.db.execute('SELECT fingerprint,response FROM requests WHERE key=?', (request_key,)).fetchone()
        if receipt:
            if not hmac.compare_digest(receipt[0], fingerprint):
                raise ServiceError(409, 'This request key belongs to a different change.')
            return json.loads(receipt[1])
        if method == 'PATCH':
            result = todos.answer(data) if 'file' in data else todos.move(data)
        else:
            raise ServiceError(404, 'This to-do action was not found.')
        with service.transaction():
            service.db.execute('INSERT INTO requests(key,fingerprint,response) VALUES (?,?,?)',
                               (request_key, fingerprint, encoded(result)))
        return result
