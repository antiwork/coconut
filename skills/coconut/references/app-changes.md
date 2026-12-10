# Changing the Coconuts app, the tool or the service

The source is the repository `antiwork/coconut`. The install folder `~/Coconut` is not the place to edit.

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
2. Mac: compare with the `Coconut.app` line of `coconut status` (the build is in parentheses).
3. Report for each device: on it now, or which build brings it. Say what you did not see yourself.

## Check by hand

The repository has no tests, and `AGENTS.md` asks for none. Check the change by hand before the push.

- The app: `docs/exact.md` tells how to build it, run it, and take a screenshot.
- The service and the scripts: run `python3 -m compileall -q backend scripts`, then import each module that you changed. Call the functions that you changed against a backup copy of the database, never the live file.
