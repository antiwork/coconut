"""`coconut confine`: run one command of an agent run in a macOS sandbox, so that the run cannot read what other members
own (docs/install-and-update.md, "Confined runs of a team agent").

    coconut confine [--member <member ID>] [--store <folder>]... [--own <path>]... [--read-only <path>]... [--bridge]
                    -- <command> [<argument>]...

The command builds a sandbox profile and replaces itself with `sandbox-exec` and the command, so the process ID stays
the same. The profile allows everything, then denies:

- reads and writes of Coconut's whole data folder (the store, the logs, the folders of the members, the bridge),
- Apple Events and Launch Services (`open`), so the run cannot ask a program outside the sandbox to read for it,
- reads and writes of each `--store`: a folder of the harness that keeps the data of every member. Only a stat of the
  folder itself stays, because a harness makes it with mkdir(exist_ok=True),
- writes of each `--read-only` path, of Coconut's own source and of the Python that runs this command, so that a run
  cannot remove the guard of the next run,
- writes of the folders above each denied path, so that a run cannot move such a folder away and read it at its new
  path.

It allows again:

- with `--member`, the private folder `<data>/members/<member ID>/` of that member, which it makes (mode 0700),
- each `--own` path inside a store. A path that ends with `/` is a folder. Another path is a prefix of file names.
  `{pid}` in it is the process ID of the run,
- with `--bridge`, a read of `<data>/gateway/bridge.json`. Its token opens every route of the bridge, so a run that
  reads it can reach the chats of every member through the service. Give it only to a run that needs Coconut's tools.

A member ID must be one of the members of the teams of this Mac. Each path goes to the profile as a parameter, never
as text of the profile. Each failure exits with 1 and runs nothing: the command never runs without the sandbox.
"""
from __future__ import annotations

from contextlib import closing
import os
from pathlib import Path
import re
import sqlite3
import sys

SANDBOX = '/usr/bin/sandbox-exec'
MEMBER = re.compile(r'[0-9a-f]{64}')
USAGE = ('Usage: coconut confine [--member <member ID>] [--store <folder>]... [--own <path>]... '
         '[--read-only <path>]... [--bridge] -- <command> [<argument>]...')
# The characters that a regular expression of a profile reads as an operator.
SPECIAL = re.compile(r'([.\[\]()*+?{}|^$\\])')


class Refusal(Exception):
    pass


def members(root: Path) -> set[str]:
    """The member IDs of the teams of this Mac: the members of the log and the phone members. Read only."""
    found = set()
    try:
        with closing(sqlite3.connect(f'file:{root / "coconut.sqlite3"}?mode=ro', uri=True, timeout=10)) as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for table in ('team_members', 'team_phones'):
                if table in tables:
                    found.update(row[0] for row in db.execute(f'SELECT member FROM {table}'))
    except sqlite3.Error as error:
        raise Refusal(f'Coconut could not read the members of this Mac: {error}.') from None
    return found


def real(value: str) -> Path:
    """The path as the kernel sees it (/tmp is /private/tmp), also when its end does not exist yet."""
    if not value or '\0' in value or '\n' in value:
        raise Refusal(f'{value!r} is not a path.')
    return Path(os.path.realpath(os.path.expanduser(value)))


