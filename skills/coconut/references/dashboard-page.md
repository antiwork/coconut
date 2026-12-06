# A dashboard: a page that you show as a display

A dashboard is one screen of the work of a space: number tiles, then one list of what waits. Grow, Support and Ship are dashboards. You show a dashboard as the display of your session, and Coconut keeps it as a page of the Library that the person can pin. You write the page once and then send only what changed. This works on mote, which has a display. A harness with no display saves the same page: see "Save a dashboard when your harness has no display".

## Show a dashboard

`dashboard.html`, beside this guide, is the whole page. Do not change it and do not write your own. Set it as the display with the data of the dashboard:

```
mote state display "$(jq -n --rawfile html skills/coconut/references/dashboard.html '{
  html: $html, key: "grow", title: "Grow",
  tiles: {"1-gmv": {label: "GMV · 30 days", value: "$38.2M", note: "+4.1% vs the month before"},
          "2-revenue": {label: "Revenue · LTM", value: "$24.6M"}},
  alert: {title: "Risk reviews past SLA", count: 1},
  todos: {"1": {title: "Reconcile the November payout fees", detail: "You · Nov 30", urgent: true}}
}')"
```

`key` and `title` name the page, as in `coconut_save_document`. One session shows one dashboard, so each dashboard has its own chat.

## Save a dashboard when your harness has no display

The page draws its data from the script `display-state`. A saved page needs only `dashboard.html` and the data. The command needs `jq`. Its path of `dashboard.html` starts at the folder that holds `skills/`; use the path of the file beside this guide on your Mac. It writes the arguments of the save to `dashboard-save.json`. The data has the groups of the display, and `key` and `title` as well:

```
jq -n --rawfile html skills/coconut/references/dashboard.html '{
  key: "grow", title: "Grow",
  tiles: {"1-gmv": {label: "GMV · 30 days", value: "$38.2M", note: "+4.1% vs the month before"},
          "2-revenue": {label: "Revenue · LTM", value: "$24.6M"}},
  alert: {title: "Risk reviews past SLA", count: 1},
  todos: {"1": {title: "Reconcile the November payout fees", detail: "You · Nov 30", urgent: true}}
} as $data | {key: $data.key, title: $data.title, format: "html",
  content: ($html + "\n<script type=\"application/json\" id=\"display-state\">" + ($data | tojson | gsub("</"; "<\\/")) + "</script>\n")}' > dashboard-save.json
```

Save the page as `pages.md` says, with these arguments. Use `coconut_save_document`. An agent that Coconut does not run uses `coconut page save` (`references/cli.md`) and gives the content on standard input. `--home` is the absolute path of your agent folder. On a Mac for a team only, it is the folder that the operator declared with `coconut team new-agent --home`, and each save needs `--audience team`:

```
jq -r .content dashboard-save.json | coconut page save --home /path/of/your/agent/folder \
  --key "$(jq -r .key dashboard-save.json)" --title "$(jq -r .title dashboard-save.json)" \
  --format html --audience team --file -
```

Each save replaces the page, so send all the data at each change. A save with equal content writes nothing. The page takes the current `dashboard.html` at each save. A new template reaches a dashboard at its next save.

## Change a dashboard with a display

Send only the keys that changed. A key replaces its value, `null` removes it, and the rest stays:

```
mote state diff '{"tiles": {"1-gmv": {"value": "$38.4M"}}, "alert": {"count": 2}}'
mote state diff '{"todos": {"1": null, "2": {"title": "Send the Q4 tax summary to the accountant", "detail": "Gianfranco Piana · Nov 27"}}}'
```

Never send `html` again, and never send a whole group to change one entry.

## The data

Each group is an object with one key for each entry. The page shows the entries of a group in the order of their keys, so start a key with its place: `1-gmv`, `2-revenue`. An entry with `to` opens that `coconut://` link at a tap (`pages.md`, Buttons).

| Key | Entry | What the page shows |
|---|---|---|
| `tiles` | `label`, `value`, `note` (optional) | Tiles, two in a row. `value` is one number |
| `alert` | `title`, `count` | One red line, "title: count". Absent while `count` is 0 |
| `waiting` | `title`, `detail` (optional), `waited`, `late` (optional) | A row with how long it waited at its end, red when `late` |
| `needs` | `title`, `agent`, `letter`, `face` (optional) | A blocker of an agent, with the square of its letter |
| `todos` | `title`, `detail`, `urgent` (optional) | A row with a ring, red when `urgent` |
| `empty` | `title`, `message` | Shown while the list has no row |

`face` is the gray of the square: 0 light gray (the default), 1 dark gray, 2 mid gray, 3 ink. It has no other effect.

The list shows `alert`, then `waiting`, `needs` and `todos`.

## Rules

1. Rules 2 to 4 and 10 of `pages.md` hold: only numbers from a tool or a file, one format for each kind of number, plain words.
2. A tile holds a number and nothing else. At most six tiles.
3. Leave out a group that the dashboard does not have. Do not send an empty one.
4. Change the dashboard when its data changes, and say nothing in the chat about a change that the dashboard shows.
5. Write "No. 377", not a number sign: Coconut refuses a page whose text looks like a color value, and then the page keeps its last version.
6. A tile with no value yet shows an empty line, so never send one. Send the last value that exists, and write its day in `note`: "Yesterday: 82". Never invent a value. When no value exists, leave out the tile.
