"""The pages of the agents of this Mac for a phone member (team_phones.py), read only.

The routes have the paths and the answers that the app knows (Documents.documents, .document and .document_page): `GET /v1/documents`, `GET /v1/documents/<id or key>` and `GET /v1/documents/<id>/page`.

- The rule: a phone member sees a page when the agent saved it with the audience "team", the same pages that the log
  gives to the other Macs of the space, and when the agent is shared with the space of the member (team_shares). A page
  that is private, or of an agent that the space does not see, is not listed, and its ID or key answers 404.
- The pages are the files of the agent (FilePages) or the rows (RowPages): the same `_pages` that the sync reads. This
  module keeps no table. An ended page is not shown.
- Each page is shown as a page of another Mac of the space (`team`), so the app offers no edit or share for it.
  Its `id` is the space page ID of its `page` entry (`t-<room>-<entry>`, team_page_entries), and its `bot_id` the space
  agent ID that the space lists for the agent (TeamPhones._phone_space). `team_bots` lists the agents of the space. A page that the sync did not write yet has no entry and is not shown.
- A pin is of the member: `pins` of its `layout.json` (TeamPhoneFiles._phone_layout), a list of page keys that the member
  or an agent writes. `pinned` is true for a page whose key is in the list. A value that is no list, an item that is no
  text, a key that the list hides (APP_PAGES) and the items after MAX_PINS count as no pin, a key twice counts once,
  and a key of a page that the member no longer sees pins nothing. A page that the list hides cannot be pinned. `PATCH /v1/documents/<id>` with `{pinned}` (the route of
  Documents.pin_document) changes the list and writes the file with its other fields. That write drops the keys of the
  pages that the member no longer sees.
- A read holds the service lock for the share state, the page and its content, and reads the page again after the
  content, because an agent can edit its folder without the lock. A change answers 404.
- The list hides the keys of APP_PAGES, and a read by key shows them.
"""
from __future__ import annotations

from .service_base import ServiceError, instant, now
from .public_pages import public_url
from .team_pages import team_id
from .team_store import ACTIVE, APP_PAGES

NOT_FOUND = 'Page was not found.'
NOT_WRITTEN = 'A phone reads pages and does not change them.'
MAX_PINS = 20


def pins_of(layout) -> list[str]:
    """The page keys of `pins` of a layout file, as far as they are valid. A key that the list hides is no pin."""
    pins = layout.get('pins') if isinstance(layout, dict) else None
    if not isinstance(pins, list):
        return []
    keys = (key for key in pins if isinstance(key, str) and not key.startswith(APP_PAGES))
    return list(dict.fromkeys(keys))[:MAX_PINS]


