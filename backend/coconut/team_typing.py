"""The typing sign of an agent in a direct chat (docs/team-log.md, "The Mac for a team only", rule 12).

While a turn of an agent runs, the Mac for a team only writes the typing sign of the agent as a `direct` entry that only the
person's Mac opens (BotTyping): `on` true when the turn starts in the gateway, again every AGAIN_SECONDS, and `on` false
at the end of the turn. The person's Mac reads it in TeamStore.accept and gives `typing` in each item of `bot_directs`.
A person types in a direct chat without a sign. A space has no Team chat since 2026-12-04, so no Mac writes a `typing`
entry. No log line of this module has a name.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading

from . import team_keys

log = logging.getLogger(__name__)

# A Mac for a team only writes the typing sign of an agent again this often while the turn runs. A reader shows an agent
# for TYPING_BOT_SECONDS (team_store.py) after each read, so the row does not go between two writes.
AGAIN_SECONDS = 20
# How often BotTyping looks whether the adapter of the gateway took the turn.
SHOWN_SECONDS = 0.2
# The label of the entry ID of the typing sign of an agent in a direct chat (direct_typing_entry).
DIRECT_TYPING_LABEL = b'coconut room direct typing'
# The writers that run for each relay entry of a typing sign: (service ID, space, agent, member). Two turns of one agent in
# two conversations of one member write the same entry, so only the last one that stops writes `on` false.
WRITERS: dict[tuple, int] = {}
WRITERS_LOCK = threading.Lock()


def direct_typing_entry(token: str, room: str, bot: str, member: str) -> str:
    """The entry ID of the typing sign of an agent of this Mac (the entry ID of its `bot` entry) in its direct chat with
    `member`. One entry for each space, agent and person, so the relay holds one small entry, also after a restart.
    The member token is the key of the HMAC, so another member cannot compute the ID and take it first."""
    message = DIRECT_TYPING_LABEL + bytes.fromhex(room) + bytes.fromhex(bot) + bytes.fromhex(member)
    return hmac.new(token.encode(), message, hashlib.sha256).hexdigest()[:32]


class TeamTyping:
    """The writes of the typing of an agent. Team mixes this class in."""

    def _team_direct_typing_write(self, space: dict, agent: str, member: str, agreement: str, on: bool) -> None:
        """Write the typing sign of the agent `agent` (the ID of its `bot` entry) in its direct chat with `member`: a `direct`
        entry that is not kept, with a box that only the Mac of `member` opens. `agreement` is the public agreement key
        of that member. The caller holds the lock of the space, and no lock of the service."""
        secrets = team_keys.read(self.root, space['room'])
        plaintext = json.dumps({'to': member, 'bot': agent, 'on': on}, separators=(',', ':')).encode()
        entry = direct_typing_entry(secrets['token'], space['room'], agent, member)
        box = self.team_helper.seal_direct(space['room'], entry, secrets['agreement_key'], space['member'], member,
                                           agreement, plaintext)
        self._team_write(space, entry, False, {'kind': 'direct', 'box': box})


class BotTyping:
    """The typing sign of one agent of a Mac for a team only for the person `direct` (a member ID) while one turn runs
    (team_turns.py), on a thread of its own, so a write never fails or delays the turn.

    The thread waits until the adapter of the gateway shows the turn (`started`). Then it writes `on` true, again every
    AGAIN_SECONDS, and `on` false after `stop`. A turn that ends before the adapter shows it writes nothing. A turn that
    gets a notice at once (no adapter) never starts this thread. A failed write gives one log line. Another turn of
    the agent for the same person writes the same entry, so `on` false waits until no writer of the entry runs
    (WRITERS)."""

    def __init__(self, service, room: str, bot: str, started, direct: str):
        self.service, self.room, self.bot, self.started, self.direct = service, room, bot, started, direct
        self.done = threading.Event()
        self.thread = threading.Thread(target=self.run, name='coconut-team-typing', daemon=True)

    def start(self) -> BotTyping:
        self.thread.start()
        return self

    def stop(self) -> None:
        self.done.set()

    def run(self) -> None:
        while not self.started():
            if self.done.wait(SHOWN_SECONDS):
                return
        self.count(1)
        wrote = False
        try:
            while True:
                wrote = self.write(True) or wrote
                if self.done.wait(AGAIN_SECONDS):
                    break
        finally:
            self.count(-1)
        if wrote:
            self.write(False)

    def count(self, step: int) -> int:
        """Add `step` to the writers of the entry of this sign, and give how many run."""
        key = (id(self.service), self.room, self.bot, self.direct)
        with WRITERS_LOCK:
            WRITERS[key] = WRITERS.get(key, 0) + step
            if not WRITERS[key]:
                del WRITERS[key]
            return WRITERS.get(key, 0)

    def write(self, on: bool) -> bool:
        """Write the sign while the agent still answers in the space and the person is in the member list. True when
        the relay took it."""
        service = self.service
        try:
            with service._team_space_lock(self.room):
                # A writer that started since holds the sign on. Under the space lock, its `on` true comes after this.
                if not on and self.count(0):
                    return False
                with service.lock:
                    space = service.team_store.room(self.room)
                    share = service._team_share(self.room, self.bot, None)
                    person = service.team_store.member(self.room, self.direct)
                if space is None or share is None or person is None:
                    return False
                service._team_direct_typing_write(space, share, self.direct, person['agreement'], on)
            return True
        except Exception as error:
            log.warning('coconut.team_turns room %s: the typing entry of the bot %s did not reach the relay (%s).',
                        self.room[:8], self.bot, type(error).__name__)
            return False
