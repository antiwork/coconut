"""The state of a session: one JSON object that says what the agent does now. It is not a list of events:
a client reads it whole at any time, from the file beside the session or from `mote serve`, and then gets
the changes as merge patches (RFC 7396: a value replaces, null removes, a key that is absent stays).

    state       "running" or "idle"; `since` is when that began, and `stop` says why a turn ended
    tool_calls  the calls of this turn by id: kind, title, status, at, and ended when it is over
    messages    what the agent wrote in this turn, by id. The newest one at "idle" is the answer
    thought     the newest thought of this turn, {text, at}: a summary where the provider gives no more
    plan        text the agent keeps for the session with `mote state plan`; it can start a new session
    display     JSON the agent sets with `mote state display`, for the client to show as it likes;
                `mote state diff` sends only what is different, as such a patch
    client      what the client sets: its own part, and the only one it may write (PATCH /v1/state, a `state` line of --json)
    seen        the `client` that the model was last told of, with a prompt; equal to `client` when it knows all of it
    user        who the session is with, when it came through `mote serve` with a `user`; `asked` is when they last wrote.
                `users` is who wrote in it and when each last did, when messages come with a `name`: a session of several
    usage, context, model, session, at (the time of the last change)

Names and values are those of the Agent Client Protocol where it has them: the states, the kinds
(read, edit, delete, move, search, execute, fetch, other) and the statuses (in_progress, completed, failed)."""
import fcntl
import json
import os
import time
from pathlib import Path

KINDS = {"search": ("grep", "rg", "find"), "read": ("cat", "head", "tail", "ls", "wc", "less"), "delete": ("rm",),
         "move": ("mv",), "fetch": ("curl", "wget", "mote fetch")}
OWN = ("plan", "display")  # the keys the agent sets itself, from a shell command in another process


def kind(name, args):
    """What a tool call is, for a client that shows it: one word of body language."""
    if name != "bash":
        return name if name in ("read", "edit") else "other"
    command = " ".join(str(args.get("cmd", "")).split())
    return next((k for k, starts in KINDS.items() if command.startswith(tuple(s + " " for s in starts))), "execute")


def merge(target, patch):
    if not isinstance(patch, dict):
        return patch
    out = dict(target) if isinstance(target, dict) else {}
    for key, value in patch.items():
        if value is None:
            out.pop(key, None)
        else:
            out[key] = merge(out.get(key), value)
    return out


def diff(old, new):
    """The merge patch that turns old into new."""
    patch = {key: None for key in old if key not in new}
    for key, value in new.items():
        if key not in old or old[key] != value:
            both = isinstance(old.get(key), dict) and isinstance(value, dict)
            patch[key] = diff(old[key], value) if both else value
    return patch


def owned(patch):
    """Whether a client may send this patch: an object with `client` as its only key, in plain JSON (no NaN, no Infinity)."""
    try:
        json.dumps(patch, allow_nan=False)
    except (ValueError, RecursionError):
        return False
    return isinstance(patch, dict) and set(patch) == {"client"}


def file(session):
    return Path(session).with_suffix(".state.json")


def read(session):
    try:
        return json.loads(file(session).read_text())
    except (OSError, ValueError):
        return {}


def change(session, patch, replace=()):
    """Apply a merge patch to the state on disk and return the new state. A key in `replace` is set whole, not merged. The lock is for the two writers:
    the harness, and `mote state` that the agent runs in its shell while the harness waits for it."""
    path = file(session)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(path) + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        old = read(session)  # `at` always goes up, so a client that waits for another `at` never misses a change
        new = merge({k: v for k, v in old.items() if k not in replace}, {**patch, "at": max(round(time.time(), 2), round(old.get("at", 0) + 0.01, 2))})
        Path(str(path) + ".new").write_text(json.dumps(new))
        os.replace(str(path) + ".new", path)  # a reader never sees half a file
    return new
