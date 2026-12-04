#!/usr/bin/env python3
"""Let an agent of a team-only Mac answer in its direct chats, or stop it: `coconut team connect-chat` and `disconnect-chat`.

    python3 scripts/team_chat.py connect <agent> [--confirm]
    python3 scripts/team_chat.py disconnect <agent>

`connect` without `--confirm` changes nothing: it prints what it would do and the command that does it. With
`--confirm` it sets `chat` on the record of the agent in the service, so the service gives the turns of the team chat
to the harness of the agent, which polls the bridge of the service (`<data>/gateway/bridge.json`). `disconnect` sets
`chat` to false, so no new turn starts. Both commands are safe to repeat, and neither starts or stops a harness.

A Mac with a person refuses both: its agents answer only that person.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
from shlex import quote as quoted
import sys
import time
import urllib.error
import urllib.request

import host

# A second command for the same agent waits this long, then changes nothing.
LOCK_SECONDS = 10
FULL_MAC = ('This Mac has a person, so its agents answer only that person. An agent answers in the team chat only on a Mac '
            'that runs Coconut for a team only.')
# Requests go to loopback only, never through a proxy from the environment.
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Stop(Exception):
    """A line for the operator, and the end of the command with status 1."""


def call(data: Path, method: str, path: str, body: dict | None = None) -> dict:
    """One request to the team routes of the service, with the token of the bridge file."""
    try:
        bridge = json.loads((data / 'gateway/bridge.json').read_text())
    except (OSError, ValueError):
        raise Stop('The Coconut service did not start yet. Run coconut status, then try again.') from None
    request = urllib.request.Request(bridge['url'] + path, method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={'Authorization': 'Bearer ' + bridge['token'],
                                              'Content-Type': 'application/json'})
    try:
        with OPENER.open(request, timeout=30) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        try:
            text = json.loads(error.read()).get('error')
        except ValueError:
            text = None
        raise Stop(text or f'The Coconut service answered {error.code}.') from None
    except OSError:
        raise Stop('The Coconut service does not answer. Run coconut status, then try again.') from None


def find_bot(data: Path, argument: str) -> dict:
    """The bot with this ID, else with this name. Case does not matter."""
    bots = call(data, 'GET', '/v1/team/bots')['bots']
    found = [bot for bot in bots if bot['id'] == argument] or [
        bot for bot in bots if bot['name'].casefold() == argument.casefold()]
    if len(found) != 1:
        names = ', '.join(bot['name'] for bot in bots) or 'none'
        raise Stop(f'This Mac has no agent with the name or ID "{argument}". The agents of this Mac: {names}.')
    return found[0]


def connect(data: Path, argument: str, confirm: bool) -> list[str]:
    bot = find_bot(data, argument)
    name = bot['name']
    command = f'coconut team connect-chat {quoted(name)} --confirm'
    who = f'Then {name} answers each member of its teams who names it in the team chat, with the tools of its harness.'
    if not confirm:
        return ['This command changes nothing yet. With --confirm, the service gives the turns of the team chat to '
                f'the harness of {name}, which reads {data / "gateway/bridge.json"}.', who, 'To make the change, run:',
                command]
    call(data, 'PATCH', f'/v1/team/bots/{bot["id"]}', {'chat': True})
    return [f'The team chat of {name} is connected.', 'To check, run: coconut status']


def disconnect(data: Path, argument: str) -> list[str]:
    bot = find_bot(data, argument)
    # `plugin` is the mark of an earlier version, which held the agent and Coconut until this command ran.
    call(data, 'PATCH', f'/v1/team/bots/{bot["id"]}', {'chat': False})
    call(data, 'PATCH', f'/v1/team/bots/{bot["id"]}', {'plugin': False})
    return [f'{bot["name"]} no longer answers in the team chat.']


@contextlib.contextmanager
def home_lock(data: Path, home: str, name: str):
    """Hold the lock of one agent from the first read of the flags of its bot to the last write. A command for
    another agent does not wait. The lock is a file of the data folder with
    flock, so it holds across processes, and it goes with the process that holds it, also when that process dies."""
    folder = data / 'gateway'
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / f'chat-{hashlib.sha256(os.path.realpath(home).encode()).hexdigest()[:16]}.lock'
    with open(path, 'a') as handle:
        deadline = time.monotonic() + LOCK_SECONDS
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise Stop(f'Another command for the agent {name} runs now, so this one changed nothing. Run it '
                               'again when the other one ends.') from None
                time.sleep(0.2)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def main(arguments=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('action', choices=['connect', 'disconnect'])
    parser.add_argument('bot', metavar='agent')
    parser.add_argument('--confirm', action='store_true')
    parser.add_argument('--data-dir', type=Path, default=host.DEFAULT_DATA, help=argparse.SUPPRESS)
    args = parser.parse_args(arguments)
    try:
        if not host.backend_module('service_base').team_folder(args.data_dir):
            raise Stop(FULL_MAC)
        if args.action == 'disconnect' and args.confirm:
            raise Stop('coconut team disconnect-chat takes no --confirm.')
        bot = find_bot(args.data_dir, args.bot)
        # The command reads the bot again under the lock, so it acts on the flags that the other command left.
        with home_lock(args.data_dir, bot['home'], bot['name']):
            lines = connect(args.data_dir, args.bot, args.confirm) if args.action == 'connect' else disconnect(
                args.data_dir, args.bot)
    except Stop as stop:
        print(stop, file=sys.stderr)
        return 1
    print('\n'.join(lines))
    return 0


if __name__ == '__main__':
    sys.exit(main())
