#!/usr/bin/env python3
"""Refresh the copy of mote that Coconuts brings with it: vendor/mote, at one commit.

    python3 scripts/vendor_mote.py <commit> [--from <repository>]

It clones mote into a temporary folder, checks out the commit, and replaces vendor/mote with the package `mote` of that
commit, its LICENSE and a file VERSION that names the commit. The runner starts this copy (backend/coconut/runner/mote.py).
`--from` names another clone or address than SOURCE, for example a clone on this Mac. The clone that it names does not
change. A commit without a LICENSE file is refused: Coconuts is public, and the copy needs its license.

After a refresh, run python3 scripts/runner_check.py, then commit vendor/mote.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / 'vendor' / 'mote'
SOURCE = 'https://github.com/slavingia/mote.git'
# The files of the package that the copy keeps. scripts/mac_app.py and scripts/deploy.py ship the same kinds.
KINDS = ('.py', '.md')


def git(*arguments, folder=None) -> str:
    return subprocess.run(['git', *(('-C', str(folder)) if folder else ()), *arguments], check=True,
                          capture_output=True, text=True).stdout.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description='Refresh vendor/mote at one commit of mote.')
    parser.add_argument('commit', help='The full commit ID of mote.')
    parser.add_argument('--from', dest='source', default=SOURCE, help='The repository to clone.')
    args = parser.parse_args()
    if not re.fullmatch(r'[0-9a-f]{40}', args.commit):
        parser.error('Give the full commit ID: 40 characters.')
    with tempfile.TemporaryDirectory() as scratch:
        clone = Path(scratch) / 'mote'
        git('clone', '--quiet', '--no-checkout', args.source, str(clone))
        git('checkout', '--quiet', args.commit, folder=clone)
        date = git('show', '-s', '--format=%cI', args.commit, folder=clone)
        if not (clone / 'LICENSE').is_file():
            sys.exit('This commit of mote has no LICENSE file, so Coconuts does not copy it.')
        files = [path for path in sorted((clone / 'mote').rglob('*')) if path.is_file() and path.suffix in KINDS]
        if clone / 'mote' / 'cli.py' not in files:
            sys.exit('This commit has no mote/cli.py.')
        if TARGET.exists():
            shutil.rmtree(TARGET)
        for path in files:
            target = TARGET / path.relative_to(clone / 'mote')
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        shutil.copyfile(clone / 'LICENSE', TARGET / 'LICENSE')
    # The repository that the copy came from, as given: a clone on a Mac is named by its path.
    (TARGET / 'VERSION').write_text(f'{args.commit}\n{date}\n{args.source}\n')
    print(f'vendor/mote is mote at {args.commit} ({date}): {len(files)} files.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
