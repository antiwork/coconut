# Architecture

The SwiftUI app consumes a versioned HTTP API through an end-to-end encrypted relay tunnel. It never parses the harness CLI output.
The Mac service owns coordination. The harness of the Mac runs each turn of an agent: on the harness, the gateway runs it
through Coconut's `coconut` plugin (`the adapter`). See [another harness](#the-agents-on-another-harness).
A future execution provider can move work to another host without changing agent, task, decision, or artifact IDs.

## Ownership

| Data | Owner |
| --- | --- |
| Agent identity | Stable UUID mapped to one agent folder |
| Name and optional label | Native `profile.yaml` |
| Description and instructions | Native `SOUL.md` |
| Chat preferences and memory | Native `memories/USER.md` and `memories/MEMORY.md` |
| Working conversation, compression, and searchable history | Native profile `state.db` |
| Model, effort, tool settings | Native `config.yaml` |
| Access of every chat | Native `approvals.mode` of the default profile |
| Schedules | Calendar files in `<profile>/calendar/`; the harness `cron/jobs.json` until the one-time `--move` |
| What an agent cannot finish | One blocker file in the home of the agent (`docs/blockers.md`); Coconut has no board |
| Limits of parallel work | One turn per conversation and one card check at a time; `delegation.max_concurrent_children` of the default profile for the helpers of a task |
| Name, pinning, notification preference | Coconut presentation data |
| Pairing, transcript replay, Inbox, routing | Coconut SQLite database |
| Tool and dispatch receipts | Coconut coordination data |
| Team rooms, their members and the copy of each team log | Coconut SQLite database (`team_*` tables), copied from the relay. See [team log](team-log.md#mac). |
| Keys and member tokens of the team rooms | One private file for each room in `<data>/team` |
| Business functions | Reserved names: `accounting`, `marketing`, `support` (Accounting keeps its ledger in its repository) |
| Projects | GitHub repositories with the `coconut-project` topic; Gumroad uses `antiwork/gumroad-private` |
| To-dos and business work | Issues of `antiwork/gumroad-private` only, in three lists by label: `finance`, `support`, `product` |
| Accounting | Canonical Beancount files in `antiwork/accounting`; existing ledger calculations own report totals |
| Business reports | Published JSON snapshots on GitHub, with source paths, blob versions and freshness |

Coconut retains small projections for phone display. Native files own behavior.

Inbox threads group decisions. They do not restrict an agent's recall of its own conversation.
The gateway resumes native history and compression continuations. The phone never displays those internal boundaries.
Model and access defaults resolve from the active native default profile.
Each agent stores its MCP servers, approval settings and fallback models in its own native configuration, as in the harness. An agent without its own model uses the default model.
No agent has a limit of parallel work, and there is no total limit: every conversation starts its turn at once
(`Service._dispatch_pending_locked`). A conversation runs one turn at a time (`work_capacity.execution_key`). Card
follow-ups, mail from other agents and the checks of cards start as plain turns (`plain_turns._start_contexts`), and
one card check runs at a time: the person does not see a check and cannot stop it. The person stops any running turn
from its chat (`POST /v1/tasks/<id>/cancel`). The state and its updates have no `agent_limit` and no `queues`.
Helpers per task (`PUT /v1/settings/parallel-work`) is `delegation.max_concurrent_children`; Automatic is the harness default.
The fallback chain of the default profile is `fallback_providers`, then the legacy `fallback_model`. Only the model and the provider of each entry leave the Mac. The Coconut chat changes the chain (`coconut_settings` `fallback_models`), from the same list as the default model. `PUT /v1/settings/fallback` replaces the whole chain: an entry that the chain has keeps its other keys, and a new entry gets only its provider and model.

## Business

Accounting, Marketing and Support serve every project. A project repository never becomes a function repository.
The Business screen and its reports read GitHub through Coconut's connected account. They require no additional
SaaS connection. `COCONUT_BUSINESS_OWNER` selects the organization (default `antiwork`). Register a project by adding
the `coconut-project` topic. The native project picker preserves the repository's other topics.

`GET /v1/business` lists the functions and projects. Every to-do and all work of the business are issues of one
repository, `antiwork/gumroad-private` (`COCONUT_TODO_REPOSITORY` selects another), and nothing else holds them. The label
of an issue names its list, `finance`, `support` or `product`; an issue without one is a to-do of `product`. The iPhone
shows each list on its tab with its own count, `product` on Ship. `GET /v1/todos` lists the open to-dos with their lists, and
`PATCH /v1/todos` moves one to another list. `/v1/business/work` filters the same issues by function (Accounting and
Marketing read the list `finance` of Grow, Support its own), project and state. Coconut creates no to-do and no work:
an agent files an issue only when it gets blocked (the hint of the platform), so `POST /v1/todos`,
`POST /v1/business/functions/<key>/work` and a new chat with `todo: true` answer 410. A GitHub receipt in the issue body
recovers an accepted write after a lost response. Coconut's local request receipts coordinate retries; they do not own
business records.

`/v1/business/reports/{overview,accounting,support,risk,engineering}` reads complete published JSON snapshots.
The owner's publisher replaces the one commit of the branch `dashboards-data` of a repository with their JSON
(`business_reports.py`). The repository is the setting `business_reports` of the owner (`coconut_settings`,
`{"repository": <name>, "earlier": <name or null>}`); no repository is named in the code. `earlier` is where the
publisher wrote before (`docs/0825` on its default branch), read only while the branch is absent. Without the setting,
the reports are on that branch of the default repository of the to-dos (`COCONUT_TODO_REPOSITORY` aside), where every Mac that had them found them when the
setting came; a Mac whose repository lacks the branch answers 404 with one line that names the setting. An absent
branch is asked again after 5 minutes. `COCONUT_BUSINESS_REPORTS_REPO` still selects another repository with the
same branch, and until it has that branch, its own `docs/0825`. The data holds customer emails and the risk notes of
sellers, so nothing serves it on the web. These are company reports, not project-specific allocations. Accounting charts
use the existing Beancount aggregates without reproducing financial calculations. `/v1/business/ledger` lists canonical
`.beancount` files and reads a selected file directly from Accounting. Missing amounts stay unknown instead of becoming zero.

A team member never connects Gmail (or another service) in the app: Gumclaw holds the credentials, and the app reads
and acts through it. Gumclaw publishes each open conversation of the support queue as a team page `support-<thread>`
(`dashboards/coconut-pages.py` of `antiwork/gumroad-private`), and a Mac without a support mailbox reads that copy
(`support_threads._shared`). The Library leaves these pages out. Each choice on a conversation, Close too, goes to
Gumclaw as an issue (`support_handoffs.py`). A Mac that connected the support mailbox in an earlier version still
reads, answers and closes with it. The customer satisfaction of the Support dashboard comes the same way: only Gumclaw's
Mac has the files of its CSAT job, so the same publish saves their newest days and the day's read as the team page
`support-csat-copy`, and a Mac without the files reads that copy (`support_csat.shared`).

The business pages stay live. While an app reads `GET /v1/updates`, the Mac asks every 5 seconds whether the issues of
the work repository, the published reports or the support mailbox changed (`business_watch.py`): the newest updated
issue, the commit of the dashboards data, the history ID of the mailbox. A change drops the lists that the Mac keeps for
a few seconds and adds a `business.updated` event, which the updates carry as `business_changed`, so the to-dos, their
counts, the reports and the GitHub cards of the chats read again at once. An open issue, pull request or support
conversation also reads again every 10 seconds (`LiveReload`), for the repositories that the Mac does not watch. Every
GitHub read sends the ETag of its last answer (`GitHubBusiness._read`), and GitHub answers an unchanged read with 304
Not Modified, which costs nothing of its rate limit.

The native reports show charts, summary cards and queues, and expose the complete source data. A snapshot older than
an hour, or one without a timestamp, carries a freshness notice. The dashboards publisher and site remain active
until ingestion, every source record and every existing visualization have verified replacements. Current gaps
include Support's activity stream and human-only SLA breakdowns, risk outcome/allowance visuals and the legacy
publisher's Helper, mail and reporting integrations. Reading their GitHub snapshots does not retire those upstream systems.

## Native integration

Local edits update the interface before their network requests finish. `OptimisticUpdates` keeps confirmed values
under pending edits, reapplies the latest choice over background snapshots, and restores the newest confirmed value
after a failed save. Writes of native settings and writes within one team run in order. A failed save uses the shared
error banner. Pairing changes discard pending projections and private reading caches.

Pins, archives, settings, routine edits, Library actions and business issue states use this path. Messages and decision
answers retain their existing durable outboxes. A comment on an issue or a pull request and an answer to a support
conversation show at the end of their page at once, lighter until GitHub or Gmail confirms them, and a close or a reopen
shows its new state at once; a failure takes the comment or the answer back into its box with the reason. Opening a previously read Library page or report draws its cached
content while revalidating it. New execution waits for pending model and access edits to finish; a failed prerequisite
leaves the message or task unsent. Each local intent gets a distinct receipt key, including a return to an earlier value.
Saves return after their receipt; background refreshes coalesce instead of delaying
the control that initiated the save. Creating remote identities, authentication, uploads and first reads show their
actual progress until the service returns the required data.

Coconut installs no files into the harness source checkout.
Coconut ships its `coconut` skill in `skills/` of the install folder. The harness loads it through `skills.external_dirs`: setup adds that folder to the person's agents profiles, which are also the agents, and a profile that Coconut creates gets it at creation. The person's other harness surfaces, such as the Telegram gateway, then know how to update, pair, and repair Coconut. See [the coconut skill](install-and-update.md#the-coconut-skill).
On the harness, the gateway runs each turn with the agent's profile: its tools, context, memory and skills.
The `coconut` plugin adds Coconut's tools and hooks through the harness's plugin API.
The recorded card choice keeps its exact action scope.
A card check records the revision of native identity and memory files of the agent. The service checks that revision
before it records a current assessment. Changes during a turn leave its cards stale until another check.
Coconut adapts native approvals through the gateway callback. Each profile's own approval settings apply.

Native `off`, `smart`, and `manual` modes retain their harness meaning.
Full access is the one-time initial default. Later launches preserve the configured mode.
Switching modes affects subsequent actions. It cannot undo an action already executing.

## Decisions and recovery

The service persists each question or approval before releasing its turn and publishing an event.
Other agents continue. Context requests produce linked answers while preserving the decision.
Pending card checks include the current profile revision.
A change to identity or memory schedules a new assessment of the same card.
This check does not answer the card.
Each card that the Inbox shows accepts an answer. No check locks a card.
The source pass closes a card when GitHub says that a linked issue closed, or a linked PR merged or closed, after the card was made (`decision_sources.source_change`).
A merge card whose own PR merged closes as "Already merged.".
The person chose nothing. A task that waits only for that card continues and reads the source again.
A task that waits for another card too keeps waiting, and its next turn names the closed card.
A closed suggestion starts no turn. A later turn of its agent in the same conversation lists it as data.
A card of an older store that was revised at an unknown time does not close by this rule.
After an answer, the service starts a continuation with the recorded choice and the index of the completed tool
receipts (`coconut_read_receipts`). A turn does not repeat a completed effect.

Native tool execution is not a transaction with SQLite.
If a process dies between an effect and its completion receipt, Coconut marks the task failed for inspection.
It does not promise exactly-once execution for arbitrary shell commands or external services.
Agent deliveries commit their task and receipt together.
The explicit Coconut file executor reconciles output identity and content before retrying.

Routines are calendar files of each profile, which Coconut's clock runs (`calendar_routines.py`). A job that has not moved still runs in the gateway, in the chat of its `origin.chat_id`, else of the oldest bot of that profile (see "Phase 4: routines in the gateway").

## Isolation and routing

Coconut has three projects, Coconut, Gumroad and Personal, and each runs on its own agent folder: `coconut` and `gumroad` in `<agents folder>/profiles`, and Personal on `personal`, else `home` (its profile in earlier releases), else the agent folder itself, so every Coconut has Personal for free. Each chat has its own session, kanban tenant, workspace, and browser directory.

### Three projects, each on its own agent folder

A project is a name and its chats (`backend/coconut/bot_profiles.py`, `PROJECTS`). The `profiles` table in `coconut.sqlite3` maps each bot UUID to the agent folder that runs it, so IDs never change.

- Nobody creates a project. At each start the service makes the bot of a project once, when its profile folder exists and no bot runs on it (`_ensure_projects`). The oldest bot on a project's profile is the project. `POST /v1/bots` answers 410, and agents have no tool to create one. Coconut creates no profile, scans no profile folder, and deletes no profile.
- A project cannot be archived or deleted (409). A chat of a project can.
- A bot view carries `project`: true for a project, false for an agent of an earlier release. The Swift apps list only projects under Projects and in the message box. An agent of an earlier release keeps its profile, its chats and its routines; the Swift apps list it and its chats under Other agents. Removing it is the person's choice.
- A bot view of an agent (no `chat_of`) carries `chats`: true when `POST /v1/bots/<id>/chats` makes a new chat of it now, that is when it is not archived and its `profiles` row is active. Every such agent takes new chats, a project or not. A Mac without `chats` takes new chats only in a project.
- The Coconut project is the Coconut chat: it carries the mark `coconut_chat`, and its chats have `coconut_settings`.
- The Coconut agent is on every Mac with a person (not on a team-only Mac). Without the profile `coconut`, the service makes it on the agent folder, as Personal, and the mark keeps its ID after that. Its name is always Coconut: every bot view, push title and agent lookup reads "Coconut" whatever name is stored (a project of an earlier release can keep the placeholder "New chat"), and `PATCH /v1/bots/<id>` with another `name` answers 409. Nobody archives or deletes it.
- `PATCH /v1/bots/<id>` refuses `model_override`, `instructions`, `approval_override` and `worker_limit` with 409, and ignores `avatar` and `color`. The API still sends both, empty, so older apps decode a bot.
- Coconut keeps its own files of an agent in `<data-dir>/bots/<uuid>`: workspace, browser and temporary files.
- New chat: in the Swift apps the person picks Coconut, Gumroad or Personal; the Exact app lists every agent. `POST /v1/bots/<id>/chats` makes a bot with `chat_of` (the agent's ID), a new session, and a `profiles` row with the folder of the agent's profile. Its first message is its title (`chat_title`). A chat can be archived or removed by itself.
- A better title: with the file `<data>/connections/title.json`, a small model names a new chat after its first message (`AgentChats._model_title`). The file has the fields of `decide.json` (`url`, `model`, `key` or `key_file`, mode 0600). As in `decide.json`, `url` is the full address that gets the POST: here a chat completions endpoint, for example `{"url": "https://<gateway>/v1/chat/completions", "model": "<model id>", "key_file": "title.key"}`. The model must accept `max_tokens`. The first-line title shows at once. A background thread then sends the first 2,000 characters of the message as data, waits 10 seconds at most and never retries. The service writes the answer (its first line, without quotes, at most 72 characters) only while the chat keeps its first-line title, so a rename wins, and sends `bot.updated`. Each answer with tokens writes one row of `turn_usage` under the agent `title`, which Spend counts as one agent. The call starts only after the message commits. Without the file there is no call; a fault leaves one log line and the first-line title.
- Merge: `POST /v1/bots/<id>/merge` with `chat_id` merges that chat into the chat or the project `<id>` (`AgentChats.merge_chat`, the pinch of the grid on the iPhone). Both belong to one project and neither is archived; a project never goes into a chat, and a chat with a routine does not merge (409). The service stops the active tasks of the chat that goes in, puts its waiting cards into its transcript, and archives it (`_merged_into`); its last line says where it went, "Merged into “title”" with `merged_into` (id and title). The other chat gets the message "Merged “title”" of the person, with `merged_chat` (id and title), which starts a turn. Its private `_merged_chat` keeps the newest 12000 characters of the transcript, each message cut at 3000 (`MERGE_TRANSCRIPT`, `MERGE_MESSAGE`); `_with_merges` adds them to the history of the turn, where `MERGED_CHAT` (native_conversation.py) tells the agent to take over the work. A chat without a title takes the title of the chat that comes in.
- A chat goes to Archived by itself after a time without activity (`AgentChats.archive_idle_chats`, every 10 minutes from the dispatcher): the setting `auto_archive_hours`, 14 until the person picks another time on You or in the Coconut chat, 0 for never (`PUT /v1/settings/auto-archive`; both states carry it). Activity is a visible message, a change of its newest task, a read of a new reply (`_read_at`), its start, and a restore from Archived (`_restored_at`). A chat stays while it is pinned, has an unread reply, or still waits for something: a queued, running, waiting or paused task, a card, a wait or a result on its way back, Work that runs, or a scheduled or paused routine. An archived chat runs nothing and sends no notification, so the pass leaves those alone. A message of the person brings an archived chat back, where the service refused it before. The Chats list of the iPhone and the Mac sidebar list Archived last, under Personal, newest first. Neither shows a number of chats on any section, Archived included (the person, 2026-11-26: "Don't need counts of chats stressful"); the Agents list of the Exact app still shows an archived chat among the others, by its newest activity.
- Deleting an agent means "Remove from Coconut": its sessions stay.
`HOME` remains the Mac account home so macOS Keychain works.
`USER` identifies the Mac account so Claude Code selects its saved Keychain login.
Coconut scopes Codex, GitHub CLI, and XDG settings through their native environment variables.
Nobody connects GitHub in Coconut (the person, 2026-11-28). The app reads and writes GitHub with the gh login of the Mac
account (`github_access.py`): the GitHub notifications, the Business pages, the GitHub previews and pages, and the to-do
lists, so a comment or a move keeps the person's name. A Mac without a gh login reads the to-do lists from Gumclaw's team
page `todos-gumroad-private` (`github_todos.py`), which `dashboards/coconut-pages.py` of that repository shares at each
publish, and has no GitHub notifications.
A Mac that connected GitHub in Coconut in an earlier version, through the Antiwork-owned Coconut OAuth app, keeps that
login while it works. Coconut keeps its access and refresh tokens in private files under `<data-dir>/connections/github`,
refreshes expiring tokens before they expire, and stops refresh on shutdown. PR tracking, the app and the command of a
work source use that token while it exists. The shells of an agent in the agent runner do not get it: they run with the
logins of the Mac account. Only the worker of earlier releases gave its shells this token.
Coconut runs only `gh auth token`, which reads a login, and changes no GitHub login, Git config, or Keychain entry. A GitHub SSH remote
uses HTTPS with Coconut's credential helper. A pre-existing Git rule that rewrites GitHub HTTPS URLs back to SSH can
still select the Mac account's SSH key; remove that rule when this connection must own all GitHub Git traffic.
Claude Code shares the Mac account's native login, settings, and session history across agents and managed the harness Terminal.
Its configuration overrides remain unset so Claude Code and the harness use the same native credential store.
These paths organize data; they do not restrict a full-access process from reading other paths.
Browser tools must use the intended profile. Shared desktop control needs serialized ownership.

Homebrew packages and trust share one scope across Coconut agents. The processes of an agent set `HOMEBREW_XDG_CONFIG_HOME` to `<data-dir>/shared`. Homebrew owns `shared/homebrew/trust.json` and its write lock. agent folders, browser profiles, and supported tool settings remain separate. Keep the inherited `HOME` and tool configuration paths. Existing trust grants need an explicit move to this scope; Coconut does not merge private trust files automatically.
Coconut does not provide an operating system sandbox or universal desktop lock.

An agent sends a message to another agent with `coconut_message_bot`. The service delivers it with a stable ID and a
durable delivery receipt.
A delivery confirms queuing, not completion. Exchanges propagate cancellation. No count limits an exchange; the fuse of agent-started work (`agent_fuse.py`) refuses new requests between agents, and new input to another agent's work (`coconut_continue_work`), when agents start far more than their usual work in 24 hours. Results of requests still return, and one card asks the person to continue or stop. A typed reply on that card goes to the Coconut chat as the person's message; only a tap on the card chooses.
An assignment waits while its dependencies run. Each reply resumes the original scope in the same harness conversation.
The final result returns to the original requester. Intermediate turns do not send completion notifications.
Native profile data is not copied into peer messages automatically.

### The model of an agent

On the harness, every chat uses the default model, `<agents folder>/config.yaml`, unless its project's profile sets a model of its own. The Coconut chat changes the default model (`coconut_settings` `default_model`, `PUT /v1/settings/model`), and so does `/model` in the message box. A chat has no model of its own.

## How turns run

mote runs each turn (`backend/coconut/mote_provider.py`, `runner.py`). The runner takes its turns from the service over the `/v1/gateway/*` routes.

### No board

Coconut has no board. An agent does the work, and what it cannot finish is a blocker file (`docs/blockers.md`).

- The scheduler and the runtime of Coconut's board are gone (`kanban_scheduler`, `kanban_runtime`), and so are the board
  tools of a turn (`gateway_chat.gateway_kanban_tool`), the placeholder process of a claim (`HOLDER`), the handoff of a
  workspace to the card that follows (`workspace_handoff`), the check of a blocked card (`_native_block_check`), the
  order of audits on the board (`audit_priority`, the `label_priority` of a work source) and the handling of the respawn
  guards of the harness. A call of a board tool gets the rule of the blocker files (`mote_tool.BLOCKED`,
  `hooks.BOARD_MESSAGE`).
- No agent has a limit: each turn starts at once. A message of the person waits for an agent's turn in the same
  conversation, which the person can stop (`preempt_for_person` is gone). [Ownership](#ownership) has the rules
  that stay.
- A task of an older build keeps its board fields (`_native_outcome_id`, `_kanban_claim`). Continuing such a task or
  recovering its workspace gives 409. The other readers of these fields stay until a later change deletes them.

### The agents on another harness

The agents of a Mac can run their chats on another agent harness instead of the harness: mote, Claude Code or Codex. One
harness runs every agent; it is never a choice for each agent, except for a trial (below). The harness owns one run of a
turn. Coconut owns the
files of the agent in its profile folder and everything between turns.

- The setting is the row `harness` of the settings table (`runtimes.current`). Without the row it is `hermes`, so an
  update changes no Mac. The setting `harness` of `coconut_settings` ("run every agent on mote") changes it, and so does
  `coconut harness <name>` in Terminal, which writes the row directly and so works while the service is stopped or the
  chats fail. Both refuse a harness that is not ready: its command is
  missing, or mote finds no model key (`runtimes.unready`). The Coconut chat moves with the setting too.
- An earlier Coconut kept a choice for each agent in the files `runtime` and `mote.on` of its profile folder. They stay
  on disk for a rollback, and nothing reads them now.
- The model can differ for each agent. It is in the home of the harness in the profile folder: `mote/config.json` for
  mote, and `model` in `claude/.claude/settings.json` for Claude Code, which reads it as the settings of the project.
  Codex uses its default model.
- The keys of a harness are in one file for every agent, in the folder of its runner in the data folder:
  `<data>/mote/mote.env`, `<data>/claude-code/claude.env` or `<data>/codex/codex.env` (`runtimes.env_file`).
- A new harness, such as OpenClaw or pi, is one module and one line in `runtimes.MODULES`. The module names its label,
  its home, its file of keys, the keys that it needs, the files of its instructions, its command and its runner.
- A chat turn goes to the bridge under the home of the harness in the profile folder (`mote`, `claude`
  or `codex`) instead of the agent folder, so the gateway never takes it (`_run_in_gateway`). One runner of the service
  for each harness (`runner.py`) polls the bridge for those homes. It runs each turn in one process of the harness, with
  one session of the harness for each chat and session root (`coconut-sessions.json` in the home), and reports what the
  process does as bridge events: a tool call as `tool`, each message as `send`, and the end as `done`. A stop of Coconut stops the turn.
  The phone sees no difference.
- The mail of an agent from the person's other agents runs on the harness too: a request, a result or a return of
  `coconut_message_bot` (`gateway_bridge.harness_work_turn`). The turn runs in the chat of its work session
  (`<agent>:work:<session>`), as on the harness. It starts at once as a plain turn (`plain_turns._start_contexts`), and
  The harness runs nothing for it. The text of the turn names the sending agent and has the whole
  message, not the title that Coconut cuts at 72 characters, and its record does not repeat it. A card of such a turn
  is answered and followed up on the harness that made it while that harness is the setting
  (`gateway_chat.card_route`). The return of the result and the fuse do not change.
- A message of another Mac's agent stays on the harness: it comes from outside the Mac, and only the harness holds a flagged
  command for approval. So does the mail that such a turn sends to another agent, and its return: the new task gets
  `_outside_origin` from its source, from the assignment that it serves or its owner (`Service._store_bot_message`).
- A stop of the service ends each running turn of a harness, with its whole process group, before the Kanban claims
  end (`Runner.close`). So the recovery after the next start never queues a turn whose old command still runs, except
  a command that left the process tree of the harness.
- The harness calls the Coconut tools with the shell command `coconut` (`mote_tool.py`), which posts to
  `/v1/gateway/tools` for the turn, with the schemas of the plugin's toolset. A card or a recorded wait ends the turn.
  `coconut todos` saves the steps of an assignment for the Work view, where the harness reports its `todo_list`.
- A card that such a turn makes carries the name of the harness (`_runtime`). Its check runs on the same harness, in
  the session that made the card, while that harness is the setting (`runtimes.card_runtime`). After a change of the
  setting, its check runs on the harness, which cannot resume that session, and its instruction revision changes once. The
  service takes only `refresh_decision` from the check, and the chat gets no message of it.
- Routines run on Coconut's clock, on every harness, the harness too (`calendar_routines.py`). Each routine is a file
  `<profile>/calendar/<name>.md` in mote's calendar format; a paused one is in `calendar/paused/`, and the last start of
  each is its mark in `calendar/.ran/`. A due routine is a chat turn of its chat on the harness of the setting
  (`_chat_session`, `routine_id`, `_routine_text`): live, stoppable, silent when there is nothing to say, after a
  message of the person, and its cards are checked and answered in the session of the chat. Each scheduled time starts
  once, also across a restart, and a one-time routine's file is removed when its turn starts. Coconut's clock never runs
  a program, and ignores any other key of a file (mote's `run` too). A job with a script moves as a routine whose
  prompt first tells the agent to run the script and to stop when it prints nothing. The app's phrases (`weekdays at
  8am`, `30m`) become cron fields. A file whose job is still active does not run, so a Mac that has not moved
  works as before: cron and its mirror in Coconut are the legacy path, deleted once every Mac has moved. The
  person moves the jobs once with the agent runner stopped: `python -m coconut.calendar_routines --data-dir <dir>`
  lists what moves, stays or drops; `--move` writes the files and pauses the jobs (a rerun finishes a half move);
  `--back` pauses their files first, then enables the jobs with a future next run (the job of a one-time routine that
  ran stays disabled).
- A turn of a work session, such as a question about a Work item or a PR review, runs on the harness in the chat of its
  work session, and its text names the worktrees of that session (`gateway_chat.worktree_note`).
- No harness asks for approval: every command of the agent runs, whatever the access mode of Coconut says.
- A turn that the harness does not finish shows the harness's reason on the phone (the `detail` of its `done` event),
  not the text for the harness.
- The harness keeps no usage of a turn on another harness. At the end of each turn, the runner writes one row to the table
  `turn_usage` of the service database (`usage.record_turn_usage`), with the bridge turn ID as the key: the agent,
  the chat, the harness, the model, the tokens, and the cost when the harness gives one. A turn without tokens and
  without a cost writes no row. Claude Code gives a cost, which it computes from list prices, so the Spend screen marks
  it as an estimate. mote and Codex give tokens and no cost. Codex, and Claude
  Code from 2.1.277, report the totals of a resumed session, not of the turn: the row keeps those totals, and the
  turn counts the change since the last row of that session. The first turn of a session that began before Coconut
  kept its usage counts nothing. A Codex turn that a stop or a card ends gets no row, because Codex reports usage only
  when a turn completes. Its tokens count on the next completed turn of that session, and when the first turn of a
  session stopped, its tokens count as zero. A Claude Code turn that used several models counts under the model that
  cost most. A Codex session that changes its model keeps the name of its first model. `GET /v1/usage` and `GET /v1/bots/<id>/usage` add these rows to the sessions of the harness, in
  the same shape. A turn is in one of the two places, never in both. A harness Mac writes no row.
- A row without a cost (mote, Codex) gets an estimate when a report reads it (`usage.priced`), never in the table:
  the tokens are facts, and prices change. The price of each model and provider, in US dollars per million tokens,
  comes from `backend/coconut/prices.json`, and an entry of `<data>/prices.json` replaces the entry of the same model
  and provider. A provider of `*` matches any provider. The model ID must match exactly. Reasoning tokens cost as
  output, unless the entry has a `reasoning` price. A file with `"placeholder": true` has no prices, and a file that
  cannot be read (a link, a special file, more than 1 MiB, or a price that is not a number from 0 to 1,000,000) logs
  a warning and adds no prices. A model without a price, and a row without tokens, keep an unknown cost. A new price
  also changes the cost of past days. It shows at once on a chat, and within one minute on the report of the
  projects, which keeps its answer for 60 seconds. The harness prices its own sessions, so this file does not change them.
- `coconut_read_usage` (`usage.usage_summary`) gives an agent a short summary of that report for a Spend page: the
  last N days against the N days before, by agent, model and day (`skills/coconut/references/spend-page.md`).
- `coconut_read_agents` (`bot_profiles.agents_summary`) gives an agent the map of this Mac for a People and agents
  page: each agent with its folder, its models and turns of 30 days, its routines and its pages, and each team with
  its people and shared agents (`skills/coconut/references/people-page.md`).

#### Claude Code and Codex

- Each one signs in by itself, with the login of the person on this Mac: the Claude login of `claude`, and the
  ChatGPT login of `codex login`. Coconut copies no token. Their process inherits only a short list of variables
  of the service (`runtimes.INHERITED`: the account, shell, locale, SSH agent, certificates and login folders), so no
  key or token of the service reaches them. GitHub works as on the harness, with the gh login of the Mac. `<data>/claude-code/claude.env` and
  `<data>/codex/codex.env` (KEY=value lines) can sign them in otherwise, for example with an API key or Bedrock.
- The home is a fixed folder for each agent, because Claude Code keeps its sessions by project folder. A turn with a
  working folder of its own gets a note in its text, and Claude Code also gets that folder with `--add-dir`.
- Before each turn Coconut writes one file of instructions in the home, `CLAUDE.md` or `AGENTS.md`: the
  platform hint first, then the profile's `SOUL.md` and its memory (`runtimes.write_instructions`). Claude Code in
  print mode does not follow an import out of the project folder, and Codex has no imports, so the file holds the text. Both read a
  changed file again when a session continues. The skill `coconut-tools` and a copy of Coconut's skills
  (`runtimes.place_skills`) are in `.claude/skills` or `.agents/skills` of the home, where each harness lists the name
  and description of a skill and reads the rest when the agent needs it. The instruction revision of a card hashes that file, which changes only at the start of a turn.
- Each session root of a chat has its own session, so after Restart agents the new chat and the check of an older
  card both resume.
- Claude Code runs as `claude -p` with stream-json input and output, `--setting-sources project,local`,
  `--strict-mcp-config`, `--permission-mode bypassPermissions` and `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`. So the
  person's `~/.claude/CLAUDE.md`, skills, plugins, hooks, MCP servers and the memory of Claude Code stay out of the
  agent. The tools that schedule work for later are off. A stop is an interrupt request on the input.
- Codex runs as `codex exec --json` (`codex exec resume` for a known session) with
  `--dangerously-bypass-approvals-and-sandbox`, `--ignore-user-config`, `--ignore-rules`, the features `apps`,
  `plugins`, `memories` and `hooks` off, and each skill of the person off for the run. Codex still reads the person's
  `~/.codex/AGENTS.md`: no flag skips it. A stop is SIGINT, and the session of the chat stays whole.

#### mote

- mote (`mote_runtime.py`) runs each turn in `mote --json`.
- The profile holds the one copy of each agent's instructions, on every harness. Before each turn on mote, Coconut
  builds `SOUL.md` of the mote home from it (`mote_runtime.write_soul`): a marker line, the platform hint, the line that
  says where to edit, the profile's `SOUL.md` and `USER.md`. The agent edits the profile's `SOUL.md`, not this file.
- On mote, the memory and the learned skills are mote's own files in the mote home, inside the agent's folder. The first
  turn runs `mote --json` once, which writes mote's `config.json`, and seeds `BODY.md` with the profile's `MEMORY.md`.
  After that, Coconut never writes `BODY.md`. Each turn copies a skill file of the profile into `skills/` when it is
  missing there or older there. Coconut never removes a skill, and never touches a skill that only mote has.
- On every harness other than the harness, Coconut's own skills (`skills/` of the install, which the harness reads from
  `skills.external_dirs`) are an exact copy in the skills folder of the home, which Coconut rebuilds before each turn
  (`runtimes.place_skills`). A skill of the same name in the profile's `skills/` wins, as on the harness. A copy, not a
  link: mote's search skips links, and an edit of the copy cannot change the install folder. A folder of that name
  that Coconut did not make, such as a skill that mote learned, becomes `<name>.before-coconut` once.
- mote builds the system prompt of a chat once for each new session. So a change of the instructions reaches a chat at
  its next new session (Restart agents).
- The instruction revision of a card that a mote turn made is a hash of the built `SOUL.md`, as for `CLAUDE.md` and
  `AGENTS.md`. A change of the profile's `SOUL.md` or `USER.md` makes the card stale. A change of `BODY.md` does not.
- An earlier Coconut copied `SOUL.md` into the mote home once, and the agent edited that copy. The first build renames
  such a `SOUL.md`, which has no marker line, to `SOUL.before-one-copy.md`, which the person can delete.
- mote's model is in `<profile>/mote/config.json`, so each agent can have its own. Its key is in the service's
  environment or `<data>/mote/mote.env`, which only the mote process reads.
- On mote, the bot view of each agent carries `chat_model`, read from that file (`mote_runtime.chat_model`).
  `effective_model` stays the harness model of its other work. The apps show `chat_model` on the working line of a chat,
  and a line under the models of `/model` names it.
- On a Mac whose Claude access is Amazon Bedrock, `mote.env` holds a Bedrock API key (`AWS_BEARER_TOKEN_BEDROCK`, and
  `BEDROCK_REGION`, us-east-1 by default). The service then relays mote's model calls to Bedrock on the loopback
  (`bedrock_relay.py`): mote gets the relay's address and a token of the service, and the Bedrock key stays in the
  service. A model name without a dot, such as `claude-opus-5-5`, goes to its global inference profile.
- An agent's mote home can be a folder of a git repository, so its memory, skills and routines are files that the people
  of that repository read, change and revert (`mote_repo.py`). The profile's `mote-home.json` names it: `{"repository":
  "antiwork/gumroad-private", "folder": "agents/gumroad"}`, with an optional `branch` (main). Coconut keeps a sparse,
  partial clone with no history in `<profile>/mote-repo`, inside the profile, so no link is needed, and the home is the
  folder in it (`mote_runtime.home_of`; `profile_of` maps the home back). Before a turn Coconut commits what the folder
  still has and pulls, at most once a minute; after the turn it commits what changed in the folder, with a message that
  names the files and carries `[skip ci]`, and pushes (`Runner.after_turn`). A conflict is never settled by Coconut: the
  pull stops with both sides kept, and each turn starts with a note that asks the agent to tell the person
  (`mote_repo.notice`); a failed push keeps the commit for the next turn; a failed clone runs the turn on the harness, and a
  clone that stopped stays in `<profile>/mote-repo.partial`, which Coconut never deletes, until a person removes it. The
  transcripts, older notes of a person as they came (`sources/`), `spill/`, the `.env` files, `connectors/`, `mcp.json`, the files of Coconut and its skills, the stock
  skills of the harness (the profile's `skills/.bundled_manifest`) and the built `SOUL.md`, which holds the private
  `USER.md`, stay on the Mac: the clone's `.git/info/exclude` lists them, and `_commit` unstages `SOUL.md` even when a
  `.gitignore` brings it back, or the branch already has the file. A `SOUL.md` that an earlier Coconut pushed leaves the branch at the next push; one that a
  person may have changed there is also kept as `SOUL.edited.md`, on the Mac only, and the next turn says so
  (`mote_repo._keep_soul`). While a commit that waits holds `SOUL.md`, Coconut pushes nothing and each turn says how
  to remove it (`_held`), and so it does when git cannot tell; while a person has a rebase, a merge or a file with a
  conflict in the clone, or a file outside the folder staged, Coconut commits nothing, and while such a rebase or merge
  holds `SOUL.md` the turns run on the harness. The routines of such an agent are the files of the folder's `calendar/`
  (`calendar_routines._folders`); the first turn moves the profile's routines and their marks there. A new folder also
  takes a copy of each file of the agent's earlier `<profile>/mote` that it lacks, so the agent keeps its memory, skills
  and the sessions of its chats; the earlier home stays as it was. A link that a commit puts in the path stops the turn
  on mote before Coconut writes anything (`profiles._safe`).

### Pages as files

A Library page has two stores, and one settings row chooses the store for the whole Mac. Without the row
`pages_in_files`, Coconut keeps each page in the rows `documents` and `document_versions` (documents.RowPages). With the
row, each page is a folder `pages/<key>/` in the folder of its agent: `page.json` holds the fields, and `page.md` or
`page.html` holds the current content (page_files.FilePages). The agent folder is the agent folder folder on a full
Mac, and the declared home of the bot on a team-only Mac. Documents._pages is the one place that chooses the store, and
each caller (the Library routes, the bot tools, the team sync, the direct messages about a page) goes through it. An
agent can edit its content file directly: the edit becomes a new version when Coconut next reads the page.

The page IDs, the routes of the apps and the page entries of a team do not change, so a Mac with files and a Mac with
rows share pages as before. The person moves the pages once, with Coconut stopped:
`python3 -m coconut.page_files --data-dir <dir>` lists the plan and each problem, `--move` writes the files and turns
the row on, and `--back` writes the files back into the rows and turns it off. After every Mac has moved, these go: the
row store and the choice in Documents._pages, the switch, `--move`, `--back`, the two tables with documents.SCHEMA, and
the one-time step TeamPages._team_migrate_page_shares (page_files.py lists them).

## Team-only mode

A Mac can run a production agent with no person at it and no Coconut. To let that agent publish pages to a
team, such a Mac runs the service with `--team-only` or `COCONUT_MODE=team` (`backend/coconut/team_only.py`). The
service then keeps only the team rooms and the pages of the agents that the Mac declares. It imports nothing of the harness and
nothing of the full service, changes no harness file, starts no gateway and pairs no phone. A full service and a
team-only service never start on the data folder of the other. See [team-only mode](team-log.md#team-only-mode).

## Transport and future providers

The local Mac provider uses the relay tunnel (Noise, see [relay transport](relay-transport.md)), one-time pairing links, and device tokens bound to the phone key.
The app retains a cursor and replays ordered events after reconnecting.
The host continues while the phone is disconnected or suspended.

### Reads and retention

- The phone's reads (state, updates, events, history, cards, search, settings, learning) use their own read-only SQLite connection. A WAL reader sees the last commit. It does not wait for the service lock or for a write transaction.
- The state read pages each conversation through the `messages_chat` index and the `message_exchange_audience` list. The list holds, for each agent, the positions of the exchange rows that its conversation shows. Triggers keep it with the messages. A page reads only the newest rows of one agent. The state read also reads the tasks, the confirmed requests and the Work outcomes through indexes, so its time does not grow with the history.
- With `X-Coconut-Work: recent`, the state read and the reset of an update leave out finished Work, except the cards that the loaded messages show. A history page brings the cards of its own messages. The app has no Work list of its own, so Coconut keeps no route that stops, resumes, dismisses or archives Work.
- The service logs `coconut.request_timing` for each request from the phone: the route without IDs, the status, the time in ms, the wait of a long poll, and the stages of a state read.
- The hourly database maintenance deletes events older than 2 days, but keeps the newest 10,000. It deletes the completed receipts of outcomes that stayed idle for 7 days. It keeps the rows that a lookup still reads.
- A task that ended and did not change for 30 days is retired. Its kept events and its completed receipts go too, also when other tasks of its agent still run.
- The first pass that retires tasks copies each row that it deletes to `<data-dir>/backups/retention-<date>.sqlite3`. It starts only when the disk can keep 2 GiB free after a copy as large as the store. A backup goes after 30 days.

Provider operations cover task start, continuation, context, structured events, cancellation, and artifact retrieval through the host API.
The host owns scheduling and pending decisions. Cloud workers can implement the same operations later.
The mini encrypts notification previews and sends them through Coconut's shared Cloudflare Worker.
What notifies follows one set of notification settings of the person, for each phone and for the banners of the Mac (`notification_settings.py`, `PUT /v1/settings/notifications`): a pause, a level for people, agents, GitHub and Gmail, keywords, and a wait of the iPhone while the person works at a Mac (`PUT /v1/device/presence`). `notification_sources.py` reads the GitHub inbox and Gmail each minute and notifies each new item that the settings allow, as a push and as a banner of the Mac (`GET /v1/notifications/alerts`). See [Notification settings](team-log.md#notification-settings).
It also seals the glance of the Home Screen for each phone after the person leaves the app (`home_screen.py`): the Worker keeps the newest one for the widgets and gives it to the Live Activity, and never sees its text.
The iPhone decrypts previews locally. The relay owns the app's Apple credentials and requires verified app registration.
Agent execution and conversation storage stay on the user's Mac. Secure cloud artifacts remain a future service.
A host without the harness can run each turn with Claude's Agent SDK instead (`--provider agent-sdk`). Nothing starts it by
default. See [Coconut in the cloud](cloud.md).

## The service

The service runs on the Python of the Mac (`backend/coconut/mote_provider.py`). Each turn runs on mote. A turn of a work
session, such as a question about a Work item or a PR review, runs in the chat of that session, and its text names the
worktrees of that session, ready before the turn (`gateway_chat.worktree_note`, `work_workspace.session_worktrees`).
The work of `gateway_bridge.UNSERVED_WORK` and a status question fail with the reason. An older app that starts the
service with `--provider hermes` gets the same service. The folder of an agent is its profile folder, and its mote home
is in that folder: `COCONUT_AGENTS_HOME`, else `~/.hermes` when it exists, so the agents of an earlier version keep
their folders, else `<data>/agents`. The models come from `config.json` of the mote home. There is no trial of a second
harness on a share of the chats.
