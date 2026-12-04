"""The mote home of an agent in a folder of a git repository, so that its instructions, memory, skills and routines are
files that the people of that repository read, change and revert (mote_runtime.home_of).

A profile folder with the file REPO_FILE names the repository and its folder, for example
{"repository": "antiwork/gumroad-private", "folder": "agents/gumroad"}, with an optional "branch" (BRANCH). Coconut
keeps a sparse clone of the repository in the profile folder (CLONE), with only that folder and the files at the top,
so the home stays inside the profile and needs no link (profiles._safe). The home is the folder in that clone.

Before a turn Coconut commits what the folder still has from an earlier turn and pulls the newest commits, at most once
each PULL_SECONDS (prepare). After the turn it commits what changed in the folder and pushes it (sync), so each turn
that changes the home is one commit, as with `mote git`, and a person's change on GitHub reaches the agent at its next
turn. A commit names the files it changes and carries [skip ci], so it starts no build. A conflict with a newer commit
is never settled by Coconut: the pull stops, this Mac keeps its commits and the branch keeps the other ones, and each
turn starts with a note that asks the agent to tell the person (CONFLICT, notice). A pull or a push that fails leaves
the commit on this Mac, and the next turn tries again; a clone that fails runs the turn on the harness (runtimes.turn_home).

What stays on this Mac never reaches git: SOUL.md, which Coconut builds with the private USER.md of the profile
(_keep_soul), the notes of a person as they came (sources/, SOURCES), the transcripts (sessions/), spill/, the secrets
of skills (.env), mote's connectors/ and mcp.json, the files of Coconut and its skills (place_skills), and the stock
skills of the harness, which the profile's skills/.bundled_manifest names. The clone's .git/info/exclude lists them
(EXCLUDE), so the folder holds no ignore file of Coconut. Coconut's routines of such an agent are the files of the folder's calendar/ (routines_home);
the first turn moves the routines of the profile there, with their marks. A new folder also takes a copy of the
agent's earlier mote home (`<profile>/mote`), so the agent keeps its memory, skills and the sessions of its chats; the
earlier home stays as it was.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time

LOG = logging.getLogger(__name__)

REPO_FILE = 'mote-home.json'
CLONE = 'mote-repo'
PARTIAL = 'mote-repo.partial'
# The mote home of a profile without REPO_FILE (mote_runtime.HOME), which a new folder adopts (_adopt).
EARLIER = 'mote'
BRANCH = 'main'
URL = 'https://github.com/{repository}.git'
PULL_SECONDS = 60
TIMEOUT = 60
CLONE_TIMEOUT = 300
REPOSITORY = re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+')
PART = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]*')
# What stays on this Mac, as paths in the home (EXCLUDE).
# SOUL.md is local because Coconut builds it with the member's private USER.md (mote_runtime.write_soul).
SOULS = ('SOUL.md', 'SOUL.edited*.md')
# SOURCES holds the exact words of a person (the guide references/memory.md). memory/, in the agent's words, is shared.
SOURCES = 'sources'
LOCAL = ('sessions/', 'spill/', 'connectors/', 'mcp.json', 'coconut-sessions.json', *SOULS, 'SOUL.before-one-copy.md',
         'calendar/.ran/', SOURCES + '/')
# The files of a git command that a person runs in the clone, as for a conflict: Coconut leaves git alone (_busy).
BUSY = ('rebase-merge', 'rebase-apply', 'MERGE_HEAD', 'CHERRY_PICK_HEAD')
# Git settings that run no program of the repository and sign nothing, as mote's own git (mote/home.py, INERT).
INERT = ('-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgSign=false',
         '-c', 'user.name=mote', '-c', 'user.email=mote@localhost')
# The note of a pull that stopped on a conflict, in the clone's .git folder, so it never reaches the repository.
CONFLICT = 'coconut-conflict'
# The one-time note that a SOUL.md of the repository that a person may have changed is a file of this Mac now
# (_keep_soul), in the same place.
EDITED = 'coconut-soul-edited'
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_LOCK = threading.Lock()
_PULLED: dict[str, float] = {}


def config(profile) -> dict | None:
    """The repository, folder and branch of the mote home of a profile folder (REPO_FILE), or None without the file.
    A file that names no valid repository or folder raises ValueError, so the turn runs on the harness and the log says
    why."""
    path = Path(profile) / REPO_FILE
    if not path.is_file() or path.is_symlink():
        return None
    data = json.loads(path.read_text())
    repository, folder = data.get('repository'), str(data.get('folder') or '').strip('/')
    branch = data.get('branch') or BRANCH
    parts = folder.split('/')
    if not isinstance(repository, str) or not REPOSITORY.fullmatch(repository):
        raise ValueError(f'{path} names no repository such as "owner/name".')
    if not folder or not all(PART.fullmatch(part) for part in parts) or parts[0] == '.git':
        raise ValueError(f'{path} names no folder such as "agents/name".')
    if not isinstance(branch, str) or not re.fullmatch(r'[A-Za-z0-9_./-]+', branch) or '..' in branch:
        raise ValueError(f'{path} names no branch such as "main".')
    return {'repository': repository, 'folder': folder, 'branch': branch}


def home(profile) -> Path | None:
    """The mote home of a profile folder when REPO_FILE names one: the folder in the clone. None without the file."""
    found = config(profile)
    return Path(profile) / CLONE / found['folder'] if found else None


def routines_home(profile) -> Path | None:
    """The folder whose calendar/ holds the routines of a profile (calendar_routines._folders): the mote home in a
    repository once its calendar/ exists and the profile's own calendar/ has no routine left to move (prepare), else
    None for the profile folder."""
    try:
        found = home(profile)
    except (OSError, ValueError):
        return None
    if found is None or not (found / 'calendar').is_dir():
        return None
    return None if _left(Path(profile) / 'calendar', found / 'calendar') else found


def prepare(profile, found: dict) -> Path:
    """The home of a profile folder in its repository, ready for a turn: the clone, made at the first call; what the
    folder still has from an earlier turn, committed; the newest commits, pulled; the files that stay on this Mac,
    excluded; and the routines of the profile, moved into the folder."""
    from .profiles import _safe
    profile = Path(profile)
    clone, folder = profile / CLONE, found['folder']
    target = clone / folder
    with _lock(clone):
        if not (clone / '.git').is_dir():
            _clone(clone, found)
            _sparse(clone, folder)
        elif _busy(clone):
            # mote_runtime.prepare writes SOUL.md, with the private USER.md, over a person's text of it in the rebase.
            if _git(clone, 'ls-files', '--', *_souls(clone, folder)).stdout.strip():
                raise RuntimeError(f'A rebase or merge with SOUL.md waits in {clone}, so the turn does not run '
                                   'until it ends.')
            LOG.warning('A person settles a conflict in %s: Coconut neither commits nor pulls until it ends.', clone)
        else:
            _sparse(clone, folder)
            _safe(target, profile)
            _links(profile, clone, folder)
            _keep_soul(clone, folder)  # before _commit, which would stage a person's edit of SOUL.md as a deletion
            if time.monotonic() - _PULLED.get(str(clone), -PULL_SECONDS) >= PULL_SECONDS:
                _commit(clone, folder)
                _pull(clone, found)
        # A commit can put a link in the path or in the folder. Coconut writes nothing through one (profiles._safe
        # raises), and mote writes nothing through a link of the folder that leaves the profile (_links).
        _safe(target, profile)
        _links(profile, clone, folder)
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
        _adopt(profile, target)
        _exclude(profile, clone, folder)
        if not _busy(clone):
            _keep_soul(clone, folder)
        _move_routines(profile, target)
    return target


def sync(profile) -> None:
    """Commit what a turn changed in the home of a profile folder and push it. Nothing for a profile without a home in
    a repository, or when nothing changed. A failure leaves the commit for the next turn."""
    found = config(profile)
    if not found:
        return
    clone = Path(profile) / CLONE
    if not (clone / '.git').is_dir():
        return
    with _lock(clone):
        if _busy(clone):
            return
        _commit(clone, found['folder'])
        held = _held(clone, found['folder'], found['branch'])
        if held is None or held:
            LOG.warning('Coconut does not push the mote home %s: commits that wait hold SOUL.md, or git could not '
                        'tell (%s).', clone / found['folder'], ', '.join((held or ['no answer'])[:3]))
            return
        ahead = _git(clone, 'rev-list', '--count', f'origin/{found["branch"]}..HEAD')
        if ahead.returncode or not int(ahead.stdout.strip() or 0):
            return
        for _ in range(2):
            if not _git(clone, 'push', '--quiet', 'origin', f'HEAD:{found["branch"]}').returncode:
                return
            # The branch moved since the pull: take the new commits and push once more.
            _pull(clone, found)
        LOG.warning('The commits of the mote home %s wait on this Mac: the push to %s failed.', clone / found['folder'],
                    found['repository'])


def _lock(clone: Path) -> threading.Lock:
    with _LOCKS_LOCK:
        return _LOCKS.setdefault(str(clone), threading.Lock())


def _git(clone: Path, *args, timeout=TIMEOUT) -> subprocess.CompletedProcess:
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    try:
        return subprocess.run(['git', '-C', str(clone), *INERT, *args], capture_output=True, text=True,
                              timeout=timeout, env=dict(env, GIT_TERMINAL_PROMPT='0'))
    except (OSError, subprocess.TimeoutExpired) as error:
        return subprocess.CompletedProcess(args, 1, '', str(error))


def _clone(clone: Path, found: dict) -> None:
    """A clone of only the folder, with no history and the files of the folder alone (a sparse, partial clone). A tree
    at that place that Coconut did not clone, or that lost its .git folder, stays as it is, and the turn runs on the harness:
    it can hold transcripts and edits that are nowhere else. Git clones into PARTIAL, which takes the place of the
    clone when git is done. Git removes what a clone that fails made, and Coconut deletes nothing: a clone that was
    stopped, as by CLONE_TIMEOUT, stays in PARTIAL, and the turns run on the harness until a person removes it."""
    partial = clone.with_name(PARTIAL)
    for place in (clone, partial):
        if place.is_symlink() or place.exists() and (not place.is_dir() or any(place.iterdir())):
            raise RuntimeError(f'{place} holds files that Coconut did not clone, or a clone that stopped, so Coconut '
                               f'leaves it as it is: move it away, and the next turn clones {found["repository"]}.')
    clone.parent.mkdir(parents=True, exist_ok=True)
    done = _git(clone.parent, 'clone', '--quiet', '--depth', '1', '--filter=blob:none', '--sparse', '--branch',
                found['branch'], URL.format(repository=found['repository']), str(partial), timeout=CLONE_TIMEOUT)
    if done.returncode:
        raise RuntimeError(f'Coconut could not clone {found["repository"]}: {done.stderr.strip()[-300:]}')
    partial.rename(clone)  # OSError when files reached the place of the clone in the meantime: both stay.
    _PULLED[str(clone)] = time.monotonic()


def _sparse(clone: Path, folder: str) -> None:
    """Check out the folder alone: after the clone, and at a later turn when that step failed."""
    if _git(clone, 'sparse-checkout', 'list').stdout.split() != [folder]:
        done = _git(clone, 'sparse-checkout', 'set', folder, timeout=CLONE_TIMEOUT)
        if done.returncode:
            raise RuntimeError(f'Coconut could not check out {folder} in {clone}: {done.stderr.strip()[-300:]}')


def _pull(clone: Path, found: dict) -> None:
    """Take the newest commits of the branch. A conflict stops the rebase and keeps both sides: the commits of this
    Mac here, the others on the branch. The note CONFLICT names the files until a pull works again."""
    done = _git(clone, 'pull', '--quiet', '--rebase', '--autostash', 'origin', found['branch'])
    note = clone / '.git' / CONFLICT
    if done.returncode:
        files = _git(clone, 'diff', '--name-only', '--diff-filter=U').stdout.split()
        _git(clone, 'rebase', '--abort')
        LOG.warning('The mote home in %s did not take the newest commits of %s: %s', clone, found['repository'],
                    done.stderr.strip()[-300:])
        # A pull that fails for the network is tried again at the next turn, with no note.
        if files or 'would be overwritten' in done.stderr:
            note.write_text(', '.join(files) or done.stderr.strip().splitlines()[-1][-300:])
    else:
        note.unlink(missing_ok=True)
    _PULLED[str(clone)] = time.monotonic()


def _busy(clone: Path) -> bool:
    """A rebase, merge or cherry-pick that waits in the clone, as when a person settles a conflict, or a file with a
    conflict, as when the --autostash of a pull could not put the changes back (notice)."""
    return (any((clone / '.git' / name).exists() for name in BUSY)
            or bool(_git(clone, 'ls-files', '--unmerged').stdout.strip()))


def _keep_soul(clone: Path, folder: str) -> None:
    """Take SOUL.md out of git once, so the private USER.md in it stays on this Mac: the next push deletes it from the
    branch, and the exclude keeps it out after that (LOCAL, _commit). A SOUL.md of the branch that a person may have
    changed, because it has no marker line or its last commit is not mote's, is kept on this Mac as SOUL.edited.md (or
    SOUL.edited-2.md, ... and a text already kept is not kept twice), which stays out of git too, and the next turn
    says so. So is an edit of SOUL.md in the folder or in the index that is not committed."""
    from .mote_runtime import MARKER
    path = (_git(clone, 'ls-files', '--', _souls(clone, folder)[0]).stdout.splitlines() or [f'{folder}/SOUL.md'])[0]
    shown = _git(clone, 'show', f':{path}')
    if shown.returncode:
        return
    file = clone / path
    work = file.read_text(errors='replace') if file.is_file() and not file.is_symlink() else shown.stdout
    author = _git(clone, 'log', '-1', '--format=%an', '--', path).stdout.strip()
    head = _git(clone, 'show', f'HEAD:{path}')
    staged = bool(head.returncode) or head.stdout != shown.stdout  # a SOUL.md that HEAD lacks is staged too
    person = staged or not shown.stdout.startswith(MARKER) or author not in ('', 'mote')
    # A staged edit and a different edit in the folder are two texts: each is kept.
    texts = [shown.stdout] if staged or person and work == shown.stdout else []
    texts += [work] if work != shown.stdout else []
    kept = []
    for text in texts:
        count, name = 1, 'SOUL.edited.md'
        while ((copy := clone / folder / name).is_symlink()
               or copy.exists() and copy.read_text(errors='replace') != text):
            count += 1
            name = f'SOUL.edited-{count}.md'
        (clone / folder).mkdir(mode=0o700, parents=True, exist_ok=True)
        copy.write_text(text)
        kept.append(name)
    if kept:
        (clone / '.git' / EDITED).write_text(', '.join(kept))
        LOG.info('The SOUL.md of %s, which a person may have changed, is %s on this Mac.', clone / folder, kept)
    # --force: each text of the index that is not in HEAD or in the folder is kept above.
    _git(clone, 'rm', '--cached', '--force', '--quiet', '--', path)


def _held(clone: Path, folder: str, branch: str) -> list[str] | None:
    """The commits of this Mac that wait for a push and write SOUL.md or a kept copy of it, as a build before _keep_soul
    did when its push failed: they hold the private USER.md, so sync pushes nothing until a person removes them
    (notice). Coconut does not rewrite them, as a person's commits can wait among them. --full-history also finds
    them on a merged branch that deleted SOUL.md again, and -m in a merge that brought it. None when git could not
    tell, as on a timeout: sync pushes nothing then either."""
    found = _git(clone, 'log', '--format=%h', '--full-history', '-m', '--diff-filter=ACMRT', f'origin/{branch}..HEAD',
                 '--', *_souls(clone, folder))
    return None if found.returncode else list(dict.fromkeys(found.stdout.split()))


def _souls(clone: Path, folder: str, names=SOULS) -> list[str]:
    """The paths of SOUL.md and its kept copies, or of `names`. On a Mac whose disk ignores case, soul.md is the same
    file."""
    icase = _git(clone, 'config', '--bool', 'core.ignorecase').stdout.strip() == 'true'
    return [f'{":(icase)" if icase else ""}{folder}/{name}' for name in names]


def notice(profile) -> str:
    """The note for the agent at the start of a turn: while a pull of its home stopped on a conflict, and once after a
    person's SOUL.md became SOUL.edited.md (_keep_soul). Else ''."""
    found = config(profile)
    if not found:
        return ''
    profile, branch = Path(profile), found['branch']
    clone, lines = profile / CLONE, []
    try:
        kept = (clone / '.git' / EDITED).read_text().strip()
        (clone / '.git' / EDITED).unlink()
        lines.append(f'[Coconut] SOUL.md of {found["repository"]} ({branch}) may hold a change of a person. SOUL.md '
                     'stays on this Mac now, because Coconut builds it with the private USER.md: the next push deletes '
                     f'it from {branch}, and its text is {kept} in {clone / found["folder"]}, on this Mac only. Tell '
                     f'the person this first: what should last goes into {profile / "SOUL.md"}.')
    except OSError:
        pass
    try:
        what = (clone / '.git' / CONFLICT).read_text().strip()
    except OSError:
        what = ''
    held = _held(clone, found['folder'], branch)
    if held:
        lines.append(f'[Coconut] Commits of this Mac in {clone} wait for a push and hold SOUL.md, which Coconut builds '
                     f'with the private USER.md ({", ".join(held[:3])}). Coconut pushes nothing of this home until '
                     f'they are gone. Tell the person this first. Only when they choose: in {clone}, `git reset --soft '
                     f'"$(git merge-base HEAD origin/{branch})"` and `git commit -m "<what changed>"` make one commit '
                     'of what they changed, without SOUL.md, and the next turn takes the newest commits and pushes it.')
    if _busy(clone):
        lines.append(f'[Coconut] A rebase, merge or conflict waits in {clone}: Coconut does not commit, pull or push '
                     'this home until it ends. Tell the person, and help them finish it only when they choose.')
    elif what:
        lines.append(f'[Coconut] The newest commits of {found["repository"]} ({branch}) conflict with the commits of '
                     f'this Mac in {clone}: {what}. Coconut settled nothing. Both versions are kept: this Mac\'s in '
                     f'its commits, which wait and are not pushed, and the other on {branch}. Tell the person this '
                     f'first, and ask which version to keep. Only when they choose: in {clone}, run `git pull '
                     f'--rebase origin {branch}`, keep the lines they chose, `git add` the files and `git rebase '
                     '--continue`. The next turn pushes the commits, after a check for SOUL.md.')
    return '\n\n'.join(lines)


