# Install Coconut and update it

The iPhone runs the Exact app (`exact/`). The Mac mini runs Coconut and the database.
The app reaches the Mac through Coconut's relay, end-to-end encrypted. The relay sees route IDs, timing, and sizes, never content. See [the relay transport](relay-transport.md).
The Mac needs no VPN and no open port: Coconut listens only on `127.0.0.1`, and a sidecar keeps an outgoing connection to the relay.
This Mac uses SSH to install and update the mini.

Source files stay in this local folder. These commands do not publish a GitHub repository.

## Prepare the Mac mini once

1. Sign into the Mac mini's macOS account.
2. Enable **Remote Login** in **System Settings → General → Sharing**.
3. Allow only the macOS account that will run Coconut.
4. Install Xcode Command Line Tools with `xcode-select --install` if they are absent.
5. Enable **Prevent automatic sleeping when the display is off** in Energy settings.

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
The installer refuses an unrelated folder. 

`--copy-model-access` transfers this Mac's model keys through SSH: the keys that Coconut saved, else the keys in the `.env` of the default agent folder. The receiver stores them with permissions `0600`, and its service moves them into the harness at the restart.
Omit this flag to configure separate model access on the mini.

Model keys live in the harness, as the harness keeps them: each profile reads its provider keys from its own `.env`. At each start, update and setup, Coconut moves keys that it saved in `<data>/credentials.json` into the default profile's `.env`, then removes that file. It first claims the file with an atomic rename, so a file that arrives during the move waits for the next start. It also gives each named profile the provider keys of the default profile that the profile lacks, as `hermes_cli.profiles.backfill_profile_envs` does for a profile without a `.env`. A key that a profile already has stays. Coconut never prints a key. See `backend/coconut/model_keys.py`.
The source package never includes keys, agent data, logs, or builds.

The first installation starts a user LaunchAgent. It restarts Coconut after a process failure and starts after macOS account login.
It also installs the relay sidecar, the LaunchAgent `com.gumroad.coconut.tunnel`.
FileVault or a restart can require login before this service becomes available.

This command starts with a new database. It does not copy the development Mac's chats or profiles.

Coconut automatically gives every agent the same Homebrew configuration path, including agents created after setup.
No shell changes or onboarding step are required. agent folders and other tool settings remain separate.
New installations start with Homebrew’s default trust. Your approved package list is not bundled or copied to another person’s installation.
Existing trust lists require an explicit import; Coconut never merges private profile settings automatically.

## The coconut skill

Coconut ships a skill, `coconut`, in `skills/coconut` of the install folder. It tells an agent how to update Coconut, pair an iPhone, and find the cause of a problem.

### Commands of the coconut tool for a space

A Mac with no person at it can join a space from a message, as `coconut pair <code>` pairs an iPhone. The harness runs these commands of `Coconut.app/Contents/Helpers/coconut`:

