# The `coconut` command

The tool is in the app bundle: `/Applications/Coconut.app/Contents/Helpers/coconut`, or the same path in `~/Applications`. Run it by its full path in a shell. On mote, Claude Code and Codex, a bare `coconut` is the command of the Coconut tools, not this one: it answers a command of this list with its full path. `coconut help` prints the list below. `coconut help <command>` or `coconut <command> --help` prints the forms of one command and one example.

A word that is not a command, an unknown flag, or a wrong number of arguments prints one line on standard error and exits with 64. Nothing changes.

| Command | What it does |
|---|---|
| `coconut status` | Prints the app version, the update settings, the last update check and error, and the state of the service and the relay. |
| `coconut status --json` | Prints the state of the service and the relay as JSON. |
| `coconut update` | Checks for a newer Coconut.app now and installs it. Returns when the install starts. A failure goes to standard error and exits with 1. See `references/updates.md`. |
| `coconut update --wait` | Also waits up to 30 minutes for the end. Do not use it inside an agent turn. |
| `coconut update --json` | Prints only the result as JSON: `outcome` (`up_to_date`, `installing`, `installed`, `failed`, `no_answer` or `timeout`), `version`, `before`, and `message`. |
| `coconut settings [--json]` | Prints the update settings. With `--json`: `automatic_updates`. |
| `coconut settings automatic-updates on` or `off` | Turns automatic updates on or off. |
| `coconut harness [--json]` | Prints the harness that runs the chats of every agent (`mote`, `claude-code` or `codex`), and the choices. With `--json`: `harness` and `choices`. |
| `coconut harness <name> [--json]` | Moves every agent to that the harness. It refuses a harness whose command or model key is missing. It works while the service runs or is stopped. With `--json`: `harness` and `before`. |
| `coconut agent [--json]` | Prints the agents of this Mac: the name, the ID, the state (`active` or `deleted`), and the folder. With `--json`: also `stays`, `routines` and `waiting`. |
| `coconut agent delete <name or ID> [--json]` | Prints what a delete does: the folder, the routines that stop, and the work that waits. Changes nothing. Its last line is the command that deletes. |
| `coconut agent delete <name or ID> --confirm <name>` | Deletes the agent as Delete in the app does. The folder, the chats and the pages stay. The name after `--confirm` must be the exact name of the agent, or nothing changes. When two agents have the same name, the command asks for the ID. The Coconut agent and the projects stay. |
| `coconut agent restore <name or ID> [--json]` | Brings back a deleted agent. Restore in the app does the same. |
| `coconut pair` | Prints a one-time iPhone setup link. |
| `coconut pair <code>` | Pairs the iPhone that shows this code. See `references/pairing.md`. |
| `coconut team` | Prints the spaces of this Mac: the name, the ID, the state, the admin, the members, the agents, and the sync error. `--json` prints the answer of the service. |
| `coconut team join [--name <text>]` | Joins a space with the invite link on standard input. Never put the link in the command. |
| `coconut team add-agent <agent> [--team <name or ID>]` | On a Mac for a team only: adds an agent of this Mac to the space, by its name or its ID. On a person's Mac it prints how to share a page in the Library. |
| `coconut team remove-agent <agent> [--team <name or ID>]` | On a Mac for a team only: removes an agent of this Mac from the space. On a person's Mac it prints how to share a page. |
| `coconut team leave --confirm <name of the team> [--team <name or ID>]` | Leaves the space. The name after `--confirm` chooses the space; `--team <ID>` is necessary only when two spaces have the same name. Without `--confirm`, it prints what a leave does and the exact command for each space, changes nothing, and exits with 0. |
| `coconut usage record --agent <name or ID> --from-mote-session <file>` | Records the usage of one run that Coconut did not start, for example a helper `mote` that a script of the agent starts. See below. |
| `coconut usage read [--days <N>]` | Prints the spend of the agents of this Mac for the last N days (1 to 42, 7 by default) as JSON, the answer of `coconut_read_usage`. An agent that Coconut does not run reads it for a Spend page (`references/spend-page.md`). On a Mac where Coconut runs the agents, the command refuses inside a turn of mail from another Mac and after the end of its turn. |
| `coconut page save --home <agent folder> --key <key> --title <title> [--format markdown\|html] [--summary <text>] [--audience team] --file <path or -> [--json]` | Saves a page of the Library for an agent that Coconut does not run. See below. |
| `coconut page read --home <agent folder> [--key <key>]` | Prints the page of the key with its content and its `audience` as JSON, or the list of the pages. Not on a Mac for a team only. |
| `coconut page delete --home <agent folder> --key <key> [--json]` | Deletes the page of the key with all its versions. A key with no page changes nothing. |
| `coconut version [--json]` | Prints the version of Coconut.app. With `--json`: `version` and `build`. |

The app and its login items use these commands. Do not run them yourself:

- `coconut install-source` installs the source that the app carries. The app runs it after each update.
- `coconut migrate` moves a service of the earlier LaunchAgents to the app's login items. It opens Coconut.app and waits up to one minute for the service.
- `coconut service` and `coconut sidecar` run the service and the relay sidecar.

## Usage of a helper run

Coconut records the usage of each turn that it starts. A run that a script of an agent starts, such as a helper `mote`, is not in that record, so the Spend page misses it. At the end of such a run, the script runs `coconut usage record --agent <name> --from-mote-session <the session .jsonl>`. The command reads the model and the tokens from the session and its `.usage` file. It writes one row under the agent, priced as any turn, with the starter `system`. The run ID is the name of the session file and its number of model calls. So a second call changes nothing, and after a resume of the session only the new calls count. Times are Unix seconds, not milliseconds. On a Mac that runs Coconut for a team only, `--agent` names an agent of this Mac (`coconut team --json`, field `mac_bots`); the row is kept under that agent. Inside a turn of mail from another Mac, the command refuses. For another harness, give the numbers: `--harness`, `--model`, `--input`, `--output`, `--cache-read`, `--cache-write`, `--started`, `--ended` (Unix seconds) and `--run`. `coconut help usage` prints the forms. The report counts each run as one turn.

## Pages of an agent that Coconut does not run

An agent that a harness outside Coconut runs has no `coconut_save_document` tool. It saves its pages with `coconut page save`. The command reads the address and the token of the service itself and never prints the token, so never read the bridge file yourself. `--home` is the absolute path of your agent folder: the folder names the agent. On a person's Mac, it is the folder of your profile, and several agents can share one folder: the service then takes the oldest agent of that folder. On a Mac for a team only, it is the folder that the operator declared with `coconut team new-agent --home`. `--file -` reads the content from standard input. `--format` is `markdown` when you do not give it. The rules of `references/pages.md` hold. On a person's Mac, give no `--audience`: only the person shares a page. On a Mac for a team only, each save needs `--audience team`. A save changes nothing only when the content, the title, the format and the summary are all equal. So give again the title and the summary that you want to keep: a save without `--summary` removes the summary. Check `--key` before each save: the same key replaces the page.

## JSON status

`coconut status --json` prints these fields:

| Field | Values |
|---|---|
| `install` | The install folder. |
| `service` | `running`, `starting`, `stopped`, or `not_installed`. |
| `relay` | `connected`, `connecting`, `starting`, `offline`, `stopped`, or `not_installed`. |

## Setup and removal

- `Coconut.app --set-up` sets up Coconut without a click. The install script opens the app with it. Coconut.app has no window: a person who opens it sees one alert, which offers **Set Up** on a Mac without Coconut.
- `Uninstall Coconut.command` in the install folder removes Coconut's data. Run it only when the person asks.
