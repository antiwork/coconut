# Pair the phone of a member with this Mac

The phone and the Mac pair once. After that, the phone reaches the Mac through the relay, end-to-end encrypted. Normal updates do not need a new pairing.

## Pair with a code from the phone

The phones of this Mac must be on: `coconut settings team-phones on`. Before a pairing, Coconut on the phone shows a one-time code. The person sends it to you, for example in Telegram. On this Mac, run:

```
/Applications/Coconut.app/Contents/Helpers/coconut pair <code> <member> [<team>]
```

`<member>` is the member of the space who owns the phone. Add `--of <member ID>` when the member also has a Mac in the space: the phone then also shows and answers the blockers of the agents for that person. The phone then pairs by itself.

The install script (`curl -fsSL https://coconut-updates.gumroad.workers.dev/install | bash -s <code>`) runs `coconut pair <code>` with no member. That command stops with a line, so the script installs Coconut but pairs no phone. Run the command above after it.

## Rules for the code

- The code has 26 letters and digits. A different text is not a Coconut code.
- The code works once, for ten minutes, and only for the iPhone that made it.
- Telegram does not encrypt a chat with a Telegram bot end to end. After the iPhone pairs, the code is useless.
- If the code expired, the command says so. Ask the person to make a new code on the iPhone.

## Pair again

- The phone shows a new code when the code ends, and on a new installation.
- A person without an agent installs Coconut.app from `https://coconut-updates.gumroad.workers.dev/mac/download`, opens it, chooses **Set Up** in its alert, and runs `coconut pair <code> <member>` in Terminal.

## Pitfalls

- `coconut pair` needs a running service and the phones on. If `coconut status` shows `Relay: not installed`, run `coconut settings team-phones on`. See `references/troubleshooting.md`.
- Do not store a code in memory or in a file.
