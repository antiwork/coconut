"""Read published business reports and canonical Beancount files from GitHub only.

The owner's publisher builds the reports and replaces the one commit of the branch DATA_BRANCH of a repository with the
JSON of every report. Which repository is a setting of the owner (SETTING), never a name in the code. A publisher that
moved keeps its earlier place too: FOLDER on the default branch of another repository, read only while the branch is
absent. Nothing serves the data on the web: it holds customer emails and the risk notes of sellers.
No financial calculation or customer operation is duplicated in the client.
"""
import base64
import binascii
import hashlib
import json
import os
import time
from pathlib import PurePosixPath
from urllib.parse import quote, urlencode

from .business import key, work_repository
from .service_base import ServiceError

REPORTS = {'overview': 'home', 'accounting': 'home', 'support': 'support', 'risk': 'risk', 'engineering': 'prs',
           'periods': 'periods'}
# The branch of the published reports, with each report at its root. A publish replaces its commit (business_watch.py).
DATA_BRANCH = 'dashboards-data'
# The folder of the reports on the default branch of their earlier place, where publishers wrote before the branch.
FOLDER = 'docs/0825'
# The setting of the owner, which the Coconut chat changes (coconut_settings): {"repository": <name>, "earlier": <name
# or null>}, the repository of DATA_BRANCH and the repository of the earlier place, both of the business owner.
SETTING = 'business_reports'
UNSET = ('No business reports: {repository} has no branch {branch}. Ask the Coconut chat to set business_reports to '
         'the repository that publishes them.')
# How long a branch that GitHub said is absent counts as absent. The watch asks every 5 seconds (business_watch.py), and
# a failed read costs the shared rate limit of the login, where a read that GitHub answers 304 costs nothing.
ABSENT_SECONDS = 300


class Unset(ServiceError):
    """No reports: the branch is absent and there is no earlier place (UNSET)."""


def sources(business):
    """Where the reports are, as (repository, branch, folder): their data branch, then the earlier place or None.

    COCONUT_BUSINESS_REPORTS_REPO, as before #647, names the repository, which keeps its own earlier place. Else the
    setting of the owner (SETTING). A Mac with neither reads the branch in the default repository of the to-dos
    (business.work_repository, without COCONUT_TODO_REPOSITORY): where the reports were on every Mac that had them when
    the setting came, so such a Mac keeps them without a setting. Else it has no reports (UNSET)."""
    chosen = os.environ.get('COCONUT_BUSINESS_REPORTS_REPO')
    if chosen:
        return (key(chosen), DATA_BRANCH, ''), (key(chosen), None, FOLDER)
    setting = getattr(business, 'reports_setting', None)
    setting = (setting() if setting else None) or {}
    if setting.get('repository'):
        earlier = setting.get('earlier')
        return (key(setting['repository']), DATA_BRANCH, ''), (key(earlier), None, FOLDER) if earlier else None
    return (work_repository({}), DATA_BRANCH, ''), None


def choose(service, value):
    """Store SETTING: {"repository": <name>, "earlier": <name or null>}, or None to remove it. Answers it."""
    if value is not None:
        if not isinstance(value, dict) or not value.get('repository') or set(value) - {'repository', 'earlier'}:
            raise ServiceError(400, 'Give {"repository": <name>, "earlier": <name or null>}, or null.')
        earlier = value.get('earlier')
        value = dict(repository=key(value['repository']), earlier=key(earlier) if earlier else None)
    with service.transaction():
        if value is None:
            service.db.execute('DELETE FROM settings WHERE key=?', (SETTING,))
        else:
            service.db.execute('INSERT INTO settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET '
                               'value=excluded.value', (SETTING, json.dumps(value)))
    # A new place is read at once, even where an absent branch waited (ABSENT_SECONDS).
    service.business.__dict__.get('reports_absent', {}).clear()
    # The apps read the reports again, the risk reviews and the support handoffs forget what they kept, and the next mark
    # of the watch is its new first one.
    service.business_watch.marks.pop('reports', None)
    service.business_watch._tell(['reports'])
    return value


def _first(business, read, fresh=False):
    """The answer of `read(repository, branch, folder)` from the branch of the reports. The earlier place is read only
    when that branch is absent: once it exists, a report that it lacks is missing, and a stale copy of the earlier
    place (such as an old risk.json, whose accounts RiskReviews._account would still take as waiting) is never read.
    `fresh` asks for the branch even while it counts as absent (ABSENT_SECONDS), for a read that decides a write."""
    (repository, branch, folder), legacy = sources(business)
    absent = business.__dict__.setdefault('reports_absent', {})
    # GitHub answers 404 for a repository that the login cannot read, so an absence holds only for that login.
    seen = (hashlib.sha256(business._token().encode()).hexdigest(), repository, branch)
    if fresh or absent.get(seen, 0) <= time.monotonic():
        try:
            answer = read(repository, branch, folder)
            absent.pop(seen, None)  # a fresh read that finds the branch ends a waiting absence for every read
            return answer
        except ServiceError as error:
            if error.status != 404 or _has_branch(business, repository, branch):
                raise
            if fresh:
                # A write takes the earlier place only from a repository that GitHub shows: a lost access is a 404 too.
                business._call('GET', business._repo_path(repository))
        absent[seen] = time.monotonic() + ABSENT_SECONDS
    if legacy is None:
        raise Unset(404, UNSET.format(repository=repository, branch=branch))
    return read(*legacy)


