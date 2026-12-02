"""GitHub issues and pull requests, read and answered in Coconut.

The apps open an issue or a pull request of any repository that the GitHub login of the Mac can read, in place of a
link to github.com: its text, labels, people and comments, and for a pull request its checks, its review, its merge
state and its changed files. The person comments, closes, reopens and merges in the app. Each write goes to GitHub
with that login (github_access.py), so GitHub and every agent see it as the person's own.

    GET   /v1/github/item?repository=<owner>/<name>&number=<n>
    GET   /v1/github/item/files?repository=<owner>/<name>&number=<n>
    POST  /v1/github/item/comments   {repository, number, body}
    PATCH /v1/github/item            {repository, number, state: open|closed, reason?: completed|not_planned}
    POST  /v1/github/item/merge      {repository, number, sha}

The repository and the number travel in the query or the body, so the request log keeps the route without them.

An issue whose body holds a post for social media between `<!-- coconut-post -->` and `<!-- coconut-post-end -->`
(the Gumroad posts that wait for review) gives it as `post`: its text and its images, each with an address that the
apps load without a GitHub login. The apps show it as the post, with Share, in place of the body.

An issue of the repository of the to-dos (github_todos.py) is a to-do, which the apps show as a tool for to-dos shows
one: its title, assignee, text and comments, with nothing of GitHub. Each of its people whose GitHub profile has a name
gets `name`, which the apps show in place of the login.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import math
import re
import time

from .business import work_repository
from .github_preview import GitHubPreviews, OWNER, REPOSITORY, SHA, _count, _person, _text
from .service_base import ServiceError, encoded

NUMBER = re.compile(r'[1-9][0-9]{0,9}')
# Coconut's own markers in a body (the receipt of a comment or of new work) are not text for a person.
MARKER = re.compile(r'\n*<!--\s*coconut-[^>]*-->[ \t]*', re.I)
MAX_BODY = 60_000
MAX_COMMENTS = 100
COMMENT_PAGE = 50
MAX_FILES = 300
FILES_PAGE = 30
MAX_PATCH = 20_000
PATCH_BUDGET = 1_000_000
MERGE_METHODS = (('squash', 'allow_squash_merge'), ('merge', 'allow_merge_commit'), ('rebase', 'allow_rebase_merge'))
POST = re.compile(r'<!--\s*coconut-post\s*-->(.*?)<!--\s*coconut-post-end\s*-->', re.S | re.I)
IMAGE = re.compile(r'!\[([^\]\n]*)\]\((https://[^\s()<>]+)(?:\s+"[^"\n]*")?\)')
ASSET = r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
# An image of a private repository: github.com shows it only to a signed-in browser.
ATTACHMENT = re.compile(rf'https://github\.com/user-attachments/assets/({ASSET})', re.I)
# The same image in GitHub's HTML of the body, at an address that works for a few minutes without a login.
SIGNED = re.compile(rf'https://private-user-images\.githubusercontent\.com/[0-9]+/[0-9]+-({ASSET})\.[a-z0-9]+\?jwt=[\w.-]+',
                    re.I)
FULL = 'application/vnd.github.full+json'
MAX_POST_IMAGES = 4
MAX_SIGNED = 256


def target(repository, number):
    """The owner, the name and the number of an item, checked."""
    if not isinstance(repository, str) or repository.count('/') != 1:
        raise ServiceError(400, 'Name the repository as owner/name.')
    owner, name = repository.split('/')
    if not OWNER.fullmatch(owner) or not REPOSITORY.fullmatch(name) or name in ('.', '..'):
        raise ServiceError(400, 'Name the repository as owner/name.')
    number = str(number)
    if not NUMBER.fullmatch(number) or int(number) >= 2**31:
        raise ServiceError(400, 'Name the number of the issue or the pull request.')
    return owner, name, int(number)


def clean(body):
    """The text of a body for a person: without Coconut's markers and the space they leave."""
    return MARKER.sub('', body if isinstance(body, str) else '').strip()


