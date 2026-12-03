# Install Coconut and update it

The iPhone runs the native app. The Mac mini runs Coconut, Hermes, and the database.
The app reaches the Mac through Coconut's relay, end-to-end encrypted. The relay sees route IDs, timing, and sizes, never content. See [the relay transport](relay-transport.md).
The Mac needs no VPN and no open port: Coconut listens only on `127.0.0.1`, and a sidecar keeps an outgoing connection to the relay.
This Mac uses SSH to install and update the mini.

Source files stay in this local folder. These commands do not publish a GitHub repository.

## Prepare the Mac mini once

1. Sign into the Mac mini's macOS account.
2. Enable **Remote Login** in **System Settings → General → Sharing**.
3. Allow only the macOS account that will run Coconut.
4. Install Xcode Command Line Tools with `xcode-select --install` if they are absent.
5. Install Hermes with its [official installer](https://github.com/NousResearch/hermes-agent) in the same macOS account.
6. Enable **Prevent automatic sleeping when the display is off** in Energy settings.

SSH needs working key access from this development Mac, through any host name that reaches the mini.
After saving the mini configuration, open **Connect Mac mini.command** if SSH key access is not ready.
Enter the mini's password directly in Terminal. The command adds one Coconut-specific public key to the mini's `~/.ssh/authorized_keys`.
The private key stays in this project's `.runtime/ssh` folder. The command does not store the password.
The installer records the SSH host key inside this project's `.runtime/ssh` folder.
It refuses a changed host key. It does not change the global SSH configuration.

Apple documents [Remote Login](https://support.apple.com/guide/mac-help/allow-a-remote-computer-to-access-your-mac-mchlp1066/mac).

## Install from this Mac

Run these commands from the Coconut folder. Replace the example login with the mini's values.

```sh
python3 scripts/remote.py configure --ssh username@mini.local
python3 scripts/remote.py authorize
python3 scripts/remote.py doctor
python3 scripts/remote.py install --copy-model-access
```

The default destination is `~/Coconut` on the mini. Configuration accepts a different folder below the remote account's home.
The installer refuses an unrelated folder. It does not install Hermes. See [The Hermes that Coconut uses](#the-hermes-that-coconut-uses).

`--copy-model-access` transfers this Mac's model keys through SSH: the keys that Coconut saved, else the keys in the `.env` of the default Hermes profile. The receiver stores them with permissions `0600`, and its service moves them into Hermes at the restart.
Omit this flag to configure separate model access on the mini.

Model keys live in Hermes, as Hermes keeps them: each profile reads its provider keys from its own `.env`. At each start, update and setup, Coconut moves keys that it saved in `<data>/credentials.json` into the default profile's `.env`, then removes that file. It first claims the file with an atomic rename, so a file that arrives during the move waits for the next start. It also gives each named profile the provider keys of the default profile that the profile lacks, as `hermes_cli.profiles.backfill_profile_envs` does for a profile without a `.env`. A key that a profile already has stays. Coconut never prints a key. See `backend/coconut/model_keys.py`.
The source package never includes keys, agent data, logs, or builds.

The first installation starts a user LaunchAgent. It restarts Coconut after a process failure and starts after macOS account login.
It also installs the relay sidecar, the LaunchAgent `com.gumroad.coconut.tunnel`.
FileVault or a restart can require login before this service becomes available.

This command starts with a new database. It does not copy the development Mac's conversations or profiles.

Coconut automatically gives every agent the same Homebrew configuration path, including agents created after setup.
No shell changes or onboarding step are required. Hermes profiles and other tool settings remain separate.
New installations start with Homebrew’s default trust. Your approved package list is not bundled or copied to another person’s installation.
Existing trust lists require an explicit import; Coconut never merges private profile settings automatically.

## The Hermes that Coconut uses

Coconut runs on the Hermes that is installed in the Mac account. It does not install its own copy.
Each time the service starts, it looks for Hermes in this order:

1. `COCONUT_HERMES_PYTHON` and `COCONUT_HERMES_ROOT`, when you set them. An explicit setting is final.
2. The first `hermes` command on the service's `PATH`. Coconut follows its launcher scripts to the Hermes source folder.
3. `~/.hermes/hermes-agent`, where the official installer puts Hermes.

The official installer keeps the Python packages of Hermes in a dependency environment in the Hermes home, under `installs/<id>`. Its `facts.json` names the active environment, and Coconut runs Hermes with that environment's Python.
The Hermes home is `HERMES_HOME`. A LaunchAgent does not get the variables of your shell, so when the service has no `HERMES_HOME`, Coconut reads it from your login shell, for example from `~/.zprofile`. Without either, it uses `~/.hermes`.
Coconut starts each Hermes process with `HERMES_DISABLE_LAZY_INSTALLS=1`. Without this setting, Hermes would install a dependency environment for each Hermes home that an agent of an earlier release still uses.
An agent's worker also gets `HERMES_RUNTIME_DIR=<agent's Hermes home>/tools`. That is where the agent's terminal `hermes` installs tools such as the browser. Without this setting, the worker would read the tools of the Hermes home that owns the source folder. Agents do not share tools.
An agent's worker also gives the browser-harness daemons of `browser_exec` a private folder for their sockets: `BH_RUNTIME_DIR=/tmp/cbh-<random id>`, one for each worker process, removed when the worker stops. An AF_UNIX socket path has at most 103 bytes on macOS, which a folder in the agent's Hermes home exceeds. The daemon logs and the browser profiles stay where they were.
The login service notices a new Hermes by itself, for example after `hermes update`. Once a minute, it compares the Hermes that its next start would find with the Hermes that it runs on: the Python, the source folder, the checked-out commit, the installer's `facts.json`, and the installed packages. This comparison reads files only.
After a change, the service starts no new turn. It lets the running turns finish, for at most 10 minutes as during an update, then exits, and launchd starts it again. The new process runs the contract check against the new Hermes.
While the service waits, `GET /v1/setup` gives the reason "Coconut restarts for the new Hermes when the running turns finish." and `restarting: true`.

The service imports the Hermes modules that it uses, then runs its contract check against them.
It refuses a Hermes source folder that has a `.env` file, because every agent would get those keys. Hermes reads its keys from `~/.hermes/.env`. The check sends no model request and uses a temporary Hermes home.
The service then runs under the Python of that Hermes. It saves the result in `.runtime/host/hermes.json`.
A restart reuses a passed check while Hermes and the Coconut code stay the same. A failed check runs again at each start, so a restart is enough after you repair Hermes.

Without a usable Hermes, the service still starts, but it runs no agents.
The phone can pair and read `GET /v1/setup`, which says why. Every other route answers `503` with the code `hermes_unavailable`.
When you install or update Hermes, the service restarts by itself within a minute. After another repair, restart Coconut with `python3 scripts/host.py restart`.
A new Hermes that fails the check causes no second restart: each process compares against the Hermes that it started with.

An update changes Coconut only. It runs the contract check of the new code against the installed Hermes. It searches with the environment of the login service, so it checks the same Hermes as the service.
If that Hermes worked with the earlier version and fails with the new one, the update restores the earlier version.

The default model, approvals, and MCP servers in the phone's settings are those of your default Hermes profile. `hermes model` and `hermes config` change the same settings. Each other profile keeps its own settings.

Native Hermes owns login and credential refresh. Coconut does not copy OAuth tokens into agent profiles.

## The coconut skill for Hermes

Coconut ships a Hermes skill, `coconut`, in `skills/coconut` of the install folder. It tells Hermes how to update Coconut, pair an iPhone, and find the cause of a problem. Then the Hermes of the Telegram gateway or of the CLI can answer "update Coconut" or "why is Coconut offline".

Coconut adds `<install folder>/skills` to `skills.external_dirs` in the `config.yaml` of the default Hermes profile (`HERMES_HOME`, else `~/.hermes`), and of each profile in `<Hermes home>/profiles`. The agents are those profiles. `scripts/hermes_skills.py add` does this. It runs in `deploy.py` at each install, a first install and each update, and in `scripts/setup_coconut.py`. The service also runs the same edit at each start, in the background. A new agent profile gets the entry when Coconut creates it.
The edit uses the config reader and writer of Hermes, so comments and the other settings stay. A second run changes nothing. Coconut changes only its own entries: this skills folder and the `coconut` gateway platform below. Earlier versions changed the Hermes config only during setup. Now each update and each start set Coconut's own entries again, so an update keeps them current. A failed edit is a warning in the result of the update or in the service log. It never stops the update or the start.

An update replaces the skill files with the other source files. In an install, the skill files and folders are read-only, so `skill_manage` of Hermes cannot change them. The update makes the folders writable for its own changes, then read-only again.

The same step installs the `coconut` platform of the Hermes gateway in each of these profiles. It links `<Hermes home>/plugins/coconut` to `<install folder>/hermes_plugin/coconut`, adds `coconut` to `plugins.enabled`, and sets `gateway.platforms.coconut.enabled: true`. A plugin of another source with the name `coconut` stays, and the step reports it. The platform runs the chat turns of the harness `hermes`, and the turns that another harness lacks (`backend/coconut/runtimes.py`). See [the Hermes gateway](architecture.md#the-hermes-gateway). A gateway that already runs loads the platform after its next restart (`hermes gateway restart`).
Each update and each start set these entries again, as for the skills folder. Coconut owns the keys that it sets in `gateway.platforms.coconut`. The other keys of that block stay.
The uninstaller removes the link and both settings.

### Team commands of the coconut tool

A Mac with no person at it can join a team from a message, as `coconut pair <code>` pairs an iPhone. Hermes runs these commands of `Coconut.app/Contents/Helpers/coconut`:

| Command | What it does |
|---|---|
| `coconut team` | Prints the teams of this Mac: the name, the ID, the state, the admin, the members, the agents, and the sync error. `--json` prints the answer of the service. |
| `coconut team join [--name <text>]` | Joins a team with the invite link on standard input, in the form of the app (`coconut://team/<token>`) or its web form (`https://coconut.gumroad.com/i/<token>`). `--name` is the name of this Mac in the member list. Without it, the service uses "Member". |
| `coconut team new-agent <name> [--home <path>]` | On a team-only Mac: declares an agent for the Hermes home that it stands for. See [A Mac without a person](#a-mac-without-a-person). |
| `coconut team add-agent <agent> [--team <name or ID>]` | On a Mac for a team only: adds an agent of this Mac to the team. `<agent>` is the ID or the name of the agent. Case does not matter. On a person's Mac it prints how to share a page in the Library. |
| `coconut team remove-agent <agent> [--team <name or ID>]` | On a Mac for a team only: removes an agent of this Mac from the team. On a person's Mac it prints how to share a page. |
| `coconut team connect-chat <agent> [--confirm]` | On a team-only Mac: lets the agent answer in the team chat. Without `--confirm`, it prints each change in the Hermes home of the agent and changes nothing. See [Let the agent answer in the team chat](#let-the-agent-answer-in-the-team-chat). |
| `coconut team disconnect-chat <agent>` | Takes away what `connect-chat` added. |
| `coconut team leave --confirm <name of the team> [--team <name or ID>]` | Leaves the team, and deletes its copy and its keys on this Mac. The name after `--confirm` chooses the team; `--team <ID>` is necessary only when two teams of this Mac have the same name. Without `--confirm`, it prints what a leave does and the exact command for each team. |

- The invite link is a secret. The tool reads it only from standard input, and no output of the tool has it. In a terminal, the tool asks for the link and does not show it.
- When this Mac is in more than one team, a command for one team needs `--team`.
- A join that is done already prints "This Mac is already in this team." and exits with 0.
- Each error prints the text of the service and exits with a status that is not 0. A service that does not answer, a service without the team routes, and a Coconut without its team helper each print one line that says what to do.
- `COCONUT_INSTALL_DIR` points the tool at another install folder, for example the folder of a test service.

The tool calls the team routes of the service with the token of `<data>/gateway/bridge.json`. See [the team log](team-log.md#mac). A person makes a team and an invite on the Team screen of the app.

## GitHub access

Nobody connects GitHub in Coconut. The app uses the gh login of the Mac account, the one that `gh auth status` shows
in Terminal, and each agent uses the gh login of its terminal. Coconut only reads the login, with `gh auth token`. A Mac
without a gh login still shows the to-do lists, which Gumclaw shares with the team, but no GitHub notifications.

A Mac that connected GitHub in Coconut in an earlier version keeps that connection while it works. Coconut stores its
access and refresh tokens on the Mac with owner-only permissions and refreshes them before expiry.

Verify the account from an agent's terminal:

```sh
gh api user --jq .login
```

Agents must not run `gh auth login`, `gh auth logout`, or `gh auth setup-git`: those commands can change another
GitHub login on the Mac. Coconut changes no other GitHub login or Git config. Without a Coconut connection, existing
profile logins work as before. A Git rule that rewrites GitHub HTTPS URLs to SSH can still select the Mac account's
SSH key; remove that rule if Coconut must own all GitHub Git traffic.

## CLI login from chat

Agents use the Mac account's `CODEX_HOME`, `GH_CONFIG_DIR` and `XDG_*` folders, unless the profile's `.env` sets them.
Keep these variables unchanged during login and later commands. Do not replace `HOME`.
Claude Code uses one Mac account login for all agents.
Keep `CLAUDE_CONFIG_DIR` and `CLAUDE_SECURESTORAGE_CONFIG_DIR` unset so Claude Code and Hermes use the same native credential store.
Claude Code settings and session history also share this account scope. Hermes instructions, memory, and workspaces remain separate.
An update preserves old agent Claude directories. Coconut does not copy their tokens or settings into the account directory.
For interactive login, the agent starts a native Hermes terminal with `pty=true` and `background=true`.
The process remains available while you authorize from your phone.
The agent checks a fresh authenticated request before it reports a successful connection.
The Mac account's Keychain must permit access. See [native credential storage](https://code.claude.com/docs/en/authentication#credential-management).

## Pair the iPhone

Install the signed iPhone app before pairing. See [the iPhone setup](iphone-install.md).

1. Open **Pair iPhone.command** on this Mac.
2. Open Coconut on the iPhone. A new installation opens onboarding. Otherwise, open Settings and tap **Pair a new Mac**.
3. Tap **Need help?**, then **Scan the QR code**.
4. Scan the QR displayed on this Mac.
5. Check the Mac name, then tap **Pair**.

The QR holds a `coconut://pair` link with the relay route, the Mac's public key, and a one-time secret. It does not contain a model key or device token.
The secret works once, for ten minutes. If it expires, open the launcher again.
If no mini configuration exists, the launcher pairs with this development Mac instead.

### Pair through Hermes

A person who already uses Hermes can pair without this repository and without touching the Mac. Onboarding on the iPhone is one screen. It shows one message to send to the Hermes agent, for example in a Telegram chat with the Telegram bot of your Hermes:

```
curl -fsSL https://coconut-updates.gumroad.workers.dev/install | bash -s <code>
```

1. The iPhone makes a one-time pairing code and a rendezvous box on the relay. The message holds the code.
2. The script (`updates/install.sh`) installs the newest notarized Coconut.app, after it checks the code signature, the team ID and Gatekeeper.
3. The script opens the app, which sets up Coconut, and waits for the service and the relay.
4. The script runs `coconut pair <code>`. The Mac seals a new setup for the iPhone in the rendezvous box.
5. The iPhone opens the setup and pairs by itself.

The code works once, for 10 minutes, and only for the iPhone that made it. Telegram does not encrypt a chat with a Telegram bot end to end, so the code passes through Telegram's servers. After the iPhone pairs, the code is useless. `docs/relay-transport.md`, "Pairing code from the iPhone", describes the protocol.

**Need help?** on the screen shows the download link of Coconut.app, for a Hermes that cannot run commands. The person installs the app by hand, chooses **Pair iPhone** in its menu, and scans the QR code. Settings has **Pair a new Mac**, which opens the same screen.

A developer with a checkout of this repository runs `python3 ~/Coconut/scripts/setup_coconut.py` instead. The command does these steps:

1. It checks for macOS and Xcode Command Line Tools. Coconut.app needs macOS 15 or later. A Mac on macOS 14 gets the last build for macOS 14.
2. It finds and checks the Hermes that the person already uses, as the service does at each start. See [The Hermes that Coconut uses](#the-hermes-that-coconut-uses). It does not install its own copy. If Hermes is missing or does not pass the check, it stops and says why.
3. It adds the `coconut` skill to the Hermes profiles. See [The coconut skill for Hermes](#the-coconut-skill-for-hermes). A failure here does not stop the setup.
4. It prepares notification encryption with `push.py --rebuild`.
5. It installs Coconut.app when it is missing. It downloads the newest build from the update feed. It accepts the app only when `codesign` and Gatekeeper accept it. The app goes in `/Applications`, or in `~/Applications` when `/Applications` is not writable.
6. It makes the app run this checkout (the preference `InstallDirectory` of `com.gumroad.coconut.mac`). It keeps the Hermes settings `COCONUT_HERMES_PYTHON`, `COCONUT_HERMES_ROOT` and `HERMES_HOME` of the shell or of the earlier LaunchAgent in the preference `ServiceEnvironment`. If the app ran another folder, that service finishes its running turns, and the login items start again with this checkout.
7. It moves a service of the earlier LaunchAgents to the app with `host.py migrate-to-app`. The running agent turns finish first. The data stays in place.
8. It opens the app. The app registers its login items (the app itself, the service and the relay), and Coconut and its menu bar app start again after a restart. The command waits for the local health check.
9. It registers the relay route with the sidecar of the app, and restarts the relay login item.
10. It runs `python3 scripts/pairing.py --share`. It prints the setup link and the path of a QR image that holds the same link last.

Each failed check prints what to do. You can run the command again at any time. It skips the steps that are complete, and it prints a new setup link.
A later run uses the saved Hermes settings where the shell has none. `--reset-hermes-settings` forgets them. When the saved settings change, the service finishes its running turns and starts again with them.

Sparkle updates Coconut.app by itself. The source in this checkout stays yours: update it with `git pull`, then run `python3 scripts/host.py restart` while no agent works. The restart stops running agent turns at once.
The menu bar icon shows the state of the service, the relay and Hermes. **Pair iPhone…** shows a new setup link and its QR code.
A Hermes agent can print a link without the Command Line Tools: `/Applications/Coconut.app/Contents/Helpers/coconut pair`.

If the iPhone already has a pairing, Coconut asks before a link replaces it.

## A Mac without a person

Use this when a Mac runs a Hermes agent and nobody sits at it, and you want its agent to publish pages for your team or to answer in the team chat. The Mac gets the normal Coconut.app in team-only mode, with the same updates as any other Mac. Coconut pairs no phone, and it changes the Hermes of this Mac only when you run `coconut team connect-chat --confirm`.

You work in a terminal on that Mac, for example over SSH. In the steps, `coconut` is `/Applications/Coconut.app/Contents/Helpers/coconut`.

### Before you start

- Install the Python of Homebrew: `brew install python`. Coconut does not use the Python of Hermes.
- For the team chat, use Hermes 0.22.4 or later. It is the oldest Hermes that Coconut supports (`backend/coconut/hermes_versions.json`).
- Ask a member of the team for an invite link. Each member makes one with Invite in the team chat of the app.

### Install

1. Download Coconut.app from `https://coconut-updates.gumroad.workers.dev/mac/download`, unzip it, and move it to `/Applications`.
2. Run `open -g /Applications/Coconut.app --args --set-up --team-only`.
3. Wait one or two minutes. Then run `coconut status`. Expect `Mode: team only` and `Service: running (/Users/<you>/Coconut)`.

If macOS asks to allow Coconut in Login Items, allow it in System Settings → General → Login Items. If Coconut already runs on this Mac, the set-up does nothing: `open` gives no arguments to an app that runs. To see why, stop the app first with `pkill -x Coconut`, then run step 2 again. If the Mac has a full Coconut install, the set-up then changes nothing, and `coconut status` shows the reason as `Last update error:`.

### Join a team and add an agent

1. Run `coconut team join --name "Reporter Mac"`, then paste the invite link when the command asks for it. An agent pipes the link to the command instead. The link comes as a `coconut://team/<token>` link or as its web form, `https://coconut.gumroad.com/i/<token>`: on an iPhone, tapping that link opens Coconut on the join sheet. Expect `This Mac joined the team Example Team.`
2. Run `coconut team new-agent Reporter --home ~/.hermes`. Give the Hermes home of your agent.
3. Run `coconut team add-agent Reporter --team "Example Team"`.

### Publish a page

Your agent sends the page to the service on this Mac. The page must name the team as its audience (`"audience": "team"`):

```python
import json, pathlib, urllib.request
bridge = json.loads(pathlib.Path('~/Coconut/.runtime/host/gateway/bridge.json').expanduser().read_text())
page = {'home': str(pathlib.Path('~/.hermes').expanduser()), 'audience': 'team', 'key': 'weekly-report',
        'title': 'Weekly report', 'format': 'markdown', 'content': '3 tasks are open.'}
request = urllib.request.Request(bridge['url'] + '/v1/gateway/document', data=json.dumps(page).encode(),
                                 headers={'Authorization': 'Bearer ' + bridge['token'],
                                          'Content-Type': 'application/json'})
print(urllib.request.urlopen(request).read().decode())
```

The other Macs of the team show the page in their Library within a minute.

#### Delete a page

Your agent deletes a page with the same route and the method `DELETE`. The request names the home and the key. It needs no audience:

```python
import json, pathlib, urllib.request
bridge = json.loads(pathlib.Path('~/Coconut/.runtime/host/gateway/bridge.json').expanduser().read_text())
page = {'home': str(pathlib.Path('~/.hermes').expanduser()), 'key': 'weekly-report'}
request = urllib.request.Request(bridge['url'] + '/v1/gateway/document', data=json.dumps(page).encode(),
                                 headers={'Authorization': 'Bearer ' + bridge['token'],
                                          'Content-Type': 'application/json'}, method='DELETE')
print(urllib.request.urlopen(request).read().decode())
```

The answer is one of two:

- `{"status": "deleted", "key": "weekly-report"}`: the service removes the page with all its versions.
- `{"status": "absent", "key": "weekly-report"}`: the agent of this home has no page with this key. The service changes nothing. A delete is safe to repeat.

The other Macs of the team drop the page from their Library within a minute. This route is the way to delete a page. Do not edit the store of the service by hand.

### Check that it works

Run `coconut status`. Expect:

```
Mode: team only
Service: running (/Users/<you>/Coconut)
Agents: Reporter
Team chat of Reporter: off. To turn it on, run: coconut team connect-chat Reporter
Team: Example Team (active): 3 members, 2 agents, connected
```

A line that needs an action says what to run, for example `Teams: none. To join one, pipe an invite link to: coconut team join`.

### Let the agent answer in the team chat

Each member of the teams of the agent can then name the agent in the team chat, and the agent answers in the chat. It is one command for each agent, and you run it. Coconut never does this by itself, and it never starts, stops or restarts your Hermes gateway.

1. Run `coconut team connect-chat Reporter`. It changes nothing yet. It prints each change in the Hermes home of the agent:
   - a link `plugins/coconut` to the Coconut plugin,
   - `coconut` in `plugins.enabled` of `config.yaml`,
   - in `gateway.platforms.coconut` of `config.yaml`: `enabled: true`, `extra.mode: team` and `extra.bridge` (the address file of the Coconut service).
2. Read the changes. Then run `coconut team connect-chat Reporter --confirm`. Expect `The team chat of Reporter is connected.` The command writes with the writer of Hermes, so each comment, the order of the keys and the layout of what it does not change stay as they are. Hermes keeps its own copy of `config.yaml` in `backups/config`.
3. Restart the Hermes gateway of that Hermes home yourself, for example with `hermes gateway restart`. The gateway loads the plugin at its start.
4. Run `coconut status`. Expect `Team chat of Reporter: on. Hermes takes the messages.` (with mote, see [Run the team chat on mote](#run-the-team-chat-on-mote)). If the line says that Hermes does not take the messages, the gateway did not load the plugin: restart it, then look at its log. If the line names a path, the Hermes home misses a part of the team chat (the link `plugins/coconut`, the plugin behind it, or the entries in `config.yaml`), and the line gives the command that repairs it. If the line says `on, but this Hermes is too old for it (it lacks trusted_inbound)`, the gateway loaded the plugin, but this Hermes cannot run the team chat. Each message that names the agent then gets the notice "Hermes on this Mac needs an update, so I cannot answer." Update Hermes to 0.22.4 or later, for example with `hermes update`, then restart the Hermes gateway of the agent and run `coconut status` again. Hermes skips a plugin folder without its plugin and writes no log line about it, so a restart alone does not help there. The status does not parse `config.yaml`: after an edit with a YAML fault, it shows the fault only when the gateway restarts and no longer takes the messages.

#### Run the team chat on mote

The team chat can run without the Hermes gateway: `coconut harness mote` gives each turn of the team chat to `mote --json`, which the Coconut service starts for each turn. Coconut uses the mote home as it is and builds no file in it (no `SOUL.md`, no skill): for the agent of the default Hermes home (`~/.hermes`) that home is `~/.mote`, the home that mote takes without `MOTE_HOME`. Another agent needs its home in `harness_home` of its record (`PATCH /v1/team/bots/<agent>` with `{"harness_home": "/path/to/home"}`); without one, its chat stays on Hermes. Coconut writes only `coconut-sessions.json` there, the mote session of each chat: keep it out of git if the home is a repository.

1. Put the model key of the mote home in `<data folder>/mote/mote.env`, for example `ANTHROPIC_API_KEY=...`, and each variable that a model in its `config.json` names. The service runs as a login item and does not read the `.env` of the home for its model.
2. Run `coconut harness mote`. The next turn of each chat runs on mote.
3. Restart Coconut, so the runner polls the home at once (a running service starts it at the next message). Run `coconut status`. Expect `Team chat of Reporter: on. mote takes the messages.`

The turn gives mote the rules of the chat, the context and the sender as text. `coconut_ask` and `coconut_close_card` are the shell command `coconut` for mote. A Markdown image in the answer stays text. `coconut harness hermes` is the way back; the Hermes gateway then takes the messages again.

When only another profile of a gateway with several profiles has the team chat, Hermes logs `Skipping invalid ... 'coconut' is not a valid Platform` at each start for the sessions of that chat. The line is expected, and the chat works.

The agent uses the tools that the Hermes config gives to the channel `coconut`. Each member of its teams can make it use them. To limit them, set `platform_toolsets.coconut` in `config.yaml` of the Hermes home, for example `platform_toolsets: {coconut: [web]}`, then restart the gateway. The agent cannot get an approval for a command in the team chat: Coconut denies each approval.

To take it back:

1. Run `coconut team disconnect-chat Reporter`. It removes exactly what `connect-chat` added. Keys that you added to `gateway.platforms.coconut` stay, and a later `connect-chat` takes them as they are. A list `plugins.enabled` that only Coconut had stays as an empty list.
2. Restart the Hermes gateway of that Hermes home yourself.

An agent whose Hermes home has the team chat cannot be removed, and Coconut cannot be removed from the Mac: first run `coconut team disconnect-chat` for each agent. When a step of `connect-chat` or `disconnect-chat` fails, for example because Coconut finds no Hermes, `coconut status` shows `Team chat of Reporter: not finished.` with both commands. Each command is safe to run again, and a second run finishes the job. Two commands for the same agent do not run at the same time: the second one waits up to 10 seconds, then says that another command for this agent runs and changes nothing. A `connect-chat` that refuses a Hermes home, for example one with another plugin in `plugins/coconut`, changes nothing and leaves no guard. `disconnect-chat` clears the guard only when each part of Coconut is gone or proved absent: the link, `coconut` in `plugins.enabled`, and the keys of the team chat in `gateway.platforms.coconut`. A home that no longer exists, or whose config does not have the word coconut, needs no Hermes for that. When a part has a form that Coconut cannot read, the command removes what it can, prints one line with the exact key to correct, and keeps the guard. Correct the key, then run the command again. `coconut team remove-agent` takes an agent out of one team only: its chat stays connected, and it answers in its other teams.

### Update

Coconut.app updates itself, as on every Mac. The Mac stays in team-only mode. To update now, run `coconut update`.

### Remove

1. For each agent whose team chat is connected, run `coconut team disconnect-chat <agent>`, then restart its Hermes gateway. `coconut status` lists them. Without this step, the removal stops with a line that names the agents.
2. Leave each team: `coconut team leave --confirm "Example Team"`. Do this for each team. `coconut team` lists them. Expect `This Mac left the team Example Team.` A Mac that does not leave first stays in the member lists of the other Macs, with its agents and their pages.
3. Stop the app: `pkill -x Coconut`. This sends a signal to the process `Coconut`. An Apple event to quit the app can ask for a permission in a dialog that nobody sees. No login item starts the app again before the next step.
4. Start it to remove Coconut: `open -g /Applications/Coconut.app --args --remove`. The app removes its login items, its settings and the data of Coconut, moves `~/Coconut` to the Trash, and quits. Nothing else in Hermes changes.
5. Run `coconut status`. Expect `Service: not installed (/Users/<you>/Coconut)`. A failure shows as `Last update error:`.
6. Delete `/Applications/Coconut.app`.

### For developers

The app reads `--set-up`, `--team-only` and `--remove` only when it starts, so a command for an app that runs does nothing. The app keeps the mode in its preference `InstallMode` (`team`) and registers two login items: the app and the service. In this mode the app has no Dock icon and opens no window. The service runs with `COCONUT_MODE=team` (see [team-only mode](team-log.md#team-only-mode)). An update of this mode runs no Hermes check, no skill or plugin step, no notification build and no relay sidecar step, and checks health on the main listener. The data folder decides too: when its store has the mark of a team-only service, the app and the tool take team-only mode, and `deploy.py`, `scripts/hermes_skills.py` and `scripts/setup_coconut.py` stop before they touch Hermes (`service_base.team_folder`). `coconut pair`, `coconut migrate` and `coconut install-source --set-up` refuse on this Mac with one line.

## Releases

The release agent starts `mac-release.yml` and `testflight.yml` twice a day. Sparkle in Coconut.app installs
a published Mac build on each Mac. See [the iPhone setup](iphone-install.md#testflight-releases) for TestFlight.

Sparkle runs only inside the app, and the service keeps running when the person quits the app. So while the app does not
run, the service reads the update feed every 30 minutes, and when a newer build is out it opens the app in the background
with `open -g`, once for each build and only while automatic updates are on (`backend/coconut/app_updates.py`).
Sparkle's check is then overdue, so the app updates at once.

An install of the source waits for another one that runs, for up to 30 minutes, then installs. Sparkle opens the new app
while the install of the earlier app still waits for running turns, and the second install used to fail at once and ran
again only when the app was opened again. When the earlier install put in the same source, the second changes nothing.

## Update the backend

After code changes, open **Update Mac mini.command**. The terminal command is:

```sh
python3 scripts/remote.py update
```

The updater validates file hashes before changing source files. It stops Coconut during replacement and preserves its previous service mode.
Before it stops Coconut, the updater asks a running service to drain. The service starts no new turn, and the running turns finish.
The updater waits up to ten minutes for that, and then it stops the service. A turn that a stop interrupts loses the results of its
tool calls, and Coconut fails its task at the next start, so that it never repeats an action that may have run. The request ends by
itself after the wait, so a failed update cannot leave the service paused. A service without this support is stopped at once.
The stop also ends the background processes of the agents' turns, such as a build. After the start, each chat with such
a process that waited for its result gets a turn that names it, so the agent runs it again or tells the person.
It retains agent profiles, decisions, events, receipts, artifacts, and credentials.
Normal updates do not require another iPhone pairing.

The updater runs the Hermes contract check and checks the service's health on loopback. It rebuilds the relay sidecar, and installs it on a Mac that does not have it yet.
This development Mac then checks the health and the sidecar's state over SSH.
If the mini's Hermes worked with the earlier version and fails with the new one, the updater restores the earlier version.
An intentionally stopped service remains stopped.
If startup fails, the updater attempts to restore the previous source files. It never restores an older database automatically.
An update journal retains the source backup and previous service mode if the update stops midway.
A connection failure can hide a completed update. Before retrying, inspect the result:

```sh
python3 scripts/remote.py status
```

An iPhone interface change needs a separate signed app update. Backend changes do not install a new iPhone binary.

## Check remote use

1. Turn off Wi-Fi on the iPhone.
2. Open Coconut and check for a fresh synchronization time.
3. Send a short task, then close the app.
4. Reopen the app and inspect the result.
5. Check that a pending decision survives a backend restart.

The mini sends encrypted notifications through Coconut's shared relay and APNs.

## Remove Coconut

On the mini, open `~/Coconut/Uninstall Coconut.command`.
The uninstaller stops the owned service and removes the runtime, keys, agents, and stored work. Your Hermes installation stays.
It removes the `skills.external_dirs` entry of the `coconut` skill from the Hermes profiles, and makes the skill folders writable again.
It removes the `coconut` gateway platform from the same profiles: the plugin link and its two settings.
Delete `~/Coconut` to remove its source files afterward.

On this development Mac, the same launcher removes its separate runtime.
Before deleting its runtime, run `python3 scripts/remote.py revoke-access` to remove this installation's SSH authorization from the mini.
This command removes only the exact public key added by **Connect Mac mini.command**. Other SSH keys remain unchanged.
Delete the iPhone app to remove the client. Coconut does not uninstall Command Line Tools.
