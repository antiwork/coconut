# Contributing

## Principle: a thin client over the harness

Coconut is a client for the harness of the Mac: mote, Claude Code or Codex (`backend/coconut/runtimes.py`). The harness owns each run of a turn.

- Before you add a feature, check if the harness already has it. Use the native feature or setting.
- Prefer to delete code. A change that removes a Coconut layer is better than a change that adds one.
- Keep a Coconut copy of the data of a harness only when an app must show it. Native files own the data (see the table in [architecture](docs/architecture.md#ownership)).

## Changes

- Work directly on `main` and push. Do not open a pull request unless asked.
- Make each commit one focused change and describe the resulting behavior in its message.
- `docs/` holds only setup, architecture and the relay protocol. Fix a page there when your change makes it wrong. Do not add pages for reports, plans or one change.
- Write docs and comments in short, plain sentences in the present tense.

## Code

- The backend uses the Python standard library only. Do not add a dependency without a strong reason.
- Keep modules small and single-purpose. Do not grow `backend/coconut/service.py`.
- Do not hold the service lock during subprocess calls, network calls, or full table reads.
- The iOS app uses SwiftUI, XcodeGen (`ios/project.yml`), and strict concurrency. Generate the project with `xcodegen generate --spec ios/project.yml`.
- The relay is a Cloudflare Worker in plain JavaScript with exact dependency pins.

## Tests

The repository has no tests, no commit hook and no regression CI. Do not write tests or run test suites. QA each change by hand
before the push: build it and use it the way a person would (see [AGENTS.md](AGENTS.md)). The release agent starts the
TestFlight and Mac release workflows twice a day.

