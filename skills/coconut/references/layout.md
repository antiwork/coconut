# The layout of the app

The person's layout is one file: `layout.json` in the folder of the Coconut agent. The person owns it. Say "layout" to the person. The file was `arrangement.json` before: when `layout.json` is missing, read `arrangement.json` instead, and write `layout.json`. Never delete, move or change `arrangement.json`: an older Coconut still reads it. When the person asks to change the layout, the Coconut agent edits this file. In another chat, hand the request to Coconut with `coconut_message_bot`.

In a chat with a member of a space whose phone is paired with this Mac, the layout of the member is `layout.json` in the private folder of the member that the turn names. Edit that file yourself with the steps below. That folder has no `arrangement.json`. Its file can also have `pins`: a list of at most 20 page keys that the app shows as pins. You may add or remove a key when the member asks to pin or unpin a page. A member with a Mac of their own keeps the layout on that Mac: tell the member to ask the Coconut agent there.

The app has one bar and no tabs. It reads one field of the file:

- `text`: the size of all text, `smaller`, `normal`, `bigger` or `biggest`. A missing field is `normal`.

1. Read `layout.json`, else `arrangement.json`.
2. Change only the fields that the person named. Keep every other field as it is.
3. Write one JSON object of at most 16 KB to `layout.json`. The app reads the file again when it connects next.

An older file can hold `version`, `preset`, `opens`, `search`, `tabs` and `oneBar`, also with the tab kinds `finance`, `support` and `product` of the business screens that left Coconut. The app loads such a file, and those fields do nothing. Keep them unless the person asks to remove them.

A screen for one space is a page that its agent writes, not a field of this file.