def _commit(clone: Path, folder: str) -> None:
    """One commit of what changed in the folder, which names its files. The commit takes the index as it is, with no
    path: a path would take SOUL.md back from the folder, which _keep_soul took out of the index. So it commits
    nothing while files outside the folder wait in the index."""
    _git(clone, 'add', '--all', '--', folder)
    # A .gitignore of the repository can bring back what the exclude keeps out: SOUL.md and its kept copies are never
    # staged with a text.
    souls = _git(clone, 'diff', '--cached', '--name-only', '--diff-filter=ACMRT', '--',
                 *_souls(clone, folder)).stdout.split()
    if souls:
        _git(clone, 'rm', '--cached', '--quiet', '--', *souls)
    # The exclude does not cover a source that the branch already has, or that a .gitignore brings back: Coconut
    # commits no change of it, and deletes nothing. When git cannot tell or cannot unstage, this call commits nothing.
    spec = _souls(clone, folder, (SOURCES,))[0]
    sources = _git(clone, 'diff', '--cached', '--name-only', '--', spec)
    if sources.returncode or sources.stdout.strip() and _git(clone, 'restore', '--staged', '--', spec).returncode:
        LOG.warning('Coconut commits nothing in %s: git could not keep %s out of the commit.', clone, spec)
        return
    if sources.stdout.strip():
        LOG.warning('Coconut commits no change of %s/%s: these stay as they are on this Mac and on the branch: %s',
                    folder, SOURCES, ', '.join(sources.stdout.split()[:3]))
    outside = _git(clone, 'diff', '--cached', '--name-only', '--', '.', f':(exclude){folder}').stdout.split()
    if outside:
        LOG.warning('Files outside %s wait in the index of %s, so Coconut commits nothing: %s', folder, clone,
                    ', '.join(outside[:3]))
        return
    names = _git(clone, 'diff', '--cached', '--name-only', '--', folder).stdout.split()
    if not names:
        return
    names = [name[len(folder) + 1:] if name.startswith(folder + '/') else name for name in names]
    shown = ', '.join(names[:3]) + (f' and {len(names) - 3} more' if len(names) > 3 else '')
    done = _git(clone, 'commit', '--quiet', '-m', f'{folder}: {shown} [skip ci]')
    if done.returncode:
        LOG.warning('The mote home %s could not commit: %s', clone / folder, done.stderr.strip()[-300:])


