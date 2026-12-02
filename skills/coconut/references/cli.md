# The `coconut` command

The tool is in the app bundle: `/Applications/Coconut.app/Contents/Helpers/coconut`, or the same path in `~/Applications`. Run it by its full path in a shell. On mote, Claude Code and Codex, a bare `coconut` is the command of the Coconut tools, not this one: it answers a command of this list with its full path. `coconut help` prints the list below. `coconut help <command>` or `coconut <command> --help` prints the forms of one command and one example.

A word that is not a command, an unknown flag, or a wrong number of arguments prints one line on standard error and exits with 64. Nothing changes.

| Command | What it does |
|---|---|
| `coconut status` | Prints the app version, the update settings, the last update check and error, and the state of the service, the relay, and Hermes. |
| `coconut status --json` | Prints the state of the service, the relay, and Hermes as JSON. |
| `coconut update` | Checks for a newer Coconut.app now and installs it. Returns when the install starts. A failure goes to standard error and exits with 1. See `references/updates.md`. |
| `coconut update --wait` | Also waits up to 30 minutes for the end. Do not use it inside an agent turn. |
| `coconut update --json` | Prints only the result as JSON: `outcome` (`up_to_date`, `installing`, `installed`, `failed`, `no_answer` or `timeout`), `version`, `before`, and `message`. |
| `coconut settings [--json]` | Prints the update settings. With `--json`: `automatic_updates`. |
| `coconut settings automatic-updates on` or `off` | Turns automatic updates on or off. |
| `coconut harness [--json]` | Prints the harness that runs the chats of every agent (`hermes`, `mote`, `claude-code` or `codex`), and the choices. With `--json`: `harness` and `choices`. |
| `coconut harness <name> [--json]` | Moves every agent to that harness. It refuses a harness whose command or model key is missing. It works while the service runs or is stopped, so `coconut harness hermes` is the way back when the chats fail. With `--json`: `harness` and `before`. |
| `coconut agent [--json]` | Prints the agents of this Mac: the name, the ID, the state (`active` or `deleted`), and the folder. With `--json`: also `stays`, `routines` and `waiting`. |
| `coconut agent delete <name or ID> [--json]` | Prints what a delete does: the folder, the routines that stop, and the work that waits. Changes nothing. Its last line is the command that deletes. |
| `coconut agent delete <name or ID> --confirm <name>` | Deletes the agent as Delete in the app does. The folder, the chats and the pages stay. The name after `--confirm` must be the exact name of the agent, or nothing changes. When two agents have the same name, the command asks for the ID. The Coconut agent and the projects stay. |
| `coconut agent restore <name or ID> [--json]` | Brings back a deleted agent. Restore in the app does the same. |
| `coconut pair` | Prints a one-time iPhone setup link. |
| `coconut pair <code>` | Pairs the iPhone that shows this code. See `references/pairing.md`. |
| `coconut team` | Prints the teams of this Mac: the name, the ID, the state, the admin, the members, the agents, and the sync error. `--json` prints the answer of the service. |
| `coconut team join [--name <text>]` | Joins a team with the invite link on standard input. Never put the link in the command. |
| `coconut team add-agent <agent> [--team <name or ID>]` | On a Mac for a team only: adds an agent of this Mac to the team, by its name or its ID. On a person's Mac it prints how to share a page in the Library. |
| `coconut team remove-agent <agent> [--team <name or ID>]` | On a Mac for a team only: removes an agent of this Mac from the team. On a person's Mac it prints how to share a page. |
| `coconut team leave --confirm <name of the team> [--team <name or ID>]` | Leaves the team. The name after `--confirm` chooses the team; `--team <ID>` is necessary only when two teams have the same name. Without `--confirm`, it prints what a leave does and the exact command for each team, changes nothing, and exits with 0. |
| `coconut usage record --agent <name or ID> --from-mote-session <file>` | Records the usage of one run that Coconut did not start, for example a helper `mote` that a script of the agent starts. See below. |
| `coconut version [--json]` | Prints the version of Coconut.app. With `--json`: `version` and `build`. |

The app and its login items use these commands. Do not run them yourself:

- `coconut install-source` installs the source that the app carries. The app runs it after each update.
- `coconut migrate` moves a service of the earlier LaunchAgents to the app's login items.
- `coconut service` and `coconut sidecar` run the service and the relay sidecar.

## Usage of a helper run

Coconut records the usage of each turn that it starts. A run that a script of an agent starts, such as a helper `mote`, is not in that record, so the Spend page misses it. At the end of such a run, the script runs `coconut usage record --agent <name> --from-mote-session <the session .jsonl>`. The command reads the model and the tokens from the session and its `.usage` file. It writes one row under the agent, priced as any turn. The run ID is the name of the session file and its number of model calls. So a second call changes nothing, and after a resume of the session only the new calls count. Times are Unix seconds, not milliseconds. Inside a turn of mail from another Mac, the command refuses. For another harness, give the numbers: `--harness`, `--model`, `--input`, `--output`, `--cache-read`, `--cache-write`, `--started`, `--ended` (Unix seconds) and `--run`. `coconut help usage` prints the forms. The report counts each run as one turn.

## JSON status

`coconut status --json` prints these fields:

| Field | Values |
|---|---|
| `install` | The install folder. |
| `service` | `running`, `starting`, `stopped`, or `not_installed`. |
| `relay` | `connected`, `connecting`, `starting`, `offline`, `stopped`, or `not_installed`. |
| `hermes` | `ok`, or the reason why Hermes cannot run, such as `missing` or `incompatible`. |
| `hermes_version` | The Hermes version, when known. |
| `hermes_reason` | The reason text when Hermes cannot run. |

## Setup and removal

- `Coconut.app --set-up` sets up Coconut without a click, as **Set Up Coconut** in the menu does. The install script opens the app with it.
- Setup adds `<install folder>/skills` to `skills.external_dirs` in each Hermes profile's `config.yaml`, so Hermes loads this skill. It also installs the `coconut` gateway platform. Coconut changes only these entries of the Hermes config. Each update and each start of the service set them again.
- If a Hermes profile does not list this skill, a restart of the Coconut service adds it. Do not restart the service inside an agent turn.
- `Uninstall Coconut.command` in the install folder removes Coconut's data and that `skills.external_dirs` entry. Hermes stays. Run it only when the person asks.
