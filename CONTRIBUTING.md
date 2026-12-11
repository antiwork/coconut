# Contributing

## Direction

Coconuts is the app to run your business on GitHub, in a natural way, with an agent built in. Next comes a GitHub alternative for businesses: code, accounting and support. It is not a consumer tool.

[VISION.md](VISION.md) has the whole direction. Read it before you start, and check your change against it before you merge. A change that fits a consumer tool better than a business is off track: say so and stop, also when somebody asked for it. Only the owner changes VISION.md. A pull request that changes it, or that removes the sentence above from this file, fails `python3 scripts/vision_check.py`, and `main` does not take it without the owner's review.

## Principle: a thin client over the harness

Coconuts is a client for the harness of each agent. The harness runs each turn and takes it from the service over `/v1/gateway/*` (`backend/coconut/gateway_bridge.py`).

- Before you add a feature, check if the harness already has it. Use the native feature or setting.
- Prefer to delete code. A change that removes a Coconuts layer is better than a change that adds one.
- Keep a Coconuts copy of the data of a harness only when an app must show it. The agent folder owns the files of an agent, and Coconuts changes none of them except the pages with `pages_in_files` (see the table in [architecture](docs/architecture.md#ownership)).

## The service first, then the command, then the app

A capability lands in this order:

1. A function of the service, with a route for a tool of the Mac (the token of the bridge file, as `backend/coconut/team_groups.py`, `_team_route`).
2. A `coconuts` command that calls the route (`mac/Sources/CoconutTool`, `mac/Sources/CoconutKit`). The command line is the full client of the service, and it is what an agent uses: an agent has no special tools, it runs the command in a shell (`skills/coconut`).
3. The phone app, which is one more client. It comes after the command, or with it.

A command is one noun, then a verb, and the noun alone lists: `coconuts space`, `coconuts space join`, `coconuts chat create`. The nouns are the words that the app shows a person: space, member, agent, chat, page, spend. Add no command with an older word (team, direct, phones, group, card). An earlier name keeps working, and the help does not list it.

A pull request that adds a screen for something that the command cannot do says why.

## Changes

- Work directly on `main` and push. Do not open a pull request unless asked.
- Make each commit one focused change and describe the resulting behavior in its message.
- `docs/` holds only setup, architecture and the relay protocol. Fix a page there when your change makes it wrong. Do not add pages for reports, plans or one change.
- Write docs and comments in short, plain sentences in the present tense.

## Show a change that a person can see

Each pull request that changes what a person sees has a screenshot or a video of **before** and of **after**. This is a requirement, and a pull request without them is not ready for review.

- What a person sees: a screen, a tab, a page of the fixture, a text, a color or a motion of the app (`exact/`), the window of the Mac app (`mac/`), the site (`site/`), a page of the relay or the links, the App Store listing.
- Show the phone and the Mac where both show the change, in light and in dark. For a flow or a motion, a video is better than stills.
- Take them from the change as it runs: `bun exact.mjs verify` writes screenshots of each screen into `exact/.exact/verify/`, and `bun exact.mjs web` serves the app. For "before", use a second worktree at `origin/main`.
- Put them in the description, under "Before / After", in a table. Attach the files with `gh pr create --attach ./before.png --attach ./after.png` or `gh pr edit --attach`, or drop them into the description. Never commit them to the repository.
- When nothing that a person sees changes (the service, the docs, a skill, CI), write one line in the description instead: `Before/After: nothing a person sees changes (<why>)`.

The check `evidence` (`scripts/evidence_check.py`) fails a pull request that changes such a file and has neither two pictures or videos nor that line.

## Code

- The backend uses the Python standard library only. Do not add a dependency without a strong reason.
- Keep modules small and single-purpose. Do not grow `backend/coconut/service.py`.
- Do not hold the service lock during subprocess calls, network calls, or full table reads.
- The apps are in `exact/` (`docs/exact.md`). `mac/` holds Coconut.app without a window and the `coconuts` tool, built with SwiftPM (`mac/README.md`).
- The relay is a Cloudflare Worker in plain JavaScript with exact dependency pins.

## Tests

## Keep the company out

Coconuts for Work is for any business. What is specific to Gumroad or Antiwork stays in their own repositories: their
people, their agents, their customers, their numbers, their internal issues. Here, write "the owner" for the person who
decides, "Acme" for a company in an example and "Juno" for an agent in an example.

The check `generic` (`scripts/generic_check.py`) fails a pull request with a line that names the company outside of an
allowed use. An allowed use is structural (a bundle ID, a host of the service, this repository, the publisher of the
license), and the script lists each one with its reason. A new kind of use needs a new entry there, in a pull request
that says why. Run the check on each commit with `git config core.hooksPath .githooks`, once for each clone.

The repository has few tests, one commit hook (the check above) and no regression CI. Do not write tests or run test suites. QA each change by hand
before the push: build it and use it the way a person would (see [AGENTS.md](AGENTS.md)). The release agent starts the
Mac release workflow twice a day.

