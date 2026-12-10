"""Find the agent folder of each Coconuts agent.

A project and each of its chats run on an agent folder of the person. The `profiles` table (profile_registry) names
its folder. Coconuts creates no profile folder. It keeps its own files of an agent in `<data>/bots/<uuid>`.
"""

from __future__ import annotations

import os
from pathlib import Path
import stat
import tempfile
from uuid import UUID

if __package__:
    from . import profile_registry
else:
    import profile_registry


class ProfileError(ValueError):
    pass


NO_PROFILE = 'This agent has no agent folder.'


MAX_PROMPT_FILE_BYTES = 1024 * 1024


def profile_id(bot: dict) -> str:
    value = bot['id']
    if str(UUID(value)) != value or bot.get('profile_id', value) != value:
        raise ProfileError('The agent folder identity does not match this agent.')
    return value


def _safe(path: Path, boundary: Path) -> None:
    if path != boundary and boundary not in path.parents:
        raise ProfileError('The agent folder must stay inside its data directory.')
    for part in (path, *path.parents):
        if part.is_symlink():
            raise ProfileError('The agent folder contains a symbolic link.')
        if part == boundary:
            break


def _write(path: Path, text: str, boundary: Path) -> None:
    _safe(path, boundary)
    if path.exists() and path.read_text() == text:
        return
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, prefix='.coconut-', delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        _safe(path, boundary)
        os.replace(temporary, path)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def read_regular(path: Path, name: str, limit: int = MAX_PROMPT_FILE_BYTES, kind: str = 'The agent folder prompt file') -> bytes:
    """Read one regular file without following a link. Raise ProfileError for any other kind of file."""
    before = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode):
        raise ProfileError(f'{kind} must be a regular file: {name}')
    if before.st_size > limit:
        raise ProfileError(f'{kind} exceeds {limit // (1024 * 1024)} MiB: {name}')
    # A path can change after stat. Nonblocking open prevents a replacement FIFO from waiting.
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(descriptor, 'rb') as handle:
        current = os.fstat(handle.fileno())
        if not stat.S_ISREG(current.st_mode):
            raise ProfileError(f'{kind} must be a regular file: {name}')
        if current.st_size > limit:
            raise ProfileError(f'{kind} exceeds {limit // (1024 * 1024)} MiB: {name}')
        content = handle.read(limit + 1)
    if len(content) > limit:
        raise ProfileError(f'{kind} exceeds {limit // (1024 * 1024)} MiB: {name}')
    return content


class AgentProfiles:
    """The harness files own behavior. Coconuts records identity and phone presentation."""

    def __init__(self, data_dir: str | Path, rows: dict | None = None):
        self.root = Path(data_dir).expanduser().absolute()
        # The service passes its copy of the profiles table. Without it, each lookup reads the table.
        self.rows = rows

    def row(self, bot: dict) -> dict | None:
        identity = profile_id(bot)
        return self.rows.get(identity) if self.rows is not None else profile_registry.lookup(self.root, identity)

    def boundary(self, home: Path) -> Path:
        return self.root if self.root in home.parents else home

    def home(self, bot: dict) -> Path:
        row = self.row(bot)
        if row is None:
            raise ProfileError(NO_PROFILE)
        path = Path(row['home'])
        _safe(path, self.boundary(path))
        return path

    def sync(self, bot: dict) -> dict:
        """Check the profile of this agent. Coconuts changes no profile here."""
        status = 'deleted' if bot.get('_deleted') else 'archived' if bot.get('archived') else 'active'
        if status != 'deleted' and self.row(bot) is None:
            # The service starts, and the agent runs no turns.
            status = 'no_profile'
        elif status != 'deleted' and not self.home(bot).is_dir():
            status = 'missing'
        return dict(profile_id=profile_id(bot), bot_id=bot['id'], session_id=bot['session_id'], status=status, created=False)