| Command | What it does |
|---|---|
| `coconut team` | Prints the spaces of this Mac: the name, the ID, the state, the admin, the members, the agents, and the sync error. `--json` prints the answer of the service. |
| `coconut team join [--name <text>]` | Joins a space with the invite link on standard input, in the form of the app (`coconut://team/<token>`) or its web form (`https://coconut.gumroad.com/i/<token>`). `--name` is the name of this Mac in the member list. Without it, the service uses "Member". |
| `coconut team new-agent <name> [--home <path>]` | On a team-only Mac: declares an agent for the agent folder that it stands for. See [A Mac without a person](#a-mac-without-a-person). |
| `coconut team add-agent <agent> [--team <name or ID>]` | On a Mac for a team only: adds an agent of this Mac to the space. `<agent>` is the ID or the name of the agent. Case does not matter. On a person's Mac it prints how to share a page in the Library. |
| `coconut team remove-agent <agent> [--team <name or ID>]` | On a Mac for a team only: removes an agent of this Mac from the space. On a person's Mac it prints how to share a page. |
| `coconut team connect-chat <agent> [--confirm]` | On a team-only Mac: lets the agent answer in its direct chats. Without `--confirm`, it prints each change in the agent folder of the agent and changes nothing. See [Let the agent answer in its direct chats](#let-the-agent-answer-in-its-direct-chats). |
| `coconut team disconnect-chat <agent>` | Takes away what `connect-chat` added. |
| `coconut team leave --confirm <name of the team> [--team <name or ID>]` | Leaves the space, and deletes its copy and its keys on this Mac. The name after `--confirm` chooses the space; `--team <ID>` is necessary only when two spaces of this Mac have the same name. Without `--confirm`, it prints what a leave does and the exact command for each space. |

- The invite link is a secret. The tool reads it only from standard input, and no output of the tool has it. In a terminal, the tool asks for the link and does not show it.
- When this Mac is in more than one space, a command for one space needs `--team`.
- A join that is done already prints "This Mac is already in this team." and exits with 0.
- Each error prints the text of the service and exits with a status that is not 0. A service that does not answer, a service without the team routes, and a Coconut without its team helper each print one line that says what to do.
- `COCONUT_INSTALL_DIR` points the tool at another install folder, for example the folder of a test service.

The tool calls the team routes of the service with the token of `<data>/gateway/bridge.json`. See [the team log](team-log.md#mac). On a Mac for a team only, `python3 scripts/team.py create --name <name>` makes a space, and `python3 scripts/team.py invite <room>` prints an invite link. On a person's Mac, the service takes these two routes only from a paired phone (`team.tool_route`), because an agent can read the bridge token. The Exact app does not offer them yet, so a person's Mac cannot make a space or an invite today. It can join a space with an invite from another member.

## GitHub access

Nobody connects GitHub in Coconut. The app uses the gh login of the Mac account, the one that `gh auth status` shows
in Terminal, and each agent uses the gh login of its terminal. Coconut only reads the login, with `gh auth token`. A Mac
without a gh login still shows the to-do lists, which Gumclaw shares with the space, but no GitHub notifications.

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
Keep `CLAUDE_CONFIG_DIR` and `CLAUDE_SECURESTORAGE_CONFIG_DIR` unset so Claude Code and the harness use the same native credential store.
Claude Code settings and session history also share this account scope. The harness instructions, memory, and workspaces remain separate.
An update preserves old agent Claude directories. Coconut does not copy their tokens or settings into the account directory.
For interactive login, the agent starts a native terminal with `pty=true` and `background=true`.
The process remains available while you authorize from your phone.
The agent checks a fresh authenticated request before it reports a successful connection.
The Mac account's Keychain must permit access. See [native credential storage](https://code.claude.com/docs/en/authentication#credential-management).

## Pair the iPhone

Install the iPhone app from TestFlight before pairing. See [the iPhone setup](iphone-install.md).

1. Open Coconut on the iPhone. Before a pairing, it shows the command `pair <code>`.
2. Run `/Applications/Coconut.app/Contents/Helpers/coconut pair <code>` on this Mac, or send the command to an agent of this Mac that runs commands.
3. The iPhone pairs by itself.

The code works once, for ten minutes, and only for the iPhone that made it. The iPhone shows a new code when one ends.
On a Mac for a team only, a member's phone pairs with `coconut pair <code> <member> [<team>]`. Add `--of <member ID>` when that member also has a Mac in the space.

### Pair through an agent

A person whose Mac has an agent that runs commands, but no Coconut, can install and pair without this repository and without touching the Mac. The person sends this message with the code of the iPhone to the agent:

```
curl -fsSL https://coconut-updates.gumroad.workers.dev/install | bash -s <code>
```

1. The iPhone makes a one-time pairing code and a rendezvous box on the relay. The message holds the code.
2. The script (`updates/install.sh`) installs the newest notarized Coconut.app, after it checks the code signature, the team ID and Gatekeeper.
3. The script opens the app, which sets up Coconut, and waits for the service and the relay.
4. The script runs `coconut pair <code>`. The Mac seals a new setup for the iPhone in the rendezvous box.
5. The iPhone opens the setup and pairs by itself.

The code works once, for 10 minutes, and only for the iPhone that made it. Telegram does not encrypt a chat with a Telegram bot end to end, so the code passes through Telegram's servers. After the iPhone pairs, the code is useless. `docs/relay-transport.md`, "Pairing code from the iPhone", describes the protocol.

A person without such an agent downloads Coconut.app from `https://coconut-updates.gumroad.workers.dev/mac/download`, opens it, chooses **Set Up** in its alert, and runs `/Applications/Coconut.app/Contents/Helpers/coconut pair <code>` in Terminal.

A developer with a checkout of this repository runs `python3 ~/Coconut/scripts/setup_coconut.py` instead. The command does these steps:

1. It checks for macOS and Xcode Command Line Tools. Coconut.app needs macOS 15 or later. A Mac on macOS 14 gets the last build for macOS 14.
4. It builds the notification encryption helper with `push.py --rebuild`.
5. It installs Coconut.app when it is missing. It downloads the newest build from the update feed. It accepts the app only when `codesign` and Gatekeeper accept it. The app goes in `/Applications`, or in `~/Applications` when `/Applications` is not writable.
6. It makes the app run this checkout (the preference `InstallDirectory` of `com.gumroad.coconut.mac`). If the app ran another folder, that service finishes its running turns, and the login items start again with this checkout.
7. It moves a service of the earlier LaunchAgents to the app with `host.py migrate-to-app`. The running agent turns finish first. The data stays in place.
8. It opens the app. The app registers its login items (the app itself, the service and the relay), and Coconut and its app start again after a restart. The command waits for the local health check.
9. It registers the relay route with the sidecar of the app, and restarts the relay login item.
10. It runs `python3 scripts/pairing.py --share`. It prints the setup link.

Each failed check prints what to do. You can run the command again at any time. It skips the steps that are complete, and it prints a new setup link.

Sparkle updates Coconut.app by itself. The source in this checkout stays yours: update it with `git pull`, then run `python3 scripts/host.py restart` while no agent works. The restart stops running agent turns at once.
Coconut.app has no window. `/Applications/Coconut.app/Contents/Helpers/coconut status` shows the state of the service and the relay, and `coconut pair` prints a new setup link, also without the Command Line Tools.

If the iPhone already has a pairing, Coconut asks before a link replaces it.

## A Mac without a person

Use this when a Mac runs an agent and nobody sits at it, and you want its agent to publish pages for your space or to answer in its direct chats. The Mac gets the normal Coconut.app in team-only mode, with the same updates as any other Mac. Coconut pairs no phone, and it changes the harness of this Mac only when you run `coconut team connect-chat --confirm`.

You work in a terminal on that Mac, for example over SSH. In the steps, `coconut` is `/Applications/Coconut.app/Contents/Helpers/coconut`.

### Before you start

- Install the Python of Homebrew: `brew install python`.
- Ask a member of the space for an invite link.

### Install

1. Download Coconut.app from `https://coconut-updates.gumroad.workers.dev/mac/download`, unzip it, and move it to `/Applications`.
2. Run `open -g /Applications/Coconut.app --args --set-up --team-only`.
3. Wait one or two minutes. Then run `coconut status`. Expect `Mode: team only` and `Service: running (/Users/<you>/Coconut)`.

If macOS asks to allow Coconut in Login Items, allow it in System Settings → General → Login Items. If Coconut already runs on this Mac, the set-up does nothing: `open` gives no arguments to an app that runs. To see why, stop the app first with `pkill -x Coconut`, then run step 2 again. If the Mac has a full Coconut install, the set-up then changes nothing, and `coconut status` shows the reason as `Last update error:`.

### Join a space and add an agent

1. Run `coconut team join --name "Reporter Mac"`, then paste the invite link when the command asks for it. An agent pipes the link to the command instead. The link comes as a `coconut://team/<token>` link or as its web form, `https://coconut.gumroad.com/i/<token>`: on an iPhone, tapping that link opens Coconut on the join sheet. Expect `This Mac joined the team Example Team.`
2. Run `coconut team new-agent Reporter --home <agent folder>`. Give the full path of the agent folder of your agent.
3. Run `coconut team add-agent Reporter --team "Example Team"`.

With pages as files (`python3 -m coconut.page_files`), each page of the agent is a file in the folder of the space, not in the agent folder. Set that folder once: `PATCH /v1/team/bots/<agent ID>` with `{"folder": "<team folder>"}`, or `--folder Reporter=<team folder>` of the move. One folder of a space has one agent. Without it, the pages stay in the agent folder.

### Publish a page

Your agent sends the page to the service on this Mac. The page must name the space as its audience (`"audience": "team"`):

```python
import json, pathlib, urllib.request
bridge = json.loads(pathlib.Path('~/Coconut/.runtime/host/gateway/bridge.json').expanduser().read_text())
page = {'home': '<agent folder>', 'audience': 'team', 'key': 'weekly-report',
        'title': 'Weekly report', 'format': 'markdown', 'content': '3 tasks are open.'}
request = urllib.request.Request(bridge['url'] + '/v1/gateway/document', data=json.dumps(page).encode(),
                                 headers={'Authorization': 'Bearer ' + bridge['token'],
                                          'Content-Type': 'application/json'})
print(urllib.request.urlopen(request).read().decode())
```

The other Macs of the space show the page in their Library within a minute.

#### Delete a page

Your agent deletes a page with the same route and the method `DELETE`. The request names the home and the key. It needs no audience:

```python
import json, pathlib, urllib.request
bridge = json.loads(pathlib.Path('~/Coconut/.runtime/host/gateway/bridge.json').expanduser().read_text())
page = {'home': '<agent folder>', 'key': 'weekly-report'}
request = urllib.request.Request(bridge['url'] + '/v1/gateway/document', data=json.dumps(page).encode(),
                                 headers={'Authorization': 'Bearer ' + bridge['token'],
                                          'Content-Type': 'application/json'}, method='DELETE')
print(urllib.request.urlopen(request).read().decode())
```

The answer is one of two:

- `{"status": "deleted", "key": "weekly-report"}`: the service removes the page with all its versions.
- `{"status": "absent", "key": "weekly-report"}`: the agent of this home has no page with this key. The service changes nothing. A delete is safe to repeat.

The other Macs of the space drop the page from their Library within a minute. This route is the way to delete a page. Do not edit the store of the service by hand.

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

### What the phone of a member shows

The state answer of the service (`GET /v1/state`) has `has`: what a person can do in the space of this Mac. It has five booleans: `layout`, `main_agent`, `deleted_chats`, `work_hours` and `all_pages`. The app shows a row only when the space has its thing. A full Mac sets all five to true (`Service.has`). A Mac without a person sets only `all_pages` to true (`TeamOnlyService.has`), because its phone listener serves the list of pages and nothing else of the five. The answer to a phone of a member also has `space_name`, the name of the space. Each route that this listener does not serve (for example the layout and the settings) still answers 503 with `code` `team_only`, so an older app and the tools keep working.

### Let the agent answer in its direct chats

Each member of the spaces of the agent can then write to the agent in a direct chat, and the agent answers there. A space has no chat for everyone. It is one command for each agent, and you run it. Coconut never does this by itself, and it never starts, stops or restarts your agent runner.

1. Run `coconut team connect-chat Reporter`. It changes nothing yet. It prints what it would do: it sets the chat flag of the agent in the Coconut service. It changes no file in the agent folder.
2. Run `coconut team connect-chat Reporter --confirm`. Expect `The team chat of Reporter is connected.`
3. Start the agent, so that it polls the Coconut service for the turns of the team chat (the address file is `<data>/gateway/bridge.json`).
4. Run `coconut status`. Expect `Team chat of Reporter: on. The agent takes the messages.` If the line says `on, but no agent takes the messages`, no agent polls the service: start the agent.

The agent cannot get an approval for a command in a direct chat: Coconut denies each approval.

To take it back:

1. Run `coconut team disconnect-chat Reporter`. It clears the chat flag, so no new turn starts.

An agent with the team chat on cannot be removed, and Coconut cannot be removed from the Mac: first run `coconut team disconnect-chat` for each agent. Each command is safe to run again. Two commands for the same agent do not run at the same time: the second one waits up to 10 seconds, then says that another command for this agent runs and changes nothing.

### Confined runs of a team agent

One agent answers each member of a space, so one run must not read what another member owns. The program that starts a run (the agent runner) puts `coconut confine` before its command line. The promise is no direct read: a run for member A cannot read the private folder or the sessions of member B, and it cannot read the data of Coconut.

```
coconut confine [--member <member ID>] [--store <folder>]... [--own <path>]... [--read-only <path>]... -- <command> [<argument>]...
```

The person who sets up the runner names each folder where the harness keeps data of one person as a `--store`, and grants only the part of the current member with `--own`. The tool cannot know these folders: a folder that is not a store stays open to each run. On a Mac with more than one agent of a space, the runner names the stores of every agent home on that Mac, else a run can read the sessions of another agent.

For example, for mote, whose home keeps sessions, large tool results and a notes file for each person:

```
coconut confine --member <member ID> \
  --store <home>/sessions --own <home>/sessions/<session>. \
  --store <home>/spill --own <home>/spill/<session>/ \
  --store <home>/users --own <home>/users/<member ID>.md \
  -- mote --json --session <session>
```

A store must exist. Name `users/` only when the home has that folder: an older mote has none.

- The run cannot read or write Coconut's data folder: the store, the logs, the chats, the tunnel, the bridge, and the folders of the members. A confined run has no bridge, so it has no tools of Coconut.
- With `--member`, the run reads and writes the private folder of that member, `<data>/members/<member ID>/`. The tool makes the folder (mode 0700). It refuses a member ID that is not a member of an active space of this Mac. A run can start in that folder. The command gets the path of the folder in `COCONUT_MEMBER_FOLDER`, and the run can see only the metadata (a stat) of the two folders above it.
- With `--member`, the folder keeps its own history: a git repository in the folder, with no remote. Inside the sandbox, before the command, a small `bash` script runs `git init` when the folder has no `.git`, and `git add -A` and one commit (author `Coconut`, the UTC time as the message) when something changed. So the commit at the start of a run keeps what the earlier run changed. Git there sees no `GIT_` variable of the caller (the command keeps them) and no user or system config, runs no hook and no fsmonitor, reads no attributes or excludes file, and a fault of git never stops the run. A `.git` that is not a real folder, or a merge, a rebase, a cherry-pick, a revert or a sequence of them in progress, or unmerged files, gets no commit. The run of a member can still change `.git` of its own folder, for example its config: that changes only how the history keeps its own files, which the run can copy anyway. Then the script replaces itself with the command, so the process ID stays the same. A run can read the history and put back a file (`git log`, `git checkout <commit> -- <file>`).
- A run can change `.git/config` and `.git/hooks` of the folder of its member. So never run git on that folder outside a confined run: not Coconut, not a script, not a shell prompt that shows the git status. Such a command could run code that the run left there.
- `--store` names a folder of the harness that keeps the data of all members, for mote `sessions/` and `spill/` of the agent folder. The run cannot read or list it. It can only see that the folder is there. A store must be an existing folder, and it must not overlap the data folder in any spelling (APFS ignores case). The tool refuses a store whose path goes through a symbolic link that root does not own, because a run could replace that link before the next call. The run cannot change the path of the store as given or the folders above it.
- `--own` allows a path in a store again. A path that ends with `/` is a folder, for example `spill/<session>/` for the large tool results of one session (mote reads that folder from `MOTE_SPILL`). Another path is a prefix of file names in one folder, for example `sessions/<session>.` for the files of one session. It opens only regular files: a folder whose name has the prefix stays closed, so a run can neither list it nor move it. The tool refuses a grant that goes through a symbolic link inside the store.
- `--read-only` names a path that the run can read but not change, also inside the folder of the member. Give the files that run later outside the sandbox: the runner itself, the harness and its Python, and `~/Library/LaunchAgents`. The tool always keeps the whole install of Coconut, Coconut.app, and Coconut's Python with its site folders read-only. For a symbolic link, the tool keeps the link and the path that it names. So a confined run cannot install a package into that Python.
- The tool refuses a path with a `..` part, because the sandbox and the run could resolve it to different folders.
- The run cannot rename a folder above a denied path, cannot send Apple Events, and cannot open programs through Launch Services.
- The tool closes each open file descriptor above 2 before the run, so a descriptor that the runner left open does not reach the run. It refuses the run when descriptor 0, 1 or 2 can read a file in the data folder or in a store.
- The tool refuses a folder grant that holds a store, and two stores that differ only in case.
- The tool protects the data folder of the install, `<install>/.runtime/host`. When that folder has no `coconut.sqlite3`, or when `coconut.sqlite3` or one of its SQLite files is a symbolic link, the tool refuses the run. A service that you start by hand with another `--data-dir` is not protected.
- When the tool cannot start the sandbox, it exits with 1 and runs nothing. It works only on macOS.

What it does not cover:

- The network, the connectors and the keys in the environment of the run.
- Files that all members share, such as the memory of the agent and its git history. A fact that a run writes there reaches every member.
- The names and the arguments of other processes of the same user.
- The administrator of the Mac, and anybody who can run commands as its user outside a run.
- A symbolic link in the data folder other than the database files. The run can read the target of such a link at its own path. Coconut makes no such link.
- The profile language of `sandbox-exec` is not a documented or stable interface of Apple. A macOS update can change it.

#### What a confined run does not stop

A confined run can leave code or text that a later process runs or reads outside the sandbox. The tool does not stop this. Examples:

- The shell start files, such as `~/.zprofile`. The coconut tool reads the PATH of the login shell (`LoginEnvironment.loginPath()` in `Launch.swift`).
- The native libraries that Python loads, for example the SQLite library of Homebrew.
- The preference that names the install folder of Coconut (`defaults write com.gumroad.coconut.mac InstallDirectory`, `Install.swift`).
- A symbolic link between the path of Python and the real file, which the tool does not keep read-only.
- The skills, the scripts, the rules and the shared memory of the agent. A run of member A can write an instruction there that a later run of member B follows.

So a run cannot read another member's data directly, but a hostile run can prepare a later read. A guard against a hostile run needs a separate macOS user for each member.

After each macOS update, and after each change of `confine.py`, run the check: `python3 ~/Coconut/scripts/confine_check.py --tool /Applications/Coconut.app/Contents/Helpers/coconut`. It runs each route to the data of another member in a new temporary folder, and prints `PASS` or `FAIL` for each. It also runs the same routes without confinement, which must reach the data, so that the check itself can fail. With `--tool`, the check runs the Swift launcher of that tool with the backend of the checkout that holds the check (it copies `backend/coconut` into its temporary install), not with the backend of the install. So run the check from the same version as the installed tool.

Coconut does not confine its own runs (`runner.py`): a Mac with one person has one member, so it gains nothing there.

### Update

Coconut.app updates itself, as on every Mac. The Mac stays in team-only mode. To update now, run `coconut update`.

### Remove

1. For each agent whose team chat is connected, run `coconut team disconnect-chat <agent>`. `coconut status` lists them. Without this step, the removal stops with a line that names the agents.
2. Leave each space: `coconut team leave --confirm "Example Team"`. Do this for each space. `coconut team` lists them. Expect `This Mac left the team Example Team.` A Mac that does not leave first stays in the member lists of the other Macs, with its agents and their pages.
3. Stop the app: `pkill -x Coconut`. This sends a signal to the process `Coconut`. An Apple event to quit the app can ask for a permission in a dialog that nobody sees. No login item starts the app again before the next step.
4. Start it to remove Coconut: `open -g /Applications/Coconut.app --args --remove`. The app removes its login items, its settings and the data of Coconut, moves `~/Coconut` to the Trash, and quits.
5. Run `coconut status`. Expect `Service: not installed (/Users/<you>/Coconut)`. A failure shows as `Last update error:`.
6. Delete `/Applications/Coconut.app`.

### For developers

The app reads `--set-up`, `--team-only` and `--remove` only when it starts, so a command for an app that runs does nothing. The app keeps the mode in its preference `InstallMode` (`team`) and registers two login items: the app and the service. In each mode the app has no Dock icon and no window. The service runs with `COCONUT_MODE=team` (see [team-only mode](team-log.md#team-only-mode)). An update of this mode runs no harness check, no skill or plugin step, no notification build and no relay sidecar step, and checks health on the main listener. The data folder decides too: when its store has the mark of a team-only service, the app and the tool take team-only mode, and `deploy.py`, `scripts/hermes_skills.py` and `scripts/setup_coconut.py` stop before they touch the harness (`service_base.team_folder`). `coconut pair`, `coconut migrate` and `coconut install-source --set-up` refuse on this Mac with one line.

## Releases

The release agent starts `mac-release.yml` twice a day. Sparkle in Coconut.app installs a published Mac build on
each Mac. `exact-testflight.yml` ships the iPhone app (`docs/exact.md`).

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

The updater checks the service's health on loopback. It rebuilds the relay sidecar, and installs it on a Mac that does not have it yet.
This development Mac then checks the health and the sidecar's state over SSH.
An intentionally stopped service remains stopped.
If startup fails, the updater attempts to restore the previous source files. It never restores an older database automatically.
An update journal retains the source backup and previous service mode if the update stops midway.
A connection failure can hide a completed update. Before retrying, inspect the result:

```sh
python3 scripts/remote.py status
```

An iPhone interface change ships with the Exact app. Backend changes do not install a new iPhone binary.

## Check remote use

1. Turn off Wi-Fi on the iPhone.
2. Open Coconut and check for a fresh synchronization time.
3. Send a short task, then close the app.
4. Reopen the app and inspect the result.
5. Check that a pending decision survives a backend restart.

The mini sends encrypted notifications through Coconut's shared relay and APNs.

## Remove Coconut

On the mini, open `~/Coconut/Uninstall Coconut.command`.
The uninstaller stops the owned service and removes the runtime, keys, agents, and stored work.
Delete `~/Coconut` to remove its source files afterward.

On this development Mac, the same launcher removes its separate runtime.
Before deleting its runtime, run `python3 scripts/remote.py revoke-access` to remove this installation's SSH authorization from the mini.
This command removes only the exact public key added by **Connect Mac mini.command**. Other SSH keys remain unchanged.
Delete the iPhone app to remove the client. Coconut does not uninstall Command Line Tools.
