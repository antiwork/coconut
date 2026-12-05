# The layout of the app

The person's layout is one file: `layout.json` in the folder of the Coconut agent. The person owns it. Say "layout" to the person. The file was `arrangement.json` before: when `layout.json` is missing, read `arrangement.json` instead, and write `layout.json`. Never delete, move or change `arrangement.json`: an older Coconut still reads it. When the person asks to change the layout, the Coconut agent edits this file. In another chat, hand the request to Coconut with `coconut_message_bot`.

The app opens on a tab bar with four tabs: Grow, Support, Ship and Chat. The tabs are fixed. Grow, Support and Ship each show the page of the Library with the key `grow`, `support` or `ship`. An agent writes that page (`pages.md`); a tab whose page is missing says so. To change what a tab shows, change its page, not this file. The app reads two fields of the file:

- `oneBar`: true shows the one bar, with no tab bar: Home and one field to ask one agent. False or missing shows the tabs. It counts only with `"version": 2` in the file. The person changes it with the switch One bar in Settings, and back with Show the tab bar in the plus menu of the bar.
- `text`: the size of all text, `smaller`, `normal`, `bigger` or `biggest`. A missing field is `normal`.

1. Read `layout.json`, else `arrangement.json`.
2. Change only the fields that the person named. Keep every other field as it is.
3. Write one JSON object of at most 16 KB to `layout.json`. The app reads the file again when it connects next.

An older file can hold `"version": 1`, `preset`, `opens`, `search`, `tabs` and a `oneBar` from before 2026-12-04, also with the tab kinds `finance`, `support` and `product` of the business screens that left Coconut. The app loads such a file, and those fields do nothing. Keep them unless the person asks to remove them.

When you set `oneBar` in such a file, write `"version": 2` with it. A screen for one team is a page that its agent writes, not a field of this file.
