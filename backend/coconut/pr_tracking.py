"""Read-only GitHub observations for registered pull request artifacts."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
import contextlib
import json
import hashlib
import os
import re
import subprocess
import shutil
import time
import threading
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.parse import quote


_PR_URL = re.compile(
    r"https://github\.com/([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/"
    r"([A-Za-z0-9_.-]{1,100})/pull/([1-9][0-9]{0,9})/?"
)
_SHA = re.compile(r"[0-9a-f]{40}")
_API = "https://api.github.com"
_PASS = {"success", "neutral", "skipped"}
_FAIL = {"action_required", "cancelled", "failure", "stale", "timed_out"}
_WAIT = {"queued", "in_progress", "waiting", "requested", "pending", "expected"}


@dataclass(frozen=True)
class PRObservation:
    state: str | None
    head_sha: str | None
    title: str | None
    url: str
    detail: str
    checked_at: str
    observed: bool
    pr_state: str | None = None
    draft: bool | None = None
    checks_state: str | None = None
    required_checks_state: str | None = None
    review_checks: str | None = None
    check_failures: str | None = None
    required_checks_observed: bool = False
    base_branch: str | None = None
    diff: dict | None = None
    # The time of the merge, or of the close without a merge. GitHub gives it. None for an open PR.
    ended_at: str | None = None

    def fields(self) -> dict:
        """The observed values that a PR artifact stores."""
        return dict(status=self.state, head_sha=self.head_sha, pr_state=self.pr_state, draft=self.draft,
                    checks_state=self.checks_state, required_checks_state=self.required_checks_state,
                    review_checks=self.review_checks, check_failures=self.check_failures, diff=self.diff)


class PRTrackingError(ValueError):
    """The poll cannot establish a complete, current observation."""


# Profile trackers are short-lived. Reuse only responses authorized by the same token.
_RESPONSE_CACHE = OrderedDict()
_RETRY_AFTER = OrderedDict()
_CACHE_LOCK = threading.Lock()
_CACHE_BYTES = 8 * 1024 * 1024


# A reader that reads the same few paths again and again keeps their answers apart (see own_responses). The PR poll
# reads many paths, and in the shared cache it pushed out the paths of the GitHub thread refresher, whose conditional
# requests then counted against the rate limit.
_OWN_CACHES = {}
_OWN_CACHE_ENTRIES = 64
_OWN_CACHE_BYTES = 4 * 1024 * 1024
_SCOPE = threading.local()


@contextlib.contextmanager
def own_responses(name):
    """Keep the answers of the calling thread's cached requests in their own cache, apart from the shared one."""
    previous = getattr(_SCOPE, 'name', None)
    _SCOPE.name = name
    try:
        yield
    finally:
        _SCOPE.name = previous


def _responses():
    """The response cache and its limits for the calling thread."""
    name = getattr(_SCOPE, 'name', None)
    if name is None:
        return _RESPONSE_CACHE, 256, _CACHE_BYTES
    # dict.setdefault is atomic. Callers may hold _CACHE_LOCK, so this takes no lock.
    return _OWN_CACHES.setdefault(name, OrderedDict()), _OWN_CACHE_ENTRIES, _OWN_CACHE_BYTES


def _remember_response(key, etag, body, link=None):
    cache, entries, size = _responses()
    with _CACHE_LOCK:
        cache.pop(key, None)
        if etag:
            cache[key] = (etag, bytes(body), link)
        while len(cache) > entries or sum(len(value[1]) for value in cache.values()) > size:
            cache.popitem(last=False)


# The latest rate limit that GitHub reported for each token: {scope: (remaining, reset time)}.
_QUOTA = {}
# The requests of this thread that GitHub counted against the rate limit. A 304 answer to a conditional request is free.
_SPENT = threading.local()


def quota(token):
    """The remaining requests and the reset time that GitHub last reported for this token, or None."""
    with _CACHE_LOCK:
        return _QUOTA.get(hashlib.sha256((token or '').encode()).digest())


def spent_requests():
    """The requests of the calling thread that GitHub counted against the rate limit so far."""
    return getattr(_SPENT, 'count', 0)


@contextlib.contextmanager
def request_budget(limit):
    """Let the calling thread send at most `limit` more requests that GitHub can count.

    Each request counts against the budget before it goes out, because only GitHub's answer tells whether it counted.
    A request beyond the budget raises PRTrackingError and sets budget_stopped(). The budget ends with the block.
    """
    _SPENT.limit, _SPENT.stopped = spent_requests() + limit, False
    _SPENT.sent = spent_requests()
    try:
        yield
    finally:
        _SPENT.limit = None


