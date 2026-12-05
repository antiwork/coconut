"""The display of a session of a harness, kept as a page of the Library.

A harness with a state of its own lets the agent set a display and change it with a diff (mote: `mote state display` and
`mote state diff`, README "State"). A display with `html` is a page: the client shows the HTML and sends it each change
of the state as the message `{"type": "state", "state": {...}, "patch": {...}}`. Coconut's client for a page is the
Library, so the runner gives each change of the display to the service (runner.py), and the service saves the page of the
display again (documents.show_display): the HTML as the agent wrote it, and after it the rest of the display as that
message. The agent writes the HTML once and then only the keys that change. The page follows the rules of every HTML page
(documents.page_problems).

`key` and `title` of the display name the page, as the arguments of coconut_save_document do, and `summary` and
`audience` are those arguments too. A display without `html`, such as a picture, is no page, and nothing is saved.
"""
from __future__ import annotations

import json

KEY = 'display'
TITLE = 'Display'
FIELDS = ('summary', 'audience')
DELIVERY = ('\n<script type="application/json" id="display-state">{state}</script>\n'
            '<script>addEventListener("DOMContentLoaded", () => {{ const display = JSON.parse(document.getElementById('
            '"display-state").textContent); postMessage({{ type: "state", state: {{ display }}, patch: {{ display }} }}, '
            '"*"); }});</script>\n')


def merge(target, patch):
    """A JSON merge patch (RFC 7396): a value replaces, None removes a key, a key that is absent stays."""
    if not isinstance(patch, dict):
        return patch
    merged = dict(target) if isinstance(target, dict) else {}
    for key, value in patch.items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = merge(merged.get(key), value)
    return merged


def page(display) -> dict | None:
    """The arguments of the save of the page of a display, or None for a display that is no page."""
    if not isinstance(display, dict) or not isinstance(display.get('html'), str) or not display['html'].strip():
        return None
    state = json.dumps({name: value for name, value in display.items() if name != 'html'}).replace('</', '<\\/')
    arguments = {'key': display.get('key', KEY), 'title': display.get('title', TITLE), 'format': 'html',
                 'content': display['html'] + DELIVERY.format(state=state)}
    arguments.update({name: display[name] for name in FIELDS if name in display})
    return arguments
