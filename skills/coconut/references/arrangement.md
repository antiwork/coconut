# The arrangement of the app

The person's tabs and their settings are one file: `arrangement.json` in the folder of the Coconut agent. The person owns it. The app reads it and writes it whole. When the person asks to change the tabs or Inbox ("show my to-dos as a list"), the Coconut agent edits this file. In another chat, hand the request to Coconut with `coconut_message_bot`.

1. Read the file. When it is missing, the app shows its default: Grow, Support, Ship and Chat, and Grow opens first (their kinds stay `finance`, `support`, `product` and `chats`).
2. Change only the fields that the person named. Keep every other field as it is.
3. Write one JSON object of at most 16 KB. The app reads the file again when it connects next.

The fields:

- `version`: 1.
- `opens`: the tab that opens first: `finance`, `support`, `product`, `chats`, `inbox`, or `page:<key>` for a pinned page.
- `tabs`: the tabs in order, at most four. Search always comes last and is not in the list.
- Each tab has `name` (one or two short words, at most 10 characters, as Apple's own tab labels; a page's tab takes the first words of its title that fit, for example "Revenue" for "Revenue by category"), `symbol` (an SF Symbol name, for example `tray`) and `blocks`.
- `blocks` is a list of one block now. A block has `kind`: `finance`, `support`, `product`, `chats`, `inbox` or `page`. `pages` is no longer a tab: the Library opens from You and from the menu of an agent's chat, and the app skips an old `pages` tab.
- A `page` block has `page`: the key of a page of the Library, for example `spend`.
- An `inbox` block has `as` (`stack`: one card at a time, or `list`), `from` (`all`, or a list of agent names) and `later` (`end`).
- At least one tab stays. Grow, Support and Ship show the to-dos of their list, the figures and the badge of the Business pages; each kind other than `page` shows at most once, and at most two tabs are pages.

An example:

```json
{"version": 1, "opens": "finance", "tabs": [{"name": "Grow", "symbol": "dollarsign.circle", "blocks": [{"kind": "finance"}]}, {"name": "Support", "symbol": "lifepreserver", "blocks": [{"kind": "support"}]}, {"name": "Ship", "symbol": "hammer", "blocks": [{"kind": "product"}]}, {"name": "Chat", "symbol": "bubble.left", "blocks": [{"kind": "chats"}]}]}
```
