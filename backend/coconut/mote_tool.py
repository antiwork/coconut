"""`coconut`: the Coconut tools of a turn on mote, Claude Code or Codex (runtimes.py), as one shell command.

    coconut tools                 the tools, one line each
    coconut schema <tool>         the fields of one tool, as JSON Schema
    coconut <tool> '<json>'       call it with its fields as one JSON object; the answer is JSON
    coconut <tool> -              the same, with the JSON on stdin

The command acts for the Coconut turn that runs it. The runner (runner.py) gives the harness the ID of the turn (COCONUT_TURN) and the
file with the address and the token of the bridge (COCONUT_BRIDGE). The service acts for the task of that turn
(gateway_chat.gateway_tool), as for a tool of the `coconut` toolset of Hermes. The tools and their schemas are those of
that toolset (hermes_plugin/coconut/tools.py), without coconut_workspace, which needs Hermes, and with coconut_todos
(TODOS), which stands for the native todo_list tool of Hermes.

A card of `coconut ask` and a recorded wait end the turn. The answer says so, and the command writes the file
COCONUT_PAUSE, so the runner (runner.py) stops the turn.

Each answer is JSON on stdout. The exit code: 0 for an answer, 1 when the service refuses the call, 2 for a wrong call
(a tool that does not exist, fields that are not one JSON object), 3 when the service does not answer. The runner does
not read the code: only the model sees it.
"""
from __future__ import annotations

import difflib
import importlib.util
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
SKIPPED = ('workspace',)
# The tools that a turn on mote does not have (COCONUT_HARNESS of runner.py): an agent on mote makes no card, no board
# task and no to-do. What it cannot finish is a file in `blockers/` of its home (blockers.py, mote_runtime.BLOCKERS).
BLOCKED = ('ask', 'close_card', 'suggest', 'kanban_create', 'kanban_comment', 'kanban_list', 'kanban_show', 'todos')
NO_CARD = ('An agent on mote has no coconut {name}: no card, no board and no to-do. Do the work. When you cannot finish it '
           'yourself, write one file blockers/<YYYY-MM-DD>-<short-name>.md in your home (SOUL.md says how) and go on.')
# The task list of a turn. On Hermes the plugin reports the list of its native todo_list tool (hooks.save_todos), so the
# toolset has no such tool. The service saves it as the work of the task (gateway_chat.gateway_todos).
TODOS = {'name': 'coconut_todos', 'description': (
    'Save the steps of the assignment of this turn, so the Work view of the app shows them. It is not a to-do of the '
    'person. Where the rules of Coconut name todo_list, they mean this tool. Send the whole list each time. Coconut '
    'adds the item coconut-assignment, and completes it when every step is completed or cancelled.'), 'parameters': {
    'type': 'object', 'required': ['todos'], 'additionalProperties': False, 'properties': {'todos': {
        'type': 'array', 'maxItems': 255, 'items': {
            'type': 'object', 'required': ['id', 'content', 'status'], 'additionalProperties': False, 'properties': {
                'id': {'type': 'string', 'description': 'A short ID that stays the same for the step.'},
                'content': {'type': 'string', 'maxLength': 4000},
                'status': {'type': 'string', 'enum': ['pending', 'in_progress', 'completed', 'cancelled']}}}}}}}
REQUEST_SECONDS = 180
# The commands of the Mac helper (mac/Sources/CoconutTool), which has the same name but another path.
APP_COMMANDS = ('status', 'update', 'pair', 'team', 'harness', 'settings', 'version', 'agent', 'usage')
# The installer puts the app in ~/Applications when /Applications is not writable.
APP_TOOL = next((str(path) for path in (Path('/Applications'), Path.home() / 'Applications')
                 if (path / 'Coconut.app/Contents/Helpers/coconut').exists()), '/Applications')
APP_TOOL += '/Coconut.app/Contents/Helpers/coconut'
REFUSED, USAGE, NO_ANSWER = 1, 2, 3
ENDED = 'This ends the turn. Stop now: write nothing more and run no other command.'


