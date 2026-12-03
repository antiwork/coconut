"""Chat turns on Claude Code instead of Hermes, while the setting `harness` says claude-code (runtimes.py).

A chat turn of an agent goes to the gateway bridge under the home `<profile>/claude`, and the runner (runner.py)
runs it in `claude -p` with stream-json input and output, with one Claude Code session for each chat and session
root. A stop is an interrupt request on the input. Claude Code calls the Coconut tools with the shell command `coconut` (mote_tool.py) in
its Bash tool. This module holds what is Claude Code's: its command, its home and its protocol.

Claude Code signs in by itself, with the Claude login of the person on this Mac. Coconut copies no token. The variables
of `<data>/claude-code/claude.env` (KEY=value lines), one file for every agent, can sign it in otherwise, for example
ANTHROPIC_API_KEY, or CLAUDE_CODE_USE_BEDROCK with the AWS variables. Of the environment of this service, it inherits
only the variables in runtimes.INHERITED, so no key or token of the service reaches it. The model of each agent is
`model` in `<profile>/claude/.claude/settings.json`, which Claude Code reads as the settings of the project.

The home is a fixed project folder, because Claude Code keeps its sessions by project folder. A turn with a working
folder of its own gets that folder with --add-dir and a note in its text. Before each turn Coconut writes CLAUDE.md in
the home: the hint of the Coconut platform, then the profile's SOUL.md and its memory (runtimes.write_instructions).
Claude Code in print mode does not follow an import (@path) out of the project folder, so CLAUDE.md holds the text. The
skill coconut-tools and a copy of Coconut's skills (runtimes.place_skills) are in `.claude/skills` of the home, where
Claude Code lists the name and description of each project skill and reads the rest when the agent needs it.

The person's own setup of Claude Code stays out of the agent:
- --setting-sources project,local skips ~/.claude/settings.json and ~/.claude/CLAUDE.md, with the person's skills,
  plugins, hooks and permissions.
- --strict-mcp-config skips each MCP server.
- CLAUDE_CODE_DISABLE_AUTO_MEMORY turns off the memory of Claude Code, so the memory of the agent stays in its profile.
- The tools that schedule work for later are off: Coconut owns everything between turns, and the process ends with the
  turn.
The managed settings of the organization still apply.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import uuid

from .runner import FOLDER_TEXT, Runner, turn_images
from .runtimes import CARDS, SKILL, SKILL_TEMPLATE, TODOS, agent_env, env_file, find_command, harness_texts, make_home
from .usage import TOKEN_FIELDS

LABEL = 'Claude Code'
ABOUT = "Anthropic's coding agent, with the Claude login of this Mac."
HOME = 'claude'
ENV_FILE = 'claude.env'
# Claude Code signs in by itself.
KEYS = ()
INSTRUCTIONS = 'CLAUDE.md'
# Coconut writes CLAUDE.md from the profile before each turn, and its hash is the instruction revision of the cards.
# What it can do (runtimes.HERMES): no message reaches a running turn, and every command runs without approval.
CAPABILITIES = {'steer': False, 'resume': True, 'usage': True, 'stop': True, 'approvals': False, 'plugin': False}
PROMPT_FILES = (INSTRUCTIONS,)
MISSING = ('Claude Code is not installed on this Mac. Install it, sign in once with `claude`, then choose claude-code '
           'again.')
SKILL_TEXT = SKILL_TEMPLATE.format(label=LABEL, cards=CARDS, todos=TODOS)
# The tools that schedule work for later or notify the person outside Coconut.
OFF_TOOLS = ('CronCreate', 'CronDelete', 'CronList', 'ScheduleWakeup', 'PushNotification', 'RemoteTrigger')
# A tool of Claude Code, as a tool of Hermes that turn_phase.tool_phase knows: the tool, its argument, and the field of
# the input that fills the argument.
TOOLS = {'Bash': ('terminal', 'command', 'command'), 'Read': ('read_file', 'path', 'file_path'),
         'Edit': ('patch', 'path', 'file_path'), 'MultiEdit': ('patch', 'path', 'file_path'),
         'NotebookEdit': ('patch', 'path', 'notebook_path'), 'Write': ('write_file', 'path', 'file_path'),
         'Grep': ('search_files', 'pattern', 'pattern'), 'Glob': ('search_files', 'pattern', 'pattern'),
         'WebSearch': ('web_search', 'query', 'query'), 'WebFetch': ('web_extract', 'url', 'url'),
         'Task': ('delegate_task', 'goal', 'description'), 'Agent': ('delegate_task', 'goal', 'description'),
         'Skill': ('skill_view', 'name', 'skill')}
# The fields of modelUsage in the result line, in the order of usage.TOKEN_FIELDS.
MODEL_USAGE = ('inputTokens', 'outputTokens', 'cacheReadInputTokens', 'cacheCreationInputTokens', 'thinkingTokens')
TOTALS_VERSION = (2, 1, 277)


def command() -> str | None:
    """The Claude Code command: COCONUT_CLAUDE, claude on the PATH, or the one that its installer puts in ~/.local/bin."""
    return find_command('COCONUT_CLAUDE', 'claude', Path.home() / '.local' / 'bin' / 'claude',
                        Path('/opt/homebrew/bin/claude'), Path('/usr/local/bin/claude'))


def prepare(profile) -> Path:
    """The Claude Code home of a profile folder, ready for a turn: CLAUDE.md and the skill coconut-tools."""
    return make_home(profile, HOME, INSTRUCTIONS, f'.claude/skills/{SKILL}/SKILL.md', SKILL_TEXT)


class ClaudeRuntime(Runner):
    """The runner (runner.py) of the Claude Code homes: their command line and the stream-json protocol of `claude -p`."""

    name = 'claude-code'
    command_text, failed, stopped, mode_text = harness_texts(LABEL)
    folder_text = FOLDER_TEXT

    def command_line(self, home: Path, session: str | None, folder: str | None, turn: dict) -> tuple[list[str], dict]:
        args = [command() or 'claude', '-p', '--input-format', 'stream-json', '--output-format', 'stream-json',
                '--verbose', '--setting-sources', 'project,local', '--strict-mcp-config',
                '--permission-mode', 'bypassPermissions', '--disallowed-tools', ','.join(OFF_TOOLS)]
        if session:
            args += ['--resume', session]
        if folder:
            args += ['--add-dir', folder]
        env = agent_env(home.parent, env_file(self.folder.parent, self.name))
        env['CLAUDE_CODE_DISABLE_AUTO_MEMORY'] = '1'
        return args, env

    def prompt(self, text: str, turn: dict) -> dict:
        images = [{'type': 'image', 'source': {'type': 'base64', 'media_type': image['type'],
                                               'data': image['content_base64']}} for image in turn_images(turn)]
        content = [{'type': 'text', 'text': text}] + images if images else text
        return {'type': 'user', 'message': {'role': 'user', 'content': content}}

    def stop(self, process) -> None:
        """An interrupt request on the input."""
        self._send(process, {'type': 'control_request', 'request_id': f'coconut-stop-{uuid.uuid4().hex[:12]}',
                             'request': {'subtype': 'interrupt'}})

    def events(self, line: str, said: set):
        """The events of one line of stream-json: the session of the init line, the text and the tool calls of an
        assistant message, and the outcome of the result line. Each message and each tool result ends a step, so the
        runner sees a pause soon. A text that a stop cut off, and the text of a subagent, go nowhere."""
        try:
            event = json.loads(line)
        except ValueError:
            return
        if not isinstance(event, dict):
            return
        kind = event.get('type')
        if kind == 'system' and event.get('subtype') == 'init' and isinstance(event.get('session_id'), str):
            yield 'session', event['session_id']
            # From 2.1.277 a resumed session restores its totals, and the result line reports those.
            version = tuple(int(part) for part in re.findall(r'\d+', str(event.get('claude_code_version') or ''))[:3])
            yield 'usage', {'total': version >= TOTALS_VERSION}
            return
        if kind == 'user':
            yield 'step', None
            return
        if kind == 'assistant' and not event.get('parent_tool_use_id'):
            message = event.get('message') if isinstance(event.get('message'), dict) else {}
            blocks = [block for block in message.get('content') or [] if isinstance(block, dict)]
            if event.get('is_api_error_message') or event.get('error'):
                # Claude Code writes an error of the model API as a message of its own.
                text = ' '.join(str(block.get('text') or '') for block in blocks).strip()
                if text:
                    yield 'note', ' '.join(text.split())
                return
            for index, block in enumerate(blocks):
                if block.get('type') == 'tool_use' and block.get('id'):
                    tool, argument, field = TOOLS.get(block.get('name'), (str(block.get('name') or 'tool'), '', ''))
                    value = (block.get('input') or {}).get(field) if field else None
                    yield 'tool', block['id'], tool, ({argument: str(value)} if isinstance(value, str) else {})
                elif (block.get('type') == 'text' and str(block.get('text') or '').strip()
                      and not event.get('aborted')):
                    yield 'send', f"{event.get('uuid') or message.get('id')}:{index}", str(block['text'])
            yield 'step', None
            return
        if kind == 'result':
            # The tokens and the cost of each model. Claude Code computes the cost from list prices.
            models = {str(value.get('canonicalModel') or name): value for name, value in
                      (event.get('modelUsage') or {}).items() if isinstance(value, dict)}
            if models:
                provider = str(next(iter(models.values())).get('provider') or 'firstParty')
                yield 'usage', dict(
                    provider={'firstParty': 'anthropic'}.get(provider, provider), cost_usd=event.get('total_cost_usd'),
                    models={name: dict(zip(TOKEN_FIELDS, (value.get(key) for key in MODEL_USAGE)),
                                       cost_usd=value.get('costUSD')) for name, value in models.items()},
                    **{field: sum(int(value.get(key) or 0) for value in models.values())
                       for field, key in zip(TOKEN_FIELDS, MODEL_USAGE)})
            if event.get('subtype') == 'success' and not event.get('is_error'):
                yield 'step', 'success'
            elif str(event.get('terminal_reason') or '').startswith('aborted'):
                yield 'step', 'cancelled'
            else:
                text = event.get('result') or '; '.join(str(error) for error in event.get('errors') or [])
                yield 'note', ' '.join(str(text or event.get('subtype') or 'error').split())
                yield 'step', 'failed'

    def session_file(self, home: Path, session: str) -> Path:
        """The transcript of a session: Claude Code names the folder of a project after its path, with a dash for each
        character that is not a letter or a digit, in the CLAUDE_CONFIG_DIR of the agent's process. A session in another
        project folder counts too."""
        env = agent_env(home.parent, env_file(self.folder.parent, self.name))
        projects = Path(env.get('CLAUDE_CONFIG_DIR') or Path(env.get('HOME') or Path.home()) / '.claude') / 'projects'
        path = projects / re.sub(r'[^A-Za-z0-9]', '-', os.path.realpath(home)) / f'{session}.jsonl'
        if path.is_file() or not re.fullmatch(r'[0-9A-Za-z-]+', session):
            return path
        return next(projects.glob(f'*/{session}.jsonl'), path)


RUNNER = ClaudeRuntime
