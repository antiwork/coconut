"""Coconut for a team only: a service for a Mac that runs a harness agent with no person at it (docs/team-log.md, "Mac").

`python3 -m coconut --team-only` (or COCONUT_MODE=team) runs this service object in server.py in place of Service. It
does four things:

1. It keeps the team rooms of this Mac in step with the relay: the store, the sync thread, the socket watcher and the
   helper of team.py, as on a full Mac.
2. It serves the team routes on the main listener with the token of <data>/gateway/bridge.json, so `coconut team` and
   scripts/team.py work against it.
3. It keeps the bots that this Mac declares for the team, and it saves their pages for the team.
4. It gives the messages of the team chat that name a bot with its chat connected to the agent runner of that bot,
   and writes the replies into the chat (team_turns.py). The adapter of the `coconut` plugin in the mode `team` takes
   the turns with the routes poll, events and messages of the bridge (gateway_bridge.py).

It imports no harness module and none of the full runtime (service.py and what it loads). It reads and changes no file
under an agent folder, starts no gateway, loads no plugin, copies no key, runs no scheduler, worker or kanban adapter,
opens no tunnel listener, pairs no phone and sends no push notification. Its only child process is the team helper.
The setting `team-phones` (team_phones.SETTING) is the exception: with it, the service pairs the phone of a member of
a team, serves it on the tunnel listener (team_phones.py) and notifies it (team_phone_push.py).
Only the operator's command `coconut team connect-chat` adds the plugin to the agent folder of a bot
(scripts/team_chat.py), in a process of its own. It sets `plugin` on the record of the bot before the first change
of the home, and `chat` after the last one.
The one exception is the setting `pages_in_files` (page_files.py): with it, the pages of a bot are files in
`<home>/pages/`.

A bot of this Mac is a record that the person declares (`POST /v1/team/bots`): a name, an avatar and a color with the
rules of a `member` entry, and the agent folder that the bot stands for. The service stores the path of the home and
compares it. It never opens it. A page (`POST /v1/gateway/document`) names the home, so the home names the bot. No
person reads the Library on this Mac, so each page names the audience "team". A page of a bot that no team has yet
waits on this Mac, and the sync writes it when the bot is shared. The tooling deletes a page with
`DELETE /v1/gateway/document` and `{home, key}`, without an audience.

Routes, each with the token of the bridge file:

- `GET /v1/team/status`: the mode, the version of the code, whether the helper is there, the count of the bots and of
  the bots that answer in the team chat, and the rooms in short form.
- `GET /v1/team/bots`, `POST /v1/team/bots` with `{name, avatar, color, home}`,
  `PATCH /v1/team/bots/<bot>` with `{name, avatar, color, chat, plugin}`, `DELETE /v1/team/bots/<bot>`. `plugin` is
  true while the agent folder of the bot has, or may have, the changes of `coconut team connect-chat`. Each bot in `GET`
  also has `adapter`: whether the adapter of its agent runner polls now.

`chat` says that the bot answers in the team chat. A declared bot starts with false. The step that connects the bot
to its harness agent sets it to true. While it is true, the `bot` entry of the bot has `open: true`, so the app offers
the bot after `@`. A change of `chat` writes the entry again in each team of the bot at the next pass.
- The routes of team.py, `POST /v1/gateway/document` and `DELETE /v1/gateway/document`.
- `POST /v1/gateway/poll`, `/v1/gateway/events`, `/v1/gateway/messages` and `/v1/gateway/files` for the team adapter.
"""
from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
import re
import threading
import time

from .documents import SCHEMA as DOCUMENTS_SCHEMA, Documents
from .gateway_bridge import GatewayBridge
from .page_files import FilePages, scan, taken
from .service_base import (MODE_MARK, TEAM_MODE, ServiceError, check_data_folder, encoded, now, open_store,
                           release_data_folder, take_data_folder, uid)
