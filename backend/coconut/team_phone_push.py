"""Notifications for the phones of the members of a team-only Mac (docs/team-log.md, "Phones of a Mac for a team only").

With the setting `team-phones`, a phone of a member registers its APNs token as the Exact app does with a person's Mac:
`GET /v1/push/config`, `PUT` and `DELETE /v1/device/push`, with the same bodies and answers as push.py. The rows go into
`push_devices` and `push_routes`, with the columns of push.py.

When an agent writes into the chat of a member (`_phone_write` with another writer), the message waits 2 seconds, as
the level `every` of push_schedule waits. Then each enabled device of that member gets one notification, unless the
member read the chat up to the message. The payload has the fields of a direct message of a space agent on a person's
Mac (push.py, `_payload`): the alert with the name of the agent and the text, `thread-id`, `coconut` and `navigate`, so
the Exact app opens the chat on a tap. With a relay route, the Mac seals the payload with `<data>/push/sender.key`
(RelayTransport), and the payload has the badge: the count of unread chats of the member. A phone without a route
gets no notification: the Mac does not send to Apple itself. An open question of the agent
(card_kind `ask`, not its close) also names its blocker, the entry of the question, as `card` in `navigate`, as the
blockers of push.py do, so the app opens that question.

The waiting messages live in memory: a restart in the 2 seconds before a send loses that notification. A send that
fails for a time goes again, up to 5 times, with the same notification ID and the same sealed bytes and expiry, so the
relay sends it at most once (relay/src/device.js refuses another request with that ID). A phone whose sealing fails
goes again on its own, and the other phones go on. A token
that Apple or the relay no longer knows loses its registration. The member has no notification settings and no work
hours: each message of an agent notifies, with one exception. An ask again of a key whose question is still open and not
answered (OPEN, before the write) changes the card without a notification: a blocker file that the agent rewrites
notifies once.
"""
from __future__ import annotations

import hashlib
import heapq
import json
import logging
import re
import threading
import time
from urllib.parse import quote
from uuid import NAMESPACE_URL, uuid5

from .pairing import device_for_token
from .push_relay import RelayTransport, chat_location, direct_target, direct_thread, message_alert, validate_route
from .service_base import ServiceError
from .team_directs import card_kind
from .team_phone_cards import ANSWERED, OPEN, ask_cutoff, linked_card
from .team_store import ACTIVE
from .team_turns import SAID, reply_entry

# The same tables as PushDelivery (push.py): a Mac keeps one form of each.
SCHEMA = '''
CREATE TABLE IF NOT EXISTS push_devices (
    device_id TEXT PRIMARY KEY, token TEXT NOT NULL, environment TEXT NOT NULL,
    enabled INTEGER NOT NULL, updated REAL NOT NULL, UNIQUE(token, environment));
CREATE TABLE IF NOT EXISTS push_routes (device_id TEXT PRIMARY KEY, data TEXT NOT NULL);
'''
SETTLE = 2
TRIES = 5
LIFETIME = 86400


class Place(tuple):
    """The space and the member of a device (TeamPhones.phone_member), with the device ID in `device`."""
    device = ''


