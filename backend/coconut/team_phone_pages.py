"""The pages of the agents of a team-only Mac for a phone member (team_phones.py), read only.

The routes have the paths and the answers that the app uses on a full Mac (Documents.documents, .document and
.document_page): `GET /v1/documents`, `GET /v1/documents/<id or key>` and `GET /v1/documents/<id>/page`.

- The rule: a phone member sees a page when the agent saved it with the audience "team", the same pages that the log
  gives to the other Macs of the team, and when the agent is shared with the room of the member (team_shares). A page
  that is private, or of an agent that the room does not see, is not listed, and its ID or key answers 404.
- The pages are the files of the agent (FilePages) or the rows (RowPages): the same `_pages` that the sync reads. This
  module keeps no table. An ended page is not shown.
- Each page is shown as a page of another Mac of the team (`team`), so the app offers no edit, pin or share for it.
  Its `id` is the team page ID of its `page` entry (`t-<room>-<entry>`, team_page_entries), and its `bot_id` the team
  bot ID that the room lists for the agent (TeamPhones._phone_room), as the Library of a full Mac shows a page of
  another Mac. `team_bots` lists those agents. A page that the sync did not write yet has no entry and is not shown.
- A read takes one record of the page and checks the room, the agent, the audience and the end on that record.
- The list hides the keys of APP_PAGES (the Library of a full Mac hides them), and a read by key shows them.
"""
from __future__ import annotations

from .documents import KEY
from .service_base import ServiceError, instant, now
from .team_pages import team_id, team_ids
from .team_store import APP_PAGES

NOT_FOUND = 'Document was not found.'
NOT_WRITTEN = 'A phone reads pages and does not change them.'


class TeamPhonePages:
    """The page routes of a phone member. TeamPhones.phone_request calls `_phone_documents`."""

    def _phone_scope(self, room: str) -> tuple[dict, dict, dict]:
        """The room, the agents that it sees (bot ID -> the agent as the Library lists it, with `share`, the entry of its
        `bot` entry), and the entry of each page (document ID -> entry ID)."""
        with self.lock:
            row = self.team_store.room(room)
            names = self._phone_names(row) if row else {}
            if row is None:
                return {}, {}, {}
            owner = self.db.execute('SELECT name FROM team_names WHERE room=? AND entry=?',
                                    (room, row['member'])).fetchone()
            by_bot, records = {}, {found['id']: found for found in self._all('bots')}
            for bot, share in self.team_store.shares(room).items():
                record = records.get(bot)
                if share in names and record:
                    by_bot[bot] = {'share': share, 'id': team_id(room, share), 'name': names[share],
                                   'avatar': record['avatar'], 'color': record['color'],
                                   'team': {'room': room, 'name': row['name']},
                                   'member': {'id': row['member'], 'name': owner[0] if owner else ''}}
            return row, by_bot, self.team_store.page_entries(room)

    def _phone_shown(self, room: str, scope: tuple[dict, dict, dict], page: dict) -> dict | None:
        """One page record as the phone shows it, or None when the room does not show it. A record that cannot be
        read as a page is not shown, and it keeps the other pages."""
        row, by_bot, entries = scope
        try:
            ended = page.get('expires_at')
            if (page['bot_id'] not in by_bot or page.get('audience') != 'team' or page['id'] not in entries
                    or ended and instant(ended) <= instant(now()) or not isinstance(page['updated_at'], str)):
                return None
            return {name: value for name, value in page.items() if name not in ('audience', 'task_id')} | {
                'id': team_id(room, entries[page['id']]), 'bot_id': by_bot[page['bot_id']]['id'],
                'pinned': False, 'team': {'room': room, 'name': row['name']}}
        except (KeyError, TypeError, ValueError):
            return None

    def _phone_library(self, room: str) -> dict:
        """GET /v1/documents: the pages that the room shows to its phone members, newest first, and their agents."""
        scope = self._phone_scope(room)
        # `_pages` takes the service lock where it needs it. A read here writes no file of a page that a person edited.
        shown = [view for page in self._pages.all() if (view := self._phone_shown(room, scope, page))
                 and not view['key'].startswith(APP_PAGES)]
        shown.sort(key=lambda page: (page['updated_at'], page['id']), reverse=True)
        used = {page['bot_id'] for page in shown}
        bots = [{name: value for name, value in bot.items() if name != 'share'} for bot in scope[1].values()
                if bot['id'] in used]
        return {'documents': shown, 'team_bots': bots}

    def _phone_find(self, room: str, value: str) -> tuple[dict, str] | None:
        """The page that an ID or a key names, as the phone shows it, with its content, or None. The ID is the team
        page ID. A key names the newest page with it. The page is read once, and a content of another version is
        none."""
        scope = self._phone_scope(room)
        ids = team_ids(value)
        if ids is not None:
            documents = [document for document, entry in scope[2].items() if ids[0] == room and entry == ids[1]]
        elif KEY.fullmatch(value):
            documents = [page['id'] for page in sorted((page for page in self._pages.all() if page.get('key') == value),
                                                       key=lambda page: str(page.get('updated_at')), reverse=True)]
        else:
            documents = []
        for document in documents:
            with self.lock:
                record = self._pages.get(document)
                view = record and self._phone_shown(room, scope, record)
                content = self._pages.content(record) if view else None
            if content is not None:
                return view, content
        return None

    def _phone_documents(self, room: str, method: str, parts: list[str]) -> dict | str | None:
        """The answer of a page route, or None for a route that is no page route. The HTML of a page is a text, and
        the other answers are objects."""
        if parts[:2] != ['v1', 'documents'] or not 2 <= len(parts) <= 4 or (len(parts) == 4 and parts[3] != 'page'):
            return None
        if method != 'GET':
            raise ServiceError(405, NOT_WRITTEN)
        if len(parts) == 2:
            return self._phone_library(room)
        found = self._phone_find(room, parts[2])
        if found is None:
            raise ServiceError(404, NOT_FOUND)
        page = dict(found[0], content=found[1])
        if len(parts) == 3:
            return page
        from .page_index import page as page_html
        try:
            return page_html(page, found[1], None, app=True)
        except OSError:
            raise ServiceError(503, 'Coconut on your Mac is missing the files that show a page. Update Coconut.')