def inside(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def parse(argv: list[str]) -> tuple[dict, list[str]]:
    if '--' not in argv:
        raise Refusal(USAGE)
    split = argv.index('--')
    words, command = argv[:split], argv[split + 1:]
    options = {'--data-dir': [], '--member': [], '--store': [], '--own': [], '--read-only': [], '--bridge': []}
    index = 0
    while index < len(words):
        word = words[index]
        if word == '--bridge':
            options[word].append(True)
            index += 1
        elif word in options and index + 1 < len(words):
            options[word].append(words[index + 1])
            index += 2
        else:
            raise Refusal(f'{word} is not an option of coconut confine here. {USAGE}')
    if len(options['--data-dir']) != 1 or len(options['--member']) > 1 or not command:
        raise Refusal(USAGE)
    return options, command


def profile(options: dict, pid: int) -> tuple[str, dict[str, str]]:
    """The text of the profile and its parameters. The text names only parameters, so no value can change a rule."""
    root = real(options['--data-dir'][0])
    if inside(real(os.getcwd()), root):
        raise Refusal(f'The folder of the run, {os.getcwd()}, is inside the data folder of Coconut, which the run '
                      'cannot read.')
    rules = ['(version 1)', '(allow default)', '(deny appleevent-send)', '(deny lsopen)']
    params: dict[str, str] = {}
    denied: list[Path] = [root]

    def param(name: str, value) -> str:
        params[name] = str(value)
        return f'(param "{name}")'

    rules.append(f'(deny file-read* file-write* (subpath {param("DATA", root)}))')
    if options['--member']:
        member = options['--member'][0]
        if not MEMBER.fullmatch(member) or member not in members(root):
            raise Refusal('This member ID is not a member of a team of this Mac. Run coconut phones or coconut team.')
        folder = root / 'members' / member
        for path in (folder.parent, folder):
            path.mkdir(mode=0o700, exist_ok=True)
            os.chmod(path, 0o700)
        rules.append(f'(allow file-read* file-write* (subpath {param("MEMBER", folder)}))')
    if options['--bridge']:
        rules.append(f'(allow file-read* (literal {param("BRIDGE", root / "gateway" / "bridge.json")}))')
    stores = [real(value) for value in options['--store']]
    for number, store in enumerate(stores):
        name = param(f'STORE{number}', store)
        rules += [f'(deny file-read* file-write* (subpath {name}))', f'(allow file-read-metadata (literal {name}))']
        denied.append(store)
    for number, value in enumerate(options['--own']):
        own = real(value.replace('{pid}', str(pid)))
        if not any(inside(own, store) and own != store for store in stores):
            raise Refusal(f'--own {value} is not inside a --store.')
        if value.endswith('/'):
            rules.append(f'(allow file-read* file-write* (subpath {param(f"OWN{number}", own)}))')
        else:
            pattern = param(f'OWN{number}', SPECIAL.sub(r'\\\1', str(own)))
            rules.append(f'(allow file-read* file-write* (regex (string-append "^" {pattern})))')
    # Coconut's own source and the Python that runs this command: a run that changes them changes the next guard.
    kept = [real(value) for value in options['--read-only']] + [
        Path(__file__).resolve().parents[1], real(sys.base_prefix), real(sys.prefix), Path(sys.executable).absolute(),
        real(sys.executable)]
    for number, path in enumerate(dict.fromkeys(kept)):
        rules.append(f'(deny file-write* (subpath {param(f"KEEP{number}", path)}))')
        denied.append(path)
    # A rename of a folder above a denied path would move the path out of its rule.
    above = dict.fromkeys(parent for path in denied for parent in path.parents)
    for number, path in enumerate(above):
        rules.append(f'(deny file-write* (literal {param(f"ABOVE{number}", path)}))')
    return '\n'.join(rules) + '\n', params


def main(argv: list[str]) -> int:
    try:
        if sys.platform != 'darwin':
            raise Refusal('coconut confine works only on macOS, so it ran nothing.')
        options, command = parse(argv)
        text, params = profile(options, os.getpid())
        if not os.access(SANDBOX, os.X_OK):
            raise Refusal(f'This Mac has no {SANDBOX}, so coconut confine ran nothing.')
        flags = [flag for name, value in params.items() for flag in ('-D', f'{name}={value}')]
        # exec keeps the process ID. sandbox-exec refuses a profile that it cannot read, and then runs nothing.
        os.execv(SANDBOX, [SANDBOX, *flags, '-p', text, *command])
    except Refusal as refusal:
        print(f'coconut confine: {refusal}', file=sys.stderr)
    except OSError as error:
        print(f'coconut confine: {error.strerror or error}. It ran nothing.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
