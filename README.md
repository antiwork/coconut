# Coconut

Coconut is an app for iPhone and Mac where you work with AI agents. The agents run on your own Mac. When one needs a decision from you, it opens a GitHub issue for you, and you answer with a comment or a tick in its body.

Most apps ask you to work for them: you open them, learn them, and keep them tidy. Coconut is built the other way. The agents do the work, and you see only what needs you.

## What is in it

- **Inbox.** The GitHub issues that wait for you, one each, as GitHub has them.
- **Chats.** Chats with your agents and with the members of your space.
- **Pages.** Things an agent makes for you: your notes, a report, this month's spending. You ask for a page, and you change it the same way.
- **Agents.** Each agent is a folder of plain files on your Mac: its instructions, memory, skills and calendar. You choose what runs them: mote, Claude Code or Codex.

## Install

You need a Mac with macOS 15 or later and an iPhone with iOS 18 or later.

1. Run this command in Terminal on your Mac. It installs Coconut.app and starts Coconut:

```bash
curl -fsSL https://coconut-updates.gumroad.workers.dev/install | bash
```

2. Open Coconut in the Applications folder. Its window makes your space, with your agent.
3. [Install the iPhone app](https://testflight.apple.com/join/BftxmcBQ). The window shows a code for it. Then point the camera of the iPhone at the pairing code in the window. An agent pairs a phone in a terminal: see [Pair the iPhone](docs/install-and-update.md#pair-the-iphone).
4. In the same window, press **Start** at "Finish the set-up with Claude Code". [Claude Code](https://code.claude.com/docs/en/setup) opens in Terminal and does the rest: the skills of your agent, its model, and GitHub. It asks you two questions. Without Claude Code, see [Finish the set-up](docs/install-and-update.md#finish-the-set-up-the-skills-the-model-and-github).

Your iPhone reaches the Mac through an encrypted relay, so the Mac needs no VPN and no open port. To update, run `coconut update`. More in [install and update](docs/install-and-update.md).

## Where it stands

Coconut is early. The Inbox and the chats work today, on iPhone and on Mac. Pages work, and much of the rest is being built in the open.

## Development

Work directly on `main`. Check each change by hand, then push: the repository has no automated tests. Read [AGENTS.md](AGENTS.md) first: it holds the design rules. See [architecture](docs/architecture.md), [relay transport](docs/relay-transport.md), [docs/exact.md](docs/exact.md) and [mac/README.md](mac/README.md).

## Removal

See [Remove Coconut](docs/install-and-update.md#remove-coconut).

## License

[MIT](LICENSE.md).
