"""mote behind the interface of the runner (base.Harness): the harness that Coconut brings with it.

mote (https://github.com/slavingia/mote) is a small agent: one loop, four tools and a home of plain files. Coconut has a
copy of it in `vendor/mote/` of its install folder (scripts/vendor_mote.py), so a Mac needs no install of mote. A run is
`<python> -c "from mote.cli import main; main()" --json [--session <id>]` with that copy on PYTHONPATH and the agent
folder as MOTE_HOME: mote makes its own files there at the first run (SOUL.md, BODY.md, config.json).

The key of the model comes from one of two files of KEY=value lines (key_place). An agent folder that is a mote home
already can have its own `.env` with one of KEYS: then the variables of that file go to the mote process, as the
home's own start of mote gives them. Else the key is in `<data>/mote/mote.env` (mode 0600), the place for a new Mac.
The runner copies no key from one file to the other. mote keeps the keys of KEYS out of its shell commands and masks
each value of a `.env` in what the model reads; the shell of the agent can still read the files of this Mac account.

A home that is a mote home already stays as it is: mote makes its files only in a folder without config.json, and the
runner changes a config.json only when it names no owner. mote runs no turn for such a home, and asks for an owner only
at a terminal. So a new home gets the name of the account of this Mac as its owner (MOTE_OWNER), and so does a
config.json that names none (fill_owner). A home with `.git` in it gets one commit of mote for each turn: that is what
mote does for each home under git (`mote git`), with or without this runner.

The agent calls `mote recall` and `mote state` in its shell, so `<data>/mote/bin/mote` starts the same copy (shim).
"""
from __future__ import annotations

import json
import os
import shlex
import sys
from pathlib import Path

from .base import Harness, base_env, env_file

# The copy of mote: the package `mote` is the folder vendor/mote of the install folder.
VENDOR = Path(__file__).resolve().parents[3] / 'vendor'
START = 'from mote.cli import main; main()'
# The variables that sign mote in to a model provider (mote/secrets.py, PROVIDER).
KEYS = ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'OPENAI_API_KEY', 'MOTE_KEY')
# The counters of mote's usage, with the names of usage.TOKEN_FIELDS.
TOKENS = {'in': 'input_tokens', 'out': 'output_tokens', 'read': 'cache_read_tokens', 'write': 'cache_write_tokens'}


def owner() -> str:
    """The owner of a home that names none: the full name of the account of this Mac, else its login name."""
    import pwd
    try:
        account = pwd.getpwuid(os.getuid())
    except KeyError:
        return os.environ.get('USER') or 'the person who runs this Mac'
    return account.pw_gecos.split(',')[0].strip() or account.pw_name


def fill_owner(home: Path) -> None:
    """Name the owner in the config.json of a home that names none. A config.json that is a link or no JSON object
    stays as it is, and mote reports it at the turn."""
    path = home / 'config.json'
    if path.is_symlink() or not path.is_file():
        return
    try:
        config = json.loads(path.read_text())
    except (OSError, ValueError):
        return
    if isinstance(config, dict) and not str(config.get('owner') or '').strip():
        config['owner'] = owner()
        new = path.with_name('config.json.new')
        new.write_text(json.dumps(config, indent=2) + '\n')
        os.replace(new, path)


