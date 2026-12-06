"""Chat turns on mote instead of the harness, while the setting `harness` says mote (runtimes.py).

mote (https://github.com/slavingia/mote) is a small agent: one loop, four tools and a home of plain files.

A chat turn of an agent goes to the gateway bridge (gateway_bridge.py) under the home `<profile>/mote`, the home of
mote for that agent, instead of the agent folder of the profile, so the agent runner never takes it
(gateway_chat._run_in_gateway). A thread of this service takes the turns of that home as the coconut adapter of the harness
takes the others: the runner (runner.py) polls the bridge in this process, runs each
turn in `mote --json` with one mote session for each chat and session root, and reports what mote does to the bridge.
From the bridge on, everything is as for the harness: the phone, a stop, blockers and the other Coconut tools, which mote calls
with the shell command `coconut` (mote_tool.py). This module holds what is mote's: its command, its home and its
protocol.

A blocker that a mote turn makes carries `_runtime: 'mote'` (runtimes.home_runtime), and its check runs in the mote session
of the chat, which holds the earlier turns that the blocker came from (gateway_chat.run_gateway_context). The service takes
only coconut_refresh_decision from the check, and the chat gets no message of it (service._start_context). The
instruction revision of such a blocker hashes the SOUL.md that Coconut built (runtimes.card_runtime), so a change of
BODY.md does not change it.

Before each turn, Coconut builds SOUL.md of the mote home from the profile, as it builds the file of instructions of
Claude Code and Codex: the hint of the Coconut platform, the line that names the profile's SOUL.md, the profile's
SOUL.md and USER.md (write_soul). So the profile holds the one copy of the instructions of each agent. The memory and
the skills that mote learns are mote's own files in the home: BODY.md, which Coconut seeds once from the profile's
MEMORY.md, and skills/, which gets each skill file of the profile that is missing there or older there (write_skills).
Coconut's own skills, such as `coconut`, are an exact copy in skills/ that Coconut rebuilds before each turn
(runtimes.place_skills). mote lists no skill: the agent finds one with `mote recall`, which greps the home.
mote builds its system prompt once for each new session, so a change reaches a chat at its next new session. The
first turn also runs `mote --json` once, which writes mote's config.json. Since slavingia/mote 037ecb9 (2026-12-03) mote
runs no turn for a home whose config.json names no owner, and it asks for one only at a terminal, which that command
has not. So each turn names the person who runs this Mac as the owner of a home that names none (fill_owner), the
homes of an earlier mote too, and an owner that is there stays.

An earlier Coconut copied SOUL.md into the home once, and the agent edited that copy. The first build renames such a
SOUL.md, which has no MARKER line, to SOUL.before-one-copy.md, which the person can delete.

mote reads the model of each agent from `<profile>/mote/config.json`, and the key from the environment of this service
or from `<data>/mote/mote.env` (KEY=value lines), one file for every agent (runtimes.env_file). Only the mote process
gets these, and mote keeps its model keys out of its shell commands. A Bedrock API key (AWS_BEARER_TOKEN_BEDROCK, with
BEDROCK_REGION) never reaches mote: the service relays mote's model calls to Bedrock (bedrock_relay.py), and mote gets
the address and the token of the relay.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time

from .bedrock_relay import KEY as BEDROCK_KEY
from .runner import Runner, read_file, turn_images, write_file
from .runtimes import (SKILL, SKILL_TEMPLATE, base_env, bot_harness, coconut_skills, find_command, harness_texts,
                       hint, key_env, memory_text, place_skills, skill_files)
from .usage import TOKEN_FIELDS


LABEL = 'mote'
ABOUT = 'a small agent with four tools and a home of plain files.'
HOME = 'mote'
ENV_FILE = 'mote.env'
# The keys of mote's model providers (mote/secrets.py, PROVIDER), and the Bedrock key of the relay (_model_env).
KEYS = ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'OPENAI_API_KEY', 'MOTE_KEY', BEDROCK_KEY)
# Coconut writes SOUL.md before each turn, and its hash is the instruction revision of the blockers.
# What it can do (runtimes.OWN_CAPABILITIES): a message reaches a running turn only on a mote that takes one (steers), and every
# command runs without approval.
CAPABILITIES = {'steer': lambda: steers(), 'resume': True, 'usage': True, 'stop': True, 'approvals': False,
                'plugin': False}
# `mote --help` names this input line on a mote that takes a message in a running turn (slavingia/mote#114).
STEER_LINE = '{"type": "message"'
# The mote command and its change time that `steers` last asked, the answer, and when to ask again after a failed check.
_STEERS: list = [None, False, None]
_STEERS_LOCK = threading.Lock()
STEER_RETRY_SECONDS = 60
# Held by each read and write back of a home's config.json in this service (prepare, fill_owner and
# MoteCatalog.set_default), so a model that the person saves is never written over by a turn's older copy.
CONFIG_LOCK = threading.Lock()
PROMPT_FILES = ('SOUL.md',)
# The first line of a SOUL.md that Coconut builds (write_soul), and the heading of mote's own BODY.md (mote/BODY.md).
MARKER = '<!-- Coconut builds this file before each turn. -->'
HEADING = '# The user and their setup'
# mote puts this many characters of BODY.md in each request. Its own BODY.md and a profile's memory fit.
BODY_IN_PROMPT = 6000
PLACEHOLDER = '(nothing yet)'
INSTALL = 'uv tool install git+https://github.com/slavingia/mote'
MISSING = f'mote is not installed on this Mac. Install it with `{INSTALL}`, then choose mote again.'
# A tool call in mote's state, as a tool of the harness that turn_phase.tool_phase knows, with the argument it reads.
KINDS = {'execute': ('terminal', 'command'), 'delete': ('terminal', 'command'), 'move': ('terminal', 'command'),
         'read': ('read_file', 'path'), 'edit': ('patch', 'path'), 'search': ('search_files', 'pattern'),
         'fetch': ('web_extract', 'url')}
SKILL_TEXT = SKILL_TEMPLATE.format(label=LABEL)
# The counters of mote's usage (mote/providers), in the order of usage.TOKEN_FIELDS.
USAGE = ('in', 'out', 'read', 'write')


def command() -> str | None:
    """The mote command: COCONUT_MOTE, mote on the PATH, or the one that `uv tool install` puts in ~/.local/bin."""
    return find_command('COCONUT_MOTE', 'mote', Path.home() / '.local' / 'bin' / 'mote')


def steers() -> bool:
    """Whether the installed mote takes a message in a running turn. It asks `mote --help` once for each install, in an
    empty home, so the check writes nothing in a real one. An older mote gets the message at the next turn, as before."""
    mote = command()
    try:
        stamp = (mote, os.stat(mote).st_mtime) if mote else None
    except OSError:
        stamp = None
    if stamp is None:
        return False
    # One check at a time: the state of the apps and each running turn ask.
    with _STEERS_LOCK:
        known, answer, retry = _STEERS
        if known == stamp and (retry is None or time.monotonic() < retry):
            return answer
        with tempfile.TemporaryDirectory() as home:
            try:
                done = subprocess.run([mote, '--help'], env=dict(base_env(), MOTE_HOME=home), capture_output=True,
                                      text=True, timeout=10)
                text, failed = done.stdout, done.returncode != 0
            except (OSError, subprocess.SubprocessError):
                text, failed = '', True
        # A check that failed asks again after STEER_RETRY_SECONDS, not at each call.
        _STEERS[:] = [stamp, STEER_LINE in text, time.monotonic() + STEER_RETRY_SECONDS if failed else None]
        return _STEERS[1]


# The profile of each home that prepare made: a home in a repository has another parent (profile_of).
_PROFILES: dict[str, Path] = {}



def home_of(profile) -> Path:
    """The mote home of a profile folder: a folder of a git repository that the profile's mote-home.json names
    (mote_repo), else `<profile>/mote`, also for a mote-home.json that cannot be read, which prepare refuses."""
    from . import mote_repo
    try:
        return mote_repo.home(profile) or Path(profile) / HOME
    except (OSError, ValueError):
        return Path(profile) / HOME


def profile_of(home) -> Path:
    """The profile folder of a home of a harness: the one that prepare made it for, else its parent folder."""
    return _PROFILES.get(os.path.realpath(home)) or Path(home).parent


def chat_model(service, profile, bot_id=None) -> dict | None:
    """The model of the chat turns of the chat `bot_id` of the agent of a profile folder while they run on mote, as
    turn_home routes them: the harness of the chat is mote (runtimes.bot_harness) and the mote command exists. It comes
    from config.json of its home (home_model), so each agent can have its own model. None on another harness. The
    agent view calls it for every agent, so on another harness it costs only the read of the settings."""
    if bot_harness(service, bot_id) != 'mote' or command() is None:
        return None
    return home_model(profile)


def home_model(profile) -> dict | None:
    """The model of the mote home of a profile folder (home_of), from its config.json. None for a config that is absent
    or unreadable."""
    return config_model(home_of(profile))


def config_model(home) -> dict | None:
    """The model of a mote home, from its config.json. None for a config that is absent or unreadable."""
    from .profiles import ProfileError, read_regular
    try:
        # The agent view reads this on each state read: only a regular, small file, so a pipe cannot hold a state read.
        config = json.loads(read_regular(Path(home) / 'config.json', 'config.json', limit=65536,
                                         kind='The mote config'))
    except (OSError, ValueError, ProfileError, RecursionError):
        return None
    def text(value):
        # JSON of Python can hold half of a surrogate pair, which the apps refuse with the whole state.
        try:
            return value if isinstance(value, str) and value.strip() and value.encode() else None
        except UnicodeEncodeError:
            return None
    model = text(config.get('model')) if isinstance(config, dict) else None
    if model is None:
        return None
    return {'model': model, 'provider': text(config.get('provider')) or 'anthropic',
            'reasoning_effort': text(config.get('effort')), 'runtime': 'mote'}


def write_skills(profile: Path, home: Path) -> None:
    """Copy each skill file of the profile into the home when the home lacks it or has an older copy. mote reads skills
    one folder deep, so the skills of the harness's categories land side by side, and the first skill of a name wins. A skill
    or a file that only the home has stays: mote writes skills when it learns. The skill coconut-tools is Coconut's."""
    from .profiles import ProfileError, _safe
    skills = profile / 'skills'
    found = sorted(skills.rglob('SKILL.md')) if skills.is_dir() else []
    wanted = {path.parent.name: path.parent for path in reversed(found) if path.parent not in (skills, skills / SKILL)}
    for name, source in wanted.items():
        for path, file in skill_files(source).items():
            target = home / 'skills' / name / path
            # Never write through a link. A file that cannot be copied, for example where mote has a file in place of
            # a folder of the profile, stays as mote has it, and the turn goes on.
            try:
                _safe(target, home)
                if not target.is_dir() and (not target.exists() or target.stat().st_mtime < file.stat().st_mtime):
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(file, target)
            except (OSError, ProfileError):
                continue
    if read_file(home / 'skills' / SKILL / 'SKILL.md') != SKILL_TEXT:
        write_file(home / 'skills' / SKILL / 'SKILL.md', SKILL_TEXT)


