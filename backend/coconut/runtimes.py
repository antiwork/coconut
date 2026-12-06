"""The harness that runs the chat turns of the agents: the harness, mote, Claude Code or Codex.

The harness owns one run of a turn. Coconut owns the files of the agent, which are in the folder of its agent folder
(SOUL.md, the memory and the skills), and everything between turns: the blockers, the schedules and the session of each
chat and session root.

One harness runs the chats of every agent of this Mac: the setting `harness` of the service (current). Until the person
chooses one, it is mote on a Mac that has mote and a key for it, else the value OWN. The person chooses with the setting
`harness` of coconut_settings or with `coconut harness <name>` in Terminal (main), which also works while the chats fail (choose). The model can differ for each agent: it is in the
home of the harness in the profile folder, for example `mote/config.json`. The key of a harness is in the file ENV_FILE
of its runner folder in the data folder, for example `<data>/mote/mote.env` (env_file). Claude Code and Codex use the
logins of the person on this Mac.

A chat turn on another harness goes to the gateway bridge under the home of that harness in the profile folder, so no
The harness gateway takes it (gateway_chat._run_in_gateway). So does a turn of a work session: mail from the person's other
agents (a request, a result or a return of coconut_message_bot), a question about a Work item, a PR review. Such a turn
runs in the chat of its work session, with the worktrees of that session in its text (gateway_bridge.harness_work_turn).
One runner of this service for each harness (runner.py) polls the bridge for these homes. A blocker that such a turn makes
carries the name of its harness (`_runtime`, home_runtime). Its check runs in the same harness and in the session that
made the blocker, while that harness is the setting (card_runtime).

The routines of the agents run on Coconut's clock as calendar files of the profile folders, each run a turn of its chat
on the harness (calendar_routines.py). The person moves the jobs to the files once, with
`python -m coconut.calendar_routines --move`.

What a harness lacks stays on the harness: a routine that needs a feature that only the harness has, the status questions, the
audits of work sources, the checks of the other blockers, the messages of other Macs' agents (only the harness holds a flagged
command for approval; gateway_bridge.UNSERVED_WORK) and the turns of the team chat of a team-only Mac. A turn that the
harness cannot take, for example on a Mac without its command, runs on the harness.

This module also holds what the harnesses share: the hint of the Coconut platform, the skill coconut-tools, the texts of
a turn, the environment and the files of instructions.
"""
from __future__ import annotations

import argparse
import contextlib
import importlib
import json
import logging
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import threading

from .runner import read_file

LOG = logging.getLogger(__name__)

# The module of each harness other than the harness. A new harness is one module and one line here. Each module has:
# - LABEL, its name for the person, and ABOUT, one line about it for the choices of coconut_settings;
# - HOME, its folder in the profile folder, and ENV_FILE, its file of variables in its runner folder (env_file);
# - KEYS: the variables of which it needs one, in ENV_FILE or in the environment of the service, else empty;
# - PROMPT_FILES, the files of its home that Coconut builds from the profile, whose hash is the instruction revision
#   of its blockers;
# - MISSING, command(), prepare(profile) and RUNNER, the class of its runner (runner.py);
# - CAPABILITIES, what it can do (OWN_CAPABILITIES names each one).
MODULES = {'mote': 'mote_runtime', 'claude-code': 'claude_runtime', 'codex': 'codex_runtime'}
# The value of a service whose provider runs the turns itself (the fixtures and the Agent SDK). The stores of earlier
# versions hold this word, so it stays. No person can choose it (CHOICES).
OWN = 'hermes'
RUNTIMES = (OWN, *MODULES)
CHOICES = tuple(MODULES)
# The harness of a Mac whose person never chose one, when it can take the turns there (current).
DEFAULT = 'mote'
# What a harness can do, as data. The service reads a capability (capable), never the name of a harness:
# - steer: a running turn takes a new message of the person at a safe point (hooks.steer_live_message). Without it, the
#   message waits for the end of the turn and starts the next one (message_queue.py).
# - resume: a turn continues the session of its chat.
# - usage: the harness reports the tokens of each turn itself (usage.py).
# - stop: Coconut can stop a running turn.
# - approvals: the harness holds a flagged command until the person answers its blocker, so the access mode applies.
# - plugin: the Coconut plugin runs inside the harness, the agent runner of the profile folder. It adds the records of
#   a turn, holds the tools of a turn with a mode, and keeps the system prompt of a session. A harness without it runs
#   in a runner of this service (runner.py), in a home of its own, and has a command to find (unready).
OWN_CAPABILITIES = {'steer': True, 'resume': True, 'usage': True, 'stop': True, 'approvals': True, 'plugin': True}
# The row of the settings table that names the harness of every agent (current).
SETTING = 'harness'
STAYS = 'The chats of every agent, their mail from your other agents and their routines run there.'
SWITCH_NOTE = ('The next turn of each chat of every agent runs there, also of this chat, and so do the checks of the '
               'cards that they make there. ' + STAYS)
