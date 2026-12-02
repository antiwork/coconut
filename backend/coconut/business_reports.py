"""Read published business reports and canonical Beancount files from GitHub only.

The dashboards are built on the ops machine every 15 minutes (`dashboards/` of antiwork/gumroad-private), and each
publish replaces the one commit of the branch DATA_BRANCH there with the JSON of every dashboard (publish-data.sh).
Until that branch exists, the reports come from where the dashboards published before they moved (LEGACY): `docs/0825`
on main of antiwork/dashboards. Nothing serves the data on the web: it holds customer emails and the risk notes of
sellers, and the public site of antiwork/dashboards went offline on 2026-12-02.
No financial calculation or customer operation is duplicated in the client.
"""
import base64
import binascii
import json
import os
import time
from pathlib import PurePosixPath
from urllib.parse import quote, urlencode

from .business import key
from .service_base import ServiceError

REPORTS = {'overview': 'home', 'accounting': 'home', 'support': 'support', 'risk': 'risk', 'engineering': 'prs',
           'periods': 'periods'}
# The branch of the published reports, with each report at its root. A publish replaces its commit (business_watch.py).
DATA_BRANCH = 'dashboards-data'
# The folder of the reports on the default branch, where they were before the move (LEGACY: of antiwork/dashboards).
FOLDER = 'docs/0825'
LEGACY = ('dashboards', None, FOLDER)
# How long a branch that GitHub said is absent counts as absent. The watch asks every 5 seconds (business_watch.py), and
# a failed read costs the shared rate limit of the login, where a read that GitHub answers 304 costs nothing.
ABSENT_SECONDS = 300


def sources():
    """Where the reports are, as (repository, branch, folder): their data branch, then the place before the move. The
    repository that COCONUT_BUSINESS_REPORTS_REPO names keeps its own earlier place, FOLDER on its default branch, as
    before #647; without it, the data branch of antiwork/gumroad-private, then LEGACY."""
    chosen = os.environ.get('COCONUT_BUSINESS_REPORTS_REPO')
    if chosen:
        return (key(chosen), DATA_BRANCH, ''), (key(chosen), None, FOLDER)
    return ('gumroad-private', DATA_BRANCH, ''), LEGACY


def _first(business, read):
    """The answer of `read(repository, branch, folder)` from the branch of the reports. The earlier place is read only
    when that branch is absent: once it exists, a report that it lacks is missing, and a stale copy of the earlier
    place (such as an old risk.json, whose accounts RiskReviews._account would still take as waiting) is never read."""
    (repository, branch, folder), legacy = sources()
    absent = business.__dict__.setdefault('reports_absent', {})
    if absent.get((repository, branch), 0) > time.monotonic():
        return read(*legacy)
    try:
        return read(repository, branch, folder)
    except ServiceError as error:
        if error.status != 404 or _has_branch(business, repository, branch):
            raise
    absent[(repository, branch)] = time.monotonic() + ABSENT_SECONDS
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
    return _first(business, read)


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


def report(business, name):
    if name not in REPORTS:
        raise ServiceError(404, 'This report is unavailable.')

    def read(repository, branch, folder):
        path = (folder + '/' if folder else '') + REPORTS[name] + '.json'
        return (repository, path) + contents(business, repository, path, branch)

    repository, path, text, source = _first(business, read)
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