def budget_stopped():
    """True when the budget of the calling thread stopped a request (see request_budget)."""
    return getattr(_SPENT, 'stopped', False)


def _charge():
    """Stop a request that the budget of the calling thread cannot hold."""
    limit = getattr(_SPENT, 'limit', None)
    if limit is None:
        return
    if _SPENT.sent + 1 > limit:
        _SPENT.stopped = True
        raise PRTrackingError('The GitHub request budget of this reader is spent.')
    _SPENT.sent += 1


def _remember_quota(scope, headers):
    try:
        remaining, reset = int(headers.get('X-RateLimit-Remaining')), float(headers.get('X-RateLimit-Reset', 0))
    except (TypeError, ValueError):
        return
    with _CACHE_LOCK:
        _QUOTA[scope] = (remaining, reset)
        while len(_QUOTA) > 256:
            _QUOTA.pop(next(iter(_QUOTA)))


def _rate_limit(scope, headers, status, *, secondary=False):
    if status not in (403, 429) and headers.get('X-RateLimit-Remaining') != '0':
        return
    if (status == 403 and not secondary and not headers.get('Retry-After')
            and headers.get('X-RateLimit-Remaining') != '0'):
        return
    now = time.time()
    try:
        until = max(now + float(headers.get('Retry-After', 0)),
                    float(headers.get('X-RateLimit-Reset', 0))
                    if headers.get('X-RateLimit-Remaining') == '0' else 0)
    except (TypeError, ValueError):
        until = now
    with _CACHE_LOCK:
        _RETRY_AFTER[scope] = max(_RETRY_AFTER.get(scope, 0), until if until > now else now + 60)
        _RETRY_AFTER.move_to_end(scope)
        while len(_RETRY_AFTER) > 256:
            _RETRY_AFTER.popitem(last=False)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never send the token to a location supplied by a response.
        return None


def parse_pr_url(url: str) -> tuple[str, str, str]:
    """Accept one exact GitHub PR location before any network request."""
    match = _PR_URL.fullmatch(url) if isinstance(url, str) else None
    if not match or match[2] in {".", ".."}:
        raise PRTrackingError("Use an HTTPS GitHub pull request URL.")
    return match[1], match[2], match[3]


def _pr_fields(pr: dict[str, Any]) -> tuple[str, str, bool, bool, str]:
    if not isinstance(pr, dict):
        raise PRTrackingError("GitHub returned incomplete pull request data.")
    sha = pr.get("head", {}).get("sha") if isinstance(pr.get("head"), dict) else None
    state, draft, merged, title = (pr.get(key) for key in ("state", "draft", "merged", "title"))
    if (
        not isinstance(sha, str)
        or not _SHA.fullmatch(sha)
        or state not in {"open", "closed"}
        or type(draft) is not bool
        or type(merged) is not bool
        or not isinstance(title, str)
        or (merged and state != "closed")
    ):
        raise PRTrackingError("GitHub returned incomplete pull request data.")
    return sha, state, draft, merged, title


def _diff(pr: dict[str, Any]) -> dict | None:
    """The size of the PR's changes, as GitHub counts them for its Files tab."""
    values = {key: pr.get(key) for key in ('additions', 'deletions', 'changed_files')}
    if all(type(value) is int and value >= 0 for value in values.values()):
        return values
    return None


def _app_and_name(check: dict[str, Any]) -> tuple:
    app = check.get("app")
    return app.get("id") if isinstance(app, dict) else None, check.get("name")


def _failed(check: dict[str, Any]) -> bool:
    phase = check.get("status")
    return phase == "failure" or (phase == "completed" and check.get("conclusion") in _FAIL)


def _failed_run_has_newer(checks: list[dict[str, Any]]) -> bool:
    """True when a failed run has a newer run with the same app and name, which can supersede it."""
    return any(isinstance(f.get("name"), str) and o["id"] > f["id"] and _app_and_name(o) == _app_and_name(f)
               for f in checks if _failed(f) for o in checks)


def _latest_runs(checks: list[dict[str, Any]], suites: dict[int, tuple]) -> list[dict[str, Any]]:
    """Keep only the newest run of each job, as GitHub and `gh pr checks` do.

    filter=latest keeps the newest run in one check suite, but a workflow that runs again on the same commit makes a
    new suite. A job is the name, the workflow and the event, and a newer run has a higher id. `suites` maps a check
    suite of GitHub Actions to its workflow and event. A run outside `suites` stays. The commit stays in the key, so
    that the commit guard in _classify still sees a run on another commit.
    """
    newest = {}
    for check in checks:
        suite = check.get("check_suite")
        suite_id = suite.get("id") if isinstance(suite, dict) else None
        name, commit = check.get("name"), check.get("head_sha")
        key = check["id"]
        if type(suite_id) is int and suite_id in suites and isinstance(name, str) and isinstance(commit, str):
            key = (name, *suites[suite_id], commit)
        if key not in newest or check["id"] > newest[key]["id"]:
            newest[key] = check
    return list(newest.values())