def schemas() -> dict:
    """{tool: schema} of the coconut toolset of the Hermes plugin of this install."""
    spec = importlib.util.spec_from_file_location('coconut_plugin_tools', ROOT / 'hermes_plugin' / 'coconut' / 'tools.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    found = {}

    class Registry:
        def register_tool(self, name, schema, **_):
            found[name] = schema

    module.register(Registry())
    found[TODOS['name']] = TODOS
    skipped = SKIPPED + (BLOCKED if os.environ.get('COCONUT_HARNESS') == 'mote' else ())
    return {name[len('coconut_'):]: schema for name, schema in found.items()
            if name.startswith('coconut_') and name[len('coconut_'):] not in skipped}


def call(tool: str, arguments: dict) -> dict:
    turn, bridge = os.environ.get('COCONUT_TURN'), os.environ.get('COCONUT_BRIDGE')
    if not turn or not bridge:
        return {'error': 'The command coconut works only in a Coconut turn outside Hermes.', 'usage': True}
    try:
        address = json.loads(Path(bridge).read_text())
        request = urllib.request.Request(
            address['url'].rstrip('/') + '/v1/gateway/tools', method='POST',
            data=json.dumps({'turn_id': turn, 'tool': tool, 'arguments': arguments}).encode(),
            headers={'Authorization': 'Bearer ' + address['token'], 'Content-Type': 'application/json',
                     'User-Agent': 'coconut-mote'})
        with urllib.request.urlopen(request, timeout=REQUEST_SECONDS) as response:
            result = json.loads(response.read() or b'{}')
    except urllib.error.HTTPError as error:
        # The service refused the call, for example a card without its fields. Its reason helps the model.
        try:
            result = {'error': json.loads(error.read() or b'{}').get('error', str(error))}
        except ValueError:
            result = {'error': str(error)}
    except (OSError, ValueError, KeyError) as error:
        result = {'error': f'The Coconut service did not answer ({type(error).__name__}).', 'no_answer': True}
    if not isinstance(result, dict):
        result = {'result': result}
    if result.get('paused') or result.get('ended'):
        pause = os.environ.get('COCONUT_PAUSE')
        if pause:
            Path(pause).touch()
        result['next'] = ENDED
    return result


def _line(schema: dict) -> str:
    text = ' '.join(str(schema.get('description') or '').split())
    first = text.split('. ')[0].rstrip('.')
    return first[:160]


def _unknown(name: str, tools: dict) -> dict:
    """The answer for a name that is no tool: the Mac helper for one of its commands, else the nearest tool."""
    if name in BLOCKED and os.environ.get('COCONUT_HARNESS') == 'mote':
        return {'error': NO_CARD.format(name=name)}
    if name in APP_COMMANDS:
        return {'error': f'coconut {name} is a command of the Coconut app, not a tool. Run it by its full path: '
                         f'{APP_TOOL} {name}'}
    near = difflib.get_close_matches(name, list(tools), n=1)
    return {'error': f'No tool {name!r}.' + (f' Did you mean {near[0]!r}?' if near else '') + ' `coconut tools` lists them.'}


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ('-h', '--help', 'help'):
        print(__doc__.split('\n\n')[1])
        return 0
    tools = schemas()
    if argv[0] == 'tools':
        for name, schema in sorted(tools.items()):
            print(f'{name}: {_line(schema)}')
        return 0
    if argv[0] == 'schema':
        name = (argv[1] if len(argv) > 1 else '').removeprefix('coconut_')
        if name not in tools:
            print(json.dumps(_unknown(name, tools)))
            return USAGE
        print(json.dumps({'description': tools[name].get('description'), 'parameters': tools[name].get('parameters')},
                         indent=1, ensure_ascii=False))
        return 0
    name = argv[0].removeprefix('coconut_')
    if name not in tools:
        print(json.dumps(_unknown(name, tools)))
        return USAGE
    raw = argv[1] if len(argv) > 1 else '{}'
    if raw == '-':
        raw = sys.stdin.read()
    try:
        arguments = json.loads(raw or '{}')
    except ValueError as error:
        print(json.dumps({'error': f'The fields must be one JSON object ({error}).'}))
        return USAGE
    if not isinstance(arguments, dict):
        print(json.dumps({'error': 'The fields must be one JSON object.'}))
        return USAGE
    result = call(name, arguments)
    usage, no_answer = result.pop('usage', False), result.pop('no_answer', False)
    print(json.dumps(result, indent=1, ensure_ascii=False))
    return USAGE if usage else NO_ANSWER if no_answer else REFUSED if result.get('error') else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
