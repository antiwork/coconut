"""Reactions on the messages of a direct chat with an agent (docs/team-log.md, "Reactions").

A person puts one of six emoji (team_store.REACTIONS) on a message. Each person has one reaction on a message.
`PUT /v1/team/rooms/<room>/directs/<chat>/messages/<id>/reaction` with `{emoji}` sets it (team_directs.py routes it).
An empty `emoji` takes the reaction back. The route sets a value, so a repeat is safe: the same emoji again writes
nothing. The app takes the reaction back when the person picks the same emoji again: it sends an empty `emoji`.

A reaction is a `direct` entry with a box, as a direct message, so the other members do not learn who talks with whom.
A Mac derives the entry ID from the message, so a change of the reaction is the next `rev` of the same entry. A
reaction changes no unread count and no read position, notifies nothing, and starts no turn of an agent. A Mac for a team
only has no person, so it answers 409. A phone member of such a Mac reacts in its own chat, and the row stays on that
Mac (TeamPhones._phone_react). A `reaction` entry of an older Mac, on a message of the Team chat, shows nowhere.
"""
from __future__ import annotations

import hashlib
import hmac
import json

from . import team_keys
from .team_messages import GONE_MESSAGE
from .team_store import REACTIONS, entry_id

# The label of the entry ID of a reaction (reaction_entry).
DIRECT_REACTION_LABEL = b'coconut room direct reaction'
CHOOSE = 'Choose one of these reactions: ' + ' '.join(REACTIONS) + '.'
# The answer of a Mac for a team only.
TEAM_ONLY = 'This Mac runs Coconut for a team only, so nobody reacts here.'


def reaction_entry(token: str, room: str, message: str) -> str:
    """The entry ID of the reaction of this Mac's person on a message: from the space and the entry ID of the message,
    so a change and a repeat write the same entry. The member token is the key of the HMAC, so another member cannot
    take the ID first."""
    return hmac.new(token.encode(), DIRECT_REACTION_LABEL + bytes.fromhex(room) + bytes.fromhex(message),
                    hashlib.sha256).hexdigest()[:32]


def reaction_emoji(value) -> str:
    """The emoji of a request: one of REACTIONS, or an empty text that takes the reaction back."""
    from .service_base import ServiceError
    if value != '' and value not in REACTIONS:
        raise ServiceError(400, CHOOSE)
    return value


class TeamReactions:
    """The routes of the reactions. Team mixes this class in."""

    def team_direct_react(self, room_id: str, chat: str, entry: str, data: dict) -> dict:
        """Set the reaction of this Mac's person on a message of a direct chat, and answer `{room, member, message}`,
        or `{room, bot, message}` for a chat with an agent. The box goes to the other member of the chat, so a write needs
        the rules of a direct message: a member or an agent that can no longer get one answers 409. The same emoji again
        writes nothing, also then."""
        from .service_base import ServiceError
        from .team import team_errors
        emoji = reaction_emoji(data.get('emoji'))
        member, agent = self._team_direct_chat(room_id, chat)
        if not entry_id(entry):
            raise ServiceError(404, GONE_MESSAGE)
        with team_errors(), self._team_space_lock(room_id):
            space = self._team_writable(room_id)
            with self.lock:
                if agent is not None:
                    member = self.team_store.bot_member(room_id, agent)
                row = self.team_store.direct(room_id, entry)
                if row is None or row['member'] != member or row['bot'] != agent:
                    raise ServiceError(404, GONE_MESSAGE)
                same = self.team_store.own_reaction(room_id, entry, space['member'], member, agent) == emoji
                agreement = None if same else self._team_direct_reachable(space, member, agent)
            if not same:
                plaintext = {'to': member, 'message': entry, 'emoji': emoji}
                if agent is not None:
                    plaintext['bot'] = agent
                secrets = team_keys.read(self.root, room_id)
                reaction_id = reaction_entry(secrets['token'], room_id, entry)
                box = self.team_helper.seal_direct(room_id, reaction_id, secrets['agreement_key'], space['member'], member,
                                                   agreement, json.dumps(plaintext, ensure_ascii=False,
                                                                         separators=(',', ':')).encode())
                self._team_write(space, reaction_id, False, {'kind': 'direct', 'box': box}, tries=2,
                                 reaction={'message': entry, 'emoji': emoji, 'peer': member, 'bot': agent})
        return self._team_direct_answer(room_id, member, agent, entry)