def _has_branch(business, repository, branch):
    """Whether the repository has the branch: GitHub answers 404 for a branch, or a repository, that is not there."""
    try:
        business._call('GET', business._repo_path(repository) + '/git/ref/heads/' + quote(branch, safe=''))
    except ServiceError as error:
        if error.status != 404:
            raise
        return False
    return True


def mark(business):
    """The newest commit of the reports, which each publish changes: business_watch.py compares it."""
    def read(repository, branch, folder):
        query = dict(per_page=1, **({'sha': branch} if branch else {}), **({'path': folder} if folder else {}))
        values = business._call('GET', business._repo_path(repository) + '/commits?' + urlencode(query))
        newest = values[0] if isinstance(values, list) and values and isinstance(values[0], dict) else {}
        return newest.get('sha') or ''
    try:
        return _first(business, read)
    except Unset:
        # No reports yet is a mark too, so the first publish of the branch tells the apps (BusinessWatch.check).
        return ''


def contents(business, repository, path, branch=None):
    ref = '?ref=' + quote(branch, safe='') if branch else ''
    result = business._call('GET', business._repo_path(repository) + '/contents/' + quote(path, safe='/') + ref)
    if not isinstance(result, dict) or result.get('encoding') != 'base64' or not result.get('sha'):
        raise ServiceError(502, 'GitHub did not return this report. Refresh and try again.')
    try:
        content = base64.b64decode(result['content']).decode('utf-8')
    except (KeyError, ValueError, UnicodeError, binascii.Error):
        raise ServiceError(502, 'This GitHub file is not readable text.') from None
    return content, result


def report(business, name, fresh=False):
    if name not in REPORTS:
        raise ServiceError(404, 'This report is unavailable.')

    def read(repository, branch, folder):
        path = (folder + '/' if folder else '') + REPORTS[name] + '.json'
        return (repository, path) + contents(business, repository, path, branch)

    repository, path, text, source = _first(business, read, fresh)
    try:
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError()
    except ValueError:
        raise ServiceError(502, 'The published report is not valid JSON.') from None
    return dict(key=name, data=data, source=dict(repository=business.owner + '/' + repository, path=path,
                sha=source['sha'], url=source['html_url']),
                generated_at=data.get('generated_at') or data.get('generatedAt'),
                ledger_url=f'https://github.com/{business.owner}/accounting/blob/main/main.beancount')


def ledger(business, path=None):
    if path is not None:
        parts = PurePosixPath(path).parts
        if not path.endswith('.beancount') or not parts or '..' in parts or path.startswith('/') or '\\' in path:
            raise ServiceError(400, 'Choose a Beancount file from Accounting.')
        text, source = contents(business, 'accounting', path)
        return dict(path=path, content=text, url=source['html_url'], sha=source['sha'])
    # The recursive tree of the whole Accounting repository holds every receipt in records/ and passes the 2 MB limit
    # of a GitHub response. The index reads the top level, then each folder on its own. A folder that is too large to
    # list, or that GitHub truncates, is named in `skipped` instead of failing the whole index.
    repository = business._repo('accounting')
    branch = repository['default_branch']
    top = business._call('GET', business._repo_path('accounting') + '/git/trees/' + quote(branch, safe=''))
    files, skipped = [], []
    for item in top.get('tree', []):
        if item.get('type') == 'blob' and item['path'].endswith('.beancount'):
            files.append(dict(path=item['path'], sha=item['sha']))
        elif item.get('type') == 'tree':
            try:
                tree = business._call('GET', business._repo_path('accounting') + '/git/trees/'
                                      + quote(item['sha'], safe='') + '?recursive=1')
            except ServiceError as error:
                if error.status != 502:
                    raise
                skipped.append(item['path'])
                continue
            if tree.get('truncated'):
                skipped.append(item['path'])
            files += [dict(path=item['path'] + '/' + entry['path'], sha=entry['sha']) for entry in tree.get('tree', [])
                      if entry.get('type') == 'blob' and entry['path'].endswith('.beancount')]
    return dict(files=sorted(files, key=lambda item: (item['path'] != 'main.beancount', item['path'])), skipped=skipped)
