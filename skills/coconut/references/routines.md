# Routines that spend model tokens only when there is work

A routine is a file `<name>.md` in the folder `calendar` of your agent folder. Coconuts does not run routines. Each run costs model tokens, also when it finds nothing to do.

```
---
name: New issues
when: 0 8 * * 1-5
---
First run `python3 scripts/new-issues.py` in `/path/to/the/agent/folder`. If it prints nothing, stop now and reply with nothing.
Otherwise triage the issues that it lists.
```

`when` is five cron fields.

## Spend few tokens

To spend few tokens, tell the routine to run its check command first and stop when it prints nothing. A good check:

1. Exits fast. It reads only what tells whether there is work: an updated time, a revision, a count, or a list of IDs.
2. Compares it with the state that the last run saved in a file beside it, and saves the new state after the comparison.
3. Prints nothing when nothing changed, and the facts that the run needs when something changed.
4. Prints the reason when a read fails, so the run looks.
5. Never prints secrets. It reads credentials from the environment of the agent.

Do not create a routine that polls for the result of other work, for example a one-time routine "result pickup in 10 minutes". Each such run is a model turn, and it often finds no result yet. For an answer of the person, open a GitHub issue assigned to them, and read it at your next turn (`gh issue view <number> --comments`). Coconuts does not watch GitHub, so their comment or tick starts no turn by itself.
