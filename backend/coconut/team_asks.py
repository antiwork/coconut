"""The questions of the older chats, as their messages still hold them (docs/issues.md).

A question of an agent to a person used to be `ask` in the box of a direct message, and the person answered it on a card
of the app. A question is a GitHub issue since 2026-12-10 (docs/issues.md), and the service writes no `ask`: it only
reads the ones that older messages already hold, so their history still shows the words that the person saw. Nothing in
this module writes, and no reader of today makes a new question from it.
"""
from __future__ import annotations

import re

# The longest title and option of an `ask`, and the most options, as an older sender wrote them.
MAX_ASK = 300
MAX_OPTIONS = 8
# The longest task of an option (ask_task), and the characters that hide or turn text.
MAX_TASK = 2000
# The optional texts of an old question: `kind` and `priority`, each 1 to MAX_LABEL printable characters (ask_labels).
LABELS = ('kind', 'priority')
MAX_LABEL = 40
HIDDEN = re.compile('[\u00ad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]')


def ask_fields(value) -> dict | None:
    """The `ask` that an older message holds, or None: a title and 1 to MAX_OPTIONS different options, each a valid text
    of 1 to MAX_ASK characters, `key` when the box has a valid one (1 to 100 characters on one line), and `kind` and
    `priority` when they fit (ask_labels). With a key and `closed` (a valid text of 1 to MAX_ASK characters) instead, it
    is the close of the question of that key: {key, closed}. A reader ignores each other key."""
    from .team_store import unicode_text
    if not isinstance(value, dict):
        return None
    key = value.get('key')
    key = key.strip() if isinstance(key, str) and unicode_text(key) and 0 < len(key.strip()) <= 100 \
        and '\n' not in key else None
    closed = value.get('closed')
    if key and 'title' not in value and unicode_text(closed) and closed.strip() and len(closed) <= MAX_ASK:
        return dict(key=key, closed=closed)
    title, options = value.get('title'), value.get('options')
    texts = [title, *(options if isinstance(options, list) else [None])]
    if (not 1 <= len(texts) - 1 <= MAX_OPTIONS
            or not all(unicode_text(text) and text.strip() and len(text) <= MAX_ASK for text in texts)
            or len(set(texts[1:])) != len(texts) - 1):
        return None
    # One item for each option: None, or the task that a tap of the option gives the person's own agent. A reader
    # before 2026-12-03 drops the list and shows plain options; the text of each option shows its task.
    tasks = value.get('tasks')
    if tasks is not None:
        tasks = [ask_task(item) for item in tasks] if isinstance(tasks, list) and len(tasks) == len(options) else [False]
        if False in tasks:
            return None
    return dict(title=title, options=list(options), **({'key': key} if key else {}),
                **({'tasks': tasks} if tasks and any(tasks) else {}), **ask_labels(value))


def ask_task(value) -> str | None | bool:
    """One item of `tasks` of an old question: None, or a text of 1 to MAX_TASK characters without characters that hide
    or turn text. False when it does not fit."""
    from .team_store import unicode_text
    if value is None:
        return None
    return value if unicode_text(value) and value.strip() and len(value) <= MAX_TASK and not HIDDEN.search(value) \
        else False


def ask_labels(value: dict) -> dict:
    """The `kind` and `priority` of an `ask`, without the spaces at their ends, that fit: 1 to MAX_LABEL characters,
    each printable (no line break, no character that hides or turns text), and at least one letter or digit, so no
    blank label hides the agent. A reader before 2026-12-04 drops both. A
    reader before 2026-12-07 keeps only a lower-case word of `a-z`, `0-9` and `-` of at most 30 characters."""
    texts = {name: value[name].strip() for name in LABELS if isinstance(value.get(name), str)}
    return {name: text for name, text in texts.items()
            if len(text) <= MAX_LABEL and text.isprintable() and any(char.isalnum() for char in text)}
