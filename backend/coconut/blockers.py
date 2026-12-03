"""The blockers of an agent show in the Inbox as cards.

An agent keeps no to-do, no card, no ask and no board task, on each harness: it does the work, and what it cannot
finish itself is one file in the folder `blockers` of its profile (folder_of). The folder is the whole list of what
waits for the person, and each harness reads and writes the same files (RULE, in the instructions of each harness). This
module shows each file as a card of the agent in the Inbox:

- A file that is new gets a card: the first heading is its title, the rest is its text.
- A file that changed gets a new revision of its card, with the new text.
- A file that is gone resolves its card: the agent deletes the file when the thing is done.
- The person answers the card with "Unblocked" or with a typed reply. Coconut writes the answer at the end of the file
  and sends it to the agent as the person's message in its chat, as a reply to the card. The card stays open until the
  agent deletes the file, so the Inbox and the folder never say two things.

The clock of the service reads the folders (sync_blockers), at most once each SECONDS. A read that fails changes nothing.
Each read first moves the open cards of the time before blockers into files (_move_cards): a card that an agent asked
with coconut_ask or coconut_suggest becomes a file, and the file gets its card at once.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from pathlib import Path
import time

LOG = logging.getLogger(__name__)

FOLDER = 'blockers'
SECONDS = 15
MAX_TEXT = 6000
MAX_FILES = 50
INDEX = ("CREATE INDEX IF NOT EXISTS decisions_blocker ON decisions (json_extract(data,'$._blocker.file')) "
         "WHERE json_extract(data,'$._blocker') IS NOT NULL")
OPEN = ("SELECT data FROM decisions WHERE json_extract(data,'$._blocker') IS NOT NULL "
        "AND json_extract(data,'$.status') IN ('pending','dismissed')")
# The open cards that are not a file yet. The card of the spend fuse (agent_fuse) and the question of a team agent
# (team_asks) are not a card of an agent of this Mac: they stay.
MOVE = ("SELECT data FROM decisions WHERE json_extract(data,'$.status')='pending' AND json_extract(data,'$._blocker') "
        "IS NULL AND json_extract(data,'$._agent_fuse_card') IS NULL AND json_extract(data,'$._team_ask') IS NULL")
MOVED = 'Moved to the blocker file {name}.'
MOVED_RESPONSE = ('Coconut has no cards now. This question is the blocker file {path}, and the person answers there. '
                  'Do not ask again.')
# The rule of each harness (hermes_plugin HINT has its short form; write_soul and write_instructions add this one).
RULE = """## Do the work, or write a blocker

Do the work. Keep no to-do list, no card, no ask and no board: a thing is either done or it is a blocker. Coconut has no \
coconut_ask, coconut_suggest, no to-do tool and no board tools, also where a skill or an older note names them.

When you cannot finish a thing yourself (the person must decide, a secret or an access is missing, another party owns \
the clock), write one file `{folder}/<YYYY-MM-DD>-<short-name>.md`, say in your reply that you did, and go on with \
other work. The first line is `# ` and one plain sentence that says what waits for the person. Then, in this order: what \
you tried to do, what stops it with the real output, the one thing that unblocks it, and what you do the moment it is \
unblocked. One file for one thing: look in the folder for the same thing first and change that file.