# The variables of this service's environment that a Claude Code or Codex process inherits, with each LC_* variable
# (agent_env): the account, the shell, the locale, the terminal and the time zone; the temporary folder; the SSH agent
# and the TLS certificates, so git and the model calls work as for the harness (ENVIRONMENT); the encoding
# of macOS; and the folders where Claude Code and Codex keep their logins. Every key and token of the service stays out.
# GitHub works as on the harness: gh and git use the login of this Mac in HOME.
INHERITED = ('HOME', 'USER', 'LOGNAME', 'PATH', 'SHELL', 'TMPDIR', 'LANG', 'TERM', 'TZ', 'SSH_AUTH_SOCK',
             '__CF_USER_TEXT_ENCODING', 'SSL_CERT_FILE', 'SSL_CERT_DIR', 'CLAUDE_CONFIG_DIR', 'CODEX_HOME')
SKILL = 'coconut-tools'
TOOLS_NOTE = ('Here the tools of Coconut are the shell command `coconut` (skill coconut-tools): `coconut save_document` '
              'for coconut_save_document, and so on. `coconut tools` lists them.')
# Where the memory of the space is, in the instructions of each harness (hint). mote lists no guide, and an agent that
# got only the name of the guide did not find it, so the sentence names the guide by its full path.
MEMORY_NOTE = ('What the person gives you to keep (a note, a capture, "remember ...", a decision or a preference that they '
               'state) goes into the folder `memory/` of your home: on mote, the folder that `mote home` '
               'prints, and not your profile folder. Read the guide {guide} first, and follow it. Before you answer a '
               'question that the facts, people, plans, preferences or earlier decisions of the person can change, '
               'search `memory/` as that guide says. When the search finds nothing and these instructions do not hold '
               'the fact, say that you have no note on it.')
# The skill coconut-tools on the harness {label}.
SKILL_TEMPLATE = """---
name: coconut-tools
description: Documents, other agents, routines and the settings of Coconut, through the shell command `coconut`.
---

# Coconut tools

This agent runs in Coconut on {label}. The tools of Coconut are one shell command, `coconut`, which acts for the turn
that runs it:

    coconut tools                 the tools, one line each
    coconut schema <tool>         the fields of one tool, as JSON Schema
    coconut <tool> '<json>'       call it with its fields as one JSON object; the answer is JSON
    coconut <tool> - <<'EOF'      the same, with the JSON on stdin, for a long text

Where the rules of Coconut name coconut_save_document, coconut_message_bot and so on, they mean these commands.

- Read `coconut schema <tool>` before the first call of a tool. The fields are strict.
- Coconut has no card, no board and no to-do for you. What you cannot finish yourself is one blocker file (your
  instructions say where and how). The person reads it as a card in the Inbox, and the answer comes as a message.
- `coconut save_document`, `read_document` and `delete_document` keep pages in the Library of the app.
- `coconut message_bot` hands work to another agent of this Mac.
- `coconut read_usage` reads the spend of the agents of this Mac, for a Spend page. It changes nothing.
- `coconut read_agents` reads the agents and the teams of this Mac, for a People and agents page.
- Your routines are files `<name>.md` in the folder `calendar` of your profile folder, the parent folder of your
  home, in the format of mote's calendar: frontmatter with `name`, `when` (five cron fields, `every 15m`, or one date
  and time, in the time of this Mac), then the prompt. Coconut runs each one as a turn of this chat, and never runs a
  program: to spend few tokens, the prompt runs a check command first and stops when it prints nothing. A paused
  routine is in `calendar/paused/`.
- `coconut settings` reads and changes the settings of Coconut, in the Coconut agent only. The setting
  `harness` chooses the harness of every agent, this one too. Action "read" lists the choices.
"""

