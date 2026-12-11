# The layout of the app

The layout of a member whose phone is paired with this Mac is one file: `layout.json` in the private folder of the member that the turn names. The member owns it. Say "layout" to the member. When the member asks to change the layout, edit this file with the steps below.

The app opens on a tab bar with four tabs: Finance, Product, Support and Chat. The tabs are fixed. Finance, Product and Support each show the page of the Library with the key `grow`, `support` or `ship`. An agent writes that page (`pages.md`); a tab whose page is missing says so. To change what a tab shows, change its page, not this file. The app reads these fields of the file:

- `oneBar`: true shows the one bar, with no tab bar: Home and one field to ask one agent. False or missing shows the tabs. It counts only with `"version": 2` in the file: write both together. The member changes it with the switch One bar in Settings, and back with Show the tab bar in the plus menu of the bar.
- `text`: the size of all text, `smaller`, `normal`, `bigger` or `biggest`. A missing field is `normal`.
- `colors`: the color that the member gave a chat, an object from the id of a chat to one of `yellow`, `green`, `teal` or `blue`, such as `{"<chat id>": "blue"}`. The chat shows it in the lists and on its three dots. The member changes it with Color in the "..." of the chat. To remove a color, delete that key. The app shows no color for another name and keeps it in the file.
- `pins`: a list of at most 20 page keys that the app shows as pins. Add or remove a key when the member asks to pin or unpin a page.

The space has a file of its own: `layout.json` in the folder of the space, the folder of its agent (an agent shared with only that space). The service gives it to each phone member of the space with the member's layout. Only its `tabs` will count, as the page tabs of a member whose own file has none; that comes with a change of the app, and the app of today does not read it. Edit the space's file only when a member asks to change the tabs of the whole space.

1. Read `layout.json`.
2. Change only the fields that the member named. Keep every other field as it is.
3. Write one JSON object of at most 16 KB to `layout.json`. The app reads the file again when it connects next.

An older file can hold more fields. The app loads such a file, and those fields do nothing. Keep them unless the member asks to remove them.

A screen for one space is a page that its agent writes, not a field of this file.
