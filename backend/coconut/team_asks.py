"""A blocker for a named person: the question of a space agent for one member (docs/team-log.md, "A question for a person").

The question is a direct message of the agent to the member, with `ask` in its box. That member's Mac makes a blocker of
it, and a tap writes "Chose: <option>" with `answer` as a direct reply to the question. The agent side is
team_turns.question. A Mac on a build before 2026-12-01 asked with a `message` of the Team chat. A space has no Team
chat since 2026-12-04, so such a question makes no blocker, and its open blocker closes at the next pass of its space.
"""
from __future__ import annotations

import hashlib
import re

from .service_base import ServiceError

# The longest title and option of an `ask`, and the most options: the limits of a blocker.
MAX_ASK = 300
MAX_OPTIONS = 8
# A question older than this, for example in the history that a Mac reads again, makes no blocker.
ASK_SECONDS = 7 * 86400
CHOSE = 'Chose: {label}'
# The longest task of an option (ask_task), and the characters that hide or turn text: the blocker shows all of a task.
MAX_TASK = 2000
# The optional texts of a question: `kind` (the app shows it above the title) and `priority`, as the sender writes
# them. An agent takes them from the lines `Kind:` and `Priority:` of its blocker file. The service knows no list of
# kinds. Each one is a text of 1 to MAX_LABEL printable characters (ask_labels), else it is dropped. Only the words of
# URGENT, in any case, make a priority urgent (ask_urgent).
LABELS = ('kind', 'priority')
MAX_LABEL = 40
URGENT = ('high', 'urgent')
HIDDEN = re.compile('[\u00ad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]')
RISK_LIMIT = 200
OPTION_EXPLANATION_LIMIT = 200


def decision_risk(payload):
    level, reason = payload.get('risk_level'), payload.get('risk', '')
    if (level not in (None, 'low', 'medium', 'high', 'not_assessed')
            or not isinstance(reason, str) or (level is not None and not reason.strip())):
        raise ServiceError(400, 'Use low, medium, high, or not_assessed for risk_level, with a concrete reason in risk.')
    if level is None and reason.strip():
        # The blocker shows the level as the heading of the risk. A reason alone shows only "Risk".
        raise ServiceError(400, 'Set risk_level to low, medium, high, or not_assessed whenever you state a risk.')
    if len(reason) > RISK_LIMIT:
        raise ServiceError(400, f'State the risk in one sentence of at most {RISK_LIMIT} characters.')
    return dict(risk_level=level, risk=reason.strip())


def decision_options(options):
    if (not isinstance(options, list) or not 1 <= len(options) <= 8
            or any(not isinstance(option, dict)
                   or any(not isinstance(option.get(key), str) or not option[key].strip() or len(option[key]) > limit
                          for key, limit in (('id', 80), ('label', 300)))
                   or not isinstance(option.get('explanation', ''), str) for option in options)
            or len({option['id'] for option in options}) != len(options)):
        raise ServiceError(400, 'Supply one to eight distinct choices with concise explanations.')
    if any(len(option.get('explanation', '')) > OPTION_EXPLANATION_LIMIT for option in options):
        raise ServiceError(400, f'Keep each option explanation to one short sentence of at most {OPTION_EXPLANATION_LIMIT} characters.')
    return [dict(id=option['id'], label=option['label'], answer='approve',
                 explanation=option.get('explanation', ''), **decision_risk(option)) for option in options]


def card_key(value):
    """The key of a blocker: 1 to 100 characters on one line, without the spaces at its ends."""
    key = value.strip() if isinstance(value, str) else ''
    if not 1 <= len(key) <= 100 or '\n' in key:
        raise ServiceError(400, 'Give the card a key of 1 to 100 characters on one line.')
    return key


def decision_correction(data: dict) -> str:
    value = data.get('correction')
    if value is None:
        return ''
    if not isinstance(value, str) or len(value) > 10000:
        raise ServiceError(400, 'Corrections must contain at most 10000 characters.')
    return value


def ask_fields(value) -> dict | None:
    """The `ask` of a message payload, or None: a title and 1 to MAX_OPTIONS different options, each a valid text of
    1 to MAX_ASK characters, `key` when the box has a valid one (1 to 100 characters on one line), and `kind` and
    `priority` when they fit (ask_labels). With a key and
    `closed` (a valid text of 1 to MAX_ASK characters) instead, it is the close of the blocker of that key:
    {key, closed}. A reader ignores each other key. A reader before 2026-12-02 knows no `key` and no close: it makes a
    blocker of each question, and shows a close as a plain message."""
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


def ask_labels(value: dict) -> dict:
    """The `kind` and `priority` of an `ask`, without the spaces at their ends, that fit: 1 to MAX_LABEL characters,
    each printable (no line break, no character that hides or turns text), and at least one letter or digit, so no
    blank label hides the agent. A reader before 2026-12-04 drops both. A
    reader before 2026-12-07 keeps only a lower-case word of `a-z`, `0-9` and `-` of at most 30 characters."""
    texts = {name: value[name].strip() for name in LABELS if isinstance(value.get(name), str)}
    return {name: text for name, text in texts.items()
            if len(text) <= MAX_LABEL and text.isprintable() and any(char.isalnum() for char in text)}


def ask_urgent(ask: dict) -> bool:
    """True when the `priority` of an `ask` is a word of URGENT, in any case: its blocker needs attention now."""
    return ask_labels(ask).get('priority', '').casefold() in URGENT


def ask_task(value) -> str | None | bool:
    """One item of `tasks`: None, or a text of 1 to MAX_TASK characters without characters that hide or turn text.
    False when it does not fit."""
    from .team_store import unicode_text
    if value is None:
        return None
    return value if unicode_text(value) and value.strip() and len(value) <= MAX_TASK and not HIDDEN.search(value) \
        else False


def ask_options(ask: dict) -> list[dict]:
    """The options of the blocker of an `ask`. An option with a task has `task` and `task_hash`, the sha256 of the text
    that the blocker shows: a tap sends the hash back, so only the shown text runs."""
    options = decision_options([dict(id=str(index), label=label) for index, label in enumerate(ask['options'])])
    for option, task in zip(options, ask.get('tasks') or []):
        if task:
            # The turn of the task ends with it, and a message drops the spaces at its end (require_text).
            option.update(task=task.rstrip(), task_hash=hashlib.sha256(task.rstrip().encode()).hexdigest())
    return options


def ask_text(title: str, context: str, options: list[dict]) -> str:
    """The text of a question, which an older Mac shows: one line for each option, with its explanation."""
    lines = '\n'.join(f'- {o["label"]}' + (f': {o["explanation"]}' if o.get('explanation') else '') for o in options)
    return '\n\n'.join(part for part in (title.strip(), context.strip(), lines) if part)


def ask_context(text: str, ask: dict) -> str:
    """The text of a question without its title, and without its options when they have no explanation."""
    body = text.strip().removeprefix(ask['title'].strip())
    return body.strip().removesuffix('\n'.join('- ' + o for o in ask['options'])).strip()
