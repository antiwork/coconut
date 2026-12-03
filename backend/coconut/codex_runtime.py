"""Chat turns on Codex instead of Hermes, while the setting `harness` says codex (runtimes.py).

A chat turn of an agent goes to the gateway bridge under the home `<profile>/codex`, and the runner (runner.py)
runs it in `codex exec --json`, with one Codex session for each chat and session root (`codex exec resume` continues
it). Codex reads the whole prompt from its input before it starts, so the runner closes the input after the prompt. A stop is SIGINT: Codex
then stops its commands and ends without a last event, and its session stays whole. Codex calls the Coconut tools with
the shell command `coconut` (mote_tool.py). This module holds what is Codex's: its command, its home and its protocol.

Codex signs in by itself, with the ChatGPT login of the person on this Mac (`codex login`) or the API key that it keeps
in CODEX_HOME. Coconut copies no token. The variables of `<data>/codex/codex.env` (KEY=value lines), one file for every
agent, reach Codex too. Of the environment of this service, it inherits only the variables in runtimes.INHERITED. Codex
uses its default model.

The home is a fixed folder, and each turn runs in it. A turn with a working folder of its own gets a note in its text.
Before each turn Coconut writes AGENTS.md in the home: the hint of the Coconut platform first, then the profile's
SOUL.md and its memory (runtimes.write_instructions). Codex has no imports, so the file holds the text. The skill
coconut-tools and a copy of Coconut's skills (runtimes.place_skills) are in `.agents/skills` of the home, where Codex
finds the skills of a project.

Most of the person's own setup of Codex stays out of the agent:
- --ignore-user-config skips ~/.codex/config.toml, with its model, MCP servers, plugins, hooks and features.
- --ignore-rules skips the person's rules for commands.
- The features apps, plugins, memories and hooks are off, so the ChatGPT apps of the account and the memory of Codex do
  not load.
- Each skill of the person in CODEX_HOME/skills and ~/.agents/skills is off for the run (personal_skills).
Codex still reads the person's own instructions in CODEX_HOME/AGENTS.md: no flag skips them, and a CODEX_HOME of its
own would need a login of its own. Codex also loads CODEX_HOME/.env before it reads --ignore-user-config, so the
variables of a personal ~/.codex/.env reach the agent too.

Codex reads at most project_doc_max_bytes of AGENTS.md (32 KiB by default). The hint of Coconut comes first in the
file, and each run raises the limit above the size of the file.
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import tempfile

from .runner import FOLDER_TEXT, Runner, turn_images
from .runtimes import CARDS, SKILL, SKILL_TEMPLATE, TODOS, agent_env, env_file, find_command, harness_texts, make_home
from .usage import TOKEN_FIELDS

LABEL = 'Codex'
ABOUT = "OpenAI's coding agent, with the ChatGPT login of this Mac."
HOME = 'codex'
ENV_FILE = 'codex.env'
# Codex signs in by itself.
KEYS = ()
INSTRUCTIONS = 'AGENTS.md'
# Coconut writes AGENTS.md from the profile before each turn, and its hash is the instruction revision of the cards.
# What it can do (runtimes.HERMES): no message reaches a running turn, and every command runs without approval.
CAPABILITIES = {'steer': False, 'resume': True, 'usage': True, 'stop': True, 'approvals': False, 'plugin': False}
PROMPT_FILES = (INSTRUCTIONS,)
MISSING = ('Codex is not installed on this Mac. Install it with `brew install --cask codex`, sign in once with '
           '`codex login`, then choose codex again.')
SKILL_TEXT = SKILL_TEMPLATE.format(label=LABEL, cards=CARDS, todos=TODOS)
OFF_FEATURES = ('apps', 'plugins', 'memories', 'hooks')
# The depth of the search for skills in a folder of the person, as Codex searches (MAX_SCAN_DEPTH), and a limit of
# folders for each one (MAX_SKILLS_DIRS_PER_ROOT).
SKILL_DEPTH = 6
SKILL_FOLDERS = 2000
# The bytes above the size of AGENTS.md that Codex may read of the instructions of the project.
DOC_MARGIN = 32768
# The fields of the usage of turn.completed, in the order of usage.TOKEN_FIELDS, and the bytes of a rollout that
# usage_source reads.
USAGE = ('input_tokens', 'output_tokens', 'cached_input_tokens', 'cache_write_input_tokens', 'reasoning_output_tokens')
ROLLOUT_HEAD = 1 << 20


def command() -> str | None:
    """The Codex command: COCONUT_CODEX, codex on the PATH, or the one that Homebrew installs."""
    return find_command('COCONUT_CODEX', 'codex', Path('/opt/homebrew/bin/codex'), Path('/usr/local/bin/codex'),
                        Path.home() / '.local' / 'bin' / 'codex')


def codex_home(env: dict) -> Path:
    """The CODEX_HOME of a Codex process with the environment `env`."""
    return Path(env.get('CODEX_HOME') or Path(env.get('HOME') or Path.home()) / '.codex')


def personal_skills(env: dict) -> list[str]:
    """The flags that turn off each skill of the person for one run of Codex with the environment `env`. Codex finds
    the person's skills as each SKILL.md in CODEX_HOME/skills and ~/.agents/skills, at most SKILL_DEPTH folders deep. It
    follows links to folders and skips hidden folders (codex-rs/ext/skills/src/loader). So the skills that come with
    Codex, in the hidden folder CODEX_HOME/skills/.system, stay. Each path goes in as found and as its real path."""
    paths = set()
    for root in (codex_home(env) / 'skills', Path(env.get('HOME') or Path.home()) / '.agents' / 'skills'):
        seen = set()
        for folder, names, files in os.walk(root, followlinks=True):
            real = os.path.realpath(folder)
            if real in seen or len(seen) >= SKILL_FOLDERS:
                names[:] = []
                continue
            seen.add(real)
            depth = len(Path(folder).relative_to(root).parts)
            names[:] = [name for name in names if not name.startswith('.')] if depth < SKILL_DEPTH else []
            if 'SKILL.md' in files:
                paths.update((os.path.join(folder, 'SKILL.md'), os.path.join(real, 'SKILL.md')))
    if not paths:
        return []
    return ['-c', 'skills.config=[' + ', '.join('{path=%s, enabled=false}' % json.dumps(path)
                                                for path in sorted(paths)) + ']']


def prepare(profile) -> Path:
    """The Codex home of a profile folder, ready for a turn: AGENTS.md and the skill coconut-tools."""
    return make_home(profile, HOME, INSTRUCTIONS, f'.agents/skills/{SKILL}/SKILL.md', SKILL_TEXT)


def _command_text(command) -> str:
    """The command of a command item without the shell that Codex wraps around it: `/bin/zsh -lc 'ls'` is `ls`."""
    text = str(command or '')
    try:
        words = shlex.split(text)
    except ValueError:
        return text
    return words[2] if len(words) == 3 and words[1] in ('-c', '-lc') else text


class CodexRuntime(Runner):
    """The runner (runner.py) of the Codex homes: their command line and the JSONL events of `codex exec --json`."""

    name = 'codex'
    command_text, failed, stopped, mode_text = harness_texts(LABEL)
    folder_text = FOLDER_TEXT
    close_input = True

    def __init__(self, service):
        super().__init__(service)
        # The processes that got SIGINT from a stop, by process ID (exit_outcome).
        self.interrupted: set[int] = set()
        # The private folder of the images of each running turn, by turn ID (command_line, finish).
        self.images: dict[str, str] = {}
        # The rollout of each session, so a turn does not search the whole Codex history (session_file).
        self.rollouts: dict[str, Path] = {}

    def command_line(self, home: Path, session: str | None, folder: str | None, turn: dict) -> tuple[list[str], dict]:
        # Without a sandbox Codex can work in the folder of the turn. `codex exec resume` has no --add-dir.
        flags = ['--json', '--skip-git-repo-check', '--dangerously-bypass-approvals-and-sandbox',
                 '--ignore-user-config', '--ignore-rules']
        for feature in OFF_FEATURES:
            flags += ['--disable', feature]
        env = agent_env(home.parent, env_file(self.folder.parent, self.name))
        flags += personal_skills(env)
        try:
            size = (home / INSTRUCTIONS).stat().st_size
        except OSError:
            size = 0
        flags += ['-c', f'project_doc_max_bytes={size + DOC_MARGIN}']
        flags += self._images(turn)
        codex = command() or 'codex'
        args = [codex, 'exec', 'resume'] + flags + [session, '-'] if session else [codex, 'exec'] + flags + ['-']
        return args, env

    def _images(self, turn: dict) -> list[str]:
        """The flags that attach the images of a turn. Codex takes an image as a file, so each image goes to a private
        folder of the turn, which finish removes. The form --image=<file> keeps the next argument out of the list of
        images of `codex exec`."""
        images = turn_images(turn)
        if not images:
            return []
        folder = tempfile.mkdtemp(prefix='coconut-codex-')
        with self.lock:
            self.images[str(turn['id'])] = folder
        flags = []
        for index, image in enumerate(images, 1):
            extension = str(image['type']).split('/', 1)[1].split('+', 1)[0] or 'png'
            path = Path(folder) / f'{index}.{extension}'
            path.write_bytes(base64.b64decode(image['content_base64']))
            flags.append(f'--image={path}')
        return flags

    def finish(self, turn: dict) -> None:
        with self.lock:
            folder = self.images.pop(str(turn.get('id')), None)
        if folder:
            shutil.rmtree(folder, ignore_errors=True)

    def prompt(self, text: str, turn: dict) -> str:
        """The text of the turn. Its images go with the command line (_images)."""
        return text

    def stop(self, process) -> None:
        with self.lock:
            self.interrupted.add(process.pid)
        try:
            process.send_signal(signal.SIGINT)
        except OSError:
            pass

    def exit_outcome(self, process) -> str | None:
        with self.lock:
            if process.pid in self.interrupted:
                self.interrupted.discard(process.pid)
                return 'cancelled'
        return None

    def events(self, line: str, said: set):
        """The events of one line of `codex exec --json`: the session of thread.started, a tool call when an item starts,
        a message when an agent message completes, and the outcome of the turn. Each completed item ends a step, so the
        runner sees a pause soon."""
        try:
            event = json.loads(line)
        except ValueError:
            return
        if not isinstance(event, dict):
            return
        kind = event.get('type')
        if kind == 'thread.started' and isinstance(event.get('thread_id'), str):
            yield 'session', event['thread_id']
        elif kind in ('item.started', 'item.completed') and isinstance(event.get('item'), dict):
            item = event['item']
            call, sort = str(item.get('id') or ''), item.get('type')
            if sort == 'command_execution':
                yield 'tool', call, 'terminal', {'command': _command_text(item.get('command'))}
            elif sort == 'file_change':
                changes = [change for change in item.get('changes') or [] if isinstance(change, dict)]
                yield 'tool', call, 'patch', {'path': str(changes[0].get('path') or '') if changes else ''}
            elif sort == 'mcp_tool_call':
                yield 'tool', call, str(item.get('tool') or 'mcp'), {}
            elif sort == 'web_search':
                yield 'tool', call, 'web_search', {'query': str(item.get('query') or '')}
            elif sort == 'agent_message' and kind == 'item.completed' and str(item.get('text') or '').strip():
                yield 'send', call, str(item['text'])
            elif sort == 'error' and str(item.get('message') or '').strip():
                yield 'note', ' '.join(str(item['message']).split())
            if kind == 'item.completed':
                yield 'step', None
        elif kind == 'turn.completed':
            # The totals of the session (a resume restores them), with tokens and no cost. The input tokens include the
            # cache reads and the cache writes.
            used = {field: int((event.get('usage') or {}).get(key) or 0) for field, key in zip(TOKEN_FIELDS, USAGE)}
            used['input_tokens'] = max(0, used['input_tokens'] - used['cache_read_tokens'] - used['cache_write_tokens'])
            yield 'usage', dict(used, total=True)
            yield 'step', 'success'
        elif kind == 'turn.failed':
            error = event.get('error') if isinstance(event.get('error'), dict) else {}
            yield 'note', ' '.join(str(error.get('message') or 'The turn failed.').split())
            yield 'step', 'failed'
        elif kind == 'error' and str(event.get('message') or '').strip():
            yield 'note', ' '.join(str(event['message']).split())

    def usage_source(self, home: Path, session: str | None) -> dict:
        """The output of `codex exec --json` names no model. The rollout of the session names the provider in its first
        line and the model in the turn_context line of its first turn, in its first ROLLOUT_HEAD bytes."""
        found = {}
        with open(self.session_file(home, session), 'rb') as handle:
            for line in handle.read(ROLLOUT_HEAD).decode(errors='replace').splitlines():
                if '"session_meta"' in line[:200] or '"turn_context"' in line[:200]:
                    try:
                        payload = json.loads(line).get('payload') or {}
                    except (ValueError, AttributeError):
                        continue
                    found.update({key: str(payload[name]) for key, name in (('provider', 'model_provider'),
                                                                            ('model', 'model')) if payload.get(name)})
                    if 'model' in found:
                        break
        return found

    def session_file(self, home: Path, session: str) -> Path:
        """The rollout of a session: CODEX_HOME/sessions/<year>/<month>/<day>/rollout-<time>-<session>.jsonl, in the
        CODEX_HOME of the agent's process."""
        known = self.rollouts.get(session)
        if known is not None and known.is_file():
            # The session ID is in the file name, and a resume adds to the same rollout.
            return known
        sessions = codex_home(agent_env(home.parent, env_file(self.folder.parent, self.name))) / 'sessions'
        missing = sessions / f'{session}.jsonl'
        if not session.replace('-', '').isalnum():
            return missing
        found = next(sessions.glob(f'*/*/*/rollout-*-{session}.jsonl'), None)
        if found is None:
            return missing
        self.rollouts[session] = found
        return found


RUNNER = CodexRuntime
