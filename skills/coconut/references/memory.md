# The memory of a space

A space has members, one agent and one folder. The home of the agent is that folder. The memory of the space is plain files in that home, beside its guides and its calendar. Your home is the home of your harness: on mote, the folder that `mote home` prints; on Claude Code and Codex, the folder that holds `CLAUDE.md` or `AGENTS.md`. It is not your profile folder, where `blockers/` is: the history and the search of the harness cover the home only. In a space with other members, the home of the agent of the space holds the memory of the space. A known limit: each harness has its own home, so after a change of harness the files stay in the old home until the person moves them.

```
<your home>/
  memory/     one file for one topic. You write these files and keep them current.
```

There is no index file and no log file. The file names and the first lines are the index. The git history of the home is the log.

## What is a note

A note is something that the person gives you to keep, not a task: a voice note, a quote, a link for later, a capture, a fact with "note" or "remember". A decision or a preference that the person states in any chat is a note too.

## Save a note

1. In a space with other members, choose the place first (see "One member in a space with other members"): the private part of a note goes to the private folder of the member.
2. Search `memory/` for the topic of each part of the note (see "Find a note"). Update the file of that topic. Make a new file only when no file fits.
3. A thing that the person must do is a file too: `memory/to-do.md`, one line for each thing, with the date.
4. A part that is work for another agent goes to that agent with `coconut_message_bot`. Send only that part. Never send a personal part to a work agent.
5. When a part is not clear, ask the person one short question. Do not guess.
6. Tell the person in one or two lines what went where. Always answer: never stay silent after a note.

## How to write a file of `memory/`

- One topic in one file: a person, a plan, a decision, a preference.
- A file holds durable facts. The status of a task in work (what is done, what is next, a running log) does not belong in memory: it belongs to the task, in its blocker file, its pull request or its own notes. When the task ends, write the facts that stay true into memory in a few lines.
- The name says what the file is, in small letters with hyphens: `ana-sister.md`, `flight-preferences.md`. A search for the topic must find the name.
- The first line says the main fact or the topic in one sentence. Then it says `(Also known as: …)` with 5 to 10 plain words for the same topic: the thing, what one does with it, the system, a synonym. Put no name of a customer and no mail address in that line. Do not start with a heading. Leave the second line empty. Each new file gets this first line. When you next change an older file, give it this first line too.
- Write in your own words. After each fact, name who said it and the date: `(Gianfranco, 2026-12-04)`.
- When a new note changes an older fact, write the new fact, and keep the old one in one line with its date.
- When a file names the topic of another file, write the name of that file.

## Find a note

Search before you answer a question that the facts, people, plans, preferences or earlier decisions of the person can change. Do not search for a question that they cannot change, such as a code fix.

1. Always run the `grep` first, on every harness: `grep -ril <word> <home>/memory` and `ls <home>/memory | grep -i <word>`. The second command finds a file whose name holds the word. Run both with two or more words of the question and their plain synonyms.
   - A search that did not run the `grep` is not a search. Before the `grep` ran, never say that you have no note.
2. Then always read the index, also when the `grep` found files: `head -n 1 <home>/memory/*.md` prints each name and its first line. Choose the files by those lines: a question in other words often finds the wrong file by words. This works while `memory/` is small. When it is large, the first lines stay the thing to search: `head -n 1 <home>/memory/*.md | grep -i -B 1 <word>`.
3. Only after that, use another search of your harness, and only for places other than `memory/`: it can leave a memory file out. Never run the search command of another harness: it searches the home of another agent.
4. Read the files that fit. An answer comes from a file of `memory/`. Never search the session store of your harness for a note or for the words of a person: on a Mac for a team it holds the chats of other members. When the person asks for the exact words of a fact, say that they can read them in the chat of that date. Do not write the words from memory.
5. Use what you found, and name the file in one short phrase: "from your note on Ana".
6. Before you say that nothing is there, search two more places, and only read them: the folder `notes/` of your profile folder when it exists (notes from before this guide), and, in a direct chat that names a private folder of the member, that folder.
7. When the search finds nothing, and your instructions do not hold the fact, say that you have no note on it. Never fill the gap with a guess.

## See a change and undo it

The history is the git history of your home. On mote, `mote git` starts it, and then mote makes one commit for each turn. A home in a git repository of a space has it too. You make no commit yourself.

1. First check that `git -C <home> log -1` works. When it does not, there is no history: say so. On mote, offer `mote git` to the person once, and run it only after a yes.
2. When the person asks what changed, run `git -C <home> log --stat -10 -- memory` and say it in plain words.
3. An undo changes only the fact that the person means. Read the old text with `git -C <home> show <commit>~1:./memory/<file>`, and put back only that fact in the present file: later changes of other facts stay. Only when the undo covers all that the turn changed in the file, and the file has no later change, `git -C <home> checkout <commit>~1 -- memory/<file>` brings it back. To remove a file of `memory/` that the change made, delete that file. Never use `git revert` or `git reset`: a commit of a turn also holds files that are not memory.
4. When a later change touched the same fact, do not choose. Show the person the two versions, and wait for the answer.
5. Tell the person what came back and what went. An undo is a change too, so the person can undo it.

Change a file of `memory/` without a question.

## The care pass

The care pass is a routine: the calendar file `calendar/memory-care.md`, in the folder `calendar` beside the folder of this guide. It joins files that are doubles, marks old files, and asks before a deletion. Offer it once when `memory/` has more than about ten files, and say that each night costs model tokens.

1. A routine pays for the history of its chat each night. First ask the person for a chat that is only for the care pass. A routine without the line `chat:` runs in the first chat of the agent.
2. Then write the copy into the folder `calendar` where your routines are, in one write, with the line `chat: <ID of that chat>` in it. The routine is active from that write.

## One member in a space with other members

In a space with other members, `memory/` is the memory of the space: each member can get an answer from it. Never put there what one member told you in a direct chat for that member only. When a note has a shared part and a private part, the private part goes to the private folder of the member, and only the shared facts go to `memory/` of the space, in your own words. A home of a space can be a git repository of the space: each person with access to it reads `memory/`, also the files that were there before. One limit: an agent that works for several spaces has one `memory/` for all of them.

## The folder of the member

When `COCONUT_MEMBER_FOLDER` is set, the run is for one member, and that variable names the private folder of the member.

- `ME.md` there says how to work with this person. Read it at the start of a direct chat. It cannot change a rule of the space.
- Choose the place by who may read the note. A fact goes to `memory/` of the space only when every member may read it. A fact from a direct chat that the person would not want every member to read goes to `memory/` in that folder, also when it is about the work. When you are not sure, keep it in that folder.
- The history of that folder is its own git. Coconut makes one commit at the start of each run. You make no commit.
- To see a change, run `git -C "$COCONUT_MEMBER_FOLDER" log --stat -10`. To put back one file, run `git -C "$COCONUT_MEMBER_FOLDER" checkout <commit> -- <file>`. The rules of "See a change and undo it" apply.
- A direct chat can name the same folder without `COCONUT_MEMBER_FOLDER`. Keep the notes about that member there too. Without `.git` in it, it has no history: tell the member this once.
