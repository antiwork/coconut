# Issues

The inbox of a person is the GitHub issues and pull requests that are assigned to them, shown as they are on GitHub. The phone signs in to GitHub and talks to GitHub itself. Coconut keeps no copy and no word of its own for them.

| On GitHub | In Coconut |
|---|---|
| An open issue or pull request that is assigned to the person | One item of the inbox |
| A checkbox of the task list in the body | A checkbox |
| A comment | A comment |
| Closed | The item leaves the inbox |
| Labels, who opened it | The same, as text |

The Mac is not involved: it reads nothing of GitHub for the phone, writes nothing, and has no routes and no settings file for the inbox. Each read and each write is a request of the phone to GitHub as the person who signed in, so GitHub shows the person as the author of each comment and each change. Coconut adds no words to them.

## The sign-in

The phone signs in with the device flow of GitHub, which needs no secret in the app and no redirect:

1. The phone asks `POST https://github.com/login/device/code` for a code, with the client ID of the Coconut app at GitHub and the scope `repo`.
2. The screen shows the code large, with Open GitHub and Copy. Open GitHub opens `https://github.com/login/device` in the browser, where the person types the code and allows the app.
3. Meanwhile the phone asks `POST https://github.com/login/oauth/access_token` every few seconds, as GitHub says (`interval`, and 5 seconds more after each `slow_down`). When GitHub has the code, the answer has the token, and the screen closes.
4. A code that ended (`expired_token`) and a sign-in that the person cancelled on GitHub (`access_denied`) say so in plain words, with a button for a new code.

The token is only in the secret store of the phone (the Keychain, under the name `coconut-github`), with the login name of the person (`GET /user`). It is in no file, no log, no state of a screen and no request to the Mac. It goes only to `https://api.github.com`.

Sign out (Settings, GitHub) forgets the token. GitHub keeps the permission of the app until the person revokes it at github.com (Settings, Applications, Authorized OAuth Apps). When GitHub answers 401, the phone signs out by itself and says "Sign in to GitHub again." Unpairing the Mac does not sign out of GitHub.

An organization on GitHub can limit the apps that read its repositories. Then the inbox shows nothing of that organization until an owner allows the Coconut app there.

## What the phone reads

Each request has `Authorization: Bearer <token>`, `Accept: application/vnd.github+json` and `X-GitHub-Api-Version: 2022-11-28`.

- The list: `GET /search/issues?q=is:open assignee:@me archived:false&sort=updated&per_page=50`. These are the issues and pull requests assigned to the person, the newest change first, at most 50.
- The comments of one item: `GET /repos/<owner>/<repo>/issues/<number>/comments?per_page=100`, every page (up to 1,000 comments), oldest first.

The phone reads the list once it is signed in, when the Chat tab or Home of the one bar shows, once a minute while it is on the screen, and after each act. When GitHub limits the rate (403 or 429 with `retry-after` or `x-ratelimit-remaining: 0`), the phone keeps the last list, says so in one quiet line, and asks nothing until the time that GitHub gave. A read that fails for another reason also keeps the last list and says why.

## What the phone writes

| The person | On GitHub |
|---|---|
| Writes a comment | `POST /repos/<owner>/<repo>/issues/<number>/comments` with the words of the person, and nothing more |
| Ticks or clears a checkbox | The phone reads the body fresh (`GET /repos/<owner>/<repo>/issues/<number>`), changes that one checkbox and sends the body (`PATCH`, `body`). No comment is added |
| Closes an issue | `PATCH` with `state: closed` and `state_reason: completed`. No comment is added. A pull request has no Close issue: it is merged or closed on GitHub |

A checkbox is found by its number among the checkboxes of the body that are outside a code block. The phone refuses the tick when the words of that checkbox are not the words that the screen showed (the issue changed on GitHub), and when two checkboxes have the same words. It then says why, and the checkbox goes back.

The search of GitHub learns of a write some seconds later. So the list shows the item as the write left it until a read of GitHub shows the same, or for three reads.

GitHub has no key that makes a repeated write harmless, so the phone never sends a write a second time by itself. After a cut the person sends again.

## The fixture of the tests

The tests have no Mac and read nothing from the network (docs/exact.md, "The fixture of the tests"). Their fixture is signed in as `fixture` with three items. Sign out and the sign-in work there too: the sign-in shows a code that GitHub does not know, and the fixture grants it at the first ask.

Not here yet: a change of the assignee, a merge of a pull request, and a review.
