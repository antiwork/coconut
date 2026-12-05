"""The pages of the agents of a team-only Mac for a phone member (team_phones.py), read only.

The routes have the paths and the answers that the app uses on a full Mac (Documents.documents, .document and
.document_page): `GET /v1/documents`, `GET /v1/documents/<id or key>` and `GET /v1/documents/<id>/page`.

- The rule: a phone member sees a page when the agent saved it with the audience "team", the same pages that the log
  gives to the other Macs of the team, and when the agent is shared with the room of the member (team_shares). A page
  that is private, or of an agent that the room does not see, is not listed, and its ID or key answers 404.
- The pages are the files of the agent (FilePages) or the rows (RowPages): the same `_pages` that the sync reads. This
  module keeps no table. An ended page is not shown.
- Each page is shown as a page of another Mac of the team (`team`), so the app offers no edit, pin or share for it.
  Its `bot_id` is the team bot ID that the room lists for the agent (TeamPhones._phone_room).
"""
from __future__ import annotations

from .documents import KEY, expired
from .service_base import ServiceError
from .team_pages import team_id

NOT_FOUND = 'Document was not found.'
NOT_WRITTEN = 'A phone reads pages and does not change them.'


class TeamPhonePages:
    """The page routes of a phone member. TeamPhones.phone_request calls `_phone_documents`."""

    def _phone_library(self, room: str) -> list[dict]:
        """The pages that the room shows to its phone members, newest first, each as a team page of the app."""
        with self.lock:
            row = self.team_store.room(room)
            names = self._phone_names(row) if row else {}
            by_bot = {bot: share for bot, share in self.team_store.shares(room).items() if share in names}
        current = self._now()
        shown = []
        # `_pages` takes the service lock where it needs it. A read here writes no file of a page that a person edited.
        for page in self._pages.all():
            if page['bot_id'] in by_bot and page.get('audience') == 'team' and not expired(page, current):
                shown.append({name: value for name, value in page.items() if name not in ('audience', 'task_id')}
                             | {'bot_id': team_id(room, by_bot[page['bot_id']]), 'pinned': False,
                                'team': {'room': room, 'name': row['name']}})
        shown.sort(key=lambda page: (page['updated_at'], page['id']), reverse=True)
        return shown

    def _phone_documents(self, room: str, method: str, parts: list[str]) -> dict | str | None:
        """The answer of a page route, or None for a route that is no page route. The HTML of a page is a text, and
        the other answers are objects."""
        if parts[:2] != ['v1', 'documents'] or not 2 <= len(parts) <= 4 or (len(parts) == 4 and parts[3] != 'page'):
            return None
        if method != 'GET':
            raise ServiceError(405, NOT_WRITTEN)
        if len(parts) == 2:
            return {'documents': self._phone_library(room), 'team_bots': []}
        pages = self._phone_library(room)
        page = next((found for found in pages if found['id'] == parts[2]), None)
        # A link `coconut://page/<key>` names the key: the newest page with it (Documents._keyed_document).
        if page is None and KEY.fullmatch(parts[2]):
            page = next((found for found in pages if found['key'] == parts[2]), None)
        if page is None:
            raise ServiceError(404, NOT_FOUND)
        with self.lock:
            document = self._pages.get(page['id'])
            content = self._pages.content(document) if document else None
        if content is None:
            raise ServiceError(404, NOT_FOUND)
        page = dict(page, content=content)
        if len(parts) == 3:
            return page
        from .page_index import page as page_html
        try:
            return page_html(page, content, None, app=True)
        except OSError:
            raise ServiceError(503, 'Coconut on your Mac is missing the files that show a page. Update Coconut.')
