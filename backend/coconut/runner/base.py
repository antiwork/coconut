"""The one interface of a harness for the runner (__main__.py). A harness module fills it and names its class HARNESS.

A harness owns one run: the model calls, the context and the tools. The runner owns the rest: which turn runs, the
session of each chat, what goes to the chat, the stop and the usage row. So a module says only these things:

- where the program of the harness is, whether it is there and whether it is signed in;
- the command line and the environment of one run for a chat, with the session to continue;
- the input line that starts a turn, and the input line that stops it;
- what one line of its output means, as events (Harness.events).

The runner reads no store of a harness. It knows a session only by the ID that the harness printed.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

# The variables of the runner's environment that a harness process gets, with each LC_* variable (base_env): the
# account, the shell, the locale, the terminal, the time zone, the temporary folder, the SSH agent, the TLS
# certificates and the folder where Claude Code keeps its login. No key or token of the service reaches a harness.
INHERITED = ('HOME', 'USER', 'LOGNAME', 'PATH', 'SHELL', 'TMPDIR', 'LANG', 'TERM', 'TZ', 'SSH_AUTH_SOCK',
             '__CF_USER_TEXT_ENCODING', 'SSL_CERT_FILE', 'SSL_CERT_DIR', 'CLAUDE_CONFIG_DIR')


def base_env() -> dict:
    return {name: value for name, value in os.environ.items() if name in INHERITED or name.startswith('LC_')}


def find_command(variable: str, name: str, *paths) -> str | None:
    """The program of a harness: the path in the variable, the name on the PATH, or the first of `paths` that is there."""
    named = os.environ.get(variable)
    for path in (named, shutil.which(name), *paths):
        if path and Path(path).is_file() and os.access(path, os.X_OK):
            return str(path)
    return None


def env_file(path: Path, private: bool = False) -> dict:
    """The variables of a file of KEY=value lines. With `private`, the file is Coconuts' own and holds a key, so only
    the person of this Mac may read it: a file that others can read gets mode 0600 here."""
    try:
        if private and path.stat().st_mode & 0o077:
            os.chmod(path, 0o600)
        lines = path.read_text().splitlines()
    except (OSError, UnicodeDecodeError):
        return {}
    found = {}
    for line in lines:
        name, mark, value = line.strip().partition('=')
        name, value = name.removeprefix('export ').strip(), value.strip()
        if mark and name and not name.startswith('#'):
            if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
                value = value[1:-1]
            found[name] = value
    return found


class Harness:
    # The name of the setting, and the name for a person.
    name = ''
    label = ''
    # What the agent writes into the chat when the harness cannot run a turn.
    MISSING = ''
    SIGNED_OUT = ''
    # The file of an agent folder that says who the agent is, in the words of a person. The harness reads it at each run.
    persona = ''
    # True for a harness that answers with a key of a model that Coconuts keeps for it (set_key).
    takes_key = False
    # What `key` adds after it kept a key: when the harness reads another key first.
    key_note = ''

    def __init__(self, data: Path):
        # The data folder of the service. A harness keeps its key file in a folder of its own there.
        self.data = data

    def binary(self) -> str | None:
        """The path of the program of the harness, or None when this Mac does not have it."""
        raise NotImplementedError

    def installed(self) -> bool:
        return self.binary() is not None

    def account(self, home: Path | None = None) -> dict:
        """For the agent folder `home`, or for this Mac without one: `signed_in` (None when the harness did not say), `account` (the label that the harness itself reports, or None) and `sign_in` (how a person signs
        it in). More keys are facts for `status`, never a secret."""
        raise NotImplementedError

    def has_key(self, home: Path | None = None) -> bool | None:
        """Whether the key of the model is there, for the agent folder `home`. None for a harness that takes no key.
        It reads files only and runs no program, so the setup window can ask every two seconds."""
        return None

    def signed_in(self, wait: float = 10) -> bool | None:
        """For a harness that signs in by itself: whether it is signed in. It can run a program, for at most `wait`
        seconds. None when nobody knows, and for a harness that takes a key (has_key says it)."""
        return None

    def set_key(self, text: str) -> None:
        """Keep the key of the model: one key, or one line NAME=value. A ValueError says why not, without the key."""
        raise ValueError(f'{self.label} takes no key of a model. It signs in by itself: {self.sign_in}')

    def remove_key(self) -> bool:
        """Remove the key that set_key kept. Return whether one was there."""
        return False

    def prepare(self, home: Path) -> str | None:
        """Make the agent folder ready for a run. Return None, or what the agent writes into the chat when the folder
        cannot run a turn. Most harnesses need nothing."""

    def session_lost(self, home: Path, session: str) -> bool:
        """Whether the harness no longer has the session, when it can say so before a run. Else the output says it
        (the event `lost`). Only these two forget a session: a run that fails in another way keeps it."""
        return False

    def command_line(self, home: Path, session: str | None) -> tuple[list[str], dict]:
        """The arguments and the environment of one run for a chat of the agent folder `home`. With `session`, the run
        continues that session. The run works in `home`."""
        raise NotImplementedError

    def prompt(self, text: str) -> dict:
        """The input line that starts a turn with this text."""
        raise NotImplementedError

    def stop(self) -> dict:
        """The input line that stops the running turn."""
        raise NotImplementedError

    def events(self, line: str, run: dict):
        """Yield the events of one line of the output. `run` is a dict of this one process, for what the harness must
        remember between lines. The events:

        - ('session', id): the session of the run. The runner keeps it for the next turn of the chat.
        - ('send', key, text): one complete message of the agent. A key goes to the chat once.
        - ('text', piece): the next piece of the message that the agent writes now. The chat shows the pieces as a
          draft until the `send` of that message. A harness that has no pieces sends none.
        - ('usage', fields): fields of the usage of the turn (usage.GATEWAY_USAGE). A later value replaces an earlier one.
        - ('note', text): why a turn failed, for the log.
        - ('end', outcome): the end of the turn: 'success', 'cancelled' or 'failed'.
        - ('lost',): the harness no longer has the session of the run. The runner starts the turn again in a new one.
        """
        raise NotImplementedError