def write_soul(profile: Path, home: Path) -> None:
    """Write SOUL.md of the home: MARKER, the hint of the Coconut platform, the line that says where the instructions
    and the memory are, then the profile's SOUL.md and USER.md. The hint comes early, as in runtimes.write_instructions.
    Only a change writes the file. A link or a file that is not regular in the profile raises ProfileError."""
    from .profiles import _write as write_safe
    from . import blockers
    from .runtimes import _profile_text
    soul, user = profile / 'SOUL.md', profile / 'memories' / 'USER.md'
    parts = [MARKER, hint(profile), f'Coconut builds this file before each turn from {soul} and {user}. To change your '
             f'instructions, edit {soul}, not this file. Your memory is BODY.md in this folder. Coconut also rebuilds '
             f'its skills in skills/ before each turn ({", ".join(coconut_skills())}): put what you learn in a skill '
             'of your own.', blockers.rule(profile),
             _profile_text(soul, profile).strip(), memory_text(_profile_text(user, profile), '')]
    write_safe(home / 'SOUL.md', '\n\n'.join(part for part in parts if part) + '\n', profile)


def owner() -> str:
    """The owner that a mote home names when it names none: the full name of this Mac's account, else its login name.
    mote asks for a name and an organization; Coconut knows only the person (fill_owner)."""
    import pwd
    try:
        account = pwd.getpwuid(os.getuid())
    except KeyError:
        return os.environ.get('USER') or 'the person who runs this Mac'
    return account.pw_gecos.split(',')[0].strip() or account.pw_name