The person reads each file as a card in the Inbox of Coconut and answers there. Coconut writes the answer at the end of \
the file and sends it to you. Then finish the work and delete the file: a deleted file closes the card."""
UNBLOCKED = 'I did what this blocker asks. Go on.'
WONT_DO = "Won't do. Drop this blocker and leave its work undone."
# The answer of a person at the end of a blocker file, here and in the to-dos of the team (github_todos).
ANSWER = '\n\n## Answer of {who}, {day}\n\n{text}\n'
TURN = ('My answer to your blocker {folder}/{name}: {text}\n\n(Coconut wrote this answer at the end of the file. '
        'Finish the work and delete the file, or change the file when something still stops you.)')


def folder_of(profile) -> Path:
    """The folder of the blocker files of a profile: `blockers` of the profile folder, the same on each harness. A mote
    home in a git repository (mote_repo) has it in the repository, so the team reads the files there."""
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


def read_blockers(folder) -> dict[str, tuple[str, str]] | None:
    """The blockers of a folder: {file name: (title, text)}. None when the folder cannot be read, so a card never
    closes because of a fault. README.md says what the folder is for and is no blocker. A link is not read."""
    folder = Path(folder)
    if not folder.exists():
        return {}
    found = {}
    try:
        for path in sorted(folder.iterdir())[:MAX_FILES]:
            if path.suffix != '.md' or path.name.lower() == 'readme.md' or path.is_symlink() or not path.is_file():
                continue
            lines = path.read_text(errors='replace').strip().splitlines()
            title = next((line.lstrip('# ').strip() for line in lines if line.strip()), '') or path.stem
            body = '\n'.join(lines[1:]).strip() if lines and lines[0].lstrip().startswith('#') else '\n'.join(lines)
            found[path.name] = (title[:160], body[:MAX_TEXT])
    except OSError:
        return None
    return found


class Blockers:
    def _blocker_home(self, bot: dict):
        """The folder of the blocker files of the agent of a chat, or None when its profile has none."""
        try:
            profile = Path(self.provider.catalog._profile_home(bot['id']))
        except Exception:
            return None
        return folder_of(profile) if profile.is_dir() else None

    def blocker_folders(self, repository: str) -> set[str]:
        """The blocker folders of the agents of this Mac whose mote home is in `repository`, as paths in it. Their files
        are cards of this Mac, so the to-dos of the repository leave them out (github_todos)."""
        from . import mote_repo
        with self.lock:
            bots = [bot for bot in self._all('bots') if not bot.get('_deleted')]
        found = set()
        for bot in bots:
            try:
                home = mote_repo.config(self.provider.catalog._profile_home(bot['id']))
            except Exception:
                continue
            if home and home['repository'].lower() == repository.lower():
                found.add(f"{home['folder']}/{FOLDER}".lower())
        return found

    def sync_blockers(self, *, force: bool = False) -> None:
        """Make, change and resolve the cards of the blocker files of every agent. The caller holds no transaction."""
        moment = time.monotonic()
        if not force and moment - getattr(self, '_blockers_read', 0.0) < SECONDS:
            return
        self._blockers_read = moment
        try:
            with self.lock:
                bots = [bot for bot in self._all('bots') if not bot.get('_deleted')]
            files, seen = {}, set()
            for bot in bots:
                home = self._blocker_home(bot)
                # Several chats can share one home: its blockers are cards of the first of them only.
                if home is None or os.path.realpath(home) in seen:
                    continue
                seen.add(os.path.realpath(home))
                found = read_blockers(home)
                if found is not None:
                    files[bot['id']] = found
            with self.transaction():
                moved = self._move_cards({bot['id']: bot for bot in bots})
            # A card that moved is a file now: read its folder again, so the file has its card in this pass.
            for bot_id in moved:
                found = read_blockers(self._blocker_home(next(bot for bot in bots if bot['id'] == bot_id)))
                if found is not None:
                    files[bot_id] = found
            with self.transaction():
                self._apply_blockers({bot['id']: bot for bot in bots}, files)
        except Exception:
            LOG.exception('Coconut could not read the blockers of the agents.')

    def _move_cards(self, bots: dict) -> set:
        """Write each open card of the time before blockers as a blocker file, and resolve the card. What waited for
        the card ends as for a card that its agent closed (_end_waiting_card). The bots whose folder got a file."""
        from .service_base import now as stamp
        moved = set()
        for row in self.db.execute(MOVE).fetchall():
            card = json.loads(row[0])
            bot = bots.get(card['bot_id'])
            folder = self._blocker_home(bot) if bot else None
            if folder is None:
                continue
            words = re.sub(r'[^a-z0-9]+', '-', card['title'].lower()).strip('-')[:40].strip('-') or 'card'
            name = f"{card['created_at'][:10]}-{words}-{card['id'][:6]}.md"
            path = folder / name
            options = [f"- {option['label']}" + (f": {option['explanation']}" if option.get('explanation') else '')
                       for option in card.get('options') or [] if option.get('label')]
            text = '\n\n'.join(part for part in (
                '# ' + ' '.join(card['title'].split()), (card.get('explanation') or '').strip(),
                'The choices of the card:\n' + '\n'.join(options) if options else '',
                f"This was a card of Coconut from {card['created_at'][:10]}. Coconut made it a blocker file.") if part)
            try:
                folder.mkdir(parents=True, exist_ok=True)
                if folder.is_symlink() or path.is_symlink():
                    continue
                if not path.exists():
                    path.write_text(text + '\n')
            except OSError:
                continue
            outcome = MOVED.format(name=name)
            card.update(status='resolved', resolution='moved_to_blocker', resolved_at=stamp(), outcome=outcome,
                        revision=card['revision'] + 1, inbox_undo_until=None)
            self._end_waiting_card(card, self._get('tasks', card['task_id']), outcome,
                                   MOVED_RESPONSE.format(path=path), 'moved_to_blocker')
            self._put('decisions', card)
            self._event('decision.updated', self._public(card), card['bot_id'], card['task_id'])
            moved.add(bot['id'])
        return moved

    def _apply_blockers(self, bots: dict, files: dict) -> None:
        from .decision_inbox import decision_options
        from .service_base import now as stamp
        cards = {}
        for row in self.db.execute(OPEN).fetchall():
            card = json.loads(row[0])
            cards[(card['bot_id'], card['_blocker']['file'])] = card
        for (bot_id, name), card in cards.items():
            if bot_id in files and name not in files[bot_id]:
                # The agent deleted the file: the thing is done.
                card.update(status='resolved', resolved_at=stamp(), revision=card['revision'] + 1,
                            inbox_undo_until=None, outcome='Done: the agent removed this blocker.')
                self._put('decisions', card)
                self._event('decision.updated', self._public(card), card['bot_id'], card['task_id'])
        for bot_id, found in files.items():
            for name, (title, text) in found.items():
                mark = hashlib.sha256(f'{title}\n{text}'.encode()).hexdigest()
                card = cards.get((bot_id, name))
                if card is None:
                    options = decision_options([dict(id='unblocked', label='Unblocked', explanation=UNBLOCKED)])
                    self._lone_card(bots[bot_id], title, text, options, {'type': 'blocker'},
                                    _blocker=dict(file=name, mark=mark))
                elif card['_blocker'].get('mark') != mark:
                    card.update(title=title, explanation=text, revision=card['revision'] + 1)
                    card['_blocker']['mark'] = mark
                    self._put('decisions', card)
                    self._event('decision.updated', self._public(card), card['bot_id'], card['task_id'])

    def answer_blocker(self, decision: dict, data: dict, device: str) -> dict:
        """POST /v1/decisions/<id>/answer for the card of a blocker. The caller holds the transaction."""
        from .service_base import ServiceError, now as stamp, require_text
        if data.get('revision') != decision['revision']:
            raise ServiceError(409, 'This blocker changed. Read it again before you answer.')
        if data.get('choice') == 'reply' and data.get('option_id') is None:
            text = require_text(data, 'correction', 20000)
        elif data.get('option_id') == 'unblocked':
            text = UNBLOCKED
        else:
            raise ServiceError(400, 'Choose Unblocked, or reply.')
        bot = self._get('bots', decision['bot_id'])
        folder, name = self._blocker_home(bot), decision['_blocker']['file']
        path = None if folder is None else folder / Path(name).name
        if path is None or path.is_symlink() or not path.is_file():
            raise ServiceError(409, 'The agent removed this blocker. Nothing waits for you here.')
        who = self._actor_name(device) or 'The person'
        with open(path, 'a') as handle:
            handle.write(ANSWER.format(who=who, day=stamp()[:10], text=text))
        # The file changed, so the card gets its new text at the next read. The answer goes to the agent now.
        self._bring_back(bot)
        self._message_interaction = dict(reply_to=dict(message_id=decision.get('_message_id'), text=decision['title'],
                                                       author=bot['name'], role='assistant', author_bot_id=None))
        try:
            self._send(bot, {'text': TURN.format(folder=folder, name=name, text=text), 'mode': 'queue'})
        finally:
            self._message_interaction = None
        return self._public(decision)