class Mote(Harness):
    name = 'mote'
    label = 'mote'
    sign_in = 'Put the key of the model in {file}, as one line ANTHROPIC_API_KEY=... The file has mode 0600.'
    MISSING = 'Coconut on this Mac has no copy of mote. Update Coconut on the Mac.'
    SIGNED_OUT = 'I cannot answer yet: Coconut on this Mac is not set up. Open Coconut on the Mac to finish the set-up.'

    @property
    def key_file(self) -> Path:
        return self.data / 'mote' / 'mote.env'

    def binary(self) -> str | None:
        return str(VENDOR / 'mote') if (VENDOR / 'mote' / 'cli.py').is_file() else None

    def version(self) -> str | None:
        try:
            return (VENDOR / 'mote' / 'VERSION').read_text().split()[0]
        except (OSError, IndexError):
            return None

    def key_place(self, home: Path | None) -> tuple[str | None, dict]:
        """Where the key of a home is, and the variables of that file: 'home' for the `.env` of the agent folder,
        'data' for the key file of the data folder, or None."""
        places = ([('home', home / '.env', False)] if home else []) + [('data', self.key_file, True)]
        for place, path, private in places:
            found = env_file(path, private)
            if any(found.get(name) for name in KEYS):
                return place, found
        return None, {}

    def account(self, home: Path | None = None) -> dict:
        place = self.key_place(home)[0]
        # `key` says only whether a file has a key, and `key_in` which file. Never the value.
        return {'signed_in': place is not None, 'account': None, 'key': place is not None, 'key_in': place,
                'version': self.version(), 'sign_in': self.sign_in.format(file=self.key_file)}

    def prepare(self, home: Path) -> None:
        fill_owner(home)
        # The command `mote` for the shell of the agent.
        text = (f'#!/bin/sh\nPYTHONDONTWRITEBYTECODE=1 PYTHONPATH={shlex.quote(str(VENDOR))} exec {shlex.quote(sys.executable)} -c '
                f'{shlex.quote(START)} "$@"\n')
        shim = self.data / 'mote' / 'bin' / 'mote'
        try:
            if not shim.is_file() or shim.read_text() != text:
                shim.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                shim.write_text(text)
                shim.chmod(0o700)
        except OSError:
            pass

    def command_line(self, home: Path, session: str | None) -> tuple[list[str], dict]:
        env = base_env()
        env.update(self.key_place(home)[1])
        env.update(PYTHONPATH=str(VENDOR), MOTE_HOME=str(home), MOTE_OWNER=owner(), PYTHONDONTWRITEBYTECODE='1',
                   PATH=os.pathsep.join(filter(None, (str(self.data / 'mote' / 'bin'), env.get('PATH')))))
        return [sys.executable, '-c', START, '--json'] + (['--session', session] if session else []), env

    def prompt(self, text: str) -> dict:
        return {'type': 'prompt', 'text': text}

    def stop(self) -> dict:
        return {'type': 'stop'}

    def events(self, line: str, run: dict):
        """The events of one line of `mote --json`: the session, a note, or a patch of the state of the turn. The idle
        state ends the turn, and its stop reason gives the outcome."""
        try:
            event = json.loads(line)
        except ValueError:
            return
        if not isinstance(event, dict):
            return
        kind = event.get('type')
        if kind == 'session' and isinstance(event.get('id'), str):
            yield 'session', event['id']
            if isinstance(event.get('model'), str):
                yield 'usage', {'model': event['model']}
        elif kind in ('note', 'error') and str(event.get('text') or event.get('message') or '').strip():
            yield 'note', ' '.join(str(event.get('text') or event.get('message')).split())
        if kind != 'state' or not isinstance(event.get('patch'), dict):
            return
        patch = event['patch']
        said = run.setdefault('said', set())
        messages = [(key, message) for key, message in (patch.get('messages') or {}).items()
                    if isinstance(message, dict) and key not in said and str(message.get('text') or '').strip()]
        for key, message in sorted(messages, key=lambda item: item[1].get('at') or 0):
            said.add(key)
            yield 'send', key, str(message['text'])
        if isinstance(patch.get('model'), str):
            yield 'usage', {'model': patch['model']}
        if isinstance(patch.get('usage'), dict):
            # The state has what this process used, and a process runs one turn. A patch holds only the counters that
            # changed, and the first patch of a process holds those of the turn before: the runner keeps the newest
            # value of each, so at the idle state it has the usage of this turn.
            yield 'usage', {TOKENS[name]: int(count or 0) for name, count in patch['usage'].items() if name in TOKENS}
        if patch.get('state') == 'idle':
            stop = patch.get('stop')
            if stop == 'end_turn' or (said and stop in ('max_tokens', 'refusal')):
                yield 'end', 'success'
            else:
                yield 'end', 'cancelled' if stop == 'cancelled' else 'failed'


HARNESS = Mote
