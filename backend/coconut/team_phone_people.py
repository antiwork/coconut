"""The people of the phones of this Mac: who a phone member is for the agent (team_phones.py).

A phone member is always an identity of its own: a member ID of this Mac, its own private folder and its own session
with each agent. Its name can be the name of a member of the log, for a person who moves from their own Mac to a phone
while that Mac is still in the space (team_phones.phone_pairing). Coconuts does not move the old direct chat. The agent
gets one note about it, in the first turn of the chat of the phone member with that agent.
"""
from __future__ import annotations

from .team_store import same_name

# The note of the first turn, for a phone member whose name a member of the log also has.
SAME_NAME = ('{name} writes from a phone that this Mac paired. A member with a Mac of their own has the same name. '
             'In Coconuts they are two members: this chat starts empty, and your direct chat with that member stays '
             'where it is. Do not assume that {name} here read what you wrote there.')


class TeamPhonePeople:
    """The part of Service that tells the agent about the identity of a phone member."""

    def _team_phone_members(self, space: str) -> list[dict]:
        """The phone members of the space in the shape of TeamStore.members, for the list of the people of the
        space (team_phones._phone_space). The caller holds the service lock."""
        if not self.team_phones:
            return []
        return [{'member': member, 'name': name, 'bot_only': False, 'direct': True, 'phone': True}
                for member, name in self.db.execute('SELECT member, name FROM team_phones WHERE room=?', (space,))]

    def _team_phone_of(self, space: str, member: str) -> str | None:
        """The member of the log that a phone member is linked to (`of`), or None. The caller holds the service lock."""
        row = self.team_phones and self.db.execute('SELECT of FROM team_phones WHERE room=? AND member=?',
                                                   (space, member)).fetchone()
        return row[0] if row else None

    def _team_person_note(self, space: str, member: str, share: str) -> str:
        """The note of SAME_NAME for the first turn of a direct chat of a phone member, else ''. The first turn is a
        turn of a chat with no message of the agent yet. The caller holds the service lock."""
        if not self.team_phones:
            return ''
        row = self.db.execute('SELECT name FROM team_phones WHERE room=? AND member=?', (space, member)).fetchone()
        if row is None or not any(same_name(other['name'], row[0]) for other in self.team_store.members(space)):
            return ''
        own = self.team_store.room(space)['member']
        if self.db.execute('SELECT 1 FROM team_directs WHERE room=? AND member=? AND bot=? AND writer=? LIMIT 1',
                           (space, member, share, own)).fetchone():
            return ''
        return '\n\n' + SAME_NAME.format(name=row[0])
