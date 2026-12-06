"""The number on the app icon: pending blockers, unread chats and the items of "Needs attention" on Home.

The iPhone gets it in each push (PushDelivery.badge_count), and the apps count the same things from their own state
(AppStore.appBadgeCount, with HomeFeed and AttentionRules). A blocker that waits long is one blocker, so the attention part
leaves out the rule for late blockers. It also leaves out stale data, which only a phone can see.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from .team_store import ACTIVE

# Work that got blocked or failed counts for this long.
WORK_WINDOW = timedelta(hours=24)
STUCK_STATES = {'blocked', 'failed', 'needs_recovery'}


def parse(value) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None


def shown_bots(service) -> dict[str, dict]:
    """The agents that exist and are not archived, by ID."""
    return {agent['id']: agent for agent in service._all('bots') if not agent.get('_deleted') and not agent.get('archived')}


def pending_cards(service) -> int:
    """The pending blockers that the person can see: not hidden, and not of a removed agent."""
    visible = {agent['id'] for agent in service._all('bots') if not agent.get('_deleted')}
    count = 0
    for (raw,) in service.db.execute("SELECT data FROM decisions WHERE json_extract(data,'$.status')='pending'"):
        blocker = json.loads(raw)
        if blocker.get('_hidden') or blocker.get('_deleted'):
            continue
        if blocker['bot_id'] not in visible:
            continue
        task = service._get('tasks', blocker['task_id'])
        if task['bot_id'] in visible and task.get('conversation_bot_id', task['bot_id']) in visible:
            count += 1
    return count


def team_unread(service) -> int:
    """The unread messages of the direct chats with an agent in the active spaces. A space has no chat of people, so a
    message of an older Mac in one counts nowhere."""
    store = service.team_store
    return sum(store.direct_unread(space['room'], row['member'], row['bot']) for space in store.rooms()
               if space['state'] == ACTIVE for row in store.bot_direct_chats(space['room']))


def unread_chats(service) -> int:
    """The unread messages of the agent chats that are not muted, and of the spaces."""
    return sum(max(0, agent.get('unread_count', 0)) for agent in shown_bots(service).values()
               if agent.get('notifications', True)) + team_unread(service)


def halted_agents(service) -> int:
    return sum(1 for agent in shown_bots(service).values() if agent.get('health'))


def stuck_work(service, now: datetime) -> int:
    """The To-dos and tasks that got blocked or failed within the window. A To-do and its task count one time."""
    active = set(shown_bots(service))

    def recent(value) -> bool:
        time = parse(value) if value else None
        return time is not None and now - time <= WORK_WINDOW
    todos = [item for item in service._all('artifacts')
             if item.get('kind') == 'work' and not item.get('_deleted') and item.get('status') in STUCK_STATES
             and item.get('bot_id') in active and recent(item.get('observed_at') or item.get('created_at'))]
    covered = {item.get('task_id') for item in todos if item.get('task_id')}
    tasks = [task for task in service._all('tasks')
             if not task.get('_deleted') and task.get('status') in STUCK_STATES
             and task.get('conversation_bot_id', task['bot_id']) in active and recent(task.get('updated_at'))
             and task['id'] not in covered]
    return len(todos) + len(tasks)


def attention_items(service, now: datetime) -> int:
    return halted_agents(service) + stuck_work(service, now)


def parts(service, now: datetime | None = None) -> dict[str, int]:
    """The three counts that make the badge. The caller needs no lock: each read takes it."""
    now = now or datetime.now(timezone.utc)
    return {'cards': pending_cards(service), 'unread': unread_chats(service),
            'attention': attention_items(service, now)}


def badge_count(service, now: datetime | None = None) -> int:
    return sum(parts(service, now).values())