def _links(profile: Path, clone: Path, folder: str) -> None:
    """Refuse a link of the repository in the folder that leaves the profile, such as skills/coconut-tools or sessions
    to another place of the Mac: Coconut and mote write there before and during each turn."""
    from .profiles import ProfileError
    listed = _git(clone, 'ls-files', '-s', '-z', '--', folder)
    if listed.returncode:
        raise ProfileError(f'Coconut could not list the files of {clone / folder}: {listed.stderr.strip()[-300:]}')
    inside = os.path.realpath(profile)
    for entry in listed.stdout.split('\0'):
        mode, _, path = entry.partition(' ')
        path = path.partition('\t')[2]
        place = os.path.realpath(clone / path) if mode == '120000' else inside
        if place != inside and not place.startswith(inside + os.sep):
            raise ProfileError(f'{clone / path} is a link of the repository to {place}, outside the profile, so the '
                               'agent does not run until a commit removes it.')


def _exclude(profile: Path, clone: Path, folder: str) -> None:
    """Write the clone's .git/info/exclude: what stays on this Mac (LOCAL), the skills of Coconut and the stock skills
    of the harness, by their path in the folder."""
    from .runtimes import SKILL, coconut_skills
    stock = []
    try:
        manifest = (profile / 'skills' / '.bundled_manifest').read_text()
        stock = [line.split(':', 1)[0].strip() for line in manifest.splitlines() if line.strip()]
    except OSError:
        pass
    skills = sorted({SKILL, *coconut_skills(), *(name for name in stock if PART.fullmatch(name))})
    lines = ['# Written by Coconut before each turn (mote_repo.py): what stays on this Mac.', '.env', '*.env',
             '__pycache__/', '.DS_Store', *(f'/{folder}/{path}' for path in LOCAL),
             *(f'/{folder}/skills/{name}/' for name in skills)]
    path = clone / '.git' / 'info' / 'exclude'
    text = '\n'.join(lines) + '\n'
    try:
        if path.read_text() == text:
            return
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _adopt(profile: Path, target: Path) -> None:
    """Copy the agent's earlier mote home (EARLIER) into a folder that has no config.json yet: each file that the
    folder lacks, so its memory, skills and the sessions of its chats go on. The exclude keeps what stays on this Mac
    out of git, and the earlier home stays as it was."""
    from .profiles import _safe
    earlier = profile / EARLIER
    if (target / 'config.json').exists() or earlier.is_symlink() or not (earlier / 'config.json').is_file():
        return
    for path in sorted(earlier.rglob('*')):
        if path.is_symlink() or not path.is_file():
            continue
        into = target / path.relative_to(earlier)
        if into.exists():
            continue
        _safe(into, profile)
        into.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, into)
    LOG.info('The mote home %s took the files of %s.', target, earlier)


