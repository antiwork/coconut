# The layout of the app

The person's tabs and their settings are their layout, one file: `layout.json` in the folder of the Coconut agent. The person owns it. Say "layout" to the person. The file was `arrangement.json` before: when `layout.json` is missing, read `arrangement.json` instead, and write `layout.json`. Never delete, move or change `arrangement.json`: an older Coconut still reads it. The app reads it and writes it whole. When the person asks to change the tabs or Inbox ("show my to-dos as a list", "add my Spend page as a tab"), the Coconut agent edits this file. In another chat, hand the request to Coconut with `coconut_message_bot`.

The person wants every part of the screen to be theirs to change, in the app and by asking Coconut (Sahil, 2026-12-02: "100% of the pixels on screen should be customizable"), with many small options that change for one person at once, as TikTok's flags do ("tons of flags and then things can be dynamically changed OTA easily and per user"). This file is each person's own, and the app reads it again at each connection, so a change here needs no release. It holds what can change today. A new option of a screen goes into this file and this list, with a default for a file that lacks it, so that Coconut can change it too.

1. Read `layout.json`, else `arrangement.json`. When both are missing, the app shows the default layout below.
2. Change only the fields that the person named. Keep every other field as it is. To start over, write the default whole.
3. Write one JSON object of at most 16 KB to `layout.json`, with `"version": 2`. The app reads the file again when it connects next.

The default layout (Sahil, 2026-12-04: "four tabs, no pages in the actual tab bar. I want Grow, Support, Ship and Chat as the 4"): Grow, Support, Ship and Chat. Grow opens first, the search sits under Chat's title, and Chat shows its chats in sections. Above the tab bar is the field that asks an agent.

```json
{"version": 2, "opens": "finance", "search": "chats", "tabs": [{"name": "Grow", "symbol": "chart.xyaxis.line", "blocks": [{"kind": "finance"}]}, {"name": "Support", "symbol": "lifepreserver.fill", "blocks": [{"kind": "support"}]}, {"name": "Ship", "symbol": "hammer.fill", "blocks": [{"kind": "product"}]}, {"name": "Chat", "symbol": "bubble.left.and.bubble.right.fill", "blocks": [{"kind": "chats", "sections": true}]}]}
```

A file of version 1 is from before 2026-12-04 (the starting layouts Manager and Maker, which are gone). The app shows the default for it and keeps only its `text`. Do not write version 1. When you change such a file, write the default with the person's change and `"version": 2`.

The fields:

- `version`: 2. The app ignores the tabs, `opens`, `search` and `oneBar` of a file with another version.
- `oneBar`: true shows the one bar, with no tab bar: Home, the pages and one field to ask one agent. False or missing shows the tabs. The person changes it with the switch One bar in You, and back with Show the tab bar in the plus menu of the bar. The tabs stay in the file.
- `text`: the text size, `smaller`, `bigger` or `biggest`. Missing is the normal size.
- `opens`: the tab that opens first: `finance`, `support`, `product`, `inbox`, `chats`, `pages`, or `page:<key>` for a pinned page.
- `search`: `tab`, the system search tab at the end of the bar (also when the field is missing), or `chats`, a search field under the title of the chats tab and no search tab. `chats` needs a chats tab.
- `tabs`: the tabs in order, at most four. The search tab comes last and is not in the list.
- Each tab has `name` (one or two short words, at most 10 characters, as Apple's own tab labels; a page's tab takes the first words of its title that fit, for example "Revenue" for "Revenue by category"), `symbol` (an SF Symbol name, for example `tray`) and `blocks`.
- `blocks` is a list of one block now. A block has `kind`: `finance` (Grow), `support` (Support), `product` (Ship), `inbox`, `chats`, `pages` or `page`. The code names `finance` and `product` stay from the earlier Swift app.
- `finance`, `support` and `product` are the pages of the business: the to-dos of that list (issues of antiwork/gumroad-private labelled `finance`, `support` or `product`), the figures of the Mac's reports, and what waits. Each one's badge counts its to-dos and its lines past their limit.
- A `chats` block has `sections`: true shows Working, Pinned, Unread and Chats under their titles, with the count of unread chats on the tab; false or missing shows one list, the main agent first.
- A `page` block has `page`: the key of a page of the Library, for example `spend`. It may have `owner`: the team whose page it is, by the team's name or its room ID. Without `owner` it is the person's own page. A tab whose page is not there never breaks: it says why in one line. A page of a team that the person is not in offers Remove tab. A page that Coconut makes from a guide (`spend`, `people`, `status`) offers Make this page, which asks Coconut for it. Any other offers Remove tab.
- An `inbox` block has `as` (`stack`: one card at a time, or `list`), `from` (`all`, or a list of agent names) and `later` (`end`).
- At least one tab stays. Each kind other than `page` shows at most once. Without a `pages` tab the Library opens from You and from the menu of an agent's chat.