def _post(body):
    """The post of a body (POST) and the body without it, or None and the body. The images of the post are its
    Markdown images, in order; the rest is its text."""
    match = POST.search(body) if isinstance(body, str) else None
    if not match:
        return None, body
    block = match.group(1)
    images = [dict(alt=_text(alt.strip(), 1000) or None, source=source) for alt, source in IMAGE.findall(block)]
    return (dict(text=clean(IMAGE.sub('', block)), images=images[:MAX_POST_IMAGES]),
            body[:match.start()] + body[match.end():])


def _expiry(address, now):
    """When a signed address stops working: the expiry of its token, else five minutes from now."""
    try:
        payload = address.split('jwt=', 1)[1].split('.')[1]
        return float(json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))['exp'])
    except (IndexError, KeyError, TypeError, ValueError):
        return now + 300


def _labels(issue):
    return [dict(name=_text(label['name'], 50),
                 color=label['color'].lower() if re.fullmatch(r'[0-9a-fA-F]{6}', label.get('color') or '') else None)
            for label in issue.get('labels') or [] if isinstance(label, dict) and isinstance(label.get('name'), str)]


def _comment_entry(comment):
    return dict(id=str(comment.get('id') or ''), kind='comment', author=_person(comment.get('user')),
                body=clean(comment.get('body')), created_at=comment.get('created_at'),
                updated_at=comment.get('updated_at'), state=None)


def _review_entry(review):
    state = {'APPROVED': 'approved', 'CHANGES_REQUESTED': 'changes_requested', 'COMMENTED': 'commented',
             'DISMISSED': 'dismissed'}.get(review.get('state'))
    return dict(id='review-' + str(review.get('id') or ''), kind='review', author=_person(review.get('user')),
                body=clean(review.get('body')), created_at=review.get('submitted_at'),
                updated_at=review.get('submitted_at'), state=state)


