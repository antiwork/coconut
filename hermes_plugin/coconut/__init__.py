"""The `coconut` platform of the Hermes gateway, with its tools and hooks. See adapter.py, tools.py and hooks.py.

Hermes imports this package in each of its processes that loads plugins, so the adapter loads only when the gateway
creates it, and the tools and hooks act only in a Coconut chat of the gateway.

`gateway.platforms.coconut.extra.mode: team` in the profile is the mode of the team chat of a Mac that runs Coconut
for a team only (team.py). In that mode the plugin registers the guard of the direct chats (privacy.py), the platform
and its adapter, and coconut_ask with `person` (a card for one member, backend/coconut/team_asks.py) and coconut_close_card, and nothing else. A fault in that mode turns the channel off with one log line, and the gateway and
its other channels go on. Only in that mode does the plugin register a sender for a cron run without a gateway
(team.send_standalone).
"""
import dataclasses
import logging
import os

NAME = 'coconut'
TEAM = 'team'
# The variable of the home chat of a cron delivery to a bare `coconut` (cron_deliver_env_var). Only the mode `team`
# registers it.
HOME_CHANNEL = 'COCONUT_HOME_CHANNEL'
LOG = logging.getLogger(__name__)
# The hint of each session of the platform: the Team chat, a named chat and a direct chat. The rules of each turn
# (team_turns.RULES and RULES_DIRECT) say who can write and who reads, and when coconut_ask gives a member a card.
# The person removed to-do creation from Coconut (2026-11-26): "Agent does that only as part of getting blocked on doing
# something". So the hint lets an agent file a to-do only when it is blocked, and Coconut itself creates none
# (backend/coconut/github_todos.py). Nobody connects GitHub or Gmail in Coconut (the person, 2026-11-28: "a team member
# should never have to do anything to set up the connection"): an agent uses the gh login of its Mac, and Gumclaw holds
# the credentials of the team's services, so the hint sends no one to a screen of Coconut to connect.
TEAM_HINT = ('You are in a chat of a team in Coconut. The rules of the chat say who can write to you and who reads '
             'your reply.')
HINT = ('You are in Coconut, the iPhone app of the person who runs this Hermes. Coconut shows Markdown. '
        'Write the answer for a phone screen. When the person writes to you, start with one short sentence that says '
        'what you will do, before you call a tool: the phone shows your text as you write it. Do the work, and keep no '
        'to-do, no card and no board. When you cannot finish a thing yourself (the person must decide, an access is '
        'missing, another party owns the clock), write one file blockers/<YYYY-MM-DD>-<short-name>.md in your profile '
        'folder: first line `# ` and one sentence that says what waits, then what you tried, what stops it, the one '
        'thing that unblocks it, and what you do then. When the person must choose between ways, end the file with '
        '`## Options`: 2 to 4 items `- <label>: <one sentence>`, each label says what happens, and the one you '
        'recommend ends with `(recommended)`. The person reads the file as a card in the Inbox and answers '
        'there; the answer comes to you as a message. Then finish the work and delete the file. Nobody connects GitHub or Gmail in Coconut: you use the gh login of this Mac, and support '
        'mail goes through Gumclaw, which holds the Google access of the team. '
        'A to-do is an issue of antiwork/gumroad-private, and nothing else holds one: no other repository and no to-do of '
        'Coconut. File one only as part of getting blocked: when the work you do cannot go on until someone acts, open '
        'an issue that says what blocks it and what would unblock it, labelled with its list, finance, support or '
        'product; Coconut shows each list with its own count on its tab: finance on Grow, support on Support and '
        'product on Ship. Work you can do yourself gets no to-do: do it. '
        'Accounting uses the canonical Beancount ledger; reuse its calculations, preserve double entry, and keep '
        'financial data private. '
        'If gh has no login, ask Gumclaw with coconut_team_message to do the GitHub part, and never ask the person to '
        'connect GitHub. Never run gh auth login, gh auth logout, or gh auth setup-git: '
        'other GitHub logins on this Mac must stay unchanged. Verify gh api user from your terminal before reporting '
        'that GitHub is connected.')
# The phone shows the replies and the interim messages. Tool progress and long-run notices would be extra messages.
DISPLAY = {'tool_progress': 'off', 'tool_preview_length': 0, 'show_reasoning': False,
           'long_running_notifications': False, 'busy_ack_detail': False}


def _adapter(config):
    from .adapter import CoconutAdapter
    return CoconutAdapter(config)


def platform_hint():
    """HINT and the worker's rules for a merge, for bot changes and for the Library (card_tools).

    Hermes puts the hint of the platform into the system prompt of each Coconut session, with no size limit. The prompt
    sections of all plugins share a budget of 8000 characters, and the rules are longer: Hermes skipped two of their
    three parts in each session."""
    from .tools import cards
    module = cards()
    # Without DECISION_INSTRUCTIONS: an agent makes no card now, HINT has the rule of the blocker files.
    rules = (module.PR_MERGE_INSTRUCTIONS, module.BOT_DELETION_INSTRUCTIONS, module.LIBRARY_INSTRUCTIONS)
    return '\n\n'.join([HINT, *(text.strip() for text in rules)])


