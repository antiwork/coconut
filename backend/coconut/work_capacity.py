"""Classify Coconut turns for dispatch: the person's turns go first, and one execution runs one turn at a time.

The harness has no person or chat turn, so these rules stay in Coconut. No agent has a limit (work_limits).
"""


def execution_key(task):
    if task.get('_work_status_only'):
        return task['id']
    return task.get('_execution_session_id') or task['bot_id']


def chat_turn(task):
    """Whether the chat dispatcher starts this task as a turn of the agent's chat (`_chat_session`).

    A chat turn that owns a native outcome, which an older build made on its board, is not one: the service
    starts it as a turn of its outcome (service._run_task).
    """
    return bool(task.get('_chat_session')) and not task.get('_native_outcome_id')


def mail_turn(task):
    """Whether a turn carries the mail of another agent, a request (`source_task_id`) or a return (`_is_return`), and so
    runs as a plain turn (plain_turns._start_contexts). A turn that owns a native outcome of an older build is not
    one."""
    return bool(task.get('source_task_id') or task.get('_is_return')) and not (
        task.get('_native_outcome_id') or task.get('_work_status_only') or chat_turn(task))


def person_turn(task):
    """Whether a chat turn answers the person: a message, a reaction or a blocker answer of the person.

    A turn of an agent exchange (`source_task_id`, `_bot_messages`), the return of delegated work (`_is_return`) and the
    result of a background process (`_background_completion`) are turns of the agent's chat too, but no person
    waits on them. An answer of the person to a blocker (`_resume_decision`) is a person's turn, also when an agent
    exchange asked the blocker: it keeps the task and its reply route. A person's turn goes first in dispatch
    (service._dispatch_order).
    """
    return chat_turn(task) and not bot_input_turn(task)


def bot_input_turn(task):
    """Whether no person waits on a turn: its input is an agent exchange, the return of delegated work, the result of a
    background process, the processes that a restart of the harness stopped (stopped_processes.py) or a routine, and not an
    answer of the person to a blocker. Such a turn may end in silence (gateway_chat), and a message of the person stops it
    and runs first."""
    return not task.get('_resume_decision') and bool(
        task.get('source_task_id') or task.get('_bot_messages') or task.get('_is_return')
        or task.get('_background_completion') or task.get('_stopped_processes') or task.get('routine_id'))
