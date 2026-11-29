"""Chat turns on mote instead of Hermes, while the setting `harness` says mote (runtimes.py).

mote (https://github.com/slavingia/mote) is a small agent: one loop, four tools and a home of plain files.

A chat turn of an agent goes to the gateway bridge (gateway_bridge.py) under the home `<profile>/mote`, the home of
mote for that agent, instead of the Hermes home of the profile, so the Hermes gateway never takes it
(gateway_chat._run_in_gateway). A thread of this service takes the turns of that home as the coconut adapter of Hermes
takes the others (hermes_plugin/coconut/adapter.py): the runner (runner.py) polls the bridge in this process, runs each
turn in `mote --json` with one mote session for each chat and session root, and reports what mote does to the bridge.
From the bridge on, everything is as for Hermes: the phone, a stop, cards and the other Coconut tools, which mote calls
with the shell command `coconut` (mote_tool.py). This module holds what is mote's: its command, its home and its
protocol.

A card that a mote turn makes carries `_runtime: 'mote'` (runtimes.home_runtime), and its check runs in the mote session
of the chat, which holds the conversation that the card came from (gateway_chat.run_gateway_context). The service takes
only coconut_refresh_decision from the check, and the chat gets no message of it (service._start_context). The
instruction revision of such a card hashes SOUL.md and BODY.md of the mote home, which the check reads
(runtimes.card_runtime).

The first turn makes the mote home from the profile: mote's own files, the profile's SOUL.md with the hint of the
Coconut platform, its memory in BODY.md and a copy of its skills. From then on mote keeps its own home, and Hermes keeps
its own. Only the paragraph of the hint in SOUL.md stays Coconut's: each turn brings it up to date (write_hint), as
Hermes reads the hint of the plugin for each session, so a new rule of the platform reaches both. mote reads the model
of each agent from `<profile>/mote/config.json`, and the key from the environment of this service or from
`<data>/mote/mote.env` (KEY=value lines), one file for every agent (runtimes.env_file). Only the mote process gets
these, and mote keeps its model keys out of its shell commands. A Bedrock API key (AWS_BEARER_TOKEN_BEDROCK, with
BEDROCK_REGION) never reaches mote: the service relays mote's model calls to Bedrock (bedrock_relay.py), and mote gets
the address and the token of the relay.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess

from .bedrock_relay import KEY as BEDROCK_KEY
from .runner import Runner, read_file, turn_images, write_file
from .runtimes import SKILL, SKILL_TEMPLATE, base_env, current, find_command, harness_texts, hint, key_env, memory_text


LABEL = 'mote'
ABOUT = 'a small agent with four tools and a home of plain files.'
HOME = 'mote'
ENV_FILE = 'mote.env'
# The keys of mote's model providers (mote/secrets.py, PROVIDER), and the Bedrock key of the relay (_model_env).
KEYS = ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'OPENAI_API_KEY', 'MOTE_KEY', BEDROCK_KEY)
# The agent edits its own SOUL.md and BODY.md in the home, and their hash is the instruction revision of its cards.
PROMPT_FILES = ('SOUL.md', 'BODY.md')
OWN_INSTRUCTIONS = True
# mote puts this many characters of BODY.md in each request. Its own BODY.md and a profile's memory fit.
BODY_IN_PROMPT = 6000
PLACEHOLDER = '(nothing yet)'
INSTALL = 'uv tool install git+https://github.com/slavingia/mote'
MISSING = f'mote is not installed on this Mac. Install it with `{INSTALL}`, then choose mote again.'
# A tool call in mote's state, as a tool of Hermes that turn_phase.tool_phase knows, with the argument it reads.
KINDS = {'execute': ('terminal', 'command'), 'delete': ('terminal', 'command'), 'move': ('terminal', 'command'),
         'read': ('read_file', 'path'), 'edit': ('patch', 'path'), 'search': ('search_files', 'pattern'),
         'fetch': ('web_extract', 'url')}
# The first words of HINT, which find its paragraph in SOUL.md (write_hint). Keep them the first words of HINT: a hint
# that starts otherwise is not written, so the paragraph in SOUL.md stays as it was.
HINT_START = 'You are in Coconut, the iPhone app'
SKILL_TEXT = SKILL_TEMPLATE.format(label=LABEL)


def command() -> str | None:
    """The mote command: COCONUT_MOTE, mote on the PATH, or the one that `uv tool install` puts in ~/.local/bin."""
    return find_command('COCONUT_MOTE', 'mote', Path.home() / '.local' / 'bin' / 'mote')


def chat_model(service, profile) -> dict | None:
    """The model of the chat turns of the agent of a profile folder while they run on mote, as turn_home routes them:
    the setting is mote and the mote command exists. It comes from `<profile>/mote/config.json`, so each agent can have
    its own model. None on another harness, and for a config that is absent or unreadable. The bot view calls it for
    every bot, so on another harness it costs only the read of the setting (runtimes.current)."""
    profile = Path(profile)
    if current(service) != 'mote' or command() is None:
        return None
    from .profiles import ProfileError, read_regular
    try:
        # The bot view reads this on each state read: only a regular, small file, so a pipe cannot hold a state read.
        config = json.loads(read_regular(profile / HOME / 'config.json', 'config.json', limit=65536,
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


def write_hint(home: Path) -> None:
    """Bring the paragraph of SOUL.md that starts as the hint up to date with the hint of the plugin. The rest of SOUL.md
    is the agent's and stays as it is. A hint that cannot be read changes nothing."""
    current = hint()
    if not current.startswith(HINT_START):
        return
    path = home / 'SOUL.md'
    paragraphs = read_file(path).split('\n\n')
    for index, paragraph in enumerate(paragraphs):
        if paragraph.strip().startswith(HINT_START):
            if paragraph.strip() != current:
                paragraphs[index] = current + ('\n' if paragraph.endswith('\n') else '')
                write_file(path, '\n\n'.join(paragraphs))
            return


