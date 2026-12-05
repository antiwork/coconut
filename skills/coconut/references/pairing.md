# Pair an iPhone with this Mac

The iPhone and the Mac pair once. After that, the iPhone reaches the Mac through the relay, end-to-end encrypted. Normal updates do not need a new pairing.

## Pair with a code from the iPhone

Before a pairing, Coconut on the iPhone shows one command, `pair <code>`, with a **Copy the command** button. The person sends it to you, for example in Telegram or in a chat with Coconut. On this Mac, run:

```
/Applications/Coconut.app/Contents/Helpers/coconut pair <code>
```

The command prints `Sending the setup to the iPhone.`, then `Waiting for the iPhone to pair.`, then `The iPhone is paired with this Mac.` The iPhone then pairs by itself.

On a Mac for a team only, with the phones of the members on, the phone of a member pairs with `coconut pair <code> <member> [<team>]`. Add `--of <member ID>` when the member also has a Mac in the space: the phone then also shows and answers the blockers of the agents for that person.

If this Mac has no Coconut, install it and pair in one step:

```
curl -fsSL https://coconut-updates.gumroad.workers.dev/install | bash -s <code>
```

Run it with `terminal`. The script does these steps:

1. It installs the newest notarized Coconut.app, if this Mac has no usable one. It checks the download, the code signature, the team ID, and Gatekeeper.
2. It opens the app, which sets up Coconut. The setup can take a few minutes.
3. It waits for the service and the relay.
4. It turns on automatic updates.
5. It runs `coconut pair <code>`.
6. It prints a note for the agent: how to turn automatic updates off, and how to update Coconut.

Tell the person the note. Ask whether to keep automatic updates on. The script is safe to run again. It keeps an installed Coconut.app that can do the setup.

## Rules for the code

- The code has 26 letters and digits. A different text is not a Coconut code.
- The code works once, for ten minutes, and only for the iPhone that made it.
- Telegram does not encrypt a chat with a Telegram bot end to end. After the iPhone pairs, the code is useless.
- If the code expired, the command says so. Ask the person to make a new code on the iPhone.

## Pair again

- The iPhone app shows a new code when the code ends, and on a new installation.
- A person without an agent installs Coconut.app from `https://coconut-updates.gumroad.workers.dev/mac/download`, opens it, chooses **Set Up** in its alert, and runs `coconut pair <code>` in Terminal.

## Pitfalls

- `coconut pair` needs a running service and a relay route. If `coconut status` shows `Relay: not installed`, the setup is not complete. See `references/troubleshooting.md`.
- Do not store a code in memory or in a file.