class TeamPhonePush:
    """The notifications of TeamPhones. TeamOnlyService has this class before TeamPhones."""

    def _init_team_phones(self, phones: bool) -> None:
        super()._init_team_phones(phones)
        if not phones:
            return
        self.db.executescript(SCHEMA)
        self._push_relay = RelayTransport(self.root)
        # (time, number, space, member, bot entry, message entry, device or None, tries[, what the first try made])
        self._push_due: list[tuple] = []
        self._push_number = 0
        self._push_wake = threading.Condition()
        threading.Thread(target=self._push_run, name='coconut-phone-push', daemon=True).start()

    def phone_member(self, token: str, peer: str) -> tuple[str, str]:
        place = Place(super().phone_member(token, peer))
        with self.lock:
            place.device = device_for_token(self.db, token, peer)
        return place

    def phone_request(self, method: str, path: str, data: dict, place: tuple[str, str], repeat: str = '') -> dict:
        if (method, path) == ('GET', '/v1/push/config'):
            return {**self._push_relay.configuration(), **self._push_path(place.device)}
        if (method, path) == ('PUT', '/v1/device/push'):
            return self._push_register(place.device, data)
        if (method, path) == ('DELETE', '/v1/device/push'):
            # Notifications off on the phone: the Mac forgets its token and its relay route (PushDelivery.unregister).
            with self.transaction():
                for table in ('push_devices', 'push_routes'):
                    self.db.execute(f'DELETE FROM {table} WHERE device_id=?', (place.device,))
            return {'registered': False, 'configured': self._push_configured()}
        return super().phone_request(method, path, data, place, repeat)

    def _phone_write(self, room, entry, writer, member, share, text, reply_to=None, thread=None, **card) -> None:
        # `card` is the ask of a question or the answer of a blocker (team_phone_cards.py). The caller holds the lock.
        quiet = self.team_phones and self._card_open(room, member, share, card.get('ask'))
        super()._phone_write(room, entry, writer, member, share, text, reply_to, thread, **card)
        if writer != member and not quiet:
            self._push_later(SETTLE, room, member, share, entry, None, 0)

    def _team_say(self, room, bot, trigger, part, text, request=True, direct=None, **options) -> str:
        # A question for a member of the log notifies the phones linked to that member (team_phone_cards.py).
        ask = options.get('ask') or {}
        fresh = self._blocker_is_new(room, reply_entry(room, trigger, bot, part), ask)
        share = quiet = None
        if direct and linked_card(ask) and self.team_phones:
            with self.lock:
                share = dict(self.team_store.answering(room)).get(bot)
                quiet = self._card_open(room, direct, share, ask, linked=True)
        result = super()._team_say(room, bot, trigger, part, text, request, direct, **options)
        if result == SAID and fresh and direct:
            # A key is open for one member at a time: the blockers of the other members close (team_phone_cards.py).
            try:
                self._card_reassign(room, bot, reply_entry(room, trigger, bot, part), direct, ask)
            except Exception:
                # The new question is written: a failure of the close must not hide that. The old blocker stays open.
                logging.getLogger(__name__).exception('coconut.team_phone_push room %s: a reassign failed.', room[:8])
        if result == SAID and direct and linked_card(ask) and self.team_phones and not quiet:
            with self.lock:
                phones = self.db.execute('SELECT member FROM team_phones WHERE room=? AND of=?',
                                         (room, direct)).fetchall()
            for (phone,) in phones:
                self._push_later(SETTLE, room, phone, share, reply_entry(room, trigger, bot, part), None, 0)
        return result

    # Steps

    def _card_open(self, space: str, member: str, share: str, ask: dict | None, linked: bool = False) -> bool:
        """True when the member has an open question of the agent with the key of `ask` (OPEN), before the write of
        `ask`: an ask again of that key changes the card and notifies nothing. With `linked`, an answer of a linked phone
        (ANSWERED) also ends the question. The caller holds the service lock."""
        if not ask or 'key' not in ask or 'closed' in ask:
            return False
        return any(bot == share and json.loads(raw).get('key') == ask['key']
                   and not (linked and self.db.execute(ANSWERED, (space, member, entry)).fetchone())
                   for entry, bot, _, raw, _ in self.db.execute(OPEN, (space, member, ask_cutoff())).fetchall())

    def _push_register(self, device: str, data: dict) -> dict:
        """PUT /v1/device/push, with the checks and the answer of PushDelivery.registration. The preferences and the
        work hours of the body are not kept: the member has none."""
        token, environment, enabled = data.get('token'), data.get('environment'), data.get('enabled')
        if (not isinstance(token, str) or not re.fullmatch(r'[0-9a-fA-F]{32,512}', token)
                or len(token) % 2 or environment not in ('development', 'production') or type(enabled) is not bool):
            raise ServiceError(400, 'Supply an APNs token, environment, and notification preference.')
        token, route = token.lower(), data.get('relay')
        with self.transaction():
            if route is not None:
                if not validate_route(route) or not self._push_relay.configured:
                    raise ServiceError(400, 'Register this iPhone with Coconut notifications first.')
                self.db.execute('INSERT INTO push_routes VALUES (?,?) ON CONFLICT(device_id) DO UPDATE SET '
                                'data=excluded.data', (device, json.dumps(route)))
            elif self.db.execute('SELECT 1 FROM push_routes WHERE device_id=?', (device,)).fetchone():
                raise ServiceError(409, 'This iPhone uses encrypted notifications. Refresh its registration.')
            self.db.execute('DELETE FROM push_devices WHERE token=? AND environment=? AND device_id<>?',
                            (token, environment, device))
            self.db.execute('''INSERT INTO push_devices (device_id,token,environment,enabled,updated) VALUES
                (?,?,?,?,?) ON CONFLICT(device_id) DO UPDATE SET token=excluded.token,environment=excluded.environment,
                enabled=excluded.enabled,updated=excluded.updated''', (device, token, environment, int(enabled),
                                                                        time.time()))
        if route is None:
            logging.getLogger(__name__).warning('Coconut has no path to the phone %s (%s). Its notifications stop here.',
                                                device[:8], environment)
        return {'registered': True, 'configured': self._push_configured()}

    def _push_path(self, device: str) -> dict:
        """What this Mac can use to reach one phone: `route` (a relay route). `direct` is always false: a Mac no longer
        sends to Apple itself, and the field stays for the Exact app that reads it. `route` false means that no
        notification reaches the phone. An older app ignores both. A phone with no token has none of them."""
        with self.lock:
            row = self.db.execute('SELECT p.environment, r.device_id FROM push_devices p LEFT JOIN push_routes r '
                                  'ON r.device_id=p.device_id WHERE p.device_id=?', (device,)).fetchone()
        if not row:
            return {}
        return {'route': row[1] is not None and self._push_relay.configured, 'direct': False}

    def _push_configured(self) -> bool:
        return self._push_relay.configured

    def _push_later(self, delay, *item) -> None:
        with self._push_wake:
            self._push_number += 1
            heapq.heappush(self._push_due, (time.monotonic() + delay, self._push_number, *item))
            self._push_wake.notify()

    def _push_run(self) -> None:
        while not self.stopping.is_set():
            with self._push_wake:
                wait = self._push_due[0][0] - time.monotonic() if self._push_due else 1
                if wait > 0:
                    self._push_wake.wait(min(wait, 1))
                    continue
                item = heapq.heappop(self._push_due)[2:]
            try:
                self._push_send(*item)
            except Exception as error:
                # A failed notification never stops the service, and the log names no text.
                logging.getLogger(__name__).warning('Coconut could not notify a phone: %s', type(error).__name__)

    def _push_send(self, space, member, share, entry, device, tries, kept=None) -> None:
        """Notify each device of the member of one message of an agent, or the one device of a retry. A retry sends
        what the first try made (`kept`: the payload or the sealed envelope, and the expiry), because the relay
        refuses another request with the same notification ID."""
        if self.stopping.is_set() or not self._push_configured():
            return
        with self.lock:
            # A blocker of the member of the log of a linked phone is in the chat of that member.
            rows = self._phone_rows(space, member, share, 'AND d.entry=?', (entry,)) or self._phone_rows(
                space, self._team_phone_of(space, member), share, 'AND d.entry=?', (entry,))
            found = self.team_store.room(space)
            # The member read the chat up to the message, the message is gone, or the agent is no longer shared with
            # the space (_phone_share): nothing notifies.
            if (not rows or found is None or found['state'] != ACTIVE or share not in self._phone_names(found)
                    or rows[0]['member'] == member
                    and rows[0]['first'] <= self._phone_read_position(space, member, share, rows[0]['thread'] or '')
                    # A question that the member answered before the notice is no longer a blocker.
                    or card_kind(rows[0]) == 'ask' and entry not in {
                        blocker['id'] for blocker in self._phone_cards(space, member)}):
                return
            badge = sum(1 for chat in self._phone_space(found, member)['bot_directs'] if chat['unread'])
            devices = self.db.execute('''SELECT p.device_id, p.token, p.environment, p.updated, r.data
                FROM push_devices p JOIN devices d ON d.id=p.device_id LEFT JOIN push_routes r ON r.device_id=p.device_id
                WHERE d.member=? AND p.enabled=1 AND p.device_id IS COALESCE(?, p.device_id)''',
                                      (member, device)).fetchall()
        chat = (member, share)
        for device_id, token, environment, updated, route in devices:
            notification = str(uuid5(NAMESPACE_URL, f'{device_id}:item:direct:{space}:{entry}'))
            collapse = hashlib.sha256(entry.encode()).hexdigest()
            route = json.loads(route) if route else None
            sent = kept
            if sent is None:
                payload = {'aps': {'alert': message_alert(rows[0], found['name']), 'sound': 'default',
                                   'thread-id': direct_thread(space, chat)},
                           'coconut': {'version': 1, 'device_id': device_id, 'kind': 'direct',
                                       'direct': direct_target(space, chat)},
                           # The conversation of the message, as push.direct_location names it.
                           'navigate': chat_location(f'dm-t-{space}-{share}' + (f'-{rows[0]["thread"]}' if
                                                                               rows[0]['thread'] else ''),
                                                     card=entry if card_kind(rows[0]) == 'ask' else None)
                           + '&device=' + quote(device_id, safe='')}
                sent = {'payload': payload, 'expires': time.time() + LIFETIME}
            if not route or not self._push_relay.configured:
                # No path to this phone, and a retry cannot make one. The app reads that from /v1/push/config.
                continue
            if 'envelope' not in sent:
                sent['payload']['aps']['badge'] = badge
                try:
                    sent = {'envelope': self._push_relay.seal(route['public_key'], sent['payload'], notification,
                                                              sent['expires']), 'expires': sent['expires']}
                except Exception:
                    # The helper failed for this phone only: try it again later, and go on with the others.
                    if tries + 1 < TRIES:
                        self._push_later(30 * 2 ** tries, space, member, share, entry, device_id, tries + 1)
                    continue
            status, reason = self._push_relay.send(route, sent['envelope'], notification, collapse, sent['expires'])
            if status == 410 or (status == 400 and reason in ('BadDeviceToken', 'DeviceTokenNotForTopic')) or (
                    route and status == 401):
                # Apple or the relay no longer knows the phone. A registration that changed meanwhile stays.
                with self.transaction():
                    if self.db.execute('DELETE FROM push_devices WHERE device_id=? AND updated=?',
                                       (device_id, updated)).rowcount:
                        self.db.execute('DELETE FROM push_routes WHERE device_id=?', (device_id,))
            elif status in (0, 403, 429, 500, 503) and tries + 1 < TRIES:
                self._push_later(30 * 2 ** tries, space, member, share, entry, device_id, tries + 1, sent)
