"""The blockers of an agent show in the Inbox as blockers.

An agent keeps no to-do, no blocker, no ask and no board task, on each harness: it does the work, and what it cannot
finish itself is one file in the folder `blockers` of its profile (folder_of). The folder is the whole list of what
waits for the person, and each harness reads and writes the same files (RULE, in the instructions of each harness). This
module shows each file as a blocker of the agent in the Inbox:

- A file that is new gets a blocker: the first heading is its title, the rest is its text. A file can end with a section
  `## Options` (parse_options): each item is a choice of the blocker, and the blocker text is the file without the section.
  Without the section, or with one that does not fit, the blocker has the one choice "Unblocked".
- A file that changed gets a new revision of its blocker, with the new text and choices.
- A file that is gone resolves its blocker: the agent deletes the file when the thing is done.
- The person answers the blocker with a choice or with a typed reply. Coconut writes the answer at the end of the file and
  sends it to the agent as the person's message in its chat, as a reply to the blocker. The blocker then leaves the Inbox as
  answered. The mark of the file after the answer is the mark of the blocker, so only a change of the agent makes the blocker
  pending again.

The dispatch thread of the service reads the folders (sync_blockers), at most once each SECONDS. The end of each turn of an agent
also asks for a read at once (blocker_turn_ended), and a new file of that read is a blocker of the chat of the turn. A
read that fails changes nothing. Each read first moves the open blockers of the time before blockers into files
(_move_cards): a blocker that an agent asked with coconut_ask or coconut_suggest becomes a file, and the file gets its blocker
at once. On a service without the harness, each read also moves the open tasks that only the harness runs into files
(_move_board_tasks).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from pathlib import Path
import stat
import time

LOG = logging.getLogger(__name__)

FOLDER = 'blockers'
SECONDS = 15
MAX_TEXT = 6000
MAX_FILES = 50
INDEX = ("CREATE INDEX IF NOT EXISTS decisions_blocker ON decisions (json_extract(data,'$._blocker.file')) "
         "WHERE json_extract(data,'$._blocker') IS NOT NULL")
# The blockers of the files that are still there: pending, dismissed, or answered while the agent works on the answer.
ANSWERED = ('approved', 'replied')
OPEN = ("SELECT data FROM decisions WHERE json_extract(data,'$._blocker') IS NOT NULL "
        "AND json_extract(data,'$.status') IN ('pending','dismissed','approved','replied')")
# The open blockers that are not a file yet. The blocker of the spend fuse (agent_fuse) and the question of a space agent
# (team_asks) are not a blocker of an agent of this Mac: they stay.
MOVE = ("SELECT data FROM decisions WHERE json_extract(data,'$.status')='pending' AND json_extract(data,'$._blocker') "
        "IS NULL AND json_extract(data,'$._agent_fuse_card') IS NULL AND json_extract(data,'$._team_ask') IS NULL")
MOVED = 'Moved to the blocker file {name}.'
MOVED_RESPONSE = ('Coconut has no cards now. This question is the blocker file {path}, and the person answers there. '
                  'Do not ask again.')
# The rule of each harness (write_soul and write_instructions add this one).
RULE = """## Do the work, or write a blocker

Do the work. Keep no to-do list, no card, no ask and no board: a thing is either done or it is a blocker. Coconut has no \
coconut_ask, coconut_suggest, no to-do tool and no board tools, also where a skill or an older note names them.

When you cannot finish a thing yourself (the person must decide, a secret or an access is missing, another party owns \
the clock), write one file `{folder}/<YYYY-MM-DD>-<short-name>.md`, say in your reply that you did, and go on with \
other work. The first line is `# ` and one plain sentence that says what waits for the person. Then, in this order: what \
you tried to do, what stops it with the real output, the one thing that unblocks it, and what you do the moment it is \
unblocked. One file for one thing: look in the folder for the same thing first and change that file.

When the person must choose between ways, end the file with a section `## Options`: 2 to 4 items \
`- <label>: <one sentence>`. Each label says what happens, for example `- Merge the PR`. Put `(recommended)` at the end \
of the label of the one you recommend. The card shows each item as a button.

