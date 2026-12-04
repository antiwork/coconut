# Blockers

An agent does the work. It keeps no to-do, no card, no ask and no board task, on each harness (the harness, mote, Claude Code,
Codex). What it cannot finish itself is one file, `blockers/<YYYY-MM-DD>-<short-name>.md`. The folder is the whole list
of what waits for a person, and each harness reads and writes the same files. The person reads each file as a card in the
Inbox of the app.

A person has two agents:

- **Personal** runs on the Mac of the person. Its harness is mote when mote is installed and has a key
  (`runtimes.current`). Its blockers are in `blockers/` of its profile folder (`blockers.folder_of`), or in the mote
  home when that is a folder of a git repository.
- **Work** is the agent of the team. Each member writes to it in its direct chat. Its blockers are in its own home, on
  the Mac that runs it.

## The file

The first line is `# ` and one plain sentence that says what waits. Then: what the agent tried to do, what stops it with
the real output, the one thing that unblocks it, and what the agent does the moment it is unblocked. A blocker of the
Work agent has a second line `For: <name>`, the one team member who can unblock it.

When the person must choose between ways, the file ends with a section `## Options` (`blockers.parse_options`):

```markdown
# Choose how to ship the fix of the login loop

I fixed the loop in #812. CI is green, and the review found nothing.

## Options

- Merge now: The fix goes out with the next release.
- Merge after the release (recommended): The release stays as tested; the fix goes out on Monday.
  Your agent does: Merge #812 on Monday at 9:00 and say so in this chat.
- Close the PR: The loop stays.
```

- Each item is one choice: `- <label>` or `- <label>: <explanation>`. The section runs to the next heading or to the end.
- A label that ends with `(recommended)` is the recommended choice. The card lists it first, without the mark.
- An indented line `Your agent does: <task>` under an item is the task of that choice. The card shows it under the text,
  as on a team card. The agent gets the task with the answer only when the app sent the hash of the task that it showed.
- The id of a choice is its place in the file: `option-1`, `option-2`. It is stable while the file does not change.
- The card text is the file without the section. With no section, or with a section that does not fit (no item, more
  than 4 items, a line that is not an item, a label or explanation that is too long), the card has the one choice
  "Unblocked", and its text is the whole file.
- A typed reply is possible on each card.

## Personal: the files of this Mac (`backend/coconut/blockers.py`)

The end of each turn of an agent, on any harness, asks for a read of the folders at once
(`gateway_bridge.GatewayBridge.follow` calls `Blockers.blocker_turn_ended`). The clock of the service also reads the
folder of each agent, at most once each 15 seconds.

- A new file makes a card, with the choices of its `## Options` or the one choice "Unblocked".
- Several chats can share one home. A new file that the read at the end of a turn finds is a card of the chat of that
  turn. A new file that the clock finds is a card of the first chat of the home. The card stays in its chat.
- A file that changed changes its card.
- A file that is gone resolves its card: the agent deletes the file when the thing is done.
- An answer (a choice or a typed reply) is written at the end of the file as `## Answer of <who>, <date>` and sent to
  the agent as the person's message in its chat. The card then leaves the Inbox: a choice makes it `approved` with the
  label of the choice, and a reply makes it `replied`. The card keeps the mark of the file with the answer, so the answer
  does not bring the card back. When the agent changes the file later (a new question in the same file), the card is
  pending again with a new revision. An answer to a revision that the file no longer has is refused (409).

The instructions of each harness have the rule with the path of the folder (`blockers.RULE` in SOUL.md of a mote home
and in CLAUDE.md and AGENTS.md; its short form in the hint of the harness plugin). No harness has `ask`, `close_card`,
`suggest`, `kanban_create`, `kanban_comment`, `kanban_list`, `kanban_show` or `todos` (`mote_tool.BLOCKED`; the plugin
registers none): a call answers with the rule, and the service refuses it (`gateway_chat.gateway_tool`, 410).

Each read first moves the open cards of the time before blockers into files (`Blockers._move_cards`): the card is
resolved with "Moved to the blocker file ...", what waited for it ends, and the file gets its card in the same pass.
The choices of a card with 1 to 4 choices become the section `## Options`, so the card of the file has the same buttons.
A file that an earlier run wrote with the text "The choices of the card:" stays as it is.
The card of the spend fuse and a question of a team agent stay cards.

On a service without the harness (`--provider mote`), each read also moves the open tasks that only the harness runs
(`Blockers._move_board_tasks`, `gateway_bridge.UNSERVED_WORK`): a native outcome of the board of an older build, a message
of another Mac's agent and the work it led to, an audit of a work source, a cron run. mote has no board and no
approvals, so such a task has no runner. Its file has the title, what the person asked, where the task stood, and two
choices: "Do it now", which sends the work to the agent in its chat, and "Drop it". The task ends as cancelled with
"Moved to the blocker file ...". The tasks of the chats and of the work sessions, such as a question about a Work item
or a PR review, run on mote and stay tasks.

## Work: the files of the team agent

The program that runs the Work agent sends each file to the person of its `For:` line with `POST /v1/gateway/messages`:
`ask` with a title, the option "Unblocked" and the file name as `key`, and `person`. The person's Mac keeps one card for
each key, so a send of a changed file changes that card. When the file is gone, the program sends `close` with the key,
one line of reason and `person`, which resolves the card. The person answers the card in the direct chat with the Work
agent, and the answer starts a turn there. A phone member of a team-only Mac gets the card on the phone (docs/team-log.md, "Phones of
a Mac for a team only"). `person` is a name or a member ID. A name of one member with a Mac names that member, also when a
phone member has the same name. A phone that the operator linked to that member (`coconut pair ... --of`) shows the card
too, and its answer closes the card on the member's Mac.

## The team: blocker files as to-dos (`backend/coconut/github_todos.py`)

An agent whose home is in the repository of the to-dos (`agents/<home>/` of antiwork/gumroad-private, the setting
`COCONUT_TODO_REPOSITORY`) has its files in `agents/<home>/blockers/`, and every Mac with a GitHub login lists them in
`/v1/todos`, the to-dos of Grow, Support and Ship, beside the issues:

- A file that names an open issue of the repository on a line `Issue: <link or #number>` takes the row of that issue,
  with its number, list and assignees. A file whose issue is closed is done: the person answered there.
- A file without an issue is a row of Ship of its own, below zero in number, for the person of its line `For:`, on the
  day of its name.
- While the last part of a file is an answer (`## Answer of ...`, `blockers.answered`), it waits for its agent and has
  no row.
- The folders of the agents of this Mac are left out (`Blockers.blocker_folders`): their files are its cards.

Mark as done and Won't do, the hold menu of a row, send `PATCH /v1/todos {file, sha, reason}`. The Mac writes the answer
at the end of the file as a commit of its GitHub login, only while the file is the version that the person read (`sha`,
409 when the agent changed it), and the agent finishes the work and deletes the file. Until the team moves off GitHub
issues (Sahil, 2026-12-02: "for now until we move off GitHub issues"), the issue of the file gets the answer too, as a
comment that names its author, the agent. The files replace the issues of the agents: that move deletes the issues of
the list and the comment.