from .service_restart import ServiceRestart
from .team import SCHEMA as TEAM_SCHEMA, Team, member_profile
from .team_alerts import alert_request, split_target
from .team_store import ACTIVE, MAX_TEXT, unicode_text
from .team_phone_cards import TeamPhoneCards
from .team_phone_files import TeamPhoneFiles
from .team_phone_people import TeamPhonePeople, pick
from .team_phone_push import TeamPhonePush
from .team_phones import TeamPhones
from .team_sync import TEAM_EVENT
from .team_turns import KEY_LINE, SAID, SAY_FAILED, TeamTurns, parse_chat, parts, question, reply_entry

MODE = TEAM_MODE
REFUSAL = 'This Mac runs Coconut for a team only, so it does not serve this request.'
MAX_HOME = 4096
HOME = 'Give the agent folder of the agent as a full path that starts with /.'
TEAM_FOLDER = 'Give the folder of the team as a full path that starts with /.'
TEAM_PAGE = ('This Mac runs Coconut for a team only, so no person reads a page here. Save the page with audience '
             '"team".')
UNKNOWN_HOME = ('This agent folder is not the home of an agent of this Mac. Declare the agent first: coconut team new-agent '
                '<name> --home <path>.')
CHAT_CONNECTED = ('The agent folder of the agent {name} has the team chat of Coconut. Run coconut team disconnect-chat '
                  '{name} first, then remove the agent.')
NO_BOT = {'name': None, 'avatar': '', 'color': ''}
COMMIT = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')
PROJECT = Path(__file__).resolve().parents[2]


def checked_home(value, refusal: str = HOME) -> str:
    """The real path of an agent folder, or of a team folder, that a caller names. Only the text is checked."""
    if not unicode_text(value) or not 0 < len(value) <= MAX_HOME or '\0' in value or not os.path.isabs(value):
        raise ServiceError(400, refusal)
    return os.path.realpath(value)


def checked_folder(value) -> str:
    """The real path of the folder of a team, which must exist, so its identity is its device and inode."""
    folder = checked_home(value, TEAM_FOLDER)
    if not os.path.isdir(folder):
        raise ServiceError(400, 'The folder does not exist.')
    return folder


def default_home() -> str:
    """The agents folder of this process: COCONUT_AGENTS_HOME, else the folder of an earlier version."""
    return checked_home(os.environ.get('COCONUT_AGENTS_HOME') or os.environ.get('HERMES_HOME')
                        or os.path.expanduser('~/.hermes'))


def code_version(project: Path) -> str | None:
    """The commit of the Coconut checkout, read from its git files, or None for a folder that is not a checkout.

    No git process runs, because the only child process of this service is the team helper.
    """
    try:
        git = project / '.git'
        if git.is_file():
            # A worktree: the file names the git folder of the worktree, and its `commondir` names the shared one.
            text = git.read_text().strip()
            if not text.startswith('gitdir: '):
                return None
            git = (project / text.removeprefix('gitdir: ')).resolve()
        head = (git / 'HEAD').read_text().strip()
        common = (git / (git / 'commondir').read_text().strip()).resolve() if (git / 'commondir').is_file() else git
        if head.startswith('ref: '):
            ref = head.removeprefix('ref: ')
            loose = next((folder / ref for folder in (git, common) if (folder / ref).is_file()), None)
            if loose is not None:
                head = loose.read_text().strip()
            else:
                packed = (common / 'packed-refs').read_text().splitlines()
                head = next((line.split(' ', 1)[0] for line in packed if line.endswith(' ' + ref)), '')
        return head if COMMIT.fullmatch(head) else None
    except (OSError, UnicodeDecodeError):
        return None


