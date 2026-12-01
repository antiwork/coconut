# The arrangement of the app

The person's tabs and their settings are one file: `arrangement.json` in the folder of the Coconut agent. The person owns it. The app reads it and writes it whole. When the person asks to change the tabs or Inbox ("show my to-dos as a list"), the Coconut agent edits this file. In another chat, hand the request to Coconut with `coconut_message_bot`.

1. Read the file. When it is missing, the app shows its default: Inbox, Chats and Pages, and Inbox opens first.
2. Change only the fields that the person named. Keep every other field as it is.
3. Write one JSON object of at most 16 KB. The app reads the file again when it connects next.

The fields:

- `version`: 1.
- `opens`: the tab that opens first: `inbox`, `chats`, `pages`, or `page:<key>` for a pinned page.
- `tabs`: the tabs in order, at most four. Search always comes last and is not in the list.
- Each tab has `name` (one or two short words, at most 10 characters, as Apple's own tab labels; a page's tab takes the first words of its title that fit, for example "Revenue" for "Revenue by category"), `symbol` (an SF Symbol name, for example `tray`) and `blocks`.
- `blocks` is a list of one block now. A block has `kind`: `inbox`, `chats`, `pages` or `page`.
- A `page` block has `page`: the key of a page of the Library, for example `spend`.
- An `inbox` block has `as` (`stack`: one card at a time, or `list`), `from` (`all`, or a list of agent names) and `later` (`end`).
- At least one tab stays. Each kind other than `page` shows at most once, and at most two tabs are pages.

An example:

```json
{"version": 1, "opens": "inbox", "tabs": [{"name": "Inbox", "symbol": "tray", "blocks": [{"kind": "inbox", "as": "list", "from": "all", "later": "end"}]}, {"name": "Chats", "symbol": "bubble.left", "blocks": [{"kind": "chats"}]}]}
```
