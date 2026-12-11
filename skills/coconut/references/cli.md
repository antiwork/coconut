# The `coconuts` command

The tool is in the app bundle: `/Applications/Coconut.app/Contents/Helpers/coconuts`, or the same path in `~/Applications`. Run it by its full path in a shell. `coconuts help` prints the list below. `coconuts help <command>` or `coconuts <command> --help` prints the forms of one command and one example.

Each command is one noun, then a verb, and the noun alone lists. The nouns are the words of the app: space, member, agent, chat, page, spend.

A word that is not a command, an unknown flag, or a wrong number of arguments prints one line on standard error and exits with 64. Nothing changes.

| Command | What it does |
|---|---|
| `coconuts status` | Prints the app version, the update settings, the last update check and error, and the state of the service, the relay, the agents and the spaces. |
| `coconuts status --json` | Prints the state of the service, the relay, the agents and the spaces as JSON. |
| `coconuts update` | Checks for a newer Coconut.app now and installs it. Returns when the install starts. A failure goes to standard error and exits with 1. See `references/updates.md`. |
| `coconuts update --wait` | Also waits up to 30 minutes for the end. Do not use it inside an agent turn. |
| `coconuts update --json` | Prints only the result as JSON: `outcome` (`up_to_date`, `installing`, `installed`, `failed`, `no_answer` or `timeout`), `version`, `before`, and `message`. |
| `coconuts settings [--json]` | Prints the update settings. With `--json`: `automatic_updates`. |
| `coconuts settings automatic-updates on` or `off` | Turns automatic updates on or off. |
| `coconuts settings phones on` or `off` | Lets the phones of the members pair with this Mac, or stops them. The service starts again. |
| `coconuts member invite <member> [<space>] [--of <member ID>] [--json]` | Makes a one-time pairing link for a phone of a member and shows it as a QR code. The person pastes the link on the pairing screen of the phone, or the camera reads the code. It needs the phones on. |
| `coconuts member pair <code> <member> [<space>] [--of <member ID>]` | Pairs the phone of a member that shows this code. It needs the phones on. See `references/pairing.md`. |
| `coconuts member [--json]` | Prints each phone member, with the member ID and the ID of each phone. |
| `coconuts member remove <phone ID or member ID>` | Removes one phone, or a member with all of its phones. |
| `coconuts space` | Prints the spaces of this Mac: the name, the state, the admin, the members, the agents, and the sync error. `--json` prints the answer of the service. |
| `coconuts space create <name> [--member-name <text>]` | Makes a space. This Mac is its admin. |
| `coconuts space join [--name <text>]` | Joins a space with the invite link on standard input. Never put the link in the command. |
| `coconuts agent new <name> [--home <path>]` | Declares an agent for its agent folder. |
| `coconuts agent add <agent> [--space <name or ID>]` | Adds an agent of this Mac to the space, by its name or its ID. |
| `coconuts agent remove <agent> [--space <name or ID>]` | Removes an agent of this Mac from the space. |
| `coconuts space leave --confirm <name of the space> [--space <name or ID>]` | Leaves the space. The name after `--confirm` chooses the space; `--space <ID>` is necessary only when two spaces have the same name. Without `--confirm`, it prints what a leave does and the exact command for each space, changes nothing, and exits with 0. |
| `coconuts chat [--space <name or ID>] [--json]` | Prints each group chat of the space: its name, its ID, its members and its agent. It needs the phones on. With `--json`, the answer of the service: `groups`, and `people` with each phone member. |
| `coconuts chat create <name> --creator <member> --with <member>[,<member>]... [--agent <name>] [--space <name or ID>] [--json]` | Makes a group chat of phone members, as the member after `--creator` would on the phone. A member is a member ID, or a name that only one phone member of the space has. Without `--agent`, the chat has no agent. A refusal prints the text of the service, and nothing changes. |
| `coconuts agent connect-chat <agent> [--confirm]` | Lets the agent answer each member of its spaces who writes to it. Without `--confirm`, it prints each change and changes nothing. |
| `coconuts agent disconnect-chat <agent>` | Takes away what `connect-chat` added. |
| `coconuts setup [--json] [--github]` | Prints where the set-up of this Mac stands and the next step. With `--json`, also the end of the set-up: `harness`, `key` (true or false, never the key), `signed_in`, `outside` (a program of the person's own answers for the agent), `model_by`, `skills`, `github` and `finish`. `--github` also asks `gh` who is signed in. See `references/set-up-a-mac.md`. |
| `coconuts setup space [--you <name>] [--space <name>] [--agent <name>] [--folder <path>]` | Makes the space of the person, with its agent and the folder of the agent. A second run is safe. |
| `coconuts skills list [--folder <agent folder>] [--json]` | Prints each skill that Coconuts ships, and whether the agent folder has it: `installed`, `missing`, `older` or `changed`. |
| `coconuts skills install [--folder <agent folder>] [--json]` | Copies the skills that Coconuts ships into `<agent folder>/skills`. It prints `copied`, `updated` or `kept` for each. It never replaces a skill that a person changed. |
| `coconuts agent status [--json]` | Prints the harness that runs the agents of this Mac, and for each harness whether it is installed and signed in. |
| `coconuts agent folder` | Writes the starter file that says who the agent is into the agent folder, when the file is not there. |
| `coconuts agent key --stdin` | Keeps the key of a model for the harness, read from standard input, in a file with mode 0600. Never give a key as an argument. Without `--stdin`, in a terminal, it asks for the key and does not show it. |
| `coconuts agent key --remove` | Removes that key. |
| `coconuts agent use <harness>` or `off` | Chooses the harness that runs the agents of this Mac (`mote` or `claude-code`), or turns the runner off. It starts the service again after the running turns. On a Mac where a program of the person's own answers for an agent, `agent use <harness>` and `agent key` change nothing and say so; only a person adds `--take-over`. |
| `coconuts github status [--folder <agent folder>] [--json]` | Prints the path of `gh`, the account that it is signed in as, and the repository of the work of the space. |
| `coconuts github use <owner>/<name> [--folder <agent folder>]` | Writes the repository of the work of the space into `github.json` of the agent folder. `--folder` can name only the folder of the agent of this Mac. |
| `coconuts usage record --agent <name or ID> ...` | Records the usage of one run that Coconuts did not get from the harness. See below. |
| `coconuts spend [--days <N>]` | Prints the spend of the agents of this Mac for the last N days (1 to 42, 7 by default) as JSON. See `references/spend-page.md`. |
| `coconuts page save --home <agent folder> --key <key> --title <title> [--format markdown\|html] [--summary <text>] --audience team --file <path or -> [--json]` | Saves a page of the Library. See below. |
| `coconuts page delete --home <agent folder> --key <key> [--json]` | Deletes the page of the key with all its versions. A key with no page changes nothing. |
| `coconuts version [--json]` | Prints the version of Coconut.app. With `--json`: `version` and `build`. |

`coconuts page read` exists, but the service refuses it: the service reads no page for an agent.

## Earlier names

Each earlier name still works, with the same words after it. The help does not list them. Use the new names.

| Earlier | Now |
|---|---|
| `coconut` | `coconuts` (two names of one tool) |
| `team`, `team create`, `team join`, `team leave` | `space`, `space create`, `space join`, `space leave` |
| `team new-agent`, `team add-agent`, `team remove-agent` | `agent new`, `agent add`, `agent remove` |
| `team connect-chat`, `team disconnect-chat` | `agent connect-chat`, `agent disconnect-chat` |
| `--team <name or ID>` | `--space <name or ID>` |
| `phones`, `phones remove <ID>` | `member`, `member remove <ID>` |
| `pair <code> <name>` | `member pair <code> <name>` |
| `pair-link <name>` | `member invite <name>` |
| `usage read` | `spend` |
| `settings team-phones on` or `off` | `settings phones on` or `off` |

`coconuts team` prints `Team:` as the first word of each space, as before. `coconuts space` prints `Space:`.

The app and its login items use these commands. Do not run them yourself:

- `coconuts install-source` installs the source that the app carries. The app runs it after each update.
- `coconuts service` runs the service. While the phones are on, the service runs the relay sidecar as its child.

## Usage of a helper run

The harness reports the usage of each turn to Coconuts. A run that a script of an agent starts is not in that report, so the Spend page misses it. At the end of such a run, the script records it with `coconuts usage record`:

- `--agent <name or ID> --harness <name> --model <ID> --input <N> --output <N> --cache-read <N> --cache-write <N> --started <Unix seconds> --ended <Unix seconds> --run <ID of the run>`. `--provider`, `--reasoning` and `--session` are optional.
- `--agent <name or ID> --from-mote-session <session .jsonl>` reads the numbers from the session file of that harness.

The command writes one row under the agent, priced as any turn, with the starter `system`. The same `--run` a second time changes nothing. Times are Unix seconds, not milliseconds. `coconuts space --json`, field `mac_bots`, lists the agents of this Mac. The report counts each run as one turn.

## Pages

An agent saves its pages with `coconuts page save`. The command reads the address and the token of the service itself and never prints the token, so never read the bridge file yourself.

- `--home` is the absolute path of your agent folder: the folder names the agent. It is the folder that the operator declared with `coconuts agent new --home`.
- `--file -` reads the content from standard input. `--format` is `markdown` when you do not give it.
- Each save needs `--audience team`.
- A save changes nothing only when the content, the title, the format and the summary are all equal. So give again the title and the summary that you want to keep.
- Check `--key` before each save: the same key replaces the page.

The rules of `references/pages.md` hold.

## JSON status

`coconuts status --json` prints these fields:

| Field | Values |
|---|---|
| `install` | The install folder. |
| `service` | `running`, `starting`, `stopped`, or `not_installed`. |
| `relay` | `connected`, `connecting`, `starting`, `offline`, `stopped`, or `not_installed`. |
| `helper` | True when the team helper of the app is there. |
| `bots` | The names of the agents of this Mac. |
| `team_chats` | The chat state of each agent. |
| `teams` | The spaces of this Mac. |
| `team_error` | Why the service gave no spaces. Only when `teams` is missing. |

## Setup and removal

- `Coconut.app --set-up` sets up Coconuts without a click. The install script opens the app with it. Coconut.app has no window: a person who opens it sees one alert, which offers **Set Up** on a Mac without Coconuts.
- `Uninstall Coconut.command` in the install folder removes Coconuts' data. Run it only when the person asks.
