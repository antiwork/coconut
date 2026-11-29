# Development

Ship hyper fast, straight to `main`. Small changes, many times a day. Do not open pull requests or long-lived branches
unless the user asks.

The only testing is manual QA. The repository has no automated tests, no commit hook and no regression CI. Do not
write tests or run test suites before a push.

1. Make the change.
2. QA it by hand: build and use the change the way a person would, in the iPhone simulator, the Mac app or the
   running service. Check the exact thing you changed and the screen or flow around it.
3. If it works, merge it in: fetch, rebase onto `origin/main`, resolve every conflict, and push to `main` at once.

Preserve other changes and never force-push `main`. Promptly revert a change that causes a confirmed fault, then fix
forward. In your report, say what you checked by hand and what you did not.

GitHub runs two workflows, `testflight.yml` and `mac-release.yml`, only when the release agent starts them twice a day. Do not start it yourself.

From 2026-12-14, build a new feature of the iPhone or Mac app in `exact/` first: both apps move to Exact in December
(`docs/exact.md`, December 2026).

# Design rules

Read these before you change how data is kept or shared. If a change breaks one, say so in the commit message.

- People and teams own agents and pages. Everything else is a conversation or a to-do.
- An owner's agents and pages are plain files in one folder. Do not keep them in the database. (Target: pages are
  files only on a Mac where `pages_in_files` is on.)
- A team agent is private to its member, unless that member makes it open. (Target.)
- Only conversations, to-dos and shared pages cross between Macs. Do not change that format without a path for older
  Macs.
- One harness runs every agent of a Mac (`coconut harness`). Add no code path for one harness.
- A routine is a calendar file. Coconut's clock never runs a program.
- A change that moves a person's data is a one-time command with a way back. It never runs by itself.
- A new path names the old path that it deletes. State the net lines of each change.
