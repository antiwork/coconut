"""The one-time move of the notification settings of phone members from rows to files (team_phone_push.py).

Before 2026-12-07, a team-only Mac kept the notification settings of each phone member in the `settings` row
`notifications:<member ID>`. Now the file `<data>/members/<member ID>/notifications.json` is the source, and the
service reads no row. Until the move, a member without a file has the default settings.

The person moves the settings once, with Coconuts stopped: `python3 -m coconut.notification_files --data-dir <dir>` lists
what `--move` does and changes nothing. `--move` writes the file of each member that has a row and no file, with the
safe write of layout.json (TeamPhoneFiles._phone_member_write). A file that exists stays: the member changed the
settings after this version, and that file is newer than the row. `--back` deletes the file of each member that still
holds what `--move` wrote from its row. A file that differs stays, because it holds a later choice of the member. The
rows stay as they are, so an older Coconuts reads them again.

After every Mac has moved, delete this module and the `notifications:<member ID>` rows.
"""
from __future__ import annotations

import argparse
import fcntl
import json
from pathlib import Path
import re
import sqlite3
import sys

from .notification_settings import KEY, normalized
from .service_base import ServiceError
from .team_phone_files import TeamPhoneFiles
from .team_phone_push import SETTINGS, SETTINGS_FILE


class _Members(TeamPhoneFiles):
    """The member folders of one data folder, for the safe write of TeamPhoneFiles."""

    def __init__(self, root: Path):
        self.root = root


def run(data_dir, action=None) -> tuple[str, bool]:
    """The text of the command, and False when it could not finish: the service runs, or it skipped a row. Without
    `action`, list what `--move` does and change nothing. `move` and `back` take the lock of the service
    (service_base.take_data_folder) for the whole command, so they refuse while Coconuts runs."""
    from .arrangement import read
    root = Path(data_dir).expanduser().resolve()
    store = root / 'coconut.sqlite3'
    if not store.is_file():
        return f'No Coconuts store in {root}.', False
    lock = None
    try:
        if action:
            lock = open(root / 'service.lock', 'a')
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return ('Quit Coconuts on this Mac first (its service runs for this data folder). Run this again, then '
                        'open Coconuts.', False)
        db = sqlite3.connect(f'{store.as_uri()}?mode=ro', uri=True)
        try:
            rows = db.execute('SELECT key, value FROM settings WHERE key LIKE ?', (f'{KEY}:%',)).fetchall()
        except sqlite3.Error as error:
            # Only a store without the settings table has no rows. Each other error stops the command.
            if 'no such table' not in str(error):
                return f'Coconuts could not read the store {store}: {error}', False
            rows = []
        finally:
            db.close()
        members, lines = _Members(root), []
        for key, value in rows:
            member = key.removeprefix(f'{KEY}:')
            path = root / 'members' / member / SETTINGS_FILE
            try:
                if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', member):
                    raise ValueError('the member ID is no name of a folder')
                settings = normalized(json.loads(value))
                kept = {name: settings[name] for name in SETTINGS}
                text = json.dumps(kept)
                there = path.exists() or path.is_symlink()
                # Only a regular file of at most 16 KB that is a JSON object, with no link in its folder chain, is a
                # settings file, as the service reads it.
                found = None if not there or any(folder.is_symlink() for folder in
                                                 members._phone_member_folders(path)) else read(path)['arrangement']
                if action == 'back' and found == kept:
                    path.unlink()
                    lines.append(f'back {member}: deleted {path}')
                elif there and action != 'back' and not isinstance(found, dict):
                    raise ValueError(f'{path} exists, and it is no readable settings file. Move it away, then run '
                                     'this again.')
                elif there:
                    lines.append(f'keep {member}: {path} exists' + (', and it differs from the row' if action == 'back'
                                                                     else ''))
                    continue
                if action == 'back':
                    continue
                if action == 'move':
                    members._phone_member_write(path, text.encode())
                lines.append(f'move {member}: {text}')
            except (OSError, ValueError, ServiceError) as error:
                lines.append(f'PROBLEM {member}: {error}')
    finally:
        if lock is not None:
            lock.close()
    done = {'move': 'The settings are files now. Run again with --back to delete these files.',
            'back': 'The files that hold their row are deleted. The rows stay as they were.'}.get(
        action, 'Run again with --move to write these files.')
    problem = any(line.startswith('PROBLEM') for line in lines)
    skipped = ['The command skips each row of a PROBLEM line.'] if problem else []
    return '\n'.join([f'The notification settings of members in rows: {len(rows)}', *lines, *skipped, done]), not problem


def main(arguments=None) -> int:
    parser = argparse.ArgumentParser(prog='python -m coconut.notification_files',
                                     description='Copy the notification settings of each phone member from the Coconuts '
                                                 'store into its file notifications.json, once, with Coconuts stopped. '
                                                 'Without a flag, list what --move does.')
    parser.add_argument('--data-dir', required=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--move', action='store_const', const='move', dest='action')
    group.add_argument('--back', action='store_const', const='back', dest='action')
    args = parser.parse_args(arguments)
    text, finished = run(args.data_dir, args.action)
    print(text)
    return 0 if finished else 1


if __name__ == '__main__':
    sys.exit(main())
