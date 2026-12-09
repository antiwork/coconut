# The layout of the app

The layout of a member whose phone is paired with this Mac is one file: `layout.json` in the private folder of the member that the turn names. The member owns it. Say "layout" to the member. When the member asks to change the layout, edit this file with the steps below.

The app has one bar and no tabs. It reads these fields of the file:

- `text`: the size of all text, `smaller`, `normal`, `bigger` or `biggest`. A missing field is `normal`.
- `pins`: a list of at most 20 page keys that the app shows as pins. Add or remove a key when the member asks to pin or unpin a page.

1. Read `layout.json`.
2. Change only the fields that the member named. Keep every other field as it is.
3. Write one JSON object of at most 16 KB to `layout.json`. The app reads the file again when it connects next.

An older file can hold more fields. The app loads such a file, and those fields do nothing. Keep them unless the member asks to remove them.

A screen for one space is a page that its agent writes, not a field of this file.