def write_skill(home: Path) -> None:
    path = home / 'skills' / SKILL / 'SKILL.md'
    if read_file(path) != SKILL_TEXT:
        write_file(path, SKILL_TEXT)


def prepare(profile) -> Path:
    """The mote home of a profile folder. The first call makes it: mote writes its own files, then the home gets the
    profile's SOUL.md with the hint of Coconut, the profile's memory at the top of BODY.md, and a copy of its skills.
    mote reads skills one folder deep, so the skills of Hermes's categories land side by side."""
    profile = Path(profile)
    home = profile / HOME
    if (home / 'config.json').is_file():
        write_skill(home)
        write_hint(home)
        return home
    mote = command()
    if mote is None:
        raise RuntimeError(MISSING)
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    # mote makes SOUL.md, BODY.md and config.json in a home without config.json, and ends at the end of its input.
    subprocess.run([mote, '--json'], input='', env=dict(base_env(), MOTE_HOME=str(home)), capture_output=True,
                   text=True, timeout=60, cwd=str(home))
    if not (home / 'config.json').is_file():
        raise RuntimeError(f'{mote} made no config.json in {home}.')
    soul = read_file(profile / 'SOUL.md').strip() or read_file(home / 'SOUL.md').strip()
    write_file(home / 'SOUL.md', soul + '\n\n' + hint() + '\n')
    memory = memory_text(read_file(profile / 'memories' / 'USER.md'), read_file(profile / 'memories' / 'MEMORY.md'))
    if memory:
        # mote's own BODY.md is a heading over the placeholder "(nothing yet)", which the memory replaces.
        body = '\n'.join(line for line in read_file(home / 'BODY.md').strip().splitlines()
                         if line.strip() != PLACEHOLDER)
        write_file(home / 'BODY.md', body.strip() + '\n\n' + memory + '\n')
    skills = profile / 'skills'
    if skills.is_dir():
        for found in sorted(skills.rglob('SKILL.md')):
            target = home / 'skills' / found.parent.name
            if found.parent == skills or target.exists():
                continue
            shutil.copytree(found.parent, target, symlinks=True,
                            ignore=shutil.ignore_patterns('.env', '*.env', '__pycache__', '.git'))
    config = json.loads(read_file(home / 'config.json') or '{}')
    config['body_in_prompt'] = max(int(config.get('body_in_prompt') or 0), BODY_IN_PROMPT)
    write_file(home / 'config.json', json.dumps(config, indent=2) + '\n')
    write_skill(home)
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
        env.update(self._model_env())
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

    def events(self, line: str, said: set):
        """The events of one line of `mote --json`: a note, the session, or a patch of the state of the turn with its
        tool calls and its messages. The idle state ends the turn, and its stop reason gives the outcome."""
        try:
            event = json.loads(line)
        except ValueError:
            return
        if not isinstance(event, dict):
            return
        if event.get('type') == 'note' and str(event.get('text') or '').strip():
            yield 'note', ' '.join(str(event['text']).split())
            return
        if event.get('type') == 'session' and isinstance(event.get('id'), str):
            yield 'session', event['id']
            return
        if event.get('type') != 'state' or not isinstance(event.get('patch'), dict):
            return
        patch = event['patch']
        for call, change in (patch.get('tool_calls') or {}).items():
            if isinstance(change, dict) and change.get('kind'):
                tool, field = KINDS.get(change['kind'], ('terminal', 'command'))
                yield 'tool', call, tool, {field: str(change.get('title') or '')}
        messages = [(key, message) for key, message in (patch.get('messages') or {}).items()
                    if isinstance(message, dict) and key not in said and str(message.get('text') or '').strip()]
        for key, message in sorted(messages, key=lambda item: item[1].get('at') or 0):
            yield 'send', key, str(message['text'])
        outcome = None
        if patch.get('state') == 'idle':
            stop = patch.get('stop')
            if stop == 'end_turn' or (said and stop in ('max_tokens', 'refusal')):
                outcome = 'success'
            else:
                outcome = 'cancelled' if stop == 'cancelled' else 'failed'
        yield 'step', outcome

    def session_file(self, home: Path, session: str) -> Path:
        return home / 'sessions' / f'{session}.jsonl'

    def _model_env(self) -> dict:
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
        return values


RUNNER = MoteRuntime
