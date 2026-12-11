# Changing the Coconuts app, the tool or the service

The source is the repository `antiwork/coconuts-for-work`. The install folder `~/Coconut` is not the place to edit.

- `exact/` is the app for the phone and the Mac (`docs/exact.md`).
- `mac/` is Coconut.app without a window: the login items, the updates and the `coconut` tool.
- `backend/coconut/service.py` is the one service (`docs/architecture.md`).

## Procedure

1. Confirm the request against `origin/main` before you say anything about current behavior. A person who describes how the app works may describe the change that they want. `git fetch origin main` and `git grep ... origin/main -- exact mac backend` show what the app does today.
2. Work in a fresh worktree: `git worktree add -b <topic> <path> origin/main`. The main checkout often holds the uncommitted work of another session; never stash or reset it.
3. Follow `AGENTS.md` of the repository: its design rules, the check by hand, and the line at the end of each commit message.
4. When the change works, rebase onto the latest `origin/main`, `git push origin HEAD:main`, and confirm that `git rev-parse HEAD origin/main` match. Keep the changes of other people. Never force-push `main`. Revert a change that is confirmed broken, then fix forward.
5. Report: the commit, what changed, what you checked by hand and what you did not, and whether it reached the devices of the person.

## Releases

Read `CONTRIBUTING.md` and `git ls-tree origin/main .github/workflows/` before you promise a release. Do not start a release: the release agent starts it twice a day. Say plainly in the reply that the fix is on `main` but not on the devices yet.

## A bug report about the data of the person

The person sees the installed service, not `main`. Before you write a fix:

1. Grep `origin/main` and `git log origin/main -- <module>` for a recent fix.
2. Compare with the code that runs: `~/Coconut/backend/coconut/` is the installed service. When it lacks the module or still has the old logic, the cause is the old build.
3. Read the live data read-only: `sqlite3 -readonly ~/Coconut/.runtime/host/coconut.sqlite3`. Request results are in `.runtime/host/logs/service.log` as `coconut.request_timing` lines.
4. Prove the fix on a copy, never on the live file: `sqlite3 <live db> ".backup $TMPDIR/copy.sqlite3"`, run the changed module against the copy, print before and after for each row, then delete the copy.

## The requested feature is already on main

A short request ("Coconuts needs to be X") is often for something that landed on `main` but has not reached the devices of the person. Grep `origin/main` for the words of the feature, and read `docs/`. Then build nothing, and answer what the person needs: is it on their Mac and their phone?

1. Find the commit and its build number. A build number is the commit count: `git rev-list --count <sha>`.
2. Mac: compare with the `Coconut.app` line of `coconuts status` (the build is in parentheses).
3. Report for each device: on it now, or which build brings it. Say what you did not see yourself.

## Check by hand

`mac/`, `backend/` and `scripts/` have no tests. Check a change there by hand before the push: run `python3 -m compileall -q backend scripts`, then import each module that you changed, and call the functions that you changed against a backup copy of the database, never the live file. The app's look, `docs/exact.md` tells how to run it and take a screenshot.

`exact/` does have tests, and `bun exact.mjs verify` is the gate for every change there (2026-12-10):

- Run it from `exact/` as `PATH=$HOME/.cargo/bin:$PATH bun exact.mjs verify > /tmp/verify.log 2>&1 &`. Cargo must come from `$HOME/.cargo/bin` (`/usr/local/bin/cargo` is x86_64 and dies EBADARCH). It takes 10 to 12 minutes and prints everything at the end, so a foreground call gets backgrounded and the log is the only output.
- ⛔ **Change nothing while it runs.** It rebuilds the web bundle and compares it to a freshness stamp: an edit to `app.ts` or `app.contract` in flight ends the run with `web build is stale` and its findings belong to no state of the tree, and deleting a temporary `*.test.contract` ends it with `No such file or directory`. Make every edit first, then run it once.
- Read the summary line, not the finding count alone: the baseline that day was `82 problems (1 failed test, 81 findings)` and the changed tree gave `84 problems (83 findings, the tests passed)`. A higher number with the tests passing is normal, because the suite then reaches a screen it used to abort on. `grep -n "<a test id or an app.contract line>" .exact/verify/web-findings.txt` tells whether a finding is the change's; a count does not.
- To compare against clean `main`, use a second worktree (`git worktree add --detach /tmp/base origin/main`), ⛔ never `git stash` in `~/repos/coconut`: that checkout is shared and a stash takes sibling lanes' work.
- Two self-inflicted findings to avoid: `image "symbol:x" width=16 height=16` adds two `fixed` findings, because a symbol sized in points does not grow with Dynamic Type, so size a symbol with its text style (`font="-exact-subheadline"`) as the rest of `app.contract` does; and a literal colour needs both schemes written out (`light-dark(#000000, #000000)`) for `lower-colour-one-scheme`.
- A test that needs a phone is `test "…" on ios` in `app.test.contract`, which the web runner skips. `bun exact.mjs test ios <file> --sim "iPhone 18 Pro"` runs one file; there is no `--filter`. Four failures on this suite are not the change's (`a launch shows no pairing screen…`, the dark-mode bubble, `a found message…`, `a scroll down on Recent…`): prove it by running the same file in the clean worktree and getting the same four.
- After a rebase, run `bun install` in `exact/` before anything else. `3e6ed99a` had committed `exact/node_modules` as a symlink to one Mac's absolute path, so a rebase replaces the real folder with it and every `bun` verb then fails ELOOP.

## The change is in code but not on a phone

A new grant in `exact/app.ts` (`device.camera`, a new `net.fetch` host, a new `secret.keep`) or a new extension means no shipped binary can take the change over the air: `exact push` answers `its binary predates these sources (capabilities, …)` and the `exact-updates` workflow goes red on every commit until a new TestFlight binary exists. Say "in code, waits on a new binary" and leave the issue open. The binary's own blocker is tracked on gp#5753.