_LOCK = threading.Lock()


def harness(name: str):
    """The module of a harness without the Coconut plugin."""
    return importlib.import_module(f'.{MODULES[name]}', __package__)


def capable(name, capability: str) -> bool:
    """Whether the harness `name` can do `capability` (OWN_CAPABILITIES). A name that is no harness is the harness, as for current. A
    function in place of a value asks the installed command (mote_runtime.steers)."""
    value = (harness(name).CAPABILITIES if name in MODULES else OWN_CAPABILITIES)[capability]
    return bool(value()) if callable(value) else value


def state(service) -> dict:
    """The harness of every agent and what it can do, for the state of the apps (Service.snapshot)."""
    name = current(service)
    return {'name': name, 'capabilities': {key: capable(name, key) for key in OWN_CAPABILITIES}}


def task_harness(service, task: dict) -> str:
    """The harness that runs the turns of a task: the harness of its running turn (gateway_chat._run_in_gateway), else
    the harness of its chat (bot_harness) for a chat turn and a turn of a work session
    (gateway_bridge.harness_work_turn), while this Mac has the command of that harness (turn_home), else the value OWN (the
    work that stays on the harness, gateway_bridge.UNSERVED_WORK)."""
    from .gateway_bridge import harness_work_turn, plain_chat_turn
    if task.get('status') == 'working' and task.get('_harness') in RUNTIMES:
        return task['_harness']
    name = bot_harness(service, task.get('bot_id'))
    if capable(name, 'plugin') or not (plain_chat_turn(task) or harness_work_turn(task)):
        return OWN
    return name if harness(name).command() is not None else OWN


def find_command(variable: str, name: str, *fallbacks: Path) -> str | None:
    """The command of a harness: the path in the variable `variable`, `name` on the PATH, or the first of `fallbacks`
    that can run."""
    named = os.environ.get(variable)
    if named:
        return named if os.access(named, os.X_OK) else None
    found = shutil.which(name)
    if found:
        return found
    return next((str(path) for path in fallbacks if os.access(path, os.X_OK)), None)


def harness_texts(label: str) -> tuple[str, str, str, dict]:
    """The texts of a turn on the harness `label`: the answer to a harness command, the detail of a turn that failed and of
    one that stopped, and the start of the text of a turn with a mode (gateway_bridge.submit_turn) for each mode. The
    Coconut text of a turn with a mode names the Coconut tools by their harness names, and the harness has only shell
    commands.

    A check on such a harness can run any shell command, as each of its turns can: mote, Claude Code and Codex ask for no
    approval here, and the person who chooses the harness accepts that (docs/architecture.md). The service limits only
    the Coconut tools of the check."""
    return (f'This agent runs on {label}, which has no slash commands. Write what you want in words.',
            f'{label} could not finish this turn.', f'{label} stopped this turn.',
            {'refresh': (f'This turn runs on {label}. Here coconut_refresh_decision is the command '
                         "`coconut refresh_decision '<json>'`, and `coconut schema refresh_decision` gives its fields. "
                         'It is the only Coconut tool of this check. Commands that only read are allowed.\n\n')})


def hint(profile) -> str:
    """The hint of Coconut (card_tools.HINT), for mote's SOUL.md and for the instructions of Claude Code and Codex
    (write_instructions)."""
    from .card_tools import HINT
    from .calendar_routines import skill_file
    from .profiles import SKILLS
    own = skill_file(profile, 'coconut')
    guide = own.parent / 'references' / 'memory.md' if own else None
    if not (guide and guide.is_file()):  # A profile skill from before the guide, or no skill: the guide of Coconut.
        guide = SKILLS / 'coconut' / 'references' / 'memory.md'
    return f'{HINT} {TOOLS_NOTE} {MEMORY_NOTE.format(guide=guide)}'


