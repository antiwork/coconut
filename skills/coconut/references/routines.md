# Routines that spend model tokens only when there is work

A Coconut routine is a file `<name>.md` in the folder `calendar` of the agent's profile folder, in the format of mote's calendar. An agent whose mote home is a folder of a git repository (`mote-home.json`) keeps its routines in that folder's `calendar` instead. Coconut's clock runs it on its schedule as one turn in the agent's chat, on any harness. Each run costs model tokens, also when it finds nothing to do. Coconut never runs a program for a routine.

```
---
name: New issues
when: 0 8 * * 1-5
skills: issue-triage
folder: /path/to/the/repo
---
First run `python3 scripts/new-issues.py` in `/path/to/the/profile`. If it prints nothing, stop now and reply with nothing.
Otherwise triage the issues that it lists.
```

- `when`: five cron fields, `every 30m` (also h and d), or one date and time. Times are the Mac's. The app also takes
  `weekdays at 8am` and writes it as cron fields.
- A one-time routine's file is removed when its run starts.
- `skills`, `folder`, `context` (routines, this one too, whose last result the run gets first) and `chat` are optional.
- A paused routine is in `calendar/paused/`. The person edits, pauses and runs routines in Coconut too.

A job of Hermes cron still runs on Hermes until the person moves it with `python -m coconut.calendar_routines --move`.

## Spend few tokens

To spend few tokens, tell the routine to run its check command first and stop when it prints nothing. A good check:

1. Exits fast. It reads only what tells whether there is work: an updated time, a revision, a count, or a list of IDs.
2. Compares it with the state that the last run saved in a file beside it, and saves the new state after the comparison.
3. Prints nothing when nothing changed, and the facts that the run needs when something changed.
4. Prints the reason when a read fails, so the run looks.
5. Never prints secrets. It reads credentials from the profile's environment.

## Wait for delegated work

Do not create a routine to poll for the result of a delegated task or of another agent, for example a one-time routine "result pickup in 10 minutes". Each such run is a model turn, and it often finds no result yet.

Call `coconut_wait` with the task ID, and finish your turn. Coconut continues your turn when the task finishes or fails, with its result. For an answer of the person, the card does the same: its answer continues the work.
