# Blockers

An agent does the work. It keeps no to-do, no card, no ask and no board task, on each harness (Hermes, mote, Claude Code,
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

## Personal: the files of this Mac (`backend/coconut/blockers.py`)

The clock of the service reads the folder of each agent, at most once each 15 seconds.

- A new file makes a card of the agent, with the one option "Unblocked". The person can also type a reply.
- A file that changed changes its card.
- A file that is gone resolves its card: the agent deletes the file when the thing is done.
- An answer is written at the end of the file and sent to the agent as the person's message in its chat. The card stays
  open until the agent deletes the file.

The instructions of each harness have the rule with the path of the folder (`blockers.RULE` in SOUL.md of a mote home
and in CLAUDE.md and AGENTS.md; its short form in the hint of the Hermes plugin). No harness has `ask`, `close_card`,
`suggest`, `kanban_create`, `kanban_comment`, `kanban_list`, `kanban_show` or `todos` (`mote_tool.BLOCKED`; the plugin
registers none): a call answers with the rule, and the service refuses it (`gateway_chat.gateway_tool`, 410).

Each read first moves the open cards of the time before blockers into files (`Blockers._move_cards`): the card is
resolved with "Moved to the blocker file ...", what waited for it ends, and the file gets its card in the same pass.
The card of the spend fuse and a question of a team agent stay cards. Not moved yet: the open tasks of the board.

## Work: the files of the team agent

The program that runs the Work agent sends each file to the person of its `For:` line with `POST /v1/gateway/messages`:
`ask` with a title, the option "Unblocked" and the file name as `key`, and `person`. The person's Mac keeps one card for
each key, so a send of a changed file changes that card. When the file is gone, the program sends `close` with the key,
one line of reason and `person`, which resolves the card. The person answers the card in the direct chat with the Work
agent, and the answer starts a turn there.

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
