"""The Coconut chat: the one place where a person changes their Coconut (docs: "Customize Coconut from its own chat").

Coconut has no settings screens. The Coconut project (bot_profiles.PROJECTS) carries the mark `coconut_chat`
(bot_profiles._ensure_projects): it is the Coconut chat. It shows as "Coconut",
it stays at the top of the sidebar and of the Agents list, and nobody archives, deletes or renames it. Every Mac with a
person has it, also without a Hermes profile `coconut`. It has one tool,
`coconut_settings`, that reads every setting and changes one, through the same routes that the app used before
(Service.mutate), so each rule and each check of a change stays the same.

Where Coconut runs (`mode`) is local today. Cloud, the hosted upstream Coconut, is not built yet, so the tool refuses
it with a clear line.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

NAME = 'Coconut'
MODES = ('local', 'cloud')
CLOUD_SOON = ('Cloud, the hosted upstream Coconut, is coming soon. This Coconut runs locally on this Mac, and its '
              'agents, pages and history stay here.')
# The helpers of each task have no screen. The chat changes them through the route of the service.
LIMIT_ROUTES = {'helpers_per_task': '/v1/settings/parallel-work'}
ACCESS = ('off', 'smart', 'manual')
NOTIFICATION_TEXT = {
    'paused_until': 'Until then nothing notifies, except a card that needs attention now.',
    'people': {'all': 'each new message of the team', 'mentions': 'direct messages, notices, mentions and keywords',
               'nothing': 'no message of a person'},
    'agents': {'all': 'cards and replies', 'cards': 'cards only', 'urgent': 'only cards that need attention now'},
    'github': {'all': 'each unread notification of GitHub', 'mentions': 'mentions, review requests and assignments',
               'nothing': 'nothing of GitHub'},
    'mail': {'all': 'each new message of the Gmail inbox', 'important': 'the mail that Gmail marks important',
             'nothing': 'no mail'},
    'keywords': 'Words that notify in a team chat as a mention does.',
    'mobile_delay': 'While the person works at a Mac, the iPhone waits this many minutes. Null: the iPhone notifies at once.'}
ACCESS_TEXT = {'off': 'runs commands without asking', 'smart': 'asks for risky commands',
               'manual': 'asks before each command'}

SETTINGS_SCHEMA = {
    'name': 'coconut_settings',
    'description': (
        'Read or change the settings of this Coconut. Only a turn of Coconut has it: the Coconut chat, and the change '
        'that another agent hands to it with coconut_message_bot. Coconut has no settings screens, '
        'so the person changes everything here, in plain words: "use Opus", "let chats run commands '
        'without asking", "mute Desk", "let each agent run 4 work sessions", "fall back to Sonnet", "archive chats after a week", "run every agent on mote", "pause notifications for an hour", "notify me only of mentions". When the person sends "/help", call "read" '
        'and list in short lines what they can ask you to change, with the current values. First call with action "read" to see the current values and the choices. '
        'Then call action "change" with one setting. Say in one line what changed, from what to what, and that '
        'the person can ask to undo it. A change that deletes something or costs money needs a card first '
        '(coconut_ask). Mode "cloud" is not available yet: say that Cloud is coming soon.'),
    'parameters': {
        'type': 'object',
        'properties': {
            'action': {'type': 'string', 'enum': ['read', 'change']},
            'setting': {'type': 'string', 'enum': [
                'default_model', 'fallback_models', 'default_access', 'agent_notifications', 'agent_name', 'harness',
                'helpers_per_task', 'auto_archive_hours', 'notifications',
                'mode', 'business_reports', 'streaming']},
            'agent': {'type': 'string', 'description': 'The name or ID of the project, for an agent_* setting.'},
            'model': {'type': 'string', 'description': 'A model ID from the catalog that "read" lists.'},
            'provider': {'type': 'string', 'description': 'The provider of that model, from the catalog.'},
            'reasoning_effort': {'type': 'string'},
            'value': {'description': 'The new value: an access mode (off, smart, manual), true or false for '
                                     'notifications and for streaming, a name, hermes, mote, claude-code or codex for harness (the '
                                     'agent harness that runs the chats of every agent), local or cloud for mode, a '
                                     'number from 1 to 64 (null for '
                                     'Automatic) for helpers_per_task, the hours '
                                     'without activity after which a chat archives itself for auto_archive_hours '
                                     '(0 for never), for notifications an object with one or more of '
                                     'pause_minutes (0 to resume) or paused_until (a UTC time, null to resume), '
                                     'people (all, mentions, nothing), agents (all, cards, urgent), github (all, '
                                     'mentions, nothing), mail (all, important, nothing), keywords (the '
                                     'whole list of words) and mobile_delay (the minutes without input at a Mac '
                                     'before the iPhone notifies, null for at once), or for '
                                     'fallback_models the whole list in order, each item with a model and a provider '
                                     'from the catalog (an empty list for no fallback), or for business_reports '
                                     '{"repository": <name>, "earlier": <name or null>} (null to read the '
                                     'repository of the to-dos).'},
        },
        'required': ['action'],
    },
}


def is_coconut(service, bot_id) -> bool:
    """True for the Coconut chat, the bot with the mark `coconut_chat`, and for a further chat of it."""
    try:
        bot = service._get('bots', bot_id)
        return bool(bot.get('coconut_chat') or (bot.get('chat_of') and service._get('bots', bot['chat_of']).get('coconut_chat')))
    except Exception:
        return False


def view(service, bot: dict, result: dict) -> dict:
    """The fields of the Coconut chat in a bot view: `coconut` true, and always the name Coconut. A stored name of an
    earlier release ("Hermes", "New chat") stays in the record, and a further chat copies it (agent_chats.SHARED)."""
    if is_coconut(service, bot['id']):
        result['name'] = NAME
        if not bot.get('chat_of'):
            result['coconut'] = True
            result['mode'] = 'local'
    return result


def refuse_removal(service, bot_id, data: dict | None = None) -> None:
    """The Coconut chat stays: no archive, no delete and no other name."""
    from .service_base import ServiceError
    if not is_coconut(service, bot_id):
        return
    with service.lock:
        # A further chat of the Coconut agent can go. The Coconut chat itself stays.
        extra = bool(service._get('bots', bot_id).get('chat_of'))
    if not extra and (data is None or data.get('archived') is True):
        raise ServiceError(409, 'The Coconut chat stays: it is where you change Coconut.')
    if not extra and 'name' in data and data['name'] != NAME:
        raise ServiceError(409, 'The Coconut agent is always called Coconut. It cannot take another name.')


def _agent(service, value):
    from .service_base import ServiceError
    text = str(value or '').strip()
    # A setting belongs to the agent, not to one of its chats.
    bots = [bot for bot in service._all('bots') if not bot.get('_deleted') and not bot.get('chat_of')]
    # The name Coconut always means the Coconut agent, whatever name another agent or its record has.
    match = next((bot for bot in bots if bot['id'] == text), None) or next(
        (bot for bot in bots if text.casefold() == NAME.casefold() and is_coconut(service, bot['id'])), None) or next(
        (bot for bot in bots if bot['name'].casefold() == text.casefold()), None)
    if match is None:
        names = ', '.join(sorted(view(service, bot, dict(bot))['name'] for bot in bots if not bot.get('archived')))
        raise ServiceError(404, f'No agent is called {text!r}. The agents are: {names}.')
    return match


def read(service) -> dict:
    """Every setting that the chat can change, with its current value and its choices."""
    from .agent_fuse import FACTOR as FUSE_FACTOR, FLOOR as FUSE_FLOOR
    catalog = service._model_catalog() or {}
    default = catalog.get('default') or {}
    models = [{'model': row.get('id'), 'provider': row.get('provider'), 'name': row.get('name') or row.get('id')}
              for row in catalog.get('models') or []]
    try:
        approvals = service.reconcile_approval_updates()
    except Exception:
        approvals = {}
    agents = []
    with service.lock:
        bots = [bot for bot in service._all('bots') if not bot.get('_deleted') and not bot.get('chat_of')]
        fuse = service.agent_fuse_state()
    for bot in bots:
        shown = view(service, bot, dict(bot))
        agents.append({'id': bot['id'], 'name': shown['name'], 'coconut': bool(shown.get('coconut')),
                       'archived': bool(bot.get('archived')), 'notifications': bot.get('notifications', True)})
    from . import business_reports, runtimes
    from .runner import streaming
    return {'mode': 'local', 'modes': {'local': 'available', 'cloud': 'coming soon'},
            'default_model': {key: default.get(key) for key in ('model', 'provider', 'reasoning_effort')},
            'fallback_models': _fallback(service), 'models': models, 'default_access': approvals.get('default'),
            'access_modes': {mode: ACCESS_TEXT[mode] for mode in ACCESS}, 'access_applies': _access_applies(service),
            'agents': agents,
            'harness': runtimes.current(service), 'harnesses': runtimes.choices(service),
            'harness_way_back': runtimes.WAY_BACK,
            'business_reports': service._setting(business_reports.SETTING),
            'business_reports_about': ('The repository of the business owner whose branch dashboards-data holds the '
                                       'reports, and the repository of their earlier place (its docs/0825), or null. '
                                       'Null for both: the default repository of the to-dos.'),
            'parallel_work': {**_limits(service), 'total': ('No limit: every conversation runs its turn at once, one '
                                                             'turn per conversation. The person stops any turn from '
                                                             'its chat.')},
            'auto_archive_hours': service.auto_archive_hours(),
            'streaming': streaming(service),
            'streaming_about': ('true: a reply shows in the chat while the agent writes it, and grows. false: it '
                                'shows when it is complete. On harnesses that give their text in pieces (mote).'),
            'auto_archive': 'A chat without activity for this many hours archives itself. 0 means never.',
            'notifications': service.notification_settings(),
            'notification_choices': NOTIFICATION_TEXT,
            'agent_fuse': fuse,
            'agent_fuse_about': (f'When agents start {FUSE_FACTOR} times their usual work for each other in 24 hours (at '
                                 f'least {FUSE_FLOOR} turns), Coconut stops sending new work between them and a card '
                                 'asks the person: continue or stop. Only the person chooses, with a tap on that card; '
                                 'you cannot change it.'),
            'not_here': ('Pairing a device, turning on notifications on a phone and its work hours, and signing in to '
                         'GitHub or Google need the device itself: the header of this chat has them.')}


def _access_applies(service) -> str:
    """Where the access mode applies: everywhere on a harness that holds a flagged command for approval
    (runtimes.HERMES, `approvals`), else only on the work that stays on Hermes."""
    from . import runtimes
    name = runtimes.current(service)
    if runtimes.capable(name, 'approvals'):
        return 'Every turn of each agent whose Hermes profile has no access mode of its own (approval_override).'
    return (f'Only the work that stays on Hermes, for each agent without an access mode of its own. '
            f'{runtimes.harness(name).LABEL} runs the chats, and it runs every command without asking.')


def _fallback(service):
    """The models that Hermes tries, in order, when the default model fails. None when Hermes does not say."""
    try:
        return service.provider.native_settings()['fallback']['models']
    except Exception:
        return None


def _limits(service) -> dict:
    """The limits of parallel work: the helpers of each task."""
    result = {}
    try:
        result['helpers_per_task'] = service.provider.native_settings()['parallel_work']
    except Exception:
        pass
    return result


def change(service, arguments: dict) -> dict:
    """Change one setting through the route that the app used, and answer what it was and what it is now."""
    from .service_base import ServiceError
    setting = arguments.get('setting')
    key = str(uuid4())
    device = 'coconut-chat'
    if setting == 'mode':
        if arguments.get('value') == 'cloud':
            raise ServiceError(409, CLOUD_SOON)
        if arguments.get('value') != 'local':
            raise ServiceError(400, 'Choose local or cloud.')
        return {'setting': 'mode', 'before': 'local', 'after': 'local', 'changed': False}
    if setting == 'default_model':
        before = read(service)['default_model']
        selection = {name: arguments.get(name) for name in ('model', 'provider', 'reasoning_effort')
                     if arguments.get(name) is not None}
        service.mutate('PUT', '/v1/settings/model', selection, key, device)
        return {'setting': setting, 'before': before, 'after': selection, 'changed': True}
    if setting == 'fallback_models':
        before = _fallback(service)
        after = service.mutate('PUT', '/v1/settings/fallback', {'models': arguments.get('value')}, key, device)
        return {'setting': setting, 'before': before, 'after': after['models'], 'changed': after['models'] != before}
    if setting == 'default_access':
        if arguments.get('value') not in ACCESS:
            raise ServiceError(400, 'Choose off, smart or manual.')
        before = read(service)['default_access']
        service.mutate('PUT', '/v1/settings/approvals', {'mode': arguments['value']}, key, device)
        return {'setting': setting, 'before': before, 'after': arguments['value'], 'changed': True,
                'applies': _access_applies(service)}
    if setting == 'notifications':
        value = arguments.get('value')
        if not isinstance(value, dict):
            raise ServiceError(400, 'Supply an object with the settings to change.')
        value = dict(value)
        if 'pause_minutes' in value:
            minutes = value.pop('pause_minutes')
            if not isinstance(minutes, int) or isinstance(minutes, bool) or minutes < 0:
                raise ServiceError(400, 'Supply pause_minutes as a whole number of minutes, 0 to resume.')
            until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
            value['paused_until'] = until.strftime('%Y-%m-%dT%H:%M:%SZ') if minutes else None
        before = service.notification_settings()
        after = service.mutate('PUT', '/v1/settings/notifications', value, key, device)
        return {'setting': setting, 'before': before, 'after': after, 'changed': after != before}
    if setting == 'auto_archive_hours':
        before = service.auto_archive_hours()
        after = service.mutate('PUT', '/v1/settings/auto-archive', {'hours': arguments.get('value')}, key, device)
        return {'setting': setting, 'before': before, 'after': after['auto_archive_hours'],
                'changed': after['auto_archive_hours'] != before}
    if setting in LIMIT_ROUTES:
        value = arguments.get('value')
        before = _limits(service).get(setting)
        service.mutate('PUT', LIMIT_ROUTES[setting], {'limit': value}, key, device)
        return {'setting': setting, 'before': before, 'after': _limits(service).get(setting), 'changed': True}
    if setting in ('agent_model', 'agent_access'):
        from .bot_profiles import SHARED_SETTINGS
        raise ServiceError(409, SHARED_SETTINGS)
    if setting in ('agent_notifications', 'agent_name'):
        with service.lock:
            bot = _agent(service, arguments.get('agent'))
        if setting == 'agent_notifications':
            if not isinstance(arguments.get('value'), bool):
                raise ServiceError(400, 'Choose true or false.')
            data, before = {'notifications': arguments['value']}, bot.get('notifications', True)
        else:
            name = str(arguments.get('value') or '').strip()
            if not name or len(name) > 80:
                raise ServiceError(400, 'Choose a name of 1 to 80 characters.')
            data, before = {'name': name}, bot['name']
        service.mutate('PATCH', f'/v1/bots/{bot["id"]}', data, key, device)
        return {'setting': setting, 'agent': view(service, bot, dict(bot))['name'], 'before': before,
                'after': next(iter(data.values())) or 'default', 'changed': True}
    if setting == 'harness':
        from . import runtimes
        before = runtimes.current(service)
        after = runtimes.choose(service, arguments.get('value'))
        return {'setting': setting, 'before': before, 'after': after, 'changed': after != before,
                'note': runtimes.SWITCH_NOTE}
    if setting == 'streaming':
        from .runner import set_streaming, streaming
        before = streaming(service)
        after = set_streaming(service, arguments.get('value'))
        return {'setting': setting, 'before': before, 'after': after, 'changed': after != before,
                'note': 'It holds from the next turn.'}
    if setting == 'business_reports':
        from . import business_reports
        if 'value' not in arguments:
            raise ServiceError(400, 'Give the value of business_reports, or null to remove it.')
        before = service._setting(business_reports.SETTING)
        after = business_reports.choose(service, arguments.get('value'))
        return {'setting': setting, 'before': before, 'after': after, 'changed': after != before}
    raise ServiceError(400, 'Choose a setting that "read" lists.')


def settings_tool(service, task_id: str, arguments: dict) -> dict:
    """coconut_settings of a gateway turn. Only a turn of the Coconut agent changes Coconut."""
    from .service_base import ServiceError
    with service.lock:
        task = service._get('tasks', task_id)
    # The privilege belongs to the Coconut AGENT, not to the chat the turn shows in. Another agent hands a change to
    # the Coconut chat with coconut_message_bot, and that turn runs as Coconut in a work session whose conversation is
    # the requester's (`_store_bot_message` keeps conversation_bot_id at the origin). Reading only the conversation
    # refused every delegated change with 403, after the requester had promised the person to report back.
    chat = task.get('conversation_bot_id') or task['bot_id']
    if not (is_coconut(service, task['bot_id']) or is_coconut(service, chat)):
        raise ServiceError(403, 'Only the Coconut chat changes the settings of Coconut. Ask the person to open it.')
    if arguments.get('action') == 'read':
        return read(service)
    if arguments.get('action') == 'change':
        if arguments.get('setting') == 'harness' and (task.get('_agent_mail') or task.get('_outside_origin')):
            # The harness runs every agent of this Mac, and Claude Code and Codex run each command without approval. So
            # an agent of another Mac, or work that its message started, never chooses it.
            raise ServiceError(403, "Only the person or this Mac's own agents change the harness. Ask the person.")
        if arguments.get('setting') == 'business_reports' and (task.get('_agent_mail') or task.get('_outside_origin')):
            # The place of the reports decides which accounts a risk decision may name, so work from another Mac never
            # moves it.
            raise ServiceError(403, "Only the person or this Mac's own agents change business_reports. Ask the person.")
        return change(service, arguments)
    raise ServiceError(400, 'Choose the action read or change.')