class GitHubItems(GitHubPreviews):
    """The whole of an issue or a pull request, with the writes of a person. It reads through the GitHub login of
    the business views, as the previews do, and keeps nothing: each read goes to GitHub."""

    def __init__(self, business, clock=time.monotonic):
        super().__init__(business, clock)
        # The signed address of each private image of a post, with the time it stops working (_signed).
        self.signed = {}

    def _base(self, owner, name):
        return f'repos/{owner}/{name}'

    def _post_images(self, base, number, post):
        """The images of a post with the address that the apps load. A private image gets its signed address. Without
        one (GitHub did not answer, or its HTML has no such image) the image has no address, and the apps show the
        text alone."""
        assets = {image['source']: match.group(1).lower() for image in post['images']
                  if (match := ATTACHMENT.fullmatch(image['source']))}
        signed = self._signed(base, number, set(assets.values())) if assets else {}
        post['images'] = [dict(id=assets.get(image['source']) or hashlib.sha256(image['source'].encode()).hexdigest()[:32],
                               alt=image['alt'],
                               url=signed.get(assets[image['source']]) if image['source'] in assets else image['source'])
                          for image in post.pop('images')]
        return post

    def _signed(self, base, number, assets):
        """The signed addresses of private images of an issue body, by asset ID. The page reads every few seconds, so
        each address is kept until a minute before it stops working, and GitHub's HTML of the body is read only once
        in a few minutes. Another account may not see the image, so the account is part of the key."""
        login = self.business().connection.account().get('login') or ''
        now = time.time()
        with self.lock:
            found = {asset: kept[1] for asset in assets if (kept := self.signed.get((login, asset))) and kept[0] > now + 60}
        if len(found) == len(assets):
            return found
        try:
            issue = self.business()._call('GET', f'{base}/issues/{number}', accept=FULL)
        except ServiceError as error:
            if error.status == 409:
                raise
            return found
        page = html.unescape(issue.get('body_html') or '') if isinstance(issue, dict) else ''
        with self.lock:
            for match in SIGNED.finditer(page):
                asset = match.group(1).lower()
                if asset in assets:
                    found[asset] = match.group(0)
                    self.signed[(login, asset)] = (_expiry(match.group(0), now), match.group(0))
            if len(self.signed) > MAX_SIGNED:
                self.signed = {key: kept for key, kept in self.signed.items() if kept[0] > now + 60}
            while len(self.signed) > MAX_SIGNED:
                del self.signed[min(self.signed, key=lambda key: self.signed[key][0])]
        return found

    def _comments(self, base, number, total):
        """The newest comments, oldest first, and the count of older ones that the page leaves out."""
        if not total:
            return [], 0
        pages = max(1, math.ceil(total / COMMENT_PAGE))
        shown = []
        for page in range(pages, 0, -1):
            values = self._get(f'{base}/issues/{number}/comments?per_page={COMMENT_PAGE}&page={page}')
            if not isinstance(values, list):
                raise ServiceError(502, 'GitHub returned an invalid list.')
            shown = values + shown
            if len(shown) >= MAX_COMMENTS:
                break
        shown = shown[-MAX_COMMENTS:]
        return [_comment_entry(item) for item in shown if isinstance(item, dict)], max(0, total - len(shown))

    def _merge_method(self, base):
        """The first way of merging that the repository allows, squash first. GitHub gives these settings only to an
        account that can push, so None means the account cannot merge here, or GitHub did not say."""
        repository = self._optional(base) or {}
        return next((method for method, setting in MERGE_METHODS if repository.get(setting)), None)

    def item(self, repository, number):
        owner, name, number = target(repository, number)
        base = self._base(owner, name)
        issue = self._get(f'{base}/issues/{number}')
        if not isinstance(issue, dict) or 'number' not in issue:
            raise ServiceError(502, 'GitHub returned an issue that Coconut cannot show.')
        entries, more = self._comments(base, number, _count(issue.get('comments')) or 0)
        state = 'open' if issue.get('state') == 'open' else 'closed'
        post, body = _post(issue.get('body'))
        result: dict = dict(kind='issue', repository=f'{owner}/{name}', number=number, title=_text(issue.get('title'), 1000),
                      body=clean(body), post=self._post_images(base, number, post) if post else None,
                      state=state, state_reason=issue.get('state_reason'),
                      author=_person(issue.get('user')), labels=_labels(issue),
                      assignees=[person for person in map(_person, issue.get('assignees') or []) if person],
                      created_at=issue.get('created_at'), updated_at=issue.get('updated_at'),
                      closed_at=issue.get('closed_at'), url=issue.get('html_url'),
                      viewer=self.business().connection.account().get('login'), comments=entries,
                      more_comments=more, pull=None)
        if issue.get('pull_request') is not None:
            result.update(kind='pull', pull=self._pull_details(base, number, entries, result))
        elif self._is_todo(owner, name):
            self._name([result['author'], *result['assignees'], *(entry['author'] for entry in entries)])
        return result

    def _is_todo(self, owner, name):
        """An issue of the repository of the to-dos (github_todos.py), which the apps show as a to-do: its title, its
        assignee, its text and its comments, with people by their names."""
        business = self.business()
        return f'{owner}/{name}'.lower() == f'{business.owner}/{work_repository()}'.lower()

    def _name(self, people):
        """Adds the name of each person that has one on GitHub (GitHubBusiness.names)."""
        people = [person for person in people if person]
        names = self.business().names(person['login'] for person in people)
        for person in people:
            if names.get(person['login']):
                person['name'] = names[person['login']]

    def _pull_details(self, base, number, entries, result):
        pull = self._get(f'{base}/pulls/{number}')
        merged = bool(pull.get('merged'))
        if merged:
            result['state'] = 'merged'
        reviews = self._optional(f'{base}/pulls/{number}/reviews?per_page=100')
        # A review shows in the conversation when it says something or decides: an approval, a change request.
        shown = [_review_entry(review) for review in reviews if isinstance(review, dict)
                 and (clean(review.get('body')) or review.get('state') in ('APPROVED', 'CHANGES_REQUESTED'))] \
            if isinstance(reviews, list) else []
        entries.extend(shown)
        entries.sort(key=lambda entry: (entry['created_at'] or '', entry['id']))
        head = pull.get('head') or {}
        sha = head.get('sha')
        sha = sha if isinstance(sha, str) and SHA.fullmatch(sha) else None
        open_pull = pull.get('state') == 'open'
        return dict(draft=bool(pull.get('draft')), merged=merged, merged_at=pull.get('merged_at'),
                    merged_by=(_person(pull.get('merged_by')) or {}).get('login'),
                    mergeable=pull.get('mergeable') if isinstance(pull.get('mergeable'), bool) else None,
                    mergeable_state=pull.get('mergeable_state') if isinstance(pull.get('mergeable_state'), str) else None,
                    head_sha=sha, head_ref=_text(head.get('ref'), 200),
                    base_ref=_text((pull.get('base') or {}).get('ref'), 200),
                    additions=_count(pull.get('additions')), deletions=_count(pull.get('deletions')),
                    changed_files=_count(pull.get('changed_files')), commits=_count(pull.get('commits')),
                    checks=self._checks(base, sha) if open_pull and sha else None,
                    review=self._review(base, number, pull) if open_pull else None,
                    merge_method=self._merge_method(base) if open_pull else None)

    def files(self, repository, number):
        """The changed files of a pull request with their patches. A patch past the size that a phone shows well is
        left out, and the file says so."""
        owner, name, number = target(repository, number)
        base = self._base(owner, name)
        files, budget = [], PATCH_BUDGET
        for page in range(1, MAX_FILES // FILES_PAGE + 1):
            values = self._get(f'{base}/pulls/{number}/files?per_page={FILES_PAGE}&page={page}')
            if not isinstance(values, list):
                raise ServiceError(502, 'GitHub returned an invalid list.')
            for value in values:
                if not isinstance(value, dict) or not isinstance(value.get('filename'), str):
                    continue
                patch = value.get('patch') if isinstance(value.get('patch'), str) else None
                large = patch is not None and (len(patch) > MAX_PATCH or len(patch) > budget)
                if patch is not None and not large:
                    budget -= len(patch)
                files.append(dict(path=_text(value['filename'], 400), previous_path=_text(value.get('previous_filename'), 400) or None,
                                  status=value.get('status') if isinstance(value.get('status'), str) else 'modified',
                                  additions=_count(value.get('additions')) or 0, deletions=_count(value.get('deletions')) or 0,
                                  patch=None if large else patch, too_large=large))
            if len(values) < FILES_PAGE:
                break
        return dict(files=files)

    def comment(self, repository, number, data, request_key, since=None, shown=None, account='', authors=(), hold=None):
        """Post a comment once for each request key. With `since` (the tap of a team card, team_asks), the issue
        must still be the one that the card shows, and the search for an earlier post reads every comment since then.
        A marker of this login or of `authors` (earlier posters) counts. `hold(login)` runs just before the POST."""
        owner, name, number = target(repository, number)
        body = data.get('body')
        if not isinstance(body, str) or not body.strip() or len(body) > MAX_BODY:
            raise ServiceError(400, 'Write a comment of up to 60,000 characters.')
        if '<!-- coconut-' in body.lower():
            raise ServiceError(400, 'Remove the Coconut marker from the comment.')
        base = self._base(owner, name)
        marker = f'<!-- coconut-comment:{request_key} -->'
        # A comment that GitHub took before its answer was lost is found again, so a second Send posts nothing.
        issue = self._get(f'{base}/issues/{number}')
        total = _count(issue.get('comments')) or 0
        entry = None
        if since:
            # A moved issue answers from its new place: the person did not see that one.
            if not re.fullmatch(rf'https://github\.com/{re.escape(owner)}/{re.escape(name)}/(issues|pull)/{number}',
                                str(issue.get('html_url')), re.I):
                raise ServiceError(409, 'This issue moved on GitHub. Nothing was posted.')
            # An issue closed after the card was shown (or a pull request merged) closes the card (decision_freshness).
            if issue.get('state') == 'closed' and str(issue.get('closed_at') or '') > (shown or since):
                raise ServiceError(409, 'This issue closed on GitHub. Nothing was posted.')
            # Only a comment of this login counts: another person on the issue could write the marker.
            login = str(self.business().connection.account().get('login') or '').lower()
            if not login:
                raise ServiceError(502, 'Coconut could not confirm your GitHub account. Nothing was posted.')
            # The login that the card showed (`account`), when the phone knew one, must be the one that posts.
            if account and account.lower() != login:
                raise ServiceError(409, 'Your GitHub account changed. Open the card again.')
            entry = next((_comment_entry(item) for item in self.business()._pages(
                f'{base}/issues/{number}/comments?since={since}') if isinstance(item, dict)
                and marker in (item.get('body') or '')
                and str((item.get('user') or {}).get('login') or '').lower() in {login, *authors}), None)
        elif total:
            page = max(1, math.ceil(total / COMMENT_PAGE))
            for item in self._get(f'{base}/issues/{number}/comments?per_page={COMMENT_PAGE}&page={page}') or []:
                if isinstance(item, dict) and marker in (item.get('body') or ''):
                    entry = _comment_entry(item)
                    break
        if entry is None:
            if hold:
                hold(login)
            entry = _comment_entry(self.business()._call('POST', f'{base}/issues/{number}/comments',
                                                         dict(body=body.rstrip() + '\n\n' + marker)))
        if issue.get('pull_request') is None and self._is_todo(owner, name):
            self._name([entry['author']])
        return entry

    def set_state(self, repository, number, data):
        owner, name, number = target(repository, number)
        state, reason = data.get('state'), data.get('reason')
        if state not in ('open', 'closed') or reason not in (None, 'completed', 'not_planned'):
            raise ServiceError(400, 'Choose open or closed, and completed or not planned.')
        base = self._base(owner, name)
        issue = self._get(f'{base}/issues/{number}')
        if issue.get('pull_request') is not None:
            self.business()._call('PATCH', f'{base}/pulls/{number}', dict(state=state))
        else:
            change = dict(state=state)
            if state == 'closed':
                change['state_reason'] = reason or 'completed'
            self.business()._call('PATCH', f'{base}/issues/{number}', change)
        return self.item(f'{owner}/{name}', number)

    def merge(self, repository, number, data):
        owner, name, number = target(repository, number)
        sha = data.get('sha')
        if not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{40}', sha):
            raise ServiceError(400, 'Name the head commit that you reviewed.')
        base = self._base(owner, name)
        pull = self._get(f'{base}/pulls/{number}')
        if pull.get('merged'):
            return self.item(f'{owner}/{name}', number)
        if (pull.get('head') or {}).get('sha') != sha:
            raise ServiceError(409, 'The pull request changed since you opened it. Read the new commits, then merge.')
        method = self._merge_method(base)
        if not method:
            raise ServiceError(403, 'The GitHub login of this Mac cannot merge in this repository.')
        # GitHub merges only the head that the person saw: a newer push makes it refuse.
        self.business()._call('PUT', f'{base}/pulls/{number}/merge', dict(sha=sha, merge_method=method))
        return self.item(f'{owner}/{name}', number)


def mutate_github_item(service, method, parts, data, request_key, fingerprint):
    """A write to an issue or a pull request. A repeated request key answers with the saved result, which is saved only
    after GitHub confirmed the write (business.mutate_business)."""
    if not isinstance(data, dict):
        raise ServiceError(400, 'Send a JSON object for this GitHub action.')
    client = service.github_items
    fingerprint = hashlib.sha256((fingerprint + str(service.github_access.account().get('login'))).encode()).hexdigest()
    with service.business.write_lock:
        with service._read_view() as view:
            receipt = view.db.execute('SELECT fingerprint,response FROM requests WHERE key=?', (request_key,)).fetchone()
        if receipt:
            if not hmac.compare_digest(receipt[0], fingerprint):
                raise ServiceError(409, 'This request key belongs to a different change.')
            return json.loads(receipt[1])
        repository, number = data.get('repository'), data.get('number')
        if method == 'POST' and parts == ['comments']:
            if set(data) - {'repository', 'number', 'body'}:
                raise ServiceError(400, 'Send the repository, the number and the comment.')
            result = client.comment(repository, number, data, request_key)
        elif method == 'PATCH' and parts == []:
            if set(data) - {'repository', 'number', 'state', 'reason'}:
                raise ServiceError(400, 'Send the repository, the number and the state.')
            result = client.set_state(repository, number, data)
        elif method == 'POST' and parts == ['merge']:
            if set(data) - {'repository', 'number', 'sha'}:
                raise ServiceError(400, 'Send the repository, the number and the head commit.')
            result = client.merge(repository, number, data)
        else:
            raise ServiceError(404, 'This GitHub action was not found.')
        with service.transaction():
            service.db.execute('INSERT INTO requests(key,fingerprint,response) VALUES (?,?,?)',
                               (request_key, fingerprint, encoded(result)))
        return result