def read_env(path: Path) -> dict:
    """KEY=value lines of a file, without comments and quotes."""
    values = {}
    for line in read_file(path).splitlines():
        line = line.strip()
        if line.startswith('export '):
            line = line[len('export '):].strip()
        key, equals, value = line.partition('=')
        key = key.strip()
        if equals and key and not key.startswith('#') and key.replace('_', '').isalnum():
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
                value = value[1:-1]
            values[key] = value
    return values


def base_env() -> dict:
    """The environment of mote: this service's, without the harness, Coconut and Python settings, with the usual folders of
    commands on the PATH."""
    from .bedrock_relay import KEY, REGION
    env = {key: value for key, value in os.environ.items()
           if not key.startswith('COCONUT_')
           and key not in ('PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV', KEY, REGION)}
    paths = (env.get('PATH') or '/usr/bin:/bin:/usr/sbin:/sbin').split(':')
    paths += ['/opt/homebrew/bin', '/usr/local/bin', str(Path.home() / '.local' / 'bin')]
    env['PATH'] = ':'.join(dict.fromkeys(path for path in paths if path))
    return env


def memory_text(user: str, memory: str) -> str:
    """The memory of a profile as one text: USER.md, then MEMORY.md, with a blank line for each § between entries."""
    return '\n\n'.join(text.strip().replace('\n§\n', '\n\n') for text in (user, memory) if text.strip())


def current(service) -> str:
    """The harness of every agent: the setting `harness` of the service, else the value OWN. An earlier Coconut kept a choice
    for each agent in the files `runtime` and `mote.on` of its profile folder. They stay on disk, so a rollback keeps
    them, but they choose nothing now.

    A Mac whose person never chose runs its agents on mote when mote can take the turns (unready), else on the harness: the
    Personal agent of a person is a mote home on the Mac. A choice of the person always stands."""
    from .mote_provider import on_mote
    if on_mote(service):
        # A service without the harness has one harness.
        return 'mote'
    stored = service._setting(SETTING, None)
    if stored in RUNTIMES:
        return stored
    try:
        return DEFAULT if unready(service.root, DEFAULT) is None else OWN
    except Exception:
        return OWN


def bot_harness(service, bot_id) -> str:
    """The harness of the chat turns of the chat `bot_id`: the harness of the setting (current). Each chat runs on the
    same harness."""
    return current(service)


def env_file(root, name: str) -> Path:
    """The file of variables of the harness `name` in the data folder `root`: ENV_FILE in the folder of its runner
    (Runner.folder)."""
    return Path(root) / name / harness(name).ENV_FILE


def key_env(root, name: str) -> dict:
    """The variables of the harness `name` that decide its key: its KEYS from this environment, then each variable of
    its file of variables over them, also an empty one. Both the check of the key (unready) and the start of the harness
    (mote_runtime._model_env) take this, so a check never passes on a key that the harness does not get."""
    keys = harness(name).KEYS
    return {**{key: os.environ[key] for key in keys if key in os.environ}, **read_env(env_file(root, name))}


def unready(root, name) -> str | None:
    """Why the harness `name` cannot take the turns of the service with the data folder `root`, or None when it can:
    its command is missing, or it needs a key (KEYS) that it does not get (key_env)."""
    if name not in CHOICES:
        return f'Choose {", ".join(CHOICES[:-1])} or {CHOICES[-1]}.'
    module = harness(name)
    if module.command() is None:
        return module.MISSING
    if module.KEYS:
        path = env_file(root, name)
        values = key_env(root, name)
        if not any(values.get(key) for key in module.KEYS):
            return (f'{module.LABEL} has no model key. Put one of {", ".join(module.KEYS)} in {path} (KEY=value '
                    f'lines), then choose {name} again.')
    return None


def write_choice(db, value: str) -> None:
    """Write the setting `harness` in the store `db`, as the service writes its other settings."""
    db.execute('INSERT INTO settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
               (SETTING, json.dumps(value)))


