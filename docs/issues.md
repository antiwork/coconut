# Issues

The inbox of a member is its GitHub issues and pull requests, shown as they are on GitHub. Coconut keeps no copy and no word of its own for them.

| On GitHub | In Coconut |
|---|---|
| An open issue or pull request that the search of the member finds | One item of the inbox |
| A checkbox of the task list in the body | A choice |
| A comment | An answer in words |
| Closed | Done: the item leaves the inbox |
| Assignee, labels | The same, as text |

This replaces the blocker (docs/blockers.md) in steps. The service lists the items and their comments and takes the acts of the member. The blockers still work as before, and an app that knows nothing of `issues` is not changed.

## The setting

The file `issues.json` in the data folder of the service gives a member of a space one GitHub search:

```json
{"<name of the space>": {"<name of the member>": "repo:<owner>/<repo> is:open assignee:<login>"}}
```

- The search is the search of github.com: try it there first. Any search works, for example `is:open label:<label>` or `is:open is:pr review-requested:<login>`.
- A member without a line has no inbox. Without the file nothing runs.
- No name of a repository or of a login is in the code.

The Mac reads GitHub with its own `gh`, as the login of `gh auth status`. The phone never has a GitHub token.

## What the service gives the phone

- `GET /v1/state` has `has.issues` (true when the member has a search), `issues` (the list) and `issues_fault` (the words of `gh` when the last read failed: not signed in, the limit, no network; the last list stays).
- `GET /v1/updates` has `has_issues`, `issues` and `issues_fault` when the cursor moved. A changed list moves the cursor of the member, and so does a search that the setting gave or took from the member.
- `GET /v1/issues/comments?id=<owner>/<repo>#<number>` gives the comments of one item of the list, oldest first. An item that is not in the member's list is refused with 404.

One item: `id` (`<owner>/<repo>#<number>`), `repo`, `number`, `url`, `pull_request`, `title`, `body`, `tasks` (each checkbox of the body: `index`, `text`, `checked`), `state`, `labels`, `assignees`, `author`, `comments` (the count), `created_at`, `updated_at`.

The service reads the search of a member once a minute while a phone of the member asked in the last 15 minutes, at most 50 items.

## What the member does

`POST /v1/issues/act` with `id` and `act`, on an item of the member's own list:

| `act` | Fields | On GitHub |
|---|---|---|
| `comment` | `body` | One comment in the member's words |
| `tick` | `index`, `checked`, `text` (the words of the checkbox as the phone showed them) | The checkbox of the body is ticked or cleared. Refused with 409 when the issue changed since the phone read it, or when two checkboxes have the same words |
| `close` | | The issue is closed as completed. A pull request is refused: it is merged or closed on GitHub |

GitHub records each write as the login of the Mac's `gh`. So each write names the member: a comment ends with `— <name>, in Coconut`, and a tick or a close adds one comment of that form. The answer is the item as it is after the write (`item`, or `closed: true`). A request with an `Idempotency-Key` writes once.

Not here yet: a change of the assignee, and a merge of a pull request.
