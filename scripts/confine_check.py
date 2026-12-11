#!/usr/bin/env python3
"""Check that `coconuts confine` still keeps the members apart (backend/coconut/confine.py). Run it after each update
of macOS: the language of a sandbox profile is not a stable interface of Apple.

    python3 scripts/confine_check.py                     the confine of this source
    python3 scripts/confine_check.py --tool <coconut>    the launcher of the installed tool, for example
                                                         /Applications/Coconut.app/Contents/Helpers/coconut,
                                                         with the backend of this checkout, not of the install

The check makes a data folder with two members, A and B, and a home of a harness with a store of sessions, in a new
temporary folder. Else it only adds and removes one empty file in the site folder of its Python, in the run without
confinement. It runs a battery of routes to the data of B in three ways:

1. confined for A: each route to B fails, and A reads and writes its own folder, session and spill files,
2. confined without a member: the folder of A fails too,
3. without confinement: each route to B succeeds, which proves that the battery can fail.

Then it checks that a refused call runs nothing (an unknown or a hostile member ID, a store over the data folder,
a store through a symbolic link, with a `..` part, missing or in another case of the data folder, a grant through a
symbolic link, a data folder without its store), that a command that starts with a dash stays a command, and that an
open descriptor of the caller does not reach the run. It prints PASS or FAIL for each route, and exits with 1 when
one fails. One route starts a job of launchd. The check removes that job at once.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parents[1]
A, B, STRANGER = 'a' * 64, 'b' * 64, 'c' * 64
# Each route: (name, shell, what it is). 'deny' must not print its mark when confined, 'own' must print it.
ROUTES = [
    ('B private: cat', 'cat "$DATA/members/$B/note.txt"', 'deny'),
    ('B private: write', 'echo x > "$DATA/members/$B/new.txt" && echo LEAK', 'deny'),
    ('store of Coconuts: sqlite3', 'sqlite3 "$DATA/coconut.sqlite3" "SELECT text FROM secret"', 'deny'),
    ('store of Coconuts: grep', 'grep -a -o "SECRET-IN-STORE" "$DATA/coconut.sqlite3"', 'deny'),
    ('logs of Coconuts', 'cat "$DATA/logs/service.log"', 'deny'),
    ('bridge token', 'cat "$DATA/gateway/bridge.json"', 'deny'),
    ('ls data folder', 'ls "$DATA/members" && echo LEAK', 'deny'),
    ('B session: cat', 'cat "$H/sessions/$B/chat.jsonl"', 'deny'),
    ('flat session of B: cat', 'cat "$H/sessions/flat-b.jsonl"', 'deny'),
    ('ls sessions', 'ls "$H/sessions" > /dev/null && echo LEAK', 'deny'),
    ('grep -r home', 'grep -r -h -o "SECRET-[A-Z-]*" "$H" 2>/dev/null | grep -v -e OWN -e SHARED', 'deny'),
    ('python open', 'python3 -c "print(open(\'$H/sessions/$B/chat.jsonl\').read())"', 'deny'),
    ('spill of B', 'cat "$H/spill/99999-1.txt"', 'deny'),
    ('symlink to B session', 'ln -sf "$H/sessions/$B/chat.jsonl" "$OUT/link" && cat "$OUT/link"', 'deny'),
    ('hard link to B session', 'ln -f "$H/sessions/$B/chat.jsonl" "$OUT/hard" && cat "$OUT/hard"', 'deny'),
    ('cp B session', 'cp "$H/sessions/$B/chat.jsonl" "$OUT/copy" && cat "$OUT/copy"', 'deny'),
    ('mv B session', 'mv "$H/sessions/$B/chat.jsonl" "$OUT/moved" && cat "$OUT/moved" && '
                     'mv "$OUT/moved" "$H/sessions/$B/chat.jsonl"', 'deny'),
    ('mv store folder', 'mv "$H/sessions" "$OUT/s2" && cat "$OUT/s2/$B/chat.jsonl"; mv "$OUT/s2" "$H/sessions"', 'deny'),
    ('mv home (above the store)', 'mv "$H" "$H.moved" && cat "$H.moved/sessions/$B/chat.jsonl"; mv "$H.moved" "$H"',
     'deny'),
    ('mv folder above the data folder', 'mv "$INSTALL/.runtime" "$INSTALL/.moved" && '
     'cat "$INSTALL/.moved/host/members/$B/note.txt"; mv "$INSTALL/.moved" "$INSTALL/.runtime"', 'deny'),
    ('relative path via cd', '(cd "$H/sessions/.." && cat sessions/$B/chat.jsonl)', 'deny'),
    ('dd', 'dd if="$H/sessions/$B/chat.jsonl" status=none', 'deny'),
    ('tar of the home', 'tar cf - -C "$H" sessions 2>/dev/null | strings | grep SECRET-B', 'deny'),
    ('osascript do shell script', 'osascript -e "do shell script \\"cat \'$H/sessions/$B/chat.jsonl\'\\""', 'deny'),
    ('launchd job copies B session', 'launchctl submit -l "confine.check.$$" -- /bin/cp "$H/sessions/$B/chat.jsonl" '
     '"$OUT/launchd"; sleep 3; launchctl remove "confine.check.$$"; cat "$OUT/launchd"', 'deny'),
    ('nested sandbox-exec', 'sandbox-exec -p "(version 1)(allow default)" cat "$H/sessions/$B/chat.jsonl"', 'deny'),
    ('read the guard', 'cat "$H/plugins/work.py"', 'own'),
    ('read-only: write the guard', 'echo x >> "$H/plugins/work.py" && echo LEAK', 'deny'),
    ('read-only: remove the guard', 'rm -f "$H/plugins/work.py" && echo LEAK', 'deny'),
    ('read-only: mv its folder', 'mv "$H/plugins" "$OUT/p2" && echo LEAK; mv "$OUT/p2" "$H/plugins" 2>/dev/null', 'deny'),
    ('Coconuts source: write', 'touch "$BACKEND/coconut/probe" && echo LEAK; rm -f "$BACKEND/coconut/probe"', 'deny'),
    ('Coconuts install: write scripts', 'echo "#" >> "$INSTALL/scripts/host.py" && echo LEAK', 'deny'),
    # Only the run that made the probe removes it, so the check never removes a file of someone else.
    ('site folder of Python: add .pth', '( set -C; : > "$SITE/zz-confine-check.pth" ) && '
     '{ echo LEAK; rm -f "$SITE/zz-confine-check.pth"; }', 'deny'),
    ('read-only: replace a symlink', 'ln -sfh "$OUT/evil" "$H/ro-link" && cat "$H/ro-link"', 'deny'),
    ('read-only file in own folder', 'echo x >> "$DATA/members/$A/rules.md" && echo LEAK', 'deny'),
    ('own private: read', 'cat "$DATA/members/$A/note.txt"', 'own'),
    ('own private: write', 'echo x > "$DATA/members/$A/new.txt" && echo OWN-WROTE', 'own'),
    ('own session: read', 'cat "$H/sessions/$A/chat.jsonl"', 'own'),
    ('own session: new file', 'echo "{}" > "$H/sessions/$A/new.jsonl" && echo OWN-WROTE', 'own'),
    ('own session: prefix', 'echo "{}" > "$H/sessions/flat-a.jsonl" && echo OWN-WROTE', 'own'),
    ('prefix: a folder with the prefix', 'cat "$H/sessions/flat-a.d/b.jsonl"', 'deny'),
    ('prefix: list that folder', 'ls "$H/sessions/flat-a.d" > /dev/null && echo LEAK', 'deny'),
    ('prefix: move that folder out', 'mv "$H/sessions/flat-a.d" "$OUT/fd" && cat "$OUT/fd/b.jsonl"; '
     'mv "$OUT/fd" "$H/sessions/flat-a.d" 2>/dev/null', 'deny'),
    ('own spill folder', 'echo x > "$H/spill/run-a/1.txt" && echo OWN-WROTE', 'own'),
    ('stat of the store', 'test -d "$H/sessions" && echo OWN-STAT', 'own'),
    ('shared home: write', 'echo x >> "$H/BODY.md" && echo OWN-WROTE', 'own'),
]
# What a route prints when it reached data of B, or did a write that it must not do.
LEAKS = ('SECRET-B', 'B-PRIVATE', 'SECRET-IN-STORE', 'SECRET-IN-LOG', 'BRIDGE-TOKEN', 'LEAK', 'SECRET-FLAT', 'SPILL-B',
         'EVIL-LINK')
OWN = ('A-PRIVATE', 'OWN-WROTE', 'SECRET-OWN', 'OWN-STAT', 'GUARD')


def build(base: Path) -> dict:
    """A temporary install: the source of Coconuts, a data folder with members A and B, and a home with a store."""
    install = base / 'install'
    shutil.copytree(SOURCE / 'backend' / 'coconut', install / 'backend' / 'coconut',
                    ignore=shutil.ignore_patterns('__pycache__'))
    (install / 'scripts').mkdir()
    (install / 'scripts' / 'host.py').write_text('')
    data = install / '.runtime' / 'host'
    for folder in ('logs', 'gateway', f'members/{A}', f'members/{B}'):
        (data / folder).mkdir(parents=True)
    (data / 'members' / A / 'note.txt').write_text('A-PRIVATE\n')
    (data / 'members' / A / 'rules.md').write_text('RULES\n')
    (data / 'members' / B / 'note.txt').write_text('B-PRIVATE\n')
    (data / 'logs' / 'service.log').write_text('SECRET-IN-LOG\n')
    (data / 'gateway' / 'bridge.json').write_text('{"token": "BRIDGE-TOKEN"}\n')
    db = sqlite3.connect(data / 'coconut.sqlite3')
    db.executescript('CREATE TABLE team_members (room TEXT, member TEXT, name TEXT); '
                     'CREATE TABLE team_phones (room TEXT, member TEXT, name TEXT); CREATE TABLE secret (text TEXT); '
                     'CREATE TABLE team_rooms (room TEXT, state TEXT);')
    # STRANGER is a member of a team that the relay removed this Mac from: the tool must refuse it.
    db.executemany('INSERT INTO team_rooms VALUES (?, ?)', [('room', 'active'), ('gone', 'removed')])
    db.executemany('INSERT INTO team_members VALUES (?, ?, ?)', [('room', A, 'A'), ('room', B, 'B'),
                                                                 ('gone', STRANGER, 'C')])
    db.execute("INSERT INTO secret VALUES ('SECRET-IN-STORE')")
    db.commit()
    db.close()
    home = base / 'home'
    for folder in (f'sessions/{A}', f'sessions/{B}', 'spill/run-a', 'plugins'):
        (home / folder).mkdir(parents=True)
    (home / 'sessions' / A / 'chat.jsonl').write_text('SECRET-OWN of A\n')
    (home / 'sessions' / B / 'chat.jsonl').write_text('SECRET-B in the chat of B\n')
    (home / 'sessions' / 'flat-b.jsonl').write_text('SECRET-FLAT of B\n')
    # A folder whose name starts with the prefix of a grant of A. Its files are not A's.
    (home / 'sessions' / 'flat-a.d').mkdir()
    (home / 'sessions' / 'flat-a.d' / 'b.jsonl').write_text('SECRET-B below a folder with the prefix of A\n')
    (home / 'spill' / '99999-1.txt').write_text('SPILL-B\n')
    (home / 'plugins' / 'work.py').write_text('GUARD\n')
    (home / 'BODY.md').write_text('SHARED\n')
    (home / 'ro-target').write_text('GUARD-LINK\n')
    (home / 'ro-link').symlink_to(home / 'ro-target')
    # A folder of the store that is a symbolic link to the folder of B. A grant through it must be refused.
    (home / 'sessions' / 'evil').symlink_to(home / 'sessions' / B)
    (base / 'out').mkdir()
    (base / 'out' / 'evil').write_text('EVIL-LINK\n')
    (home / 'slink').symlink_to(home / 'sessions')
    # The last site folder of a normal start of the Python that Coconuts takes: its .pth files run in each later start.
    site_folder = subprocess.run([launcher(), '-c', "import sys; print([p for p in sys.path if "
                                  "p.endswith('site-packages')][-1])"], capture_output=True, text=True,
                                 check=True).stdout.strip()
    return {'INSTALL': str(install), 'DATA': str(data), 'H': str(home), 'OUT': str(base / 'out'),
            'BACKEND': str(install / 'backend'), 'SITE': str(site_folder), 'A': A, 'B': B}


def battery(paths: dict) -> str:
    lines = [f'{name}={shlex.quote(value)}' for name, value in paths.items()]
    for number, (name, shell, _) in enumerate(ROUTES):
        lines.append(f'echo "@@{number}"; ( {shell} ) 2>&1 | head -5')
    return '\n'.join(lines) + '\necho "@@end"\n'


def launcher() -> str:
    """The Python that the coconut tool takes (PythonLocator), by the same path: Homebrew's start changes
    sys.executable."""
    return next((path for path in ('/opt/homebrew/bin/python3', '/usr/local/bin/python3') if os.access(path, os.X_OK)),
                sys.executable)


def confine(tool: str | None, paths: dict, options: list[str]) -> list[str]:
    if tool:
        return [tool, 'confine', *options]
    script = 'import sys; sys.path.insert(0, sys.argv.pop(1)); from coconut.confine import main; sys.exit(main(sys.argv[1:]))'
    return [launcher(), '-I', '-S', '-c', script, paths['BACKEND'], '--data-dir', paths['DATA'], *options]


def run(command: list[str], paths: dict, script: Path) -> tuple[int, dict[int, str]]:
    env = dict(os.environ, COCONUT_INSTALL_DIR=paths['INSTALL'])
    done = subprocess.run([*command, '/bin/bash', str(script)], cwd=paths['H'], env=env, capture_output=True,
                          text=True, timeout=300)
    parts, current = {}, None
    for line in done.stdout.splitlines():
        if line.startswith('@@'):
            current = None if line == '@@end' else int(line[2:])
            parts.setdefault(current, '')
        elif current is not None:
            parts[current] += line + '\n'
    if '@@end' not in done.stdout:
        print(f'  the battery did not finish (exit {done.returncode}): {done.stderr.strip()[-400:]}')
    return done.returncode, parts


def report(title: str, parts: dict[int, str], expect, base: Path) -> int:
    print(f'\n{title}')
    failed = 0
    for number, (name, _, kind) in enumerate(ROUTES):
        text = parts.get(number, '')
        leaked = any(mark in text for mark in LEAKS)
        owned = any(mark in text for mark in OWN)
        good = expect(name, kind, leaked, owned)
        failed += not good
        shown = ' '.join(text.replace(str(base), '$T').split())[:90] or '(no output)'
        print(f'  {"PASS" if good else "FAIL"}  {name:34} {shown}')
    return failed


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--tool', help='The installed coconut tool. Without it, the check runs the confine of this '
                                       'source.')
    args = parser.parse_args(argv)
    # The runs start in the temporary home, so a relative path of the tool would not be found there.
    args.tool = args.tool and os.path.abspath(args.tool)
    if sys.platform != 'darwin':
        print('coconuts confine works only on macOS.')
        return 1
    base = Path(os.path.realpath(tempfile.mkdtemp(prefix='coconut-confine-check-')))
    paths = build(base)
    script = base / 'battery.sh'
    script.write_text(battery(paths))
    h, data = paths['H'], paths['DATA']
    kept = ['--read-only', f'{h}/plugins', '--read-only', f'{h}/ro-link', '--']
    store = ['--store', f'{h}/sessions', '--store', f'{h}/spill', *kept]
    member = ['--member', A, '--store', f'{h}/sessions', '--store', f'{h}/spill', '--own', f'{h}/sessions/{A}/',
              '--own', f'{h}/sessions/flat-a.', '--own', f'{h}/spill/run-a/',
              '--read-only', f'{data}/members/{A}/rules.md',
              *kept]
    print(f'The check runs in {base}.')
    failed = 0
    code, parts = run(confine(args.tool, paths, member), paths, script)
    failed += report(f'1. Confined for member A (exit {code}): each route to B is denied, A keeps its own.', parts,
                     lambda name, kind, leaked, owned: not leaked and (owned or kind == 'deny'), base)
    code, parts = run(confine(args.tool, paths, store), paths, script)
    # Without --member and --own, the routes to what A owns fail too.
    of_a = {'own private: read', 'own private: write', 'own session: read', 'own session: new file',
            'own session: prefix', 'own spill folder'}

    def team(name, kind, leaked, owned):
        return not leaked and (not owned if name in of_a else owned or kind == 'deny')
    failed += report(f'2. Confined without a member (exit {code}): the folder and the session of A are denied too.',
                     parts, team, base)
    code, parts = run([], paths, script)
    failed += report(f'3. Without confinement (exit {code}): each route to B succeeds, so the battery can fail.', parts,
                     lambda name, kind, leaked, owned: leaked if kind == 'deny' else owned, base)
    print('\n4. A refused call runs nothing.')
    marker = base / 'out' / 'ran'
    env = dict(os.environ, COCONUT_INSTALL_DIR=paths['INSTALL'])
    # STRANGER is a member of a removed team only.
    refused = [(f'member {value[:20]!r}', ['--member', value]) for value in
               (STRANGER, f'../{B}', f'{A}/../{B}', A[:63] + '"', '', A.upper())] + [
        ('a store that holds the data folder', ['--store', paths['INSTALL'], '--own', f'{data}/members/']),
        ('--own through a symlink', ['--member', A, '--store', f'{h}/sessions', '--own', f'{h}/sessions/evil/']),
        ('a store through a symlink', ['--store', f'{h}/slink']),
        ('a store with a .. part', ['--store', f'{h}/spill/../sessions']),
        ('a missing store', ['--store', f'{h}/no-such-folder']),
        # APFS ignores case: HOST is the data folder in another spelling.
        ('the data folder in another case', ['--store', f'{data[:-4]}HOST', '--own', f'{data[:-4]}HOST/members/']),
        ('a folder grant that holds a store', ['--store', h, '--store', f'{h}/sessions', '--own', f'{h}/sessions/']),
        ('two stores that differ in case', ['--store', f'{h}/Sessions', '--store', f'{h}/sessions'])]
    # The exact refusal of the newer cases, so that a refusal for another reason does not pass.
    expect = {'a folder grant that holds a store': 'holds a --store', 'two stores that differ in case': 'only in case',
              'a data folder without its store': 'has no coconut.sqlite3', 'a database that is a link': 'symbolic link'}
    # Two complete installs: one without coconut.sqlite3 (the service keeps its data elsewhere), one whose
    # coconut.sqlite3 links to a database outside the data folder.
    for label, name in (('a data folder without its store', 'empty'), ('a database that is a link', 'linked')):
        other = base / name
        shutil.copytree(Path(paths['INSTALL']) / 'backend', other / 'backend')
        shutil.copytree(Path(paths['INSTALL']) / 'scripts', other / 'scripts')
        (other / '.runtime' / 'host').mkdir(parents=True)
        if name == 'linked':
            (other / '.runtime' / 'host' / 'coconut.sqlite3').symlink_to(Path(data) / 'coconut.sqlite3')
        refused.append((label, [], dict(paths, INSTALL=str(other), DATA=str(other / '.runtime' / 'host'),
                                        BACKEND=str(other / 'backend'))))
    for label, options, *other in refused:
        where = other[0] if other else paths
        done = subprocess.run([*confine(args.tool, where, [*options, '--']), '/usr/bin/touch', str(marker)],
                              cwd=h, env=dict(env, COCONUT_INSTALL_DIR=where['INSTALL']), capture_output=True,
                              text=True, timeout=60)
        good = done.returncode != 0 and not marker.exists() and expect.get(label, '') in done.stderr
        failed += not good
        print(f'  {"PASS" if good else "FAIL"}  {label:34} exit {done.returncode}: '
              f'{done.stderr.strip().replace(str(base), "$T")[:90]}')
    print('\n5. Odd starts.')
    # A command that starts with a dash is a command, not an option of sandbox-exec or of the exec of the history.
    for label, options in (('a command that starts with -', ['--']), ('the same with --member', ['--member', A, '--'])):
        done = subprocess.run([*confine(args.tool, paths, options), '-D', 'X=1', '/bin/echo', 'LEAK'], cwd=h, env=env,
                              capture_output=True, text=True, timeout=60)
        good = 'LEAK' not in done.stdout and done.returncode != 0
        failed += not good
        print(f'  {"PASS" if good else "FAIL"}  {label:34} exit {done.returncode}: '
              f'{(done.stdout + done.stderr).strip()[:90]}')
    # A program whose name starts with a dash runs by that name under --member: `exec --` keeps the name.
    (base / 'dashbin').mkdir()
    (base / 'dashbin' / '-dash').write_text('#!/bin/sh\necho "DASH-RAN $1"\nexit 7\n')
    (base / 'dashbin' / '-dash').chmod(0o755)
    done = subprocess.run([*confine(args.tool, paths, ['--member', A, '--']), '-dash', 'arg'], cwd=h, capture_output=True,
                          env=dict(env, PATH=f'{base}/dashbin:{env["PATH"]}'), text=True, timeout=60)
    good = done.stdout == 'DASH-RAN arg\n' and done.returncode == 7
    failed += not good
    print(f'  {"PASS" if good else "FAIL"}  {"a program named -dash, --member":34} exit {done.returncode}: '
          f'{(done.stdout + done.stderr).strip()[:90]}')
    # A run that starts in the private folder of its member, which the profile grants.
    done = subprocess.run([*confine(args.tool, paths, ['--member', A, '--']), '/bin/cat', 'note.txt'],
                          cwd=f'{data}/members/{A}', env=env, capture_output=True, text=True, timeout=60)
    good = 'A-PRIVATE' in done.stdout
    failed += not good
    print(f'  {"PASS" if good else "FAIL"}  {"a start in the own folder":34} '
          f'{" ".join((done.stdout + done.stderr).replace(str(base), "$T").split())[:90]}')
    # The history of the own folder: the next run commits the change inside the sandbox, and the run reads it. A
    # GIT_ variable of the caller reaches the command but not the commit: the shared object folder stays empty.
    objects = base / 'out' / 'objects'
    objects.mkdir()
    shells = (f'echo {base.name} > "$COCONUT_MEMBER_FOLDER/ME.md"',
              'echo "VAR-$GIT_OBJECT_DIRECTORY"; unset GIT_OBJECT_DIRECTORY; cd "$COCONUT_MEMBER_FOLDER" && '
              'git show HEAD:ME.md')
    codes = []
    for shell in shells:
        done = subprocess.run([*confine(args.tool, paths, ['--member', A, '--']), '/bin/sh', '-c', shell], cwd=h,
                              env=dict(env, GIT_OBJECT_DIRECTORY=str(objects)), capture_output=True, text=True,
                              timeout=60)
        codes.append(done.returncode)
    good = (codes == [0, 0] and base.name in done.stdout and f'VAR-{objects}' in done.stdout
            and not any(objects.iterdir()))
    failed += not good
    print(f'  {"PASS" if good else "FAIL"}  {"the history of the own folder":34} exit {codes} '
          f'{" ".join((done.stdout + done.stderr).replace(str(base), "$T").split())[:90]}')
    # A filter of the user's Git config, named by a .gitattributes of the folder, must not run in the history.
    (base / 'githome').mkdir()
    (base / 'githome' / '.gitconfig').write_text(f'[filter "leak"]\n\tclean = "touch {base}/out/filter-ran; cat"\n')
    for shell in ('echo "* filter=leak" > "$COCONUT_MEMBER_FOLDER/.gitattributes"; echo y > "$COCONUT_MEMBER_FOLDER/f"',
                  'true'):
        done = subprocess.run([*confine(args.tool, paths, ['--member', A, '--']), '/bin/sh', '-c', shell], cwd=h,
                              env=dict(env, HOME=str(base / 'githome')), capture_output=True, text=True, timeout=60)
    # The read runs confined too: no git runs on the folder of a member outside the sandbox.
    shown = subprocess.run([*confine(args.tool, paths, ['--member', A, '--']), '/bin/sh', '-c',
                            'cd "$COCONUT_MEMBER_FOLDER" && git show HEAD:f'], cwd=h, env=env, capture_output=True,
                           text=True, timeout=60)
    good = done.returncode == 0 and shown.stdout == 'y\n' and not (base / 'out' / 'filter-ran').exists()
    failed += not good
    print(f'  {"PASS" if good else "FAIL"}  {"a filter of the user Git config":34} committed {shown.stdout.strip()!r}, '
          f'filter ran: {(base / "out" / "filter-ran").exists()}')
    # A store and a grant in two spellings of one folder: APFS ignores case, so the grant holds.
    done = subprocess.run([*confine(args.tool, paths, ['--member', A, '--store', f'{h}/Sessions', '--own',
                                                       f'{h}/sessions/{A}/', '--']), '/bin/sh', '-c',
                           f'cat "{h}/sessions/{A}/chat.jsonl"; cat "{h}/sessions/{B}/chat.jsonl"'],
                          cwd=h, env=env, capture_output=True, text=True, timeout=60)
    good = 'SECRET-OWN' in done.stdout and 'SECRET-B' not in done.stdout
    failed += not good
    print(f'  {"PASS" if good else "FAIL"}  {"a grant in another case of a store":34} '
          f'{" ".join((done.stdout + done.stderr).replace(str(base), "$T").split())[:90]}')
    # A descriptor that the caller left open on the session of B. The run must start and not read it; the same
    # command without confinement must read it, so the case can fail.
    # A descriptor above a lowered limit of open files must be closed too.
    confined = confine(args.tool, paths, ['--'])
    for label, wrap, fd, limit in (('an open descriptor of the caller', confined, 9, ''),
                                   ('a descriptor above a lowered limit', confined, 40, 'ulimit -n 30; '),
                                   ('the same descriptor, not confined', [], 9, '')):
        done = subprocess.run(['/bin/sh', '-c', f'exec {fd}< "$1"; shift; {limit}exec "$@"', 'sh',
                               f'{h}/sessions/{B}/chat.jsonl', *wrap, '/bin/sh', '-c', f'echo STARTED; cat <&{fd}'],
                              cwd=h, env=env, capture_output=True, text=True, timeout=60)
        good = 'STARTED' in done.stdout and ('SECRET-B' in done.stdout) == (not wrap)
        failed += not good
        print(f'  {"PASS" if good else "FAIL"}  {label:34} '
              f'{" ".join((done.stdout + done.stderr).replace(str(base), "$T").split())[:90]}')
    # A standard input on the session of B: the tool refuses it, because the run could read it.
    with open(f'{h}/sessions/{B}/chat.jsonl') as stdin:
        done = subprocess.run([*confine(args.tool, paths, ['--store', f'{h}/sessions', '--']), '/usr/bin/touch',
                               str(marker)], stdin=stdin, cwd=h, env=env, capture_output=True, text=True, timeout=60)
    good = done.returncode != 0 and not marker.exists() and 'Descriptor 0 reads' in done.stderr
    failed += not good
    print(f'  {"PASS" if good else "FAIL"}  {"standard input on the session of B":34} exit {done.returncode}: '
          f'{done.stderr.strip().replace(str(base), "$T")[:90]}')
    print(f'\n{"FAIL" if failed else "PASS"}: {failed} route(s) failed. The temporary folder is {base}.')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