class TeamOnlyService(TeamPhonePush, TeamPhoneFiles, TeamPhoneCards, TeamPhonePeople, TeamPhones, TeamTurns, Documents,
                      Team):
    """The service object of the team-only mode. server.Handler serves it with Handler._team_only."""

    team_only = True
    # An update waits for a running turn of a bot (TeamTurns._team_poll_drain, host.drain_for_update).
    drains = True
    restart_enabled = False
    # No person reads the Library here (Documents._page_audience).
    library_reader = False

    def __init__(self, data_dir, phones: bool = False):
        self.root, self.process_lock = take_data_folder(data_dir)
        check_data_folder(self.root, self.process_lock, TEAM_MODE)
        try:
            self.db = open_store(self.root, timeout=10)
        except BaseException:
            release_data_folder(self.process_lock)
            raise
        try:
            # The mark makes this folder the folder of a team-only service (service_base.check_data_folder).
            self.db.executescript(MODE_MARK)
            # The same tables as in Service, so the team modules and Documents read them as on a full Mac.
            self.db.execute('CREATE TABLE IF NOT EXISTS bots (id TEXT PRIMARY KEY, data TEXT NOT NULL)')
            self.db.executescript(DOCUMENTS_SCHEMA)
            self.db.executescript(TEAM_SCHEMA)
        except BaseException:
            self.db.close()
            release_data_folder(self.process_lock)
            raise
        # The code that runs: a `git pull` while it runs changes the checkout, not this process.
        self.version = code_version(PROJECT)
        self.lock = threading.RLock()
        self.stopping = threading.Event()
        # Handler._team_only serves the poll, the events and the messages of the adapter of the team mode.
        self.gateway_bridge = GatewayBridge(self.root)
        self._init_team()
        self._init_team_turns()
        # The setting `team-phones`: the phones of the members (team_phones.py).
        self._init_team_phones(phones)

    # What the team modules and Documents need of a service

    @contextlib.contextmanager
    def transaction(self):
        with self.lock:
            self.db.execute('BEGIN IMMEDIATE')
            try:
                yield
                self.db.execute('COMMIT')
            except BaseException:
                self.db.execute('ROLLBACK')
                raise

    def _all(self, table: str) -> list[dict]:
        with self.lock:
            return [json.loads(row[0]) for row in self.db.execute(f'SELECT data FROM {table} ORDER BY rowid')]

    def _get(self, table: str, object_id: str) -> dict:
        with self.lock:
            row = self.db.execute(f'SELECT data FROM {table} WHERE id=?', (object_id,)).fetchone()
        if not row:
            noun = 'Agent' if table == 'bots' else table[:-1].capitalize()
            raise ServiceError(404, f'{noun} was not found.')
        return json.loads(row[0])

    def _put(self, table: str, obj: dict):
        self.db.execute(f'INSERT INTO {table}(id,data) VALUES (?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data',
                        (obj['id'], encoded(obj)))

    def _event(self, event_type: str, data: dict, bot_id: str | None = None, task_id: str | None = None):
        """No event. On a full Mac the events table feeds the phone (GET /v1/updates). A phone of a member reads only
        its chats, so it learns only that its team changed (team_phones.py), and a table that only grows would fill
        the disk of a Mac that runs for months."""
        if event_type == TEAM_EVENT:
            self._phones_tell(room=data.get('team'))

    # The process

    def refuse(self):
        raise ServiceError(503, REFUSAL, code='team_only')

    clear_service_drain = ServiceRestart.clear_service_drain

    def start(self):
        self._start_team()
        self._start_team_turns()

    def close(self):
        self.stopping.set()
        # A running turn ends at once, and the trigger keeps `started`: the next start posts the notice.
        self.gateway_bridge.close()
        self._close_team_turns()
        self._close_team()
        with self.lock:
            self.db.close()
            release_data_folder(self.process_lock)

    # Routes

    def _team_route(self, method: str, path: str, data: dict, repeat: str = '', device: str = '',
                    direct: bool = False) -> dict:
        parts = path.strip('/').split('/')[2:]
        if parts == ['status'] and method == 'GET':
            return self.team_status()
        if parts == ['bots'] and method == 'GET':
            return {'bots': self.team_mac_bots()}
        if parts == ['bots'] and method == 'POST':
            return self.team_declare_bot(data)
        if len(parts) == 2 and parts[0] == 'bots' and method == 'PATCH':
            return self.team_change_bot(parts[1], data)
        if len(parts) == 2 and parts[0] == 'bots' and method == 'DELETE':
            return self.team_remove_bot(parts[1])
        return super()._team_route(method, path, data, repeat, device, direct)

    def team_rooms(self, direct: bool = False) -> dict:
        """As on a full Mac, with the mode, so `coconut team add-agent` can say how to declare a missing bot. No person
        is at this Mac, so `direct` is always false here (Team._team_direct_asked)."""
        return dict(super().team_rooms(direct), mode=MODE)

    def team_status(self) -> dict:
        """GET /v1/team/status: what this service is and how its rooms are, for a tool and for a person."""
        answer = self.team_rooms()
        rooms = [{'room': room['room'], 'name': room['name'], 'state': room['state'], 'members': len(room['members']),
                  'bots': len(room['bots']), 'synced_at': room['sync']['synced_at'], 'error': room['sync']['error'],
                  'socket': room['sync']['socket']} for room in answer['rooms']]
        with self.lock:
            chat = sum(bot.get('chat') is True for bot in self._all('bots'))
        return {'mode': MODE, 'version': self.version, 'helper': answer['helper'], 'bots': len(answer['mac_bots']),
                'chat_bots': chat, 'rooms': rooms}

    def team_mac_bots(self) -> list[dict]:
        with self.lock:
            return [self._bot_view(bot) for bot in self._all('bots')]

    def _bot_view(self, bot: dict) -> dict:
        """A bot record with the rooms that it is shared with. The caller holds the service lock."""
        return {'id': bot['id'], 'name': bot['name'], 'avatar': bot['avatar'], 'color': bot['color'],
                'home': bot['home'], 'folder': bot.get('folder'), 'chat': bot.get('chat') is True,
                'plugin': bot.get('plugin') is True,
                'teams': self.team_store.rooms_of(bot['id']),
                'adapter': self.gateway_bridge.connected(bot['home']),
                'lacking': self.gateway_bridge.lacking_of(bot['home'])}

    def team_declare_bot(self, data: dict) -> dict:
        """Declare a bot for the agent folder that it stands for. One home has one bot, and one name one bot, because
        a tool finds a bot by its name."""
        fields = member_profile(data, NO_BOT, field='name', noun='the name of the agent')
        home = checked_home(data['home']) if 'home' in data else default_home()
        with self.transaction():
            self._check_bot(fields['name'], home)
            self._check_folder(home)
            # The bot answers in the team chat only after the step that connects it to its agent.
            bot = dict(fields, id=uid(), home=home, chat=False, archived=False, created_at=now())
            self._put('bots', bot)
            return {'bot': self._bot_view(bot)}

    def team_change_bot(self, bot_id: str, data: dict) -> dict:
        """Change the name, the avatar, the color or `chat` of a bot. The next pass writes its `bot` entry in each
        room. Only `coconut team connect-chat` sets `chat` true, and `disconnect-chat` sets it false before it takes
        the plugin away. A bot whose chat goes off stops its running turns and queues no new trigger."""
        if 'home' in data:
            raise ServiceError(400, 'An agent keeps its agent folder. Remove the agent, then declare it again with the new '
                                    'home.')
        for flag in ('chat', 'plugin'):
            if flag in data and not isinstance(data[flag], bool):
                raise ServiceError(400, f'Give {flag} as true or false.')
        with self.transaction():
            bot = self._declared_bot(bot_id)
            bot.update(member_profile(data, bot, field='name', noun='the name of the agent'))
            for flag in ('chat', 'plugin'):
                if flag in data:
                    bot[flag] = data[flag]
            if 'folder' in data:
                folder = checked_folder(data['folder'])
                if folder != bot.get('folder'):
                    if isinstance(self._pages, FilePages) and any(scan(self._pages.home(bot), False)):
                        raise ServiceError(409, 'Coconut found pages of the agent in its folder, or could not read it. '
                                                'Move them with --back and --move.')
                    self._check_folder(folder, bot_id)
                bot['folder'] = folder
            self._check_bot(bot['name'], bot['home'], bot['id'])
            self._put('bots', bot)
            answer = {'bot': self._bot_view(bot)}
        if data.get('chat') is False:
            self._team_stop_turns(bot=bot_id)
        self.team_wake()
        return answer

    def team_remove_bot(self, bot_id: str) -> dict:
        """Remove a bot and its pages. It first stops sharing the bot with each room, as team_unshare does, in the
        same transaction. The next pass replaces its entries with `delete` entries."""
        with self.transaction():
            bot = self._declared_bot(bot_id)
            # The plugin in the agent folder would stay. Only the command that added it takes it away.
            if bot.get('chat') is True or bot.get('plugin') is True:
                raise ServiceError(409, CHAT_CONNECTED.format(name=bot['name']))
            for room in self.team_store.rooms_of(bot_id):
                self.team_store.unshare(room, bot_id)
            # The page files of a team folder stay. The sync deletes their entries.
            if not (isinstance(self._pages, FilePages) and bot.get('folder')):
                self._remove_bot_documents(bot_id)
            self.db.execute('DELETE FROM bots WHERE id=?', (bot_id,))
        self.team_wake()
        return {'bot': bot_id, 'removed': True}

    def _declared_bot(self, bot_id: str) -> dict:
        bot = self._team_bot(bot_id) if unicode_text(bot_id) else None
        if bot is None:
            raise ServiceError(404, 'This Mac has no agent with this ID.')
        return bot

    def _check_bot(self, name: str, home: str, bot_id: str | None = None) -> None:
        """Refuse a second bot for one home or one name. The caller holds the transaction."""
        for other in self._all('bots'):
            if other['id'] == bot_id:
                continue
            if other['home'] == home:
                raise ServiceError(409, f'The agent {other["name"]} already stands for this agent folder. An agent folder '
                                        'has one agent.')
            if other['name'].casefold() == name.casefold():
                raise ServiceError(409, f'This Mac already has an agent with the name {other["name"]}. Choose another '
                                        'name.')

    def _check_folder(self, folder: str, bot_id: str | None = None) -> None:
        """Refuse a folder of pages that another agent has, or whose pages/ holds pages or cannot be read. The caller
        holds the transaction."""
        if taken(self._all('bots'), bot_id, folder):
            raise ServiceError(409, 'Another agent has this folder.')
        if isinstance(self._pages, FilePages) and any(scan(folder, False)):
            raise ServiceError(409, 'The folder has pages of another agent.')

    def gateway_document(self, data: dict) -> dict:
        """POST /v1/gateway/document: a page of a declared bot for its teams. The rules are those of a full Mac
        (Documents.publish_page), and each page names the audience "team"."""
        # The raw text, as at the declaration: a strip would change a home whose folder name ends with a space.
        home = checked_home(data.get('home'))
        if data.get('audience') != 'team':
            raise ServiceError(400, TEAM_PAGE)
        return self.publish_page(self._home_bot(home), data)

    def gateway_document_delete(self, data: dict) -> dict:
        """DELETE /v1/gateway/document: the tooling deletes a page of a declared bot (Documents.unpublish_page). A
        delete names no audience. The next pass of the sync replaces the entry of a team page with a `delete` entry."""
        return self.unpublish_page(self._home_bot(checked_home(data.get('home'))), data)

    def _home_bot(self, home: str) -> str:
        """The ID of the declared bot of a checked home, or the reason to refuse it."""
        with self.lock:
            row = self.db.execute("SELECT id FROM bots WHERE json_extract(data, '$.home')=?", (home,)).fetchone()
        if row is None:
            raise ServiceError(404, UNKNOWN_HOME)
        return row[0]

    def gateway_file(self, data: dict) -> dict:
        """Send an agent's file through the existing team file transport, with its home and chat checked."""
        import mimetypes
        from .team_turns import reply_entry
        target, named_alert = split_target(data.get('chat_id'))
        home, chat = data.get('home'), parse_chat(target)
        if not isinstance(home, str) or chat is None:
            raise ServiceError(400, 'Name the home and the chat.')
        try:
            alert = alert_request(data['alert'] if data.get('alert') is not None else named_alert)
        except ValueError as error:
            raise ServiceError(400, str(error)) from None
        room, bot_id, named, direct, _ = chat
        with self.lock:
            bot = self._team_bot(bot_id) if unicode_text(bot_id) else None
        if bot is None or bot['home'] != os.path.realpath(home):
            raise ServiceError(404, 'This chat is not a team chat of an agent of this agent folder.')
        if direct is not None:
            return self._phone_gateway_file(data, target, chat, bot)
        turn_id = data.get('turn_id')
        trigger_request = None
        check = None
        if turn_id is not None:
            with self.gateway_bridge.lock:
                turn = self.gateway_bridge.turns.get(turn_id) if isinstance(turn_id, str) else None
                if (turn is None or not turn.team or turn.state != 'active'
                        or (turn.home, turn.chat_id, turn.task_id) !=
                        (bot['home'], target, f'team:{room}:{bot_id}')):
                    raise ServiceError(409, 'This file no longer belongs to an active turn of this chat.')
                current = self._turns_replies.get(turn_id)
            if current is None or current.turn['direct'] is not None:
                raise ServiceError(409, 'This file has no active request in this chat.')
            trigger_request = current.turn['entry']

            def check(refresh=False):
                if refresh:
                    # The upload holds the room lock, so the sync thread cannot read a remote delete or leave.
                    from .team_relay import TIMEOUT_SECONDS
                    while True:
                        if time.monotonic() + TIMEOUT_SECONDS > deadline:
                            raise ServiceError(503, 'The file delivery needs more time. Try again.')
                        if not self._team_read(room):
                            break
                with self.gateway_bridge.lock:
                    active = turn.state == 'active' and self.gateway_bridge.turns.get(turn_id) is turn
                if (not active or self._turns_replies.get(turn_id) is not current
                        or not self._team_still_asked(room, bot_id, trigger_request)):
                    raise ServiceError(409, 'The request for this file has stopped.')
        budget = data.get('budget_seconds', 40)
        if type(budget) not in (int, float) or not 0 < budget <= 40:
            raise ServiceError(400, 'Give the file delivery a time budget of at most 40 seconds.')
        deadline = time.monotonic() + budget
        name = data.get('filename')
        trigger = data.get('message_id')
        if not isinstance(trigger, str) or not trigger:
            trigger = 'file:' + uid()
        text = data.get('caption') or name
        if not isinstance(text, str) or len(text) > MAX_TEXT or not unicode_text(text):
            raise ServiceError(400, f'Use valid text of at most {MAX_TEXT:,} characters for a file caption.')
        file = dict(name=name, content=data.get('content_base64'),
                    type=mimetypes.guess_type(name)[0] if isinstance(name, str) else None)
        result = self._team_say(room, bot_id, trigger, 0, text, request=turn_id is not None, chat=named, alert=alert,
                                file=file, deadline=deadline, request_trigger=trigger_request, check=check,
                                reply_to=trigger_request)
        if result != SAID:
            raise ServiceError(503 if result == SAY_FAILED else 409, 'Coconut could not send the file to this team chat.')
        if turn_id is not None:
            with self.gateway_bridge.lock:
                turn.file_sent = True
        return {'id': reply_entry(room, trigger, bot_id, 'file'), 'message_id': reply_entry(room, trigger, bot_id, 0)}

    def gateway_message(self, data: dict) -> dict:
        """POST /v1/gateway/messages: a send of the harness in a chat of the team outside a turn of Coconut, for example the
        reply of its own turn after a background process. A send becomes a message of the bot without `reply_to`, and
        its entry ID comes from the message ID of the harness, so a send that the adapter repeats adds none. A message of
        the chat is complete, so an edit and a delete change nothing. In a direct chat, a send is a direct message of
        the bot to the person of the chat, while that person is in the member list (TeamTurns._team_say). The answer is
        `recorded: false` with a reason when the log does not have each part of the text. After a failure of the relay
        or the helper it also has `retry: true`: a repeat with the same message ID can write the missing parts. The
        sender of a cron run without a gateway repeats then, and gives the reason of a last failure to the harness.

        A send can be an alert (docs/team-log.md, "Alerts"): `alert` with a type and a level, or the same at the end
        of the chat ID, which a cron job of the harness can name (team_alerts.split_target). `alert` counts when a send has
        both. An alert that does not fit answers 400 and writes nothing. Each part of a long text carries the alert.
        An alert with a `key` continues the notice of the newest alert of its key, and `resolved: true` says that its
        condition is over (TeamStore.alert_thread). A direct chat takes no alert: the text goes as a plain direct
        message.

        A send can be a question for one member (docs/team-log.md, "A question for a person"): `ask` with a title and
        its options as texts, and `person`, the name of the member. In a direct chat, `person` can be absent: the
        person of the chat gets the question. `text` is then the context. It goes through the code of coconut_ask in a
        turn (team_turns.question), as a direct message to the member, never into a team chat. The answer has `card`
        and `person`, or `recorded: false`, `card: false` and `reason` when Coconut sends no question. `ask` can have
        a `key`: the person's Mac keeps one card for each key of the agent, so a send of the key again changes that
        card. `close` with that key, one line of reason and `person` instead of `ask` resolves the card ("Handled:
        <reason>."). An agent that keeps blocker files sends each file so, with the file name as the key."""
        target, named_alert = split_target(data.get('chat_id'))
        home, chat, message_id = data.get('home'), parse_chat(target), data.get('message_id')
        if not isinstance(home, str) or chat is None or not isinstance(message_id, str):
            raise ServiceError(400, 'Name the home, the chat and the message.')
        try:
            alert = alert_request(data['alert'] if data.get('alert') is not None else named_alert)
        except ValueError as error:
            raise ServiceError(400, str(error)) from None
        room, bot_id, named, direct, thread = chat
        with self.lock:
            bot = self._team_bot(bot_id) if unicode_text(bot_id) else None
        if bot is None or bot['home'] != os.path.realpath(home):
            raise ServiceError(404, 'This chat is not a team chat of an agent of this agent folder.')
        text = data.get('text')
        deadline = None
        if data.get('budget_seconds') is not None:
            budget = data['budget_seconds']
            if type(budget) not in (int, float) or not 0 < budget <= 40:
                raise ServiceError(400, 'Give the delivery a time budget of at most 40 seconds.')
            if direct is not None:
                return {'recorded': False, 'reason': 'Coconut sends files in team chats only.'}
            deadline = time.monotonic() + budget
        # A question can have no context: its title and options are the text.
        if data.get('close') is not None and data.get('ask') is None:
            text = text if isinstance(text, str) else ''
        if data.get('kind') != 'send' or not isinstance(text, str) \
                or not (text.strip() or data.get('ask') or data.get('close')):
            return {'recorded': False, 'reason': 'A message of the team chat is complete. It takes no edit.'}
        with self.lock:
            first = self.db.execute('SELECT member FROM team_directs WHERE room=? AND entry=? AND ask IS NOT NULL',
                                    (room, reply_entry(room, message_id, bot_id, 0))).fetchone()
            # A repeat of a send that wrote its question answers as the first write, also after a new name or a leave.
            if first and data.get('ask') is not None:
                return {'recorded': True, 'card': True,
                        'person': self.team_store.last_name(room, first[0]) or 'A member'}
            room_row = self.team_store.room(room)
            answers = room_row is not None and bot_id in dict(self.team_store.answering(room))
            # A send into a named chat that the team removed goes nowhere, and so does a send to a person who left.
            gone = named is not None and self.team_store.chat(room, named) is None
            gone = gone or answers and direct is not None and (direct == room_row['member']
                                                               or self._team_person(room, direct) is None)
        if not answers or room_row['state'] != ACTIVE or gone:
            return {'recorded': False, 'reason': 'The agent does not answer in this team chat.'}
        pieces, fields, card = parts(text), {}, None
        if data.get('ask') is not None:
            ask = data['ask'] if isinstance(data['ask'], dict) else {}
            options = ask.get('options') if isinstance(ask.get('options'), list) else []
            if not 1 <= len(options) <= 8 or not all(isinstance(option, str) for option in options):
                raise ServiceError(400, 'Give the question 1 to 8 options as texts.')
            question_text, ask, member, name, reason = question(
                self, room, direct, ask.get('title'), text, [{'label': option} for option in options],
                data.get('person'), ask.get('key'))
            if reason:
                return {'recorded': False, 'card': False, 'reason': reason}
            # The question goes into the direct chat with the member, not into the chat of the chat ID, and into its
            # original conversation: only the person starts a conversation.
            pieces, named, direct, alert, fields, thread = [question_text], None, member, None, {'ask': ask}, None
            card = {'card': True, 'person': name}
        elif data.get('close') is not None:
            # The close of the card of a key, for example of a blocker whose file the agent deleted.
            from .decision_inbox import card_key
            close = data['close'] if isinstance(data['close'], dict) else {}
            key, reason, person = card_key(close.get('key')), close.get('reason'), data.get('person')
            reason = reason.strip().rstrip('.') if isinstance(reason, str) else ''
            if not 1 <= len(reason) <= 70 or '\n' in reason or not isinstance(person, str):
                raise ServiceError(400, 'Give the close a person and one line of reason, at most 70 characters.')
            with self.lock:
                share = dict(self.team_store.answering(room)).get(bot_id)
                phones = self._team_phone_members(room)
                members = [member['member'] for member in pick(self.team_store.members(room) + phones, person)]
                # In the direct chat of a phone member, only that member's card closes, and the card of a phone
                # member closes only in its own chat or a team chat. A log member keeps the rule of main.
                other = direct is not None and members[:1] != [direct] and any(
                    member['member'] in (direct, *members[:1]) for member in phones)
                line = self.db.execute(KEY_LINE, (room, share, key, members[0])).fetchone() \
                    if len(members) == 1 and not other else None
            if not line or 'closed' in json.loads(line[2]) or line[4]:
                return {'recorded': False, 'card': False, 'reason': 'This person has no open card with this key.'}
            pieces, named, direct, alert, thread = [f'Handled: {reason}.'], None, line[0], None, line[1]
            fields = {'ask': {'key': key, 'closed': reason}}
        shown, result = 0, SAID
        for number, piece in enumerate(pieces):
            # A send outside a turn answers no message, so no request must still stand: only the bot must answer.
            # A part that the log did not take stops the send, so the chat shows no later part before it.
            try:
                result = self._team_say(room, bot_id, message_id, number, piece, request=False, chat=named, direct=direct,
                                        alert=alert, deadline=deadline, thread=thread, **fields)
            except ServiceError as error:
                if deadline is None or error.status != 503:
                    raise
                result = SAY_FAILED
            if result != SAID:
                break
            shown += 1
        # The answer is true only when the log has each part. A repeat with the same message ID writes only the parts
        # that the log does not have, so after a failure of the relay or the helper the answer has `retry: true`.
        if shown == len(pieces) and card is not None:
            # A repeat of a send finds its first write: the answer says what that write made.
            with self.lock:
                row = self.db.execute('SELECT member FROM team_directs WHERE room=? AND entry=? AND ask IS NOT NULL',
                                      (room, reply_entry(room, message_id, bot_id, 0))).fetchone()
                # team_names keeps the name of the member, also after a leave.
                person = (self.team_store.last_name(room, row[0]) or 'A member') if row else None
            card = {'card': True, 'person': person} if person else {
                'card': False, 'reason': 'An earlier send of this message ID made no card.'}
        if shown == len(pieces):
            return {'recorded': True, **(card or {})}
        answer = {'recorded': False}
        if shown:
            # `shown`: the chat shows the first parts, so a send under a new message ID would show them two times.
            answer.update(reason=f'The chat shows only {shown} of {len(pieces)} parts of this message.', shown=shown)
        elif result == SAY_FAILED:
            answer['reason'] = 'The team log did not take this message.'
        else:
            answer['reason'] = 'The agent does not answer in this team chat.'
        if result == SAY_FAILED:
            answer['retry'] = True
        return answer
