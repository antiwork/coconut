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
  agent ID that the room lists for the agent (TeamPhones._phone_room), as the Library of a full Mac shows a page of
  another Mac. `team_bots` lists the agents of the room. A page that the sync did not write yet has no entry and is not shown.
- A read holds the service lock for the share state, the page and its content, and reads the page again after the
  content, because an agent can edit its folder without the lock. A change answers 404.
- The list hides the keys of APP_PAGES (the Library of a full Mac hides them), and a read by key shows them.
"""
from __future__ import annotations

from .service_base import ServiceError, instant, now
from .team_pages import team_id
from .team_store import ACTIVE, APP_PAGES

NOT_FOUND = 'Page was not found.'
NOT_WRITTEN = 'A phone reads pages and does not change them.'


class TeamPhonePages:
    """The page routes of a phone member. TeamPhones.phone_request calls `_phone_pages`."""

    def _phone_scope(self, room: str) -> tuple[dict, dict, dict]:
        """The room, the agents that it sees (agent ID -> the agent as the Library lists it, with `share`, the entry of its
        `bot` entry), and the entry of each page (page ID -> entry ID). The caller holds the service lock, and keeps
        it while it reads the pages, so a share and a page are of one moment."""
        row = self.team_store.room(room)
        if row is None or row['state'] != ACTIVE:
            # A room that the relay removed or that is gone shows nothing, as TeamStore.library hides it.
            return {}, {}, {}
        names, records = self._phone_names(row), {found['id']: found for found in self._all('bots')}
        owner = self.team_store.last_name(room, row['member']) or ''
        by_bot = {agent: {'share': share, 'id': team_id(room, share), 'name': names[share],
                        'avatar': records[agent]['avatar'], 'color': records[agent]['color'],
                        'team': {'room': room, 'name': row['name']}, 'member': {'id': row['member'], 'name': owner}}
                  for agent, share in self.team_store.shares(room).items() if share in names and agent in records}
        return row, by_bot, self.team_store.page_entries(room)

    def _phone_shown(self, room: str, scope: tuple[dict, dict, dict], page: dict) -> dict | None:
        """One page record as the phone shows it, or None when the room does not show it. A record that cannot be
        read as a page is not shown, and it keeps the other pages."""
        row, by_bot, entries = scope
        try:
            ended = page.get('expires_at')
            if (page['bot_id'] not in by_bot or page.get('audience') != 'team' or page['id'] not in entries
                    or ended and instant(ended) <= instant(now())
                    or not isinstance(page['updated_at'], str) or not isinstance(page['key'], str)):
                return None
            return {name: value for name, value in page.items() if name not in ('audience', 'task_id')} | {
                'id': team_id(room, entries[page['id']]), 'bot_id': by_bot[page['bot_id']]['id'],
                'pinned': False, 'team': {'room': room, 'name': row['name']}}
        except (KeyError, TypeError, ValueError):
            return None

    def _phone_library(self, room: str) -> dict:
        """GET /v1/documents: the pages that the room shows to its phone members, newest first, and the agents of the
        room (also the author of a page that the list hides, TeamStore.library)."""
        with self.lock:
            scope = self._phone_scope(room)
            shown = [view for page in self._pages.all() if (view := self._phone_shown(room, scope, page))
                     and not view['key'].startswith(APP_PAGES)]
        shown.sort(key=lambda page: (page['updated_at'], page['id']), reverse=True)
        return {'documents': shown, 'team_bots': [{name: value for name, value in agent.items() if name != 'share'}
                                                   for agent in scope[1].values()]}

    def _phone_find(self, room: str, value: str) -> tuple[dict, str] | None:
        """The page that a team page ID or a key names (the newest with the key), as the phone shows it, with its
        content, or None. The share, the page and its content are read under one lock. A direct edit of the folder
        does not take the lock, so the page is read again after the content: a change gives None."""
        with self.lock:
            scope = self._phone_scope(room)
            found = [(view, page) for page in self._pages.all() if (view := self._phone_shown(room, scope, page))
                     and value in (view['id'], view['key'])]
            for view, page in sorted(found, key=lambda pair: pair[0]['updated_at'], reverse=True):
                content = self._pages.content(page)
                if content is not None and self._pages.get(page['id']) == page:
                    return view, content
        return None

    def _phone_pages(self, room: str, method: str, parts: list[str]) -> dict | str | None:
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
