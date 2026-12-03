"""The blockers of an agent show in the Inbox as cards.

An agent on mote keeps no to-do, no card and no ask: it does the work, and what it cannot finish itself is one file in
`blockers/` of its mote home (SOUL.md of the home says so, mote_runtime.write_soul). The folder is the whole list of
what waits for the person. This module shows each file as a card of the agent in the Inbox, so the person reads the
blockers where the cards of the agents were:

- A file that is new gets a card: the first heading is its title, the rest is its text.
- A file that changed gets a new revision of its card, with the new text.
- A file that is gone resolves its card: the agent deletes the file when the thing is done.
- The person answers the card with "Unblocked" or with a typed reply. Coconut writes the answer at the end of the file
  and sends it to the agent as the person's message in its chat, as a reply to the card. The card stays open until the
  agent deletes the file, so the Inbox and the folder never say two things.

The clock of the service reads the folders (sync_blockers), at most once each SECONDS. A read that fails changes nothing.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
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
UNBLOCKED = 'I did what this blocker asks. Go on.'
TURN = ('My answer to your blocker {folder}/{name}: {text}\n\n(Coconut wrote this answer at the end of the file. '
        'Finish the work and delete the file, or change the file when something still stops you.)')


def read_blockers(home) -> dict[str, tuple[str, str]] | None:
    """The blockers of a mote home: {file name: (title, text)}. None when the folder cannot be read, so a card never
    closes because of a fault. README.md says what the folder is for and is no blocker. A link is not read."""
    folder = Path(home) / FOLDER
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
        """The mote home of the agent of a chat, or None when it has none."""
        from . import mote_runtime
        try:
            home = mote_runtime.home_of(self.provider.catalog._profile_home(bot['id']))
        except Exception:
            return None
        return home if home.is_dir() else None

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
                self._apply_blockers({bot['id']: bot for bot in bots}, files)
        except Exception:
            LOG.exception('Coconut could not read the blockers of the agents.')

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
        home, name = self._blocker_home(bot), decision['_blocker']['file']
        path = None if home is None else Path(home) / FOLDER / Path(name).name
        if path is None or path.is_symlink() or not path.is_file():
            raise ServiceError(409, 'The agent removed this blocker. Nothing waits for you here.')
        who = self._actor_name(device) or 'The person'
        with open(path, 'a') as handle:
            handle.write(f'\n\n## Answer of {who}, {stamp()[:10]}\n\n{text}\n')
        # The file changed, so the card gets its new text at the next read. The answer goes to the agent now.
        self._bring_back(bot)
        self._message_interaction = dict(reply_to=dict(message_id=decision.get('_message_id'), text=decision['title'],
                                                       author=bot['name'], role='assistant', author_bot_id=None))
        try:
            self._send(bot, {'text': TURN.format(folder=FOLDER, name=name, text=text), 'mode': 'queue'})
        finally:
            self._message_interaction = None
        return self._public(decision)