def _classify(
    draft: bool, checks: list[dict[str, Any]], status: dict[str, Any], sha: str
) -> tuple[str, str]:
    total = status.get("total_count")
    combined = status.get("state")
    if (
        type(total) is not int
        or total < 0
        or status.get("sha") != sha
        or combined not in {"success", "pending", "failure"}
        or not isinstance(status.get("statuses"), list)
        or (total > 0 and not status["statuses"])
        or (total == 0 and status["statuses"])
    ):
        raise PRTrackingError("GitHub returned incomplete commit status data.")
    failed = total > 0 and combined == "failure"
    pending = total > 0 and combined == "pending"
    for check in checks:
        if check.get("head_sha") != sha:
            raise PRTrackingError("A check refers to another commit. Refresh again.")
        phase, conclusion = check.get("status"), check.get("conclusion")
        if phase == "failure":
            failed = True
        elif phase in _WAIT:
            pending = True
        elif phase == "completed" and conclusion in _FAIL:
            failed = True
        elif phase != "completed" or conclusion not in _PASS:
            raise PRTrackingError("GitHub returned an unknown check result.")
    if failed:
        return "failed", "A reported check failed or needs action."
    if draft:
        return "preparing", "The pull request is a draft."
    if pending:
        return "checks_running", "Checks are queued or running."
    if not checks and total == 0:
        return "opened", "No checks reported."
    return "ready_for_review", "Reported checks passed."


_TRUSTED_AUTHORS = {'OWNER', 'MEMBER', 'COLLABORATOR'}


def _activity(kind: str, value: dict, at: str | None, operator: bool) -> dict:
    """Keep the fields an agent needs to judge one comment or review.

    Only an owner, member, or collaborator who is not an agent account supplies
    text, and only in a repository of an operator owner (`operator`). For
    other authors, keep the metadata and withhold the text.
    """
    body = value.get('body') if isinstance(value.get('body'), str) else ''
    user = value.get('user')
    if not isinstance(user, dict):
        user = {}
    item = dict(id=value.get('id'), kind=kind, author=user.get('login'), author_type=user.get('type'),
                author_association=value.get('author_association'), url=value.get('html_url'), _at=at)
    if operator and _trusted(value):
        item.update(body=body[:1500], truncated=len(body) > 1500)
        # A file path is author text too.
        if isinstance(value.get('path'), str):
            item['path'] = value['path'][:500]
    else:
        item['body_withheld'] = True
    for key in ('created_at', 'updated_at', 'submitted_at', 'state'):
        if isinstance(value.get(key), str):
            item[key] = value[key]
    return item


def _trusted(value: dict) -> bool:
    """Return true for an owner, member, or collaborator that is not an agent account."""
    user = value.get('user') if isinstance(value.get('user'), dict) else {}
    return value.get('author_association') in _TRUSTED_AUTHORS and user.get('type') != 'Bot'


# A finished check run whose name contains one of these words is a review result, like a PR review. It resumes the
# owner even when the aggregate check state does not change. The reviewer app is the person's choice, so the person
# names it in the Coconut setting review_check_names. None by default.
REVIEW_CHECK_NAMES = ()


def review_check_names_setting(value):
    """Return the saved reviewer words in lower case, or the default for a missing or invalid value.

    An empty list is valid: no check run counts as a review result.
    """
    if isinstance(value, (list, tuple)) and all(isinstance(name, str) and name.strip() for name in value):
        return tuple(name.strip().lower() for name in value)
    return REVIEW_CHECK_NAMES