def fill_owner(home: Path) -> None:
    """Name the owner in the config.json of a home that names none (owner), as mote's setup would at a terminal
    (mote/home.py, ask_owner). A config.json that is a link, as for the other readers of it (read_regular), or that is
    not a JSON object stays as it is, for mote to report at the turn."""
    from .profiles import ProfileError, read_regular
    path = home / 'config.json'
    with CONFIG_LOCK:
        try:
            config = json.loads(read_regular(path, 'config.json', limit=65536, kind='The mote config'))
        except (OSError, ValueError, ProfileError, RecursionError):
            return
        if isinstance(config, dict) and not str(config.get('owner') or '').strip():
            config['owner'] = owner()
            write_file(path, json.dumps(config, indent=2) + '\n')


def prepare(profile) -> Path:
    """The mote home of a profile folder, ready for a turn. The first call runs `mote --json`, which writes mote's own
    files, and seeds BODY.md with the profile's MEMORY.md. Each call names an owner where config.json has none
    (fill_owner), builds SOUL.md and brings the profile's skills and Coconut's (place_skills). A home in a git
    repository (mote_repo) is cloned, pulled and given the routines of the profile first; a link in its path raises, as
    in the profile."""
    from . import mote_repo
    from .profiles import _safe
    profile = Path(profile).expanduser().absolute()
    repo = mote_repo.config(profile)
    home = home_of(profile)
    _safe(home, profile)
    if repo:
        mote_repo.prepare(profile, repo)
        _safe(home, profile)
    _PROFILES[os.path.realpath(home)] = profile
    created = not (home / 'config.json').is_file()
    seed = created and not (home / 'BODY.md').exists()
    if created:
        mote = command()
        if mote is None:
            raise RuntimeError(MISSING)
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        # mote makes SOUL.md, BODY.md and config.json in a home without config.json, and ends at the end of its input.
        subprocess.run([mote, '--json'], input='', env=dict(base_env(), MOTE_HOME=str(home)), capture_output=True,
                       text=True, timeout=60, cwd=str(home))
        if not (home / 'config.json').is_file():
            raise RuntimeError(f'{mote} made no config.json in {home}.')
        with CONFIG_LOCK:
            config = json.loads(read_file(home / 'config.json') or '{}')
            config['body_in_prompt'] = max(int(config.get('body_in_prompt') or 0), BODY_IN_PROMPT)
            write_file(home / 'config.json', json.dumps(config, indent=2) + '\n')
        # The one seed of BODY.md, in a new home without it. A BODY.md that exists, or that mote deletes later, stays.
        memory = memory_text('', read_file(profile / 'memories' / 'MEMORY.md'))
        if seed and (memory or not (home / 'BODY.md').exists()):
            write_file(home / 'BODY.md', f'{HEADING}\n\n{memory}\n' if memory else f'{HEADING}\n{PLACEHOLDER}\n')
    elif (home / 'SOUL.md').is_file() and not read_file(home / 'SOUL.md').startswith(MARKER) \
            and not (home / 'SOUL.before-one-copy.md').exists():
        os.rename(home / 'SOUL.md', home / 'SOUL.before-one-copy.md')
    fill_owner(home)
    write_soul(profile, home)
    write_skills(profile, home)
    place_skills(profile, home / 'skills')
    return home


