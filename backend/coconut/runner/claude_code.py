"""Claude Code behind the interface of the runner (base.Harness): a second choice, for a Mac that has it.

A run is `claude -p` with stream-json input and output, in the agent folder, with one Claude Code session for each
chat. A stop is an interrupt request on the input. Claude Code signs in by itself, with the login of the person on this
Mac (`claude auth login`). Coconuts copies no token: `claude auth status --json` says whether it is signed in.

Each run has full access to this Mac: `--permission-mode bypassPermissions`, so no command waits for an approval that
nobody at the Mac can give. The person's own setup of Claude Code stays out of the agent: `--setting-sources
project,local` skips the settings, the skills and the hooks of the person, and `--strict-mcp-config` skips each MCP
server. The tools that schedule work for later are off (OFF_TOOLS): the process ends with the turn.
"""
from __future__ import annotations

import json
import re
import subprocess
import uuid
from pathlib import Path

from .base import Harness, base_env, find_command

# The tools that schedule work for later or notify the person outside Coconuts.
OFF_TOOLS = ('CronCreate', 'CronDelete', 'CronList', 'ScheduleWakeup', 'PushNotification', 'RemoteTrigger')
# The fields of modelUsage in the result line, with the names of usage.TOKEN_FIELDS.
MODEL_USAGE = {'inputTokens': 'input_tokens', 'outputTokens': 'output_tokens',
               'cacheReadInputTokens': 'cache_read_tokens', 'cacheCreationInputTokens': 'cache_write_tokens'}
# From this version a resumed session restores its totals, and the result line reports those.
TOTALS_VERSION = (2, 1, 277)


class ClaudeCode(Harness):
    name = 'claude-code'
    label = 'Claude Code'
    sign_in = 'Run `claude auth login` in Terminal on this Mac.'
    MISSING = 'Claude Code is not installed on this Mac. Open Coconuts on the Mac to install it.'
    SIGNED_OUT = 'Claude Code is signed out on this Mac. Open Coconuts on the Mac to sign in.'
    persona = 'CLAUDE.md'

    def binary(self) -> str | None:
        return find_command('COCONUT_CLAUDE', 'claude', Path.home() / '.local' / 'bin' / 'claude',
                            Path('/opt/homebrew/bin/claude'), Path('/usr/local/bin/claude'))

    def signed_in(self, wait: float = 10) -> bool | None:
        # Two tries in `wait` seconds. No answer is "nobody knows", never "signed out".
        status = self._status(wait / 2) if self.binary() else None
        return status.get('loggedIn') is True if status is not None else None

    def _status(self, wait: float) -> dict | None:
        """What `claude auth status --json` answers, or None when Claude Code did not say in two tries of `wait`
        seconds each: a fault of one moment is not "signed out"."""
        program = self.binary()
        if program is None:
            return None
        for _ in range(2):
            try:
                done = subprocess.run([program, 'auth', 'status', '--json'], capture_output=True, text=True,
                                      timeout=wait, stdin=subprocess.DEVNULL, env=base_env())
                status = json.loads(done.stdout)
            except (OSError, subprocess.SubprocessError, ValueError):
                status = None
            if isinstance(status, dict):
                return status
        return None

    def account(self, home: Path | None = None) -> dict:
        answer = {'signed_in': False, 'account': None, 'sign_in': self.sign_in}
        if self.binary() is None:
            return answer
        status = self._status(30)
        if status is None:
            # Claude Code did not say, two times. That is not "signed out": the turn fails, and the chat gets no
            # wrong reason.
            return dict(answer, signed_in=None)
        answer['signed_in'] = status.get('loggedIn') is True
        label = status.get('email') or status.get('authMethod')
        answer['account'] = label if isinstance(label, str) else None
        return answer

    def command_line(self, home: Path, session: str | None) -> tuple[list[str], dict]:
        args = [self.binary() or 'claude', '-p', '--input-format', 'stream-json', '--output-format', 'stream-json',
                '--verbose', '--setting-sources', 'project,local', '--strict-mcp-config',
                '--permission-mode', 'bypassPermissions', '--disallowed-tools', ','.join(OFF_TOOLS)]
        if session:
            args += ['--resume', session]
        return args, base_env()

    def prompt(self, text: str) -> dict:
        return {'type': 'user', 'message': {'role': 'user', 'content': text}}

    def stop(self) -> dict:
        return {'type': 'control_request', 'request_id': f'coconut-stop-{uuid.uuid4().hex[:12]}',
                'request': {'subtype': 'interrupt'}}

    def events(self, line: str, run: dict):
        """The events of one line of stream-json: the session of the init line, the text of an assistant message, and
        the outcome and the usage of the result line. The text of a subagent goes nowhere."""
        try:
            event = json.loads(line)
        except ValueError:
            return
        if not isinstance(event, dict):
            return
        kind = event.get('type')
        if kind == 'system' and event.get('subtype') == 'init' and isinstance(event.get('session_id'), str):
            yield 'session', event['session_id']
            version = tuple(int(part) for part in re.findall(r'\d+', str(event.get('claude_code_version') or ''))[:3])
            yield 'usage', {'total': version >= TOTALS_VERSION}
        elif kind == 'assistant' and not event.get('parent_tool_use_id'):
            message = event.get('message') if isinstance(event.get('message'), dict) else {}
            blocks = [block for block in message.get('content') or [] if isinstance(block, dict)]
            texts = [(index, str(block.get('text') or '')) for index, block in enumerate(blocks)
                     if block.get('type') == 'text' and str(block.get('text') or '').strip()]
            if event.get('is_api_error_message') or event.get('error'):
                # Claude Code writes an error of the model API as a message of its own.
                yield 'note', ' '.join(' '.join(text for _, text in texts).split())
            elif not event.get('aborted'):
                for index, text in texts:
                    yield 'send', f"{event.get('uuid') or message.get('id')}:{index}", text
        elif kind == 'result':
            models = {name: value for name, value in (event.get('modelUsage') or {}).items()
                      if isinstance(value, dict)}
            if models:
                cost = event.get('total_cost_usd')
                yield 'usage', dict(
                    {field: sum(int(value.get(key) or 0) for value in models.values())
                     for key, field in MODEL_USAGE.items()},
                    model=str(next(iter(models)))[:200], provider='anthropic',
                    cost_usd=cost if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None)
            if event.get('startup_failure_reason') == 'resume_target_not_found' or any(
                    'No conversation found' in str(error) for error in event.get('errors') or []):
                # `claude --resume` with a session that Claude Code no longer has: the runner starts a new one.
                yield 'note', ' '.join('; '.join(str(error) for error in event.get('errors') or []).split())
                yield ('lost',)
            elif event.get('subtype') == 'success' and not event.get('is_error'):
                yield 'end', 'success'
            elif str(event.get('terminal_reason') or '').startswith('aborted'):
                yield 'end', 'cancelled'
            else:
                text = event.get('result') or '; '.join(str(error) for error in event.get('errors') or [])
                yield 'note', ' '.join(str(text or event.get('subtype') or 'error').split())
                yield 'end', 'failed'


HARNESS = ClaudeCode