class GitHubPRTracker:
    """Poll GitHub with GET requests and return facts for durable storage."""

    def __init__(self, *, token: str | None = None, timeout: float = 5.0, review_check_names=REVIEW_CHECK_NAMES):
        if not 0 < timeout <= 10:
            raise ValueError("The GitHub timeout must be between 0 and 10 seconds.")
        self._token = os.environ.get("COCONUT_GITHUB_TOKEN", "") if token is None else token
        self._timeout = timeout
        self._review_check_names = review_check_names_setting(review_check_names)
        self._opener = build_opener(_NoRedirect())

    def _get(self, path: str, deadline: float, *, cache: bool = True) -> dict[str, Any] | list:
        return self._request(path, deadline, cache=cache)[0]

    def _request(self, path: str, deadline: float, *, cache: bool = True) -> tuple[dict[str, Any] | list, str | None]:
        """Return the payload and the Link header, which names the last page of a list.

        With `cache` false, the read does not use or fill the shared response cache.
        """
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise PRTrackingError("GitHub refresh exceeded its time limit.")
        _charge()
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2026-03-10",
            "User-Agent": "Coconut-Local/1",
        }
        if self._token:
            headers["Authorization"] = "Bearer " + self._token
        scope = hashlib.sha256(self._token.encode()).digest()
        key = (scope, path)
        with _CACHE_LOCK:
            if _RETRY_AFTER.get(scope, 0) > time.time():
                raise PRTrackingError("GitHub rate limit reached. Refresh resumes after its reset time.")
            responses = _responses()[0] if self._token and cache else None
            cached = responses.get(key) if responses is not None else None
            if cached:
                responses.move_to_end(key)
        if cached:
            headers['If-None-Match'] = cached[0]
        request = Request(_API + path, headers=headers, method="GET")
        try:
            response = self._opener.open(request, timeout=min(self._timeout, remaining))
        except HTTPError as error:
            try:
                _remember_quota(scope, error.headers or {})
                if error.code != 304:
                    _SPENT.count = spent_requests() + 1
                secondary = False
                if error.code == 403:
                    message = error.read(4096).lower()
                    secondary = b'secondary rate limit' in message or b'abuse detection' in message
                _rate_limit(scope, error.headers, error.code, secondary=secondary)
                if error.code == 304 and cached:
                    return json.loads(cached[1]), cached[2]
            finally:
                error.close()
            raise
        with response:
            response_headers = getattr(response, 'headers', {})
            _remember_quota(scope, response_headers)
            _SPENT.count = spent_requests() + 1
            _rate_limit(scope, response_headers, response.status)
            if response.status != 200:
                raise PRTrackingError("GitHub did not return a complete response.")
            body = bytearray()
            while True:
                if time.monotonic() > deadline:
                    raise PRTrackingError("GitHub refresh exceeded its time limit.")
                chunk = response.read1(min(65_536, 2_000_001 - len(body)))
                if not chunk:
                    break
                body.extend(chunk)
                if len(body) > 2_000_000:
                    raise PRTrackingError("GitHub returned too much data to refresh safely.")
        payload = json.loads(body)
        if not isinstance(payload, (dict, list)):
            raise PRTrackingError("GitHub returned an unexpected response.")
        link = response_headers.get('Link')
        if self._token and cache:
            _remember_response(key, response_headers.get('ETag'), body, link)
        return payload, link

    def _checks(self, prefix: str, sha: str, deadline: float) -> list[dict[str, Any]]:
        checks: list[dict[str, Any]] = []
        expected: int | None = None
        for page in range(1, 11):
            payload = self._get(
                f"{prefix}/commits/{sha}/check-runs?filter=latest&per_page=100&page={page}",
                deadline,
            )
            if not isinstance(payload, dict):
                raise PRTrackingError("GitHub returned incomplete check data.")
            total, batch = payload.get("total_count"), payload.get("check_runs")
            if (
                type(total) is not int
                or total < 0
                or not isinstance(batch, list)
                or any(not isinstance(check, dict) for check in batch)
                or (expected is not None and expected != total)
            ):
                raise PRTrackingError("GitHub returned incomplete check data.")
            expected = total
            checks.extend(batch)
            if len(checks) == total:
                ids = [check.get("id") for check in checks]
                if any(type(check_id) is not int for check_id in ids) or len(set(ids)) != len(ids):
                    raise PRTrackingError("GitHub checks changed during refresh. Refresh again.")
                return checks
            if len(checks) > total or not batch:
                raise PRTrackingError("GitHub checks changed during refresh. Refresh again.")
        raise PRTrackingError("Too many checks to confirm the pull request state.")

    def _workflow_suites(self, prefix, sha, deadline):
        """Map each Actions check suite on the commit to its (workflow_id, event).

        An empty map means that no run supersedes another. A token without Actions access (403, 404), an answer in an
        unknown shape, or more than 300 workflow runs gives an empty map. Each other error stops the refresh, so that
        the last state stays.
        """
        suites, seen = {}, 0
        for page in range(1, 4):
            try:
                payload = self._get(f"{prefix}/actions/runs?head_sha={sha}&per_page=100&page={page}", deadline)
            except HTTPError as error:
                if error.code not in (403, 404):
                    raise
                error.close()
                return {}
            if not isinstance(payload, dict):
                return {}
            total, runs = payload.get("total_count"), payload.get("workflow_runs")
            if type(total) is not int or total > 300 or not isinstance(runs, list) or not all(
                    isinstance(run, dict) and type(run.get("check_suite_id")) is int
                    and type(run.get("workflow_id")) is int and isinstance(run.get("event"), str) for run in runs):
                return {}
            suites.update((run["check_suite_id"], (run["workflow_id"], run["event"])) for run in runs)
            seen += len(runs)
            if seen == total:
                return suites
            if seen > total or not runs:
                return {}
        return {}

    def _required_checks(self, prefix, pr, checks, status, deadline):
        """Use both branch protection and effective rules; unknown rules stay unknown."""
        base = pr.get('base')
        branch = base.get('ref') if isinstance(base, dict) else None
        if not isinstance(branch, str) or not branch:
            return None, False
        try:
            path = f'{prefix}/branches/{quote(branch, safe="")}'
            branch_data = self._get(path, deadline)
            if not isinstance(branch_data, dict) or type(branch_data.get('protected')) is not bool:
                return None, False
            rules = []
            for page in range(1, 11):
                batch = self._get(f'{prefix}/rules/branches/{quote(branch, safe="")}?per_page=100&page={page}', deadline)
                if not isinstance(batch, list):
                    return None, False
                rules.extend(batch)
                if len(batch) < 100:
                    break
            else:
                return None, False
            required = []
            if branch_data['protected']:
                protection = branch_data['protection']['required_status_checks']
                if not isinstance(protection.get('contexts'), list) or not isinstance(protection.get('checks'), list):
                    return None, False
                required.extend(protection['checks'])
                configured = {item['context'] for item in required}
                required.extend({'context': context} for context in protection['contexts'] if context not in configured)
            for rule in rules:
                if rule['type'] == 'required_status_checks':
                    required.extend(rule['parameters']['required_status_checks'])
            if not required:
                return None, True
            results = []
            for rule in required:
                context = rule['context']
                if not isinstance(context, str) or not context:
                    return None, False
                app = rule.get('integration_id', rule.get('app_id'))
                candidates = [c for c in checks if c.get('name') == context
                              and (app in (None, -1) or c.get('app', {}).get('id') == app)]
                states = [c.get('conclusion') if c.get('status') == 'completed' else 'pending' for c in candidates]
                matching_statuses = [s['state'] for s in status['statuses'] if s.get('context') == context]
                if app in (None, -1):
                    states.extend(matching_statuses)
                elif not states and matching_statuses and all(s in _PASS for s in matching_statuses):
                    # Commit statuses omit the app ID. Resume assessment without claiming that the expected app passed.
                    results.append('unverified')
                    continue
                if any(s in _FAIL or s == 'error' for s in states):
                    results.append('failed')
                elif states and all(s in _PASS for s in states):
                    results.append('passed')
                else:
                    results.append('running')
            return ('failed' if 'failed' in results else 'running' if 'running' in results else
                    'unverified' if 'unverified' in results else 'passed'), True
        except HTTPError as error:
            error.close()
        except (URLError, OSError, HTTPException, PRTrackingError, ValueError, TypeError, KeyError, AttributeError):
            pass
        return None, False

    def _statuses(self, prefix, sha, deadline):
        statuses = []
        first = None
        for page in range(1, 11):
            payload = self._get(f'{prefix}/commits/{sha}/status?per_page=100&page={page}', deadline)
            if (not isinstance(payload, dict) or type(payload.get('total_count')) is not int
                    or payload['total_count'] < 0 or not isinstance(payload.get('statuses'), list)):
                raise PRTrackingError('GitHub returned incomplete commit status data.')
            if first is None:
                first = payload
            elif any(payload.get(k) != first.get(k) for k in ('state', 'sha', 'total_count')):
                raise PRTrackingError('GitHub statuses changed during refresh. Refresh again.')
            statuses.extend(payload['statuses'])
            if len(statuses) == first['total_count']:
                return dict(first, statuses=statuses)
            if not payload['statuses'] or len(statuses) > first['total_count']:
                raise PRTrackingError('GitHub returned incomplete commit status data.')
        raise PRTrackingError('Too many statuses to confirm the pull request state.')

    @classmethod
    def for_profile(cls, profile, *, review_check_names=REVIEW_CHECK_NAMES):
        """Use the gh login that this agent's terminal uses: its own folder from its .env, or the Mac account's login."""
        from .runtime_environment import LOGIN_FOLDERS, login_folders, profile_environment
        environment = dict(os.environ, **profile_environment(profile))
        for key in ('GH_TOKEN', 'GITHUB_TOKEN', 'GH_ENTERPRISE_TOKEN', 'GITHUB_ENTERPRISE_TOKEN', *LOGIN_FOLDERS):
            environment.pop(key, None)
        environment.update(login_folders(profile))
        executable = shutil.which('gh')
        token = ''
        if executable:
            try:
                result = subprocess.run([executable, 'auth', 'token', '--hostname', 'github.com'],
                                        env=environment, capture_output=True, text=True, timeout=5)
                if result.returncode == 0:
                    token = result.stdout.strip()
            except (OSError, subprocess.TimeoutExpired):
                pass
        return cls(token=token, review_check_names=review_check_names)

    def _issue_record(self, route: str, deadline: float, *, with_kind: bool = False):
        """Return the issue facts. With `with_kind`, also return the complete issue record."""
        issue = self._get('/repos/' + route, deadline)
        if (not isinstance(issue, dict) or issue.get('state') not in ('open', 'closed')
                or not isinstance(issue.get('updated_at'), str) or not issue['updated_at']
                or not isinstance(issue.get('title'), str) or type(issue.get('comments')) is not int):
            return (None, False) if with_kind else None
        facts = {key: issue.get(key) for key in ('state', 'title', 'updated_at', 'comments', 'state_reason')}
        return (facts, issue) if with_kind else facts

    def observe_issue(self, url: str) -> dict | None:
        """Read issue facts without a model call. Failure keeps the last observation.

        The facts include `closed_at`, the time of the latest close. A blocker does not keep it (decision_sources.issue_facts).
        """
        from .decision_sources import github_source
        source = github_source(url)
        if not source or source[0] != 'issues':
            return None
        try:
            facts, issue = self._issue_record(source[1], time.monotonic() + 10, with_kind=True)
            if facts is not None:
                facts['closed_at'] = issue.get('closed_at') if isinstance(issue.get('closed_at'), str) else None
            return facts
        except HTTPError as error:
            error.close()
        except (URLError, TimeoutError, OSError, HTTPException, PRTrackingError, ValueError, TypeError):
            pass
        return None

    def _list(self, path: str, deadline: float, *, cache: bool = False) -> list:
        # Per-turn list pages change often. Keep them out of the shared cache, unless the caller reads them again soon.
        values = self._get(path, deadline, cache=cache)
        if not isinstance(values, list) or any(not isinstance(value, dict) for value in values):
            raise PRTrackingError('GitHub returned an incomplete list.')
        return values

    def _newest_pages(self, path: str, deadline: float, older, *, cache: bool = False) -> tuple[list, bool]:
        """Read a list from its last page back, at most three pages.

        GitHub lists these items by ID. Read the first page and use its Link
        header to locate the last page, then read backward up to three pages.
        Stop at the first page with an item for which `older` is true. Return
        the items and whether unread pages remain. The ID order does not
        follow the time that `older` checks, so unread pages can hold new items.
        """
        probe, link = self._request(path + 'per_page=100&page=1', deadline, cache=cache)
        if not isinstance(probe, list) or any(not isinstance(value, dict) for value in probe):
            raise PRTrackingError('GitHub returned an incomplete list.')
        match = re.search(r'<[^>]*[?&]page=([1-9][0-9]{0,6})[^>]*>;\s*rel="last"', link or '')
        last = int(match[1]) if match else 1
        values = []
        for page in range(last, max(0, last - 3), -1):
            batch = probe if page == 1 else self._list(f'{path}per_page=100&page={page}', deadline, cache=cache)
            values += batch
            if any(older(value) for value in batch):
                return values, page > 1
        return values, last > 3

    def observe_issue_activity(self, url: str, since: str, deadline: float | None = None, *,
                               operator: bool = False, include_same_second: bool = False,
                               cache_lists: bool = False) -> dict | None:
        """Read the thread record and its activity after `since`. Failure returns None.

        With `cache_lists`, the activity lists use conditional requests too. A reader that reads the same lists again
        soon passes it: GitHub does not count a 304 answer against the rate limit.

        `operator` is true when an operator owns the repository. Only then do
        repository roles make an author trusted.
        `since` uses the GitHub format YYYY-MM-DDTHH:MM:SSZ. For a PR, the
        activity also includes reviews and inline review comments. The result
        keeps the newest ten items. `incomplete` is true when Coconut did not
        read all pages. Then `omitted_items` is a lower bound.
        """
        from .decision_sources import github_source
        source = github_source(url)
        if not source:
            return None
        owner, repo, kind, number = source[1].split('/')
        prefix = f'/repos/{owner}/{repo}'
        deadline = time.monotonic() + 10 if deadline is None else deadline
        items, incomplete = [], False
        try:
            issue, record = self._issue_record(f'{owner}/{repo}/issues/{number}', deadline, with_kind=True)
            if issue is None:
                return None
            # The link path does not prove the kind. GitHub uses one number space for issues and PRs.
            kind = 'pulls' if 'pull_request' in record else 'issues'
            # The thread title is text from the thread author. Apply the same trust rule as for comments.
            if operator and _trusted(record):
                issue['title'] = issue['title'][:200]
            else:
                issue.update(title=None, title_withheld=True)
            if kind == 'pulls':
                record = self._get(f'{prefix}/pulls/{number}', deadline)
                if not isinstance(record, dict) or not isinstance(record.get('updated_at'), str):
                    return None
                # A review can change the PR record and leave the issue record unchanged.
                issue['updated_at'] = max(issue['updated_at'], record['updated_at'])
            # GitHub times have whole seconds. Items at the `since` second count as new.
            # An item can repeat, but an item that arrived in the same second is not lost.
            # Read the record first. Activity that arrives between the reads shows again on the next turn. It is not lost.
            first_read = None
            if issue['updated_at'] > since or (include_same_second and issue['updated_at'] == since):
                # Filter by update time before pagination. Older comment pages
                # cannot create false incomplete warnings on an unchanged thread.
                review_since = (datetime.fromisoformat(since.replace('Z', '+00:00'))
                                - timedelta(seconds=1)).astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
                values, more = self._newest_pages(
                    f'{prefix}/issues/{number}/comments?since={quote(review_since)}&', deadline,
                    lambda v: False, cache=cache_lists)
                items += [_activity('comment', v, v.get('updated_at'), operator) for v in values
                          if isinstance(v.get('updated_at'), str) and v['updated_at'] >= since]
                incomplete = more
                # Later reads can find newer items while a comment arrives behind them. Record only this first read.
                first_read = max((item['_at'] for item in items), default=None)
                if kind == 'pulls':
                    for route, name, stamp in ((f'pulls/{number}/reviews?', 'review', 'submitted_at'),
                                               (f'pulls/{number}/comments?since={quote(review_since)}&', 'review_comment', 'updated_at')):
                        values, more = self._newest_pages(f'{prefix}/{route}', deadline,
                            lambda v: isinstance(v.get(stamp), str) and v[stamp] < since, cache=cache_lists)
                        items += [_activity(name, v, v.get(stamp), operator) for v in values
                                  if isinstance(v.get(stamp), str) and v[stamp] >= since]
                        incomplete = incomplete or more
        except HTTPError as error:
            error.close()
            return None
        except (URLError, TimeoutError, OSError, HTTPException, PRTrackingError, ValueError, TypeError):
            return None
        latest = max((item['_at'] for item in items), default=None)
        items.sort(key=lambda item: item.pop('_at'))
        result = dict(issue, new_activity=items[-10:], omitted_items=max(0, len(items) - 10), incomplete=incomplete,
                      # An item can arrive after the thread read. Record it as seen, so the next turn does not show it again.
                      observed_at=max(issue['updated_at'], first_read or ''))
        # An edit to the body, the title, the labels, or an older comment changes updated_at and adds no new item.
        if issue['updated_at'] > since and (latest is None or latest < issue['updated_at']):
            result['changed_without_new_activity'] = True
        return result

    def observe_discussion(self, url: str) -> str | None:
        """Fingerprint complete PR discussions and reviews. Never return their private text."""
        try:
            owner, repo, number = parse_pr_url(url)
            deadline = time.monotonic() + 20
            details = self._get(f'/repos/{owner}/{repo}/pulls/{number}', deadline)
            if not isinstance(details, dict) or 'body' not in details:
                return None
            records = [('details', {key: details.get(key) for key in (
                'body', 'updated_at', 'labels', 'assignees', 'requested_reviewers', 'milestone')})]
            for route in (f'issues/{number}/comments', f'pulls/{number}/comments', f'pulls/{number}/reviews'):
                for page in range(1, 11):
                    values = self._get(f'/repos/{owner}/{repo}/{route}?per_page=100&page={page}', deadline)
                    if not isinstance(values, list) or any(not isinstance(v, dict) or 'id' not in v for v in values):
                        return None
                    records.extend((route, {k: v.get(k) for k in (
                        'id', 'updated_at', 'submitted_at', 'state', 'body', 'commit_id')}) for v in values)
                    if len(values) < 100:
                        break
                else:
                    return None
            return hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()
        except HTTPError as error:
            error.close()
        except (URLError, TimeoutError, OSError, HTTPException, PRTrackingError, ValueError, TypeError):
            pass
        return None

    def _reviews(self, path: str, deadline: float) -> list:
        reviews = []
        for page in range(1, 11):
            values = self._get(f'{path}/reviews?per_page=100&page={page}', deadline)
            if (not isinstance(values, list) or any(not isinstance(value, dict)
                    or type(value.get('id')) is not int
                    or value.get('state') not in ('APPROVED', 'CHANGES_REQUESTED', 'COMMENTED', 'DISMISSED', 'PENDING')
                    for value in values)):
                raise PRTrackingError('GitHub returned incomplete pull request reviews.')
            reviews.extend(('review', value['id'], value['state'], value.get('commit_id'),
                            value.get('submitted_at'), value.get('body')) for value in values)
            if len(values) < 100:
                return reviews
        raise PRTrackingError('GitHub reviews exceed the refresh page limit.')

    def observe(self, url: str) -> PRObservation:
        """Errors carry no replacement state. Keep the last state and mark it stale."""
        checked_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        sha: str | None = None
        title: str | None = None
        base_branch: str | None = None
        try:
            owner, repo, number = parse_pr_url(url)
            url = f"https://github.com/{owner}/{repo}/pull/{number}"
            prefix = f"/repos/{owner}/{repo}"
            path = f"{prefix}/pulls/{number}"
            deadline = time.monotonic() + 20
            initial = self._get(path, deadline)
            before = _pr_fields(initial)
            sha, state, draft, merged, title = before
            base_branch = (initial.get("base") or {}).get("ref")
            diff = _diff(initial)
            ended_at = initial.get('merged_at' if merged else 'closed_at')
            ended_at = ended_at if state == 'closed' and isinstance(ended_at, str) else None
            checks_state = None
            required_checks_state = None
            required_checks_observed = False
            review_checks = None
            check_failures = None
            if merged:
                result, detail = "merged", "GitHub confirms this pull request merged."
            elif state == "closed":
                result, detail = "failed", "The pull request closed without a merge."
            else:
                checks = self._checks(prefix, sha, deadline)
                status = self._statuses(prefix, sha, deadline)
                if not isinstance(status, dict):
                    raise PRTrackingError('GitHub returned incomplete commit status data.')
                suites = self._workflow_suites(prefix, sha, deadline) if _failed_run_has_newer(checks) else {}
                latest = _latest_runs(checks, suites)
                result, detail = _classify(draft, latest, status, sha)
                required_checks_state, required_checks_observed = self._required_checks(prefix, initial, latest, status, deadline)
                review_events = self._reviews(path, deadline)
                final = self._get(path, deadline)
                after = _pr_fields(final)
                sha, base_branch = after[0], (final.get("base") or {}).get("ref")
                diff = _diff(final)
                if before[:4] != after[:4]:
                    raise PRTrackingError("The pull request changed during refresh. Refresh again.")
                if (initial.get('base') or {}).get('ref') != (final.get('base') or {}).get('ref'):
                    raise PRTrackingError('The target branch changed during refresh. Refresh again.')
                title = after[4]
                checks_state = {"failed": "failed", "checks_running": "running", "opened": "none", "ready_for_review": "passed"}[_classify(False, latest, status, sha)[0]]
                reviews = sorted(('check', c['id'], c.get('conclusion'), c.get('completed_at')) for c in checks
                                 if c.get('status') == 'completed' and any(
                                     name in str(c.get('name') or '').lower() for name in self._review_check_names))
                reviews.extend(review_events)
                if reviews:
                    review_checks = hashlib.sha256(json.dumps(sorted(reviews)).encode()).hexdigest()
                failures = [('check', str(c['id']), c.get('conclusion'), c.get('completed_at')) for c in latest if _failed(c)]
                failures += [('status', str(s.get('id')), s.get('context'), s.get('updated_at')) for s in status['statuses']
                             if s.get('state') in ('failure', 'error')]
                if failures:
                    check_failures = hashlib.sha256(json.dumps(sorted(failures)).encode()).hexdigest()
            return PRObservation(result, sha, title, url, detail, checked_at, True, "merged" if merged else state,
                                 draft, checks_state, required_checks_state, review_checks, check_failures, required_checks_observed, base_branch,
                                 diff, ended_at)
        except HTTPError as error:
            detail = f"GitHub refresh failed (HTTP {error.code})."
            error.close()
        except (URLError, TimeoutError, OSError, HTTPException):
            detail = "GitHub is unreachable. The last state may be out of date."
        except PRTrackingError as error:
            detail = str(error)
        except (ValueError, TypeError, KeyError):
            detail = "GitHub returned data that could not be verified."
        return PRObservation(None, sha, title, url, detail, checked_at, False, base_branch=base_branch)