class TeamPhonePages:
    """The page routes of a phone member. TeamPhones.phone_request calls `_phone_pages`."""

    def _phone_scope(self, space: str) -> tuple[dict, dict, dict]:
        """The space, the agents that it sees (agent ID -> the agent as the Library lists it, with `share`, the entry of its
        `bot` entry), and the entry of each page (page ID -> entry ID). The caller holds the service lock, and keeps
        it while it reads the pages, so a share and a page are of one moment."""
        row = self.team_store.room(space)
        if row is None or row['state'] != ACTIVE:
            # A space that the relay removed or that is gone shows nothing, as TeamStore.library hides it.
            return {}, {}, {}
        names, records = self._phone_names(row), {found['id']: found for found in self._all('bots')}
        owner = self.team_store.last_name(space, row['member']) or ''
        by_bot = {agent: {'share': share, 'id': team_id(space, share), 'name': names[share],
                        'avatar': records[agent]['avatar'], 'color': records[agent]['color'],
                        'team': {'room': space, 'name': row['name']}, 'member': {'id': row['member'], 'name': owner}}
                  for agent, share in self.team_store.shares(space).items() if share in names and agent in records}
        return row, by_bot, self.team_store.page_entries(space)

    def _phone_pins(self, member: str) -> list[str]:
        """The pins of the member (pins_of). A file that cannot be read pins nothing."""
        return pins_of(self._phone_layout(member, 'GET', {}, '').get('arrangement'))

    def _phone_shown(self, space: str, scope: tuple[dict, dict, dict], page: dict, pins=(), public=()) -> dict | None:
        """One page record as the phone shows it, or None when the space does not show it. A record that cannot be
        read as a page is not shown, and it keeps the other pages. `pins` are the keys of the pinned pages, and `public`
        the keys that a member made public (public_pages.py)."""
        row, by_bot, entries = scope
        try:
            ended = page.get('expires_at')
            if (page['bot_id'] not in by_bot or page.get('audience') != 'team' or page['id'] not in entries
                    or ended and instant(ended) <= instant(now())
                    or not isinstance(page['updated_at'], str) or not isinstance(page['key'], str)):
                return None
            return {name: value for name, value in page.items() if name not in ('audience', 'task_id')} | {
                'id': team_id(space, entries[page['id']]), 'bot_id': by_bot[page['bot_id']]['id'],
                'pinned': page['key'] in pins, 'team': {'room': space, 'name': row['name']},
                'public': page['key'] in public,
                'public_url': public_url(row['name'], page['key']) if page['key'] in public else None}
        except (KeyError, TypeError, ValueError):
            return None

    def _phone_library(self, space: str, member: str) -> dict:
        """GET /v1/documents: the pages that the space shows to its phone members, the pinned pages of the member first,
        then the newest, and the agents of the space (also the author of a page that the list hides, TeamStore.library)."""
        with self.lock:
            scope, pins = self._phone_scope(space), self._phone_pins(member)
            public = self._public_keys(space)
            shown = [view for page in self._pages.all() if (view := self._phone_shown(space, scope, page, pins, public))
                     and not view['key'].startswith(APP_PAGES)]
        shown.sort(key=lambda page: (page['pinned'], page['updated_at'], page['id']), reverse=True)
        from .page_index import kit_hash
        return {'documents': shown, 'kit': kit_hash(),
                'team_bots': [{name: value for name, value in agent.items() if name != 'share'}
                              for agent in scope[1].values()]}

    def _phone_find(self, space: str, member: str, value: str) -> tuple[dict, str] | None:
        """The page that a space page ID or a key names (the newest with the key), as the phone shows it, with its
        content, or None. The share, the page and its content are read under one lock. A direct edit of the folder
        does not take the lock, so the page is read again after the content: a change gives None."""
        with self.lock:
            scope, pins = self._phone_scope(space), self._phone_pins(member)
            public = self._public_keys(space)
            found = [(view, page) for page in self._pages.all()
                     if (view := self._phone_shown(space, scope, page, pins, public))
                     and value in (view['id'], view['key'])]
            for view, page in sorted(found, key=lambda pair: pair[0]['updated_at'], reverse=True):
                content = self._pages.content(page)
                if content is not None and self._pages.get(page['id']) == page:
                    return view, content
        return None

    def _phone_pin(self, space: str, member: str, value: str, data: dict) -> dict:
        """PATCH /v1/documents/<id> with `{pinned}`: pin the page for the member, or remove its pin, in the `pins` of
        its layout file. The answer is the page, as Documents.pin_document answers. The lock holds from the read of
        the file to its write; an agent that edits the file without the lock can still lose its edit."""
        from .arrangement import NAME
        pinned = data.get('pinned')
        if not isinstance(pinned, bool):
            raise ServiceError(400, 'pinned must be true or false.')
        with self.lock:
            found = self._phone_find(space, member, value)
            if found is None:
                raise ServiceError(404, NOT_FOUND)
            current = self._phone_layout(member, 'GET', {}, '')
            if 'error' in current:
                raise ServiceError(409, f'Coconuts could not read {NAME}: {current["error"]}')
            layout, key = current['arrangement'] or {}, found[0]['key']
            if pinned and key.startswith(APP_PAGES):
                raise ServiceError(409, 'This page is not in the list of pages, so it cannot be pinned.')
            scope = self._phone_scope(space)
            seen = {view['key'] for page in self._pages.all() if (view := self._phone_shown(space, scope, page))}
            pins = [pin for pin in pins_of(layout) if pin in seen and pin != key] + ([key] if pinned else [])
            if len(pins) > MAX_PINS:
                raise ServiceError(409, f'Unpin a page first: you can pin at most {MAX_PINS} pages.')
            self._phone_layout(member, 'PUT', {'arrangement': {**layout, 'pins': pins}}, '')
        return dict(found[0], pinned=pinned)

    def _phone_pages(self, space: str, member: str, method: str, parts: list[str], data: dict,
                     repeat: str = '') -> dict | str | None:
        """The answer of a page route, or None for a route that is no page route. The HTML of a page is a text, and
        the other answers are objects. A pin goes once for each Idempotency-Key (TeamPhones._phone_replay)."""
        if parts[:2] != ['v1', 'documents'] or not 2 <= len(parts) <= 4 or (len(parts) == 4 and parts[3] != 'page'):
            return None
        if method == 'PATCH' and len(parts) == 3 and 'public' in data:
            return self._phone_replay(member, repeat, method, '/'.join(parts), data,
                                      lambda: self._phone_set_public(space, member, parts[2], data))
        if method == 'PATCH' and len(parts) == 3:
            return self._phone_replay(member, repeat, method, '/'.join(parts), data,
                                      lambda: self._phone_pin(space, member, parts[2], data))
        if method != 'GET':
            raise ServiceError(405, NOT_WRITTEN)
        if len(parts) == 2:
            return self._phone_library(space, member)
        found = self._phone_find(space, member, parts[2])
        if found is None:
            raise ServiceError(404, NOT_FOUND)
        page = dict(found[0], content=found[1])
        if len(parts) == 3:
            return page
        from .page_index import page as page_html
        try:
            return page_html(page, found[1], None, app=True)
        except OSError:
            raise ServiceError(503, 'Coconuts on your Mac is missing the files that show a page. Update Coconuts.')
