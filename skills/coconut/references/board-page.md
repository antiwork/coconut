# A board

A board is a dashboard with more to see: a grid of tiles with charts, a change beside each number, and lists of what waits. Use it for the screen that a member opens most, such as a tab. `dashboard-page.md` is the plain form: number tiles and one list.

## Save a board

`board.html`, beside this guide, is the whole page. It draws its data from the script `display-state`, as the plain dashboard does. The command needs `jq`.

```
jq -n --rawfile html skills/coconut/references/board.html '{
  key: "sales", title: "Sales", accent: "green",
  tiles: [
    {kind: "hero", label: "Sales · 30 days", value: "$38.2K", wash: true, tone: "good",
     delta: {text: "+4.1%", up: true, rise: true, label: "vs the 30 days before"},
     series: [["2026-11-01", 1180], ["2026-11-02", 1320], ["2026-11-03", 1275]], series_name: "This month"},
    {kind: "stat", half: true, label: "Orders", value: "412", note: "Yesterday: 14"},
    {kind: "stat", half: true, label: "Refunds", value: "3", tone: "bad"},
    {kind: "list", label: "Waiting", rows: [{title: "Answer the wholesale request", detail: "2 days", mark: "ring", urgent: true}],
     empty: {title: "Nothing waits", message: "New requests show here."}}
  ]
} as $data | {key: $data.key, title: $data.title, format: "html",
  content: ($html + "\n<script type=\"application/json\" id=\"display-state\">" + ($data | tojson | gsub("<"; "\\u003c")) + "</script>\n")}' > board-save.json
```

Save it with `coconut page save`, as `dashboard-page.md` shows. Each save replaces the page, so send all the data at each change.

## The data

`accent` is `green`, `blue` or `violet`. `tiles` is a list, in the order of the screen. A tile:

| Field | What it does |
|---|---|
| `kind` | `hero` (full width, a large number), `stat`, or `list` |
| `half` | Two such tiles share a row on a phone |
| `label`, `aside` | The name of the tile, and a short word at its right |
| `to` | A `coconut://` link that the tile opens at a tap (`pages.md`, Buttons) |
| `value`, `unit` | The number, as text, and a small unit after it |
| `delta` | `{text, up, rise, label}`: the change as a pill. `up` is whether it is good, `rise` is where the arrow points |
| `note`, `note_tone` | One line under the number; `good` or `bad` colors it |
| `tone`, `wash` | `good`, `bad`, `calm`, `alt` or `warm`: the color of the marks of the tile; `wash` lays the tone under the tile |
| `series`, `prev` | `[[day, value], ...]`: a line chart, and the window before it as a dashed line. `unit_of` is `"$"` (the default) or `""`. `series_name` and `prev_name` name the two lines |
| `bars` | `[{l, v, tone}]`: a bar for each entry. `tall` shows the labels, `counts` the value over each bar, `even` draws the past bars as strong as the last |
| `parts` | `[{name, value}]`: one bar split into its parts |
| `rows` | `[{title, detail, trail, mark, letter, urgent, late}]`: the rows of a list tile. `mark` is `ring` (a thing to do) or `face` (the square of an agent, with its `letter`) |
| `foot` | `[[label, value], ...]`: small figures at the foot of the tile |
| `empty` | `{title, message}`: shown while a list has no row |

## The board of a session

A board can be the display of one session of the agent (mote: `mote state display`, `mote state diff`). Then a script brings the numbers with no call of a model, and the session draws: a member writes "put the open orders first" in a chat, and the agent changes the display.

The display of such a session holds the board and its data:

| Key | Holds | Who writes it |
|---|---|---|
| `html` | The page: `board.html`, or a page that the session wrote itself | The session |
| `key`, `title`, `accent` | The page of the Library that shows the board | Set once |
| `tiles` | `{id: tile}` | The script writes its tiles; the session adds tiles of its own |
| `order` | `[id, ...]`: which tiles show, and where | The session. The script only adds a new id at the end |
| `edits` | `{id: {field: value}}`: what the session changes of a tile of the script. It stays over each refresh | The session |
| `hide` | `{id: true}` | The session |

`board.html` draws this form from a `state` message of a client of mote, and a script that saves the page sends the tiles as the list that shows: each id of `order` that is not in `hide`, with its `edits` laid over the tile.

A diff replaces a list whole, so `tiles` is an object, and a script changes one tile with a patch of that tile. A script never takes back `order`, `edits`, `hide` or `html`.

## Rules

1. The rules of `dashboard-page.md` hold, but for the count of the tiles: a board shows what one screen needs, and a phone shows two `half` tiles in a row.
2. A chart shows only numbers from a tool or a file. Do not fill a day that has no number.
3. A tile that the session adds with a number in it goes stale. Write such a tile only for words or a link, or add the number to the script.
4. Never write `<` into the data block as it is: the command above writes it as `\u003c`.