def choose(service, value) -> str:
    """Move every agent to the harness `value`: the next turn of each chat runs there. A harness that is not ready
    (unready) is refused, so the chats never move to a harness that cannot answer. Each home is made at its first
    turn (Runner.home_for)."""
    from .service_base import ServiceError
    problem = unready(service.root, value)
    if problem:
        raise ServiceError(409 if value in CHOICES else 400, problem)
    with service.transaction():
        write_choice(service.db, value)
        service._event('settings.updated', {SETTING: value})
    return value


def choices(service) -> dict:
    """What each harness is, with the reason why this Mac cannot use it yet (unready)."""
    text = {}
    for name in MODULES:
        module, problem = harness(name), unready(service.root, name)
        text[name] = f'{module.LABEL}: {module.ABOUT} {STAYS}' + (f' {problem}' if problem else '')
    return text


def runner(service, name: str):
    """The runner of a harness in this service. The first call makes it."""
    with _LOCK:
        runners = getattr(service, '_runners', None)
        if runners is None:
            runners = service._runners = {}
        found = runners.get(name)
        if found is None:
            found = runners[name] = harness(name).RUNNER(service)
    return found


def turn_home(service, bot: dict, home, name: str | None = None):
    """The home of the bridge for a chat turn of `bot`: the home of the harness of its chat (bot_harness), else `home`,
    the agent folder of its profile. With `name`, the home of that harness: the check of a blocker runs on the harness that
    made the blocker (card_runtime), and so does an answer or a follow-up on a blocker of a work session
    (gateway_chat.card_route). Any trouble with the harness leaves the turn on the harness."""
    try:
        name = name or bot_harness(service, bot.get('id'))
        if capable(name, 'plugin'):
            return home
        return runner(service, name).home_for(Path(home))
    except Exception:
        # Known limit: this also holds for the check of a blocker whose harness has its command but whose home fails to
        # prepare. That check runs on the harness, which cannot resume the session of the blocker.
        LOG.exception('%s could not take a turn of %s.', name or 'The harness', home)
        return home


def home_runtime(service, home) -> str | None:
    """The harness of the home of a turn, a home that a runner of this service polls, else None."""
    if not home:
        return None
    with _LOCK:
        runners = list((getattr(service, '_runners', None) or {}).items())
    for name, found in runners:
        if found.polls(home):
            return name
    return None


def close_runners(service) -> None:
    """Stop the running turns of each runner of this service, with their commands, for a stop of the service
    (Runner.close)."""
    with _LOCK:
        runners = list((getattr(service, '_runners', None) or {}).values())
    for found in runners:
        found.close()


def card_runtime(service, decision: dict) -> str:
    """The harness that checks a blocker, and so whose instructions its revision hashes: the harness of the turn that made
    the blocker, for a blocker in a chat or in a work session (gateway_bridge.harness_work_turn), while that harness runs
    the chat of the blocker (bot_harness) and this Mac has its command. Else the value OWN: after a change of the setting, a blocker
    of the earlier harness is checked on the harness, which cannot resume the session of the blocker, and its revision changes
    once.
    The routing of the check (gateway_chat.run_gateway_context) and the revision of the blocker (decision_freshness) both
    use it. Only an unexpected error in turn_home, for example in prepare, still runs the check on the harness once, and that
    check records the revision of the harness."""
    name = decision.get('_runtime')
    if capable(name, 'plugin') or name != current(service):
        return OWN
    from .gateway_bridge import harness_work_turn, plain_chat_turn
    from .service_base import ServiceError
    try:
        task = service._get('tasks', decision['task_id'])
    except ServiceError:  # a blocker whose task is gone must not stop a blocker pass
        return OWN
    if not (plain_chat_turn(task) or harness_work_turn(task)) or harness(name).command() is None \
            or name != bot_harness(service, task.get('bot_id')):
        return OWN
    return name


def instruction_files(profile) -> list[Path]:
    """The files that hold the instructions of the agent of a profile folder on every harness: SOUL.md and the memory
    of the profile. SOUL.md comes first."""
    from .profiles import PROMPT_FILES
    return [Path(profile) / file for file in PROMPT_FILES]