def mode() -> str | None:
    """The mode of the plugin in the config of this profile: `team`, or None for a full install."""
    from hermes_cli import config
    load = getattr(config, 'load_config_readonly', None) or config.load_config
    platforms = ((load() or {}).get('gateway') or {}).get('platforms') or {}
    block = platforms.get(NAME) if isinstance(platforms, dict) else None
    extra = block.get('extra') if isinstance(block, dict) else None
    return extra.get('mode') if isinstance(extra, dict) else None


def register_team(ctx):
    """Register the guard of the direct chats and the platform with the adapter of the team chat, and nothing else.
    Each fault, also an import of a Hermes that lacks a part, gives one log line and leaves the channel off. A Hermes
    that lacks only a field of the registration that the chat needs (team.unregistered) or the middleware of the guard
    gets one log line and a channel that takes no message."""
    try:
        from gateway.platform_registry import PlatformEntry
        from . import privacy, team
        # The guard also acts on the other platforms of the profile, so it registers also when the channel stays off.
        unguarded = privacy.register(ctx)
        lacking = team.missing()
        if lacking:
            LOG.warning('Coconut: the team chat stays off, because this Hermes lacks %s. Update Coconut or Hermes.',
                        lacking)
            return
        # standalone_sender_fn delivers a cron result into a team chat from a process without a gateway.
        # cron_deliver_env_var makes `coconut` a known cron target: without it, the preflight of the scheduler
        # skips each job with a `coconut:` target, also its other targets. A target `coconut:<chat ID>` needs no
        # value in the variable. The variable is only the home chat of a bare `deliver: coconut`.
        options = dict(trusted_inbound=True, display_tier='high', display_overrides=DISPLAY, platform_hint=TEAM_HINT,
                       max_message_length=100_000, emoji='🥥', standalone_sender_fn=team.send_standalone,
                       cron_deliver_env_var=HOME_CHANNEL)
        known = {field.name for field in dataclasses.fields(PlatformEntry)}
        if 'standalone_send' in known:
            from gateway.platforms.send_targets import StandaloneSendPolicy
            options['standalone_send'] = StandaloneSendPolicy(label='Coconut', media=True)
        team.TeamAdapter.lacking = ', '.join(filter(None, (team.unregistered(known), unguarded))) or None
        if team.TeamAdapter.lacking:
            LOG.warning('Coconut: the team chat takes no message, because this Hermes lacks %s. Update Hermes.',
                        team.TeamAdapter.lacking)
        ctx.register_platform(name=NAME, label='Coconut', adapter_factory=team.TeamAdapter, check_fn=lambda: True,
                              **{key: value for key, value in options.items() if key in known})
        from . import tools
        # The service makes the question a message for the team, with a card for the member (team_turns.Reply.ask).
        ctx.register_tool(name='coconut_ask', toolset=tools.TOOLSET, schema=tools.cards().team_question_schema(),
                          handler=tools._service_tool('ask'), emoji='🥥')
        ctx.register_tool(name='coconut_close_card', toolset=tools.TOOLSET, schema=tools.cards().CLOSE_SCHEMA,
                          handler=tools._service_tool('close_card'), emoji='🥥')
    except Exception as error:
        LOG.warning('Coconut: the team chat stays off, because the plugin cannot work with this Hermes (%s).',
                    type(error).__name__)


def register(ctx):
    try:
        team = mode() == TEAM
    except Exception:
        # A full install registers as before when the config does not read.
        team = False
    if team:
        register_team(ctx)
        return
    from gateway.platform_registry import PlatformEntry
    # No cron_deliver_env_var here: the service shows a cron run as a routine task, and its jobs deliver with
    # `origin` or a bot-chat token, which the preflight of the scheduler does not check.
    options = dict(
        # Only the Coconut service on this Mac sends messages, and only for the person's paired phones.
        trusted_inbound=True, display_tier='high', display_overrides=DISPLAY, platform_hint=platform_hint(),
        max_message_length=100_000, emoji='🥥')
    # A field that this Hermes does not know would stop the registration.
    known = {field.name for field in dataclasses.fields(PlatformEntry)}
    ctx.register_platform(name=NAME, label='Coconut', adapter_factory=_adapter, check_fn=lambda: True,
                          **{key: value for key, value in options.items() if key in known})
    # A Coconut worker has its own coconut tools and runs no gateway (backend/coconut/providers.py sets this variable).
    if os.environ.get('COCONUT_BOT_ID'):
        return
    from . import hooks, tools
    tools.register(ctx)
    hooks.register(ctx)