The person reads each file as a card in the Inbox of Coconut and answers there. Coconut writes the answer at the end of \
the file and sends it to you. Then finish the work and delete the file: a deleted file closes the card. For a new \
question in the same file, change the file: the card asks again."""
UNBLOCKED = 'I did what this blocker asks. Go on.'
# The one choice of a blocker without options. A space blocker reaches the person as a question with this option.
UNBLOCKED_LABEL = 'Unblocked'
WONT_DO = "Won't do. Drop this blocker and leave its work undone."
# The answer of a person at the end of a blocker file.
ANSWER = '\n\n## Answer of {who}, {day}\n\n{text}\n'
TURN = ('My answer to your blocker {folder}/{name}: {text}\n\n(Coconut wrote this answer at the end of the file. '
        'Finish the work and delete the file, or change the file when something still stops you.)')
# A typed reply to a blocker with options chooses none of them: only a choice approves its option.
TURN_REPLY = TURN.replace('My answer to your blocker {folder}/{name}:',
                          'My reply to your blocker {folder}/{name}. It chooses none of its options:')
ANSWERED_OUTCOME = 'Sent to the agent.'

# The section of choices at the end of a file (parse_options).
OPTIONS = re.compile(r'##\s+options\s*', re.I)
ITEM = re.compile(r'(?:[-*+]|\d{1,2}[.)])\s+(\S.*)')
TASK = re.compile(r'your agent does:\s*(.*)', re.I)
RECOMMENDED = re.compile(r'\s*\(recommended\)\s*$', re.I)
MAX_OPTIONS = 4
MAX_LABEL = 300


def folder_of(profile) -> Path:
    """The folder of the blocker files of a profile: `blockers` of the profile folder, the same on each harness. A mote
    home in a git repository (mote_repo) has it in the repository, so the space reads the files there."""
    from . import mote_repo
    try:
        return (mote_repo.home(profile) or Path(profile)) / FOLDER
    except (OSError, ValueError):
        return Path(profile) / FOLDER


def rule(profile) -> str:
    return RULE.replace('{folder}', str(folder_of(profile)))


def answered(text: str) -> bool:
    """Whether the last part of a blocker is the answer of a person (ANSWER), so it waits for its agent now."""
    headings = [line for line in text.splitlines() if line.startswith('## ')]
    return bool(headings) and headings[-1].startswith('## Answer of ')


def mark_of(raw: str) -> str:
    """The mark of the whole text of a file. A blocker keeps the mark of the file that it shows."""
    return hashlib.sha256(raw.encode('utf-8', errors='replace')).hexdigest()


def parse_options(text: str) -> tuple[str, list[dict] | None]:
    """The text of a file without its last section `## Options`, and the choices of that section. The section runs to
    the next heading or to the end. Each item is `- <label>` or `- <label>: <explanation>`. A label that ends with
    `(recommended)` is the recommended choice, and it comes first. An indented line `Your agent does: <task>` under an
    item is the task of that choice, as on a space blocker (team_asks.ask_options), and the indented lines under it continue
    the task. Other indented lines continue the explanation. The id of a choice is its place in the file (`option-1`).

    (text, None) when the text has no such section, or one that does not fit: no item, more than MAX_OPTIONS, a line
    that is not an item, an empty label or a label, explanation or task that is too long. The blocker then shows the whole
    text and the one choice Unblocked."""
    from .decision_inbox import OPTION_EXPLANATION_LIMIT
    from .team_asks import ask_task
    lines = text.splitlines()
    start = next((index for index in range(len(lines) - 1, -1, -1) if OPTIONS.fullmatch(lines[index].strip())), None)
    if start is None:
        return text, None
    end = next((index for index in range(start + 1, len(lines)) if lines[index].lstrip().startswith('#')), len(lines))
    options = []
    for line in lines[start + 1:end]:
        if not line.strip():
            continue
        item = None if line[0] in ' \t' else ITEM.fullmatch(line.rstrip())
        if item:
            label, _, explanation = item.group(1).partition(': ')
            recommended = bool(RECOMMENDED.search(label) or RECOMMENDED.search(explanation))
            options.append(dict(id=f'option-{len(options) + 1}', label=RECOMMENDED.sub('', label).strip(),
                                explanation=RECOMMENDED.sub('', explanation).strip(), recommended=recommended,
                                task=None))
        elif line[0] in ' \t' and options:
            task = TASK.fullmatch(line.strip())
            option = options[-1]
            if task and option['task'] is None:
                option['task'] = task.group(1).strip()
            elif task:
                return text, None
            elif option['task'] is not None:
                option['task'] += '\n' + line.strip()
            else:
                option['explanation'] = (option['explanation'] + ' ' + line.strip()).strip()
        else:
            return text, None
    if not 1 <= len(options) <= MAX_OPTIONS or any(
            not option['label'] or len(option['label']) > MAX_LABEL
            or len(option['explanation']) > OPTION_EXPLANATION_LIMIT
            or (option['task'] is not None and ask_task(option['task']) in (False, None)) for option in options):
        return text, None
    # The first recommended choice is the one, and it comes first (decision_inbox.require_recommended_first).
    chosen = next((option for option in options if option['recommended']), None)
    for option in options:
        option['recommended'] = option is chosen
    if chosen is not None:
        options = [chosen] + [option for option in options if option is not chosen]
    return '\n'.join(lines[:start] + lines[end:]).strip(), options


def parse_blocker(raw: str, stem: str) -> dict:
    """The blocker of the text of one file: title, text, choices (None for Unblocked), the id of the recommended choice and
    the mark of the text."""
    lines = raw.strip().splitlines()
    title = next((line.lstrip('# ').strip() for line in lines if line.strip()), '') or stem
    body = '\n'.join(lines[1:]).strip() if lines and lines[0].lstrip().startswith('#') else '\n'.join(lines)
    body, options = parse_options(body)
    recommended = next((option['id'] for option in options or [] if option['recommended']), None)
    return dict(title=title[:160], text=body[:MAX_TEXT], options=options, recommended=recommended, mark=mark_of(raw))


def read_blocker(path: Path) -> dict | None:
    """The blocker of one file, or None when it is no blocker or cannot be read. A link is not read."""
    if path.suffix != '.md' or path.name.lower() == 'readme.md' or path.is_symlink() or not path.is_file():
        return None
    # Bytes, not read_text: a read with newline translation would give another mark than the answer (answer_blocker).
    return parse_blocker(path.read_bytes().decode('utf-8', errors='replace'), path.stem)


def read_blockers(folder) -> dict[str, dict] | None:
    """The blockers of a folder: {file name: blocker (parse_blocker)}. None when the folder cannot be read, so a blocker never
    closes because of a fault. README.md says what the folder is for and is no blocker. A link is not read."""
    folder = Path(folder)
    if folder.is_symlink():
        # An answer never goes through a link (answer_blocker), so a linked folder shows nothing and closes nothing.
        return None
    if not folder.exists():
        return {}
    found = {}
    try:
        for path in sorted(folder.iterdir())[:MAX_FILES]:
            blocker = read_blocker(path)
            if blocker is not None:
                found[path.name] = blocker
    except OSError:
        return None
    return found


def card_fields(blocker: dict) -> dict:
    """What a blocker shows of a blocker, in the shape of the choices of any blocker (decision_inbox.decision_options). A
    choice with a task has `task` and `task_hash`, as on a space blocker: a tap sends the hash back."""
    from .decision_inbox import decision_options
    options = blocker['options'] or [dict(id='unblocked', label=UNBLOCKED_LABEL, explanation=UNBLOCKED, task=None)]
    shaped = decision_options([{key: option[key] for key in ('id', 'label', 'explanation')} for option in options])
    for shape, option in zip(shaped, options):
        if option.get('task'):
            task = option['task'].rstrip()
            shape.update(task=task, task_hash=hashlib.sha256(task.encode()).hexdigest())
    return dict(title=blocker['title'], explanation=blocker['text'], options=shaped,
                recommended_option_id=blocker['recommended'])


def answer_text(option: dict, task: bool) -> str:
    """The answer of a choice, as the file and the agent get it: its label, its explanation, and its task when the app
    showed that task."""
    text = option['label'] + (f": {option['explanation']}" if option.get('explanation') else '')
    return text + (f"\n\nDo this: {option['task']}" if task and option.get('task') else '')


class Blockers:
    def _blocker_home(self, agent: dict):
        """The folder of the blocker files of the agent of a chat, or None when its profile has none."""
        from . import mote_repo
        try:
            profile = Path(self.provider.catalog._profile_home(agent['id']))
            # Not folder_of: a mote home that cannot be read now is no reason to read the folder of the profile, whose
            # empty list would resolve the blockers of the files in the repository.
            home = mote_repo.home(profile) if profile.is_dir() else None
        except Exception:
            return None
        if home is not None and not home.is_dir():
            # The clone of the mote home is not there now: a read of it would close each blocker.
            return None
        return (home or profile) / FOLDER if profile.is_dir() else None

    def blocker_turn_ended(self, task_id) -> None:
        """The end of a turn of any harness (gateway_bridge.GatewayBridge.follow): the next pass of the dispatch thread
        reads the blockers at once, and a new file of the home of the turn becomes a blocker of the chat of the turn."""
        with self.changed:
            row = self.db.execute('SELECT data FROM tasks WHERE id=?', (task_id,)).fetchone() \
                if isinstance(task_id, str) else None
            if row is None:
                return
            askers, bot_id = self.__dict__.setdefault('_blocker_askers', []), json.loads(row[0])['bot_id']
            # One entry for each chat, so the list stays small also where no dispatch thread reads it.
            if bot_id not in askers:
                askers.append(bot_id)
            self.changed.notify_all()

    def sync_blockers(self, *, force: bool = False) -> None:
        """Make, change and resolve the blockers of the blocker files of every agent. Only the dispatch thread calls it,
        so two reads never run at once. The caller holds no transaction."""
        moment = time.monotonic()
        with self.lock:
            askers, self._blocker_askers = self.__dict__.get('_blocker_askers', []), []
        if not (force or askers) and moment - getattr(self, '_blockers_read', 0.0) < SECONDS:
            return
        self._blockers_read = moment
        try:
            with self.lock:
                agents = {agent['id']: agent for agent in self._all('bots') if not agent.get('_deleted')}
            homes, files = {}, {}
            for agent in agents.values():
                home = self._blocker_home(agent)
                if home is not None:
                    homes[agent['id']] = (os.path.realpath(home), home)
            for bot_id, (key, home) in homes.items():
                # Several chats can share one home. A new file goes to the chat whose turn ended first in this pass,
                # else to the first chat of the home.
                if key in files:
                    continue
                found = read_blockers(home)
                if found is not None:
                    owner = next((asker for asker in askers if homes.get(asker, (None,))[0] == key), bot_id)
                    files[key] = (owner, found, home)
            callbacks = []
            with self.transaction():
                moved = self._move_cards(agents)
                moved |= self._move_board_tasks(agents, callbacks)
            for callback in callbacks:
                try:
                    callback()
                except Exception:
                    LOG.exception('Coconut could not stop the turn of a task that moved to a blocker file.')
            # A blocker that moved is a file now: read its folder again, so the file has its blocker in this pass.
            for bot_id in moved:
                key, home = homes[bot_id]
                found = read_blockers(home)
                if found is not None:
                    # The file of a moved blocker is a blocker of the chat of the old blocker.
                    files[key] = (bot_id, found, home)
            with self.transaction():
                self._apply_blockers(agents, {bot_id: key for bot_id, (key, _) in homes.items()}, files)
        except Exception:
            LOG.exception('Coconut could not read the blockers of the agents.')

    def _move_cards(self, agents: dict) -> set:
        """Write each open blocker of the time before blockers as a blocker file, and resolve the blocker. What waited for
        the blocker ends as for a blocker that its agent closed (_end_waiting_blocker). The agents whose folder got a file."""
        from .service_base import now as stamp
        moved = set()
        for row in self.db.execute(MOVE).fetchall():
            blocker = json.loads(row[0])
            agent = agents.get(blocker['bot_id'])
            folder = self._blocker_home(agent) if agent else None
            if folder is None:
                continue
            words = re.sub(r'[^a-z0-9]+', '-', blocker['title'].lower()).strip('-')[:40].strip('-') or 'card'
            name = f"{blocker['created_at'][:10]}-{words}-{blocker['id'][:6]}.md"
            path = folder / name
            choices = [option for option in blocker.get('options') or [] if option.get('label')]
            if 1 <= len(choices) <= MAX_OPTIONS:
                # The section of choices that parse_options reads, so the blocker of the file has its buttons again.
                options = '## Options\n\n' + '\n'.join(
                    '- ' + ' '.join(option['label'].split()).replace(': ', ' - ')
                    + (' (recommended)' if option['id'] == blocker.get('recommended_option_id') else '')
                    + (': ' + ' '.join(option['explanation'].split()) if option.get('explanation') else '')
                    for option in choices)
            else:
                options = 'The choices of the card:\n' + '\n'.join(
                    f"- {option['label']}" + (f": {option['explanation']}" if option.get('explanation') else '')
                    for option in choices) if choices else ''
            text = '\n\n'.join(part for part in (
                '# ' + ' '.join(blocker['title'].split()), (blocker.get('explanation') or '').strip(),
                f"This was a card of Coconut from {blocker['created_at'][:10]}. Coconut made it a blocker file.",
                options) if part)
            try:
                folder.mkdir(parents=True, exist_ok=True)
                if folder.is_symlink() or path.is_symlink():
                    continue
                if not path.exists():
                    path.write_text(text + '\n')
            except OSError:
                continue
            outcome = MOVED.format(name=name)
            blocker.update(status='resolved', resolution='moved_to_blocker', resolved_at=stamp(), outcome=outcome,
                        revision=blocker['revision'] + 1, inbox_undo_until=None)
            self._end_waiting_blocker(blocker, self._get('tasks', blocker['task_id']), outcome,
                                   MOVED_RESPONSE.format(path=path), 'moved_to_blocker')
            self._put('decisions', blocker)
            self._event('decision.updated', self._public(blocker), blocker['bot_id'], blocker['task_id'])
            moved.add(agent['id'])
        return moved

    def _move_board_tasks(self, agents: dict, callbacks: list) -> set:
        """On a service without the harness, write each open task that only the harness runs as a blocker file, and end the
        task. Such a task (gateway_chat._run_in_gateway raises NO_RUNNER for its turn) has no runner on mote: the work
        of gateway_bridge.UNSERVED_WORK, such as a native outcome of the board of an older build, and a turn of the bot's
        chat that owns one. The file asks the person to start the work again in the chat or to drop it. The
        tasks of the chats and of the work sessions that run on mote (gateway_bridge.harness_work_turn), such as a
        question about a Work item or a PR review, stay, unless the turn answers a blocker that only the harness continues
        (gateway_chat.card_route). The task ends as cancelled, so the next read does not see it. The agents whose folder
        got a file."""
        from .gateway_bridge import gateway_claim_turn, harness_work_turn
        from .mote_provider import NO_RUNNER, on_mote
        from .service_base import now
        if not on_mote(self):
            return set()
        moved = set()
        for row in self.db.execute("SELECT data FROM tasks WHERE json_extract(data,'$.status') IN "
                                   "('queued','working','scheduled','needs_you','paused','waiting','failed')").fetchall():
            task = json.loads(row[0])
            # A queued task that started before this read has failed with NO_RUNNER: it moves too.
            stopped = task['status'] == 'failed'
            if stopped and NO_RUNNER not in (task.get('summary') or ''):
                continue
            if task.get('_work_status_only') or task['id'] in self.running or not gateway_claim_turn(task):
                continue
            if harness_work_turn(task):
                # It runs on mote, unless it answers a blocker of the harness (gateway_chat.run_gateway_resume).
                found = self.db.execute('SELECT data FROM decisions WHERE id=?',
                                        (task.get('_resume_decision') or '',)).fetchone()
                blocker = json.loads(found[0]) if found else None
                if not blocker or blocker.get('status') == 'dismissed' or not self.card_route(task, blocker).get('adapter'):
                    continue
            agent = agents.get(task['bot_id'])
            folder = self._blocker_home(agent) if agent else None
            if folder is None:
                continue
            title = ' '.join(str(task.get('title') or 'Task').split())
            words = re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')[:40].strip('-') or 'task'
            name = f"{str(task.get('created_at') or '')[:10] or 'task'}-{words}-{task['id'][:6]}.md"
            path = folder / name
            asked = []
            for identity in task.get('_turn_message_ids') or [task.get('_message_id')]:
                try:
                    message = self._get('messages', identity) if identity else None
                except Exception:
                    message = None
                if message and message.get('role') == 'user' and (message.get('text') or '').strip():
                    asked.append(message['text'].strip())
            summary = '' if stopped else (task.get('summary') or '').strip()
            text = '\n\n'.join(part for part in (
                '# ' + title,
                'What was asked:\n\n' + '\n\n'.join(asked)[:MAX_TEXT // 2] if asked else '',
                'Where it stood: ' + summary[:1000] if summary else '',
                f"This was a task on the board of Coconut from {str(task.get('created_at') or '')[:10] or 'before'}, in the "
                f"state {'queued' if stopped else task['status']}. This Mac runs its agents on mote now, which has no board, so Coconut made the "
                'task a blocker file. The work is not done.',
                '## Options\n\n- Do it now (recommended): Your agent starts this work again in its chat.\n'
                f'  Your agent does: Do this work now, and delete the blocker file {name} when it is done: {title[:300]}\n'
                '- Drop it: The work stays undone.') if part)
            try:
                folder.mkdir(parents=True, exist_ok=True)
                if folder.is_symlink() or path.is_symlink():
                    continue
                if not path.exists():
                    path.write_text(text + '\n')
            except OSError:
                continue
            if stopped:
                task.update(summary=MOVED.format(name=name), updated_at=now())
                self._put('tasks', task)
                self._event('task.updated', self._public(task), task['bot_id'], task['id'])
            else:
                self._cancel_one(task, callbacks, summary=MOVED.format(name=name))
            moved.add(agent['id'])
        return moved

    def _apply_blockers(self, agents: dict, homes: dict, files: dict) -> None:
        """`homes` is the home of each chat, `files` the files of each home that a read found, with the chat that gets
        a new blocker. A blocker belongs to its home and its file: the chat of a blocker never changes."""
        from .service_base import now as stamp
        blockers = {}
        for row in self.db.execute(OPEN).fetchall():
            card = json.loads(row[0])
            if card['bot_id'] in homes:
                blockers[(homes[card['bot_id']], card['_blocker']['file'])] = card
        for (home, name), card in blockers.items():
            if home not in files or name in files[home][1]:
                continue
            # A read holds at most MAX_FILES files, so the file itself says whether it is gone.
            path = files[home][2] / name
            try:
                gone = not stat.S_ISREG(os.lstat(path).st_mode)
            except FileNotFoundError:
                gone = True
            except OSError:
                continue
            if gone:
                # The agent deleted the file (or made it a link, which no answer follows): the thing is done.
                card.update(status='resolved', resolved_at=stamp(), revision=card['revision'] + 1,
                            inbox_undo_until=None, outcome='Done: the agent removed this blocker.')
                self._put('decisions', card)
                self._event('decision.updated', self._public(card), card['bot_id'], card['task_id'])
                continue
            try:
                blocker = read_blocker(path)
            except OSError:
                blocker = None
            if blocker is not None and card['_blocker'].get('mark') != blocker['mark']:
                self._revise_blocker(card, blocker)
        for home, (owner, found, folder) in files.items():
            for name, blocker in found.items():
                card = blockers.get((home, name))
                if card is None:
                    fields = card_fields(blocker)
                    self._lone_blocker(agents[owner], fields['title'], fields['explanation'], fields['options'],
                                    {'type': 'blocker'}, recommended=fields['recommended_option_id'],
                                    _blocker=dict(file=name, mark=blocker['mark']))
                    continue
                if card['_blocker'].get('mark') == blocker['mark']:
                    continue
                # Read the file again under the lock: an answer of the person may have changed it after the read, and
                # its own text must not bring its blocker back.
                try:
                    blocker = read_blocker(folder / name)
                except OSError:
                    blocker = None
                if blocker is None or card['_blocker'].get('mark') == blocker['mark']:
                    continue
                self._revise_blocker(card, blocker)

    def _revise_blocker(self, card: dict, blocker: dict) -> None:
        """The blocker of a file that changed gets a new revision, so an answer to the file before cannot land. An
        answered blocker is pending again: the agent asks anew."""
        card['_blocker']['mark'] = blocker['mark']
        card.update(card_fields(blocker), revision=card['revision'] + 1)
        if card['status'] in ANSWERED:
            card.update(status='pending', selected_option_id=None, selected_option_label=None, decided_at=None,
                        decided_by=None, decided_by_name=None, correction=None, outcome=None, inbox_undo_until=None,
                        inbox_deferred_at=None, inbox_swipe_id=None)
        self._put('decisions', card)
        self._event('decision.updated', self._public(card), card['bot_id'], card['task_id'])

    def answer_blocker(self, decision: dict, data: dict, device: str) -> dict:
        """POST /v1/decisions/<id>/answer for the blocker of a blocker: a choice of the blocker (`option_id`), or a typed
        reply (`choice` reply with `correction`). The caller holds the transaction and checked that the blocker is
        pending."""
        from .service_base import ServiceError, now as stamp, require_text
        if data.get('revision') != decision['revision']:
            raise ServiceError(409, 'This blocker changed. Read it again before you answer.')
        option, form = None, TURN
        if data.get('choice') == 'reply' and data.get('option_id') is None:
            text = require_text(data, 'correction', 20000)
            if any(item['id'] != 'unblocked' for item in decision.get('options') or []):
                form = TURN_REPLY
        else:
            option = next((item for item in decision.get('options') or [] if item['id'] == data.get('option_id')), None)
            if option is None:
                raise ServiceError(400, 'Choose one of the choices of this blocker, or reply.')
            if data.get('task_hash') is not None and data['task_hash'] != option.get('task_hash'):
                raise ServiceError(409, 'This blocker changed. Read it again before you answer.')
            text = UNBLOCKED if option['id'] == 'unblocked' else \
                answer_text(option, bool(option.get('task_hash')) and data.get('task_hash') == option['task_hash'])
        agent = self._get('bots', decision['bot_id'])
        folder, name = self._blocker_home(agent), decision['_blocker']['file']
        if folder is None or Path(name).name != name or folder.is_symlink():
            raise ServiceError(409, 'The agent removed this blocker. Nothing waits for you here.')
        message = form.format(folder=folder, name=name, text=text)
        if len(message) > 20000:
            # _send refuses a longer message, and the file must not keep an answer that the agent never gets.
            raise ServiceError(400, f'Shorten the reply by {len(message) - 20000} characters.')
        actor = self._actor_name(device)
        who = actor or 'The person'
        moment = stamp()
        added = ANSWER.format(who=who, day=moment[:10], text=text)
        try:
            # No link: the answer goes into the file of the blocker and nowhere else.
            handle = os.open(folder / name, os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW)
        except OSError:
            raise ServiceError(409, 'The agent removed this blocker. Nothing waits for you here.') from None
        with os.fdopen(handle, 'r+b') as stream:
            raw = stream.read().decode('utf-8', errors='replace')
            if mark_of(raw) != decision['_blocker'].get('mark'):
                # The agent changed the file after the blocker showed: the person answers what the next read shows.
                raise ServiceError(409, 'This blocker changed. Read it again before you answer.')
            stream.write(added.encode('utf-8'))
            stream.flush()
            try:
                same = os.path.samestat(os.fstat(stream.fileno()), os.stat(folder / name, follow_symlinks=False))
            except OSError:
                same = False
            if not same:
                # The agent replaced the file while Coconut wrote: the answer is not in the file that it reads.
                raise ServiceError(409, 'This blocker changed. Read it again before you answer.')
        # The blocker keeps the mark of the file with its answer, so the answer does not bring the blocker back.
        decision['_blocker']['mark'] = mark_of(raw + added)
        decision.setdefault('_answers', []).append(dict(
            choice='reply' if option is None else 'approve', option_id=option and option['id'],
            correction=None if option else text, decided_by=device, decided_at=moment, revision=decision['revision']))
        decision.update(status='replied' if option is None else 'approved', revision=decision['revision'] + 1,
                        selected_option_id=option and option['id'], selected_option_label=option and option['label'],
                        correction=None if option else text, decided_at=moment, decided_by=device,
                        decided_by_name=actor, outcome=ANSWERED_OUTCOME, inbox_undo_until=None, inbox_swipe_id=None,
                        inbox_deferred_at=None)
        self._put('decisions', decision)
        self._event('decision.updated', self._public(decision), decision['bot_id'], decision['task_id'])
        # The answer goes to the agent now.
        self._bring_back(agent)
        self._message_interaction = dict(reply_to=dict(message_id=decision.get('_message_id'), text=decision['title'],
                                                       author=agent['name'], role='assistant', author_bot_id=None))
        try:
            self._send(agent, {'text': message, 'mode': 'queue'})
        finally:
            self._message_interaction = None
        return self._public(decision)