def agent_env(profile, path: Path) -> dict:
    """The environment of a Claude Code or Codex process. It inherits only the variables in INHERITED from this service,
    with the usual folders of commands on the PATH (base_env). It gets the login folders of the profile's .env
    (runtime_environment.login_folders), as the harness and the workers do, and the variables of `path`, the file of
    variables of the harness in its runner folder (env_file). So no key or token of the service reaches the agent, and
    the harness signs in by itself unless that file names a key. The runner adds the variables of the command
    `coconut`."""
    from .runtime_environment import login_folders
    env = {key: value for key, value in os.environ.items() if key in INHERITED or key.startswith('LC_')}
    env['PATH'] = base_env()['PATH']
    # Known limit: login_folders reads the profile's .env as python-dotenv does, so a ${NAME} in it takes a value of the
    # environment of this service. A .env that a person writes by hand can so put a value of the service into one of
    # the allowed folder variables.
    env.update(login_folders(profile))
    env.update(read_env(path))
    return env


def _profile_text(path: Path, boundary: Path) -> str:
    """A file of the profile as text, read as prompt_revision reads it: no link, a regular file, at most 1 MiB. A
    missing file is empty."""
    from .profiles import _safe, read_regular
    _safe(path, boundary)
    try:
        return read_regular(path, str(path.relative_to(boundary))).decode('utf-8', errors='replace')
    except FileNotFoundError:
        return ''


def write_instructions(profile, path: Path) -> None:
    """Write the one file of instructions that Claude Code (CLAUDE.md) or Codex (AGENTS.md) reads: the hint of the
    Coconut platform with its skill, then the profile's SOUL.md and its memory. The hint comes first, because Codex reads
    only the start of a long file. Only a change writes the file. Both harnesses read a changed file again when a
    session continues. A link or a file that is not regular in the profile raises ProfileError, so no file from outside
    the profile reaches the instructions, and no write lands outside it."""
    from .profiles import _write as write_safe
    profile = Path(profile).expanduser().absolute()
    soul, memory, user = instruction_files(profile)
    from . import blockers
    parts = [hint(profile), f'Coconut writes this file before each turn from {soul}, {memory} and {user}. To change your '
                     'instructions or your memory, change those files, not this one.', blockers.rule(profile),
             _profile_text(soul, profile).strip()]
    remembered = memory_text(_profile_text(user, profile), _profile_text(memory, profile))
    if remembered:
        parts.append('# Memory\n\n' + remembered)
    write_safe(path, '\n\n'.join(part for part in parts if part) + '\n', profile)


def make_home(profile, folder: str, instructions: str, skill: str, skill_text: str) -> Path:
    """The home of Claude Code or Codex, the folder `folder` of a profile folder, ready for a turn: its file of
    instructions `instructions`, the skill coconut-tools at the path `skill` in the home and Coconut's skills beside it
    (place_skills). The home and its files stay inside the profile: a link on the way raises ProfileError."""
    from .profiles import _safe, _write as write_safe
    profile = Path(profile).expanduser().absolute()
    home = profile / folder
    _safe(home, profile)
    home.mkdir(mode=0o700, exist_ok=True)
    write_instructions(profile, home / instructions)
    path = home / skill
    _safe(path.parent, profile)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_safe(path, skill_text, profile)
    place_skills(profile, path.parent.parent)
    return home


def skill_files(folder: Path) -> dict:
    """The files of a skill folder by their path in it, without links, .env files, caches and .git."""
    return {path.relative_to(folder): path for path in folder.rglob('*')
            if path.is_file() and not path.is_symlink() and not path.name.endswith('.env')
            and not {'.git', '__pycache__'} & set(path.relative_to(folder).parts)}


# The file that marks a skill folder of a harness home as Coconut's copy (place_skills).
MARK = '.coconut-copy'


def coconut_skills() -> list[str]:
    """The names of the skills of Coconut (profiles.SKILLS)."""
    from .profiles import SKILLS
    return sorted(path.parent.name for path in SKILLS.glob('*/SKILL.md'))


