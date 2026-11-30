# Coconut

Coconut is an app for iPhone and Mac where you work with AI agents. The agents run on your own Mac. When one needs a decision from you, it sends you a card, and you answer with a tap.

Most apps ask you to work for them: you open them, learn them, and keep them tidy. Coconut is built the other way. The agents do the work, and you see only what needs you.

## What is in it

- **Inbox.** The decisions that wait for you, one card each.
- **Chats.** Conversations with your agents and with the people in your team.
- **Pages.** Things an agent makes for you: your notes, a report, this month's spending. You ask for a page, and you change it the same way.
- **Agents.** Each agent is a folder of plain files on your Mac: its instructions, memory, skills and calendar. You choose what runs them: Hermes, mote, Claude Code or Codex.

## Install

You need a Mac with macOS 15 or later and an iPhone with iOS 18 or later. Today the Mac also needs [Hermes](https://github.com/NousResearch/hermes-agent) installed.

1. [Install the iPhone app](https://testflight.apple.com/join/BftxmcBQ) and open it. It shows a command.
2. Run that command in Terminal on your Mac:

```bash
curl -fsSL https://coconut-updates.gumroad.workers.dev/install | bash -s <code>
```

3. The command installs Coconut.app on the Mac and pairs your iPhone. You are done.

Your iPhone reaches the Mac through an encrypted relay, so the Mac needs no VPN and no open port. To update, run `coconut update`. More in [install and update](docs/install-and-update.md).

## Where it stands

Coconut is early. The Inbox and the chats work today, on iPhone and on Mac. Pages work, and much of the rest is being built in the open.

## Development

Work directly on `main`. Check each change by hand, then push: the repository has no automated tests. Read [AGENTS.md](AGENTS.md) first: it holds the design rules. See [architecture](docs/architecture.md), [relay transport](docs/relay-transport.md), [docs/exact.md](docs/exact.md) and [mac/README.md](mac/README.md).

## Removal

On the Mac, open `~/Coconut/Uninstall Coconut.command`. See [Remove Coconut](docs/install-and-update.md#remove-coconut).

## License

[MIT](LICENSE.md).