def _routine_files(folder: Path) -> list[Path]:
    from .calendar_routines import PAUSED
    # A linked calendar/ or paused/ is not the profile's: the clock does not read it (calendar_routines.entries), and
    # Coconut moves nothing out of it.
    bases = () if folder.is_symlink() else (folder, folder / PAUSED)
    return [path for base in bases if base.is_dir() and not base.is_symlink() for path in base.glob('*.md')
            if path.is_file() and not path.is_symlink()]


def _left(source: Path, into: Path) -> list[Path]:
    """The routines of the profile's calendar/ that the folder's calendar/ lacks. A routine of the same name in both
    stays in the folder, and the profile's copy no longer runs."""
    return [path for path in _routine_files(source) if not (into / path.relative_to(source)).exists()]


def _move_routines(profile: Path, target: Path) -> None:
    """Move the routines of the profile's calendar/ into the folder's, a routine that the folder lacks: its mark of the
    last start first, then the file, so a moved routine keeps its schedule. A rename keeps the time of each file."""
    from .calendar_routines import FOLDER, RAN
    from .profiles import _safe
    source, into = profile / FOLDER, target / FOLDER
    routines = _left(source, into)
    if not routines:
        return
    marks = source / RAN
    for path in routines:
        rest = path.relative_to(source)
        _safe(into / rest, profile)
        _safe(into / RAN / path.stem, profile)
        mark = marks / path.stem
        if mark.is_file() and not mark.is_symlink() and not marks.is_symlink() \
                and not (into / RAN / path.stem).exists():
            (into / RAN).mkdir(parents=True, exist_ok=True)
            os.replace(mark, into / RAN / path.stem)
        (into / rest).parent.mkdir(parents=True, exist_ok=True)
        os.replace(path, into / rest)
    LOG.info('The routines of %s are in %s now.', profile, into)