class MoteRuntime(Runner):
    """The runner (runner.py) of the mote homes: their command line, the `mote --json` protocol and the model keys."""

    name = 'mote'
    command_text, failed, stopped, mode_text = harness_texts(LABEL)

    def __init__(self, service):
        super().__init__(service)
        # The relay to Bedrock of each key and region (bedrock_relay.py).
        self.relays: dict[tuple[str, str], object] = {}

    def command_line(self, home: Path, session: str | None, folder: str | None, turn: dict) -> tuple[list[str], dict]:
        # mote works in the folder of the turn (Runner.workdir).
        env = base_env()
        env.update(self._model_env(turn))
        env['MOTE_HOME'] = str(home)
        return [command() or 'mote', '--json'] + (['--session', session] if session else []), env

    def prompt(self, text: str, turn: dict) -> dict:
        prompt = {'type': 'prompt', 'text': text}
        images = [f"data:{image['type']};base64,{image['content_base64']}" for image in turn_images(turn)]
        if images:
            prompt['images'] = images
        return prompt

    def stop(self, process) -> None:
        self._send(process, {'type': 'stop'})

    def steer(self, message: dict) -> dict:
        # mote answers with `taken` or `left` and this id (events).
        return {'type': 'message', 'id': message['id'], 'text': message['text']}

    def events(self, line: str, said: set):
        """The events of one line of `mote --json`: a piece of text, a note, the session, or a patch of the state of the turn with its
        tool calls and its messages. The idle state ends the turn, and its stop reason gives the outcome."""
        try:
            event = json.loads(line)
        except ValueError:
            return
        if not isinstance(event, dict):
            return
        if event.get('type') == 'text' and isinstance(event.get('text'), str):
            # A piece of the text that the model writes now. The whole text comes later as a message of the state.
            yield 'text', event['text']
            return
        if event.get('type') == 'note' and str(event.get('text') or '').strip():
            yield 'note', ' '.join(str(event['text']).split())
            return
        if event.get('type') in ('taken', 'left') and isinstance(event.get('id'), str):
            # A `left` message stays queued for the next turn, or for this one when it had not started yet.
            yield event['type'], event['id']
            return
        if event.get('type') == 'session' and isinstance(event.get('id'), str):
            yield 'session', event['id']
            if isinstance(event.get('model'), str):
                yield 'usage', {'model': event['model']}
            return
        if event.get('type') != 'state' or not isinstance(event.get('patch'), dict):
            return
        patch = event['patch']
        if 'display' in patch:
            yield 'display', patch['display']
        for call, change in (patch.get('tool_calls') or {}).items():
            if isinstance(change, dict) and change.get('kind'):
                tool, field = KINDS.get(change['kind'], ('terminal', 'command'))
                yield 'tool', call, tool, {field: str(change.get('title') or '')}
        messages = [(key, message) for key, message in (patch.get('messages') or {}).items()
                    if isinstance(message, dict) and key not in said and str(message.get('text') or '').strip()]
        for key, message in sorted(messages, key=lambda item: item[1].get('at') or 0):
            yield 'send', key, str(message['text'])
        outcome = None
        if 'usage' in patch:
            # `usage` in the state is what this process used (agent.turn): the one turn, with its compaction and its
            # look back, with tokens and no cost. A patch holds only the counters that changed, and the first patch of
            # a process holds those of the turn before. The runner keeps each field as its latest value, so at the idle
            # state it has the complete usage of the turn.
            used = patch['usage'] if isinstance(patch['usage'], dict) else {name: None for name in USAGE}
            yield 'usage', {field: int(used[name] or 0) for field, name in zip(TOKEN_FIELDS, USAGE) if name in used}
        if patch.get('state') == 'idle':
            stop = patch.get('stop')
            if stop == 'end_turn' or (said and stop in ('max_tokens', 'refusal')):
                outcome = 'success'
            else:
                outcome = 'cancelled' if stop == 'cancelled' else 'failed'
        yield 'step', outcome

    def session_file(self, home: Path, session: str) -> Path:
        return home / 'sessions' / f'{session}.jsonl'

    def usage_source(self, home: Path, session: str | None) -> dict:
        """The provider of the agent's model, from mote's config.json in the home (config_model)."""
        return {'provider': (config_model(home) or {}).get('provider', '')}

    def after_turn(self, home: Path) -> None:
        """Commit and push what the turn changed in a home in a git repository (mote_repo.sync)."""
        from . import mote_repo
        mote_repo.sync(profile_of(home))

    def notice(self, home: Path) -> str:
        """The note of a home in a git repository: a pull that stopped on a conflict, or a SOUL.md that a person changed
        there (mote_repo.notice)."""
        from . import mote_repo
        return mote_repo.notice(profile_of(home))

    def _model_env(self, turn: dict) -> dict:
        """The variables of `<data>/mote/mote.env` for mote. With a Bedrock key and no Anthropic key, mote calls the
        relay of this service, which holds the Bedrock key (bedrock_relay.py)."""
        from .bedrock_relay import KEY, REGION, Relay
        # The keys as the check of the setting sees them (runtimes.key_env): a variable of the file wins, also an empty
        # one.
        values = key_env(self.folder.parent, self.name)
        key = values.pop(KEY, None)
        region = values.pop(REGION, None) or os.environ.get(REGION) or 'us-east-1'
        if key and not any(values.get(name) for name in ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN')):
            with self.lock:
                relay = self.relays.get((key, region))
                if relay is None:
                    relay = self.relays[(key, region)] = Relay(key, region)
            values.update(ANTHROPIC_BASE_URL=relay.url, ANTHROPIC_API_KEY=relay.token)
            # The usage of the turn names the provider that the relay calls (Runner._run).
            turn.setdefault('_usage', {})['provider'] = 'bedrock'
        return values


RUNNER = MoteRuntime