def place_skills(profile: Path, folder: Path) -> None:
    """Copy each skill of Coconut (profiles.SKILLS, which the harness reads from skills.external_dirs) into `folder`, the
    skills folder of the home of mote, Claude Code or Codex in the profile folder, before each turn. So each harness
    finds the skill where it looks for skills, its references beside it, and the next turn after an update gets the new
    text. A skill of the same name in the profile's `skills/` wins, as a local skill wins over an external one on the harness.
    The copy is exact: Coconut rewrites a changed file and deletes a file that the source lacks. It copies, not links:
    mote's search (grep -r) skips links, and an edit of a copy cannot change the install folder. A folder of that name
    without the file MARK, for example a skill that mote learned before, becomes `<name>.before-coconut` once. A skill
    that cannot be copied stays as it is, and the turn goes on."""
    from .calendar_routines import skill_file
    from .profiles import SKILLS, ProfileError, _safe, _write as write_safe
    for name in coconut_skills():
        source, target = (skill_file(profile, name) or SKILLS / name / 'SKILL.md').parent, folder / name
        try:
            files = skill_files(source)
            _safe(target, profile)
            kept = folder / f'{name}.before-coconut'
            _safe(kept, profile)
            if target.is_dir() and not (target / MARK).is_file() and not kept.exists():
                os.rename(target, kept)
            for path in skill_files(target) if target.is_dir() else ():
                if path not in files and path != Path(MARK):
                    _safe(target / path, profile)
                    (target / path).unlink()
            for path, file in files.items():
                _safe((target / path).parent, profile)
                (target / path).parent.mkdir(parents=True, exist_ok=True)
                write_safe(target / path, file.read_text(), profile)
            write_safe(target / MARK, '', profile)
        except (OSError, ValueError, ProfileError) as error:
            LOG.warning('The skill %s is not in %s: %s', name, folder, error)


def main(arguments: list[str]) -> int:
    """`coconut harness [<name>]` in Terminal (mac/Sources/CoconutTool): print the harness of every agent, or choose
    one. It writes the store as the service writes it (choose): the setting and its event, in one transaction, so it
    works while the service runs or is stopped. A running service takes the new value at the next turn, and the apps get the event."""
    from .service_base import encoded, now
    parser = argparse.ArgumentParser(prog='coconut harness')
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('name', nargs='?')
    parser.add_argument('--json', action='store_true', help='Print the same facts as one JSON object.')
    args = parser.parse_args(arguments)
    path = Path(args.data_dir).expanduser() / 'coconut.sqlite3'
    if not path.is_file():
        print(f'Coconut has no store in {path.parent} yet. Start Coconut once, then try again.', file=sys.stderr)
        return 1
    # The service runs as a login item without the variables of this Terminal: it finds a harness on the PATH of the
    # login shell or in its usual place, and its key in the file of the harness. The check here does the same, so it
    # never saves a harness that the service cannot start.
    for variable in [name for name in os.environ if name.startswith('COCONUT_')] + [
            key for name in MODULES for key in harness(name).KEYS]:
        os.environ.pop(variable, None)
    with contextlib.closing(sqlite3.connect(path, timeout=10, isolation_level=None)) as db:
        row = db.execute('SELECT value FROM settings WHERE key=?', (SETTING,)).fetchone()
        before = json.loads(row[0]) if row else None
        before = before if before in CHOICES else DEFAULT
        if args.name is None:
            print(json.dumps(dict(harness=before, choices=list(CHOICES))) if args.json
                  else f'Harness: {before}\nChoices: {", ".join(CHOICES)}')
            return 0
        problem = unready(path.parent, args.name)
        if problem:
            print(problem, file=sys.stderr)
            return 1
        db.execute('BEGIN IMMEDIATE')
        write_choice(db, args.name)
        db.execute('INSERT INTO events(type,bot_id,task_id,data,created_at) VALUES (?,?,?,?,?)',
                   ('settings.updated', None, None, encoded({SETTING: args.name}), now()))
        db.execute('COMMIT')
    print(json.dumps(dict(harness=args.name, before=before)) if args.json
          else f'Harness: {args.name} (before: {before}). The next turn of each chat of every agent runs there.')
    return 0
