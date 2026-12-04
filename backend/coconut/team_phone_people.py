"""The people of the phones of a team-only Mac: who a phone member is for the agent (team_phones.py).

A phone member is always an identity of its own: a member ID of this Mac, its own private folder and its own session
with each agent. Its name can be the name of a member of the log, for a person who moves from their own Mac to a phone
while that Mac is still in the team (team_phones.phone_pairing). Coconut does not move the old direct chat. The agent
gets one note about it, in the first turn of the chat of the phone member with that agent.
"""
from __future__ import annotations

from .team_store import same_name

# The note of the first turn, for a phone member whose name a member of the log also has.
SAME_NAME = ('{name} writes from a phone that this Mac paired. A member with a Mac of their own has the same name. '
             'In Coconut they are two members: this chat starts empty, and your direct chat with that member stays '
             'where it is. Do not assume that {name} here read what you wrote there.')


class TeamPhonePeople:
    """The part of TeamOnlyService that tells the agent about the identity of a phone member."""

    def _team_person_note(self, room: str, member: str, share: str) -> str:
        """The note of SAME_NAME for the first turn of a direct chat of a phone member, else ''. The first turn is a
        turn of a chat with no message of the agent yet. The caller holds the service lock."""
        if not self.team_phones:
            return ''
        row = self.db.execute('SELECT name FROM team_phones WHERE room=? AND member=?', (room, member)).fetchone()
        if row is None or not any(same_name(other['name'], row[0]) for other in self.team_store.members(room)):
            return ''
        own = self.team_store.room(room)['member']
        if self.db.execute('SELECT 1 FROM team_directs WHERE room=? AND member=? AND bot=? AND writer=? LIMIT 1',
                           (room, member, share, own)).fetchone():
            return ''
        return '\n\n' + SAME_NAME.format(name=row[0])
