# The memory of a space

A space is one agent and its home. The memory of the space is plain files in that home, beside its guides and its calendar. Your home is the home of your harness: on mote, the folder that `mote home` prints; on Claude Code and Codex, the folder that holds `CLAUDE.md` or `AGENTS.md`. It is not your profile folder, where `blockers/` is: the history and the search of the harness cover the home only. In a team space, the home of the team agent holds the memory of the team. A known limit: each harness has its own home, so after a change of harness the files stay in the old home until the person moves them.

```
<your home>/
  memory/     one file for one topic. You write these files and keep them current.
  sources/    each note, capture and voice gist as it came. You add files. You never change one.
```

There is no index file and no log file. The file names and the first lines are the index. The git history of the home is the log.

## What is a note

A note is something that the person gives you to keep, not a task: a voice note, a quote, a link for later, a capture, a fact with "note" or "remember". A decision or a preference that the person states in any conversation is a note too.

## Save a note

1. In a team space, choose the place first (see "One member in a team space"): a note with a private part does not go into `sources/` of the team as it came. Else save the note exactly as you got it as a new file `sources/<UTC date and time>-<short-name>.md`, for example `sources/2026-12-04T0703Z-flight-preferences.md`. `date -u +%Y-%m-%dT%H%MZ` prints the time.
2. Never change, move or delete a file in `sources/`. The one exception: the person asks you in this chat to change that file.
3. Search `memory/` for the topic of each part of the note (see "Find a note"). Update the file of that topic. Make a new file only when no file fits.
4. A thing that the person must do is a file too: `memory/to-do.md`, one line for each thing, with the date.
5. A part that is work for another agent goes to that agent with `coconut_message_bot`. Send only that part. Never send a personal part to a work agent.
6. When a part is not clear, ask the person one short question. Do not guess.
7. Tell the person in one or two lines what went where. Always answer: never stay silent after a note.

## How to write a file of `memory/`

- One topic in one file: a person, a plan, a decision, a preference.
- The name says what the file is, in small letters with hyphens: `ana-sister.md`, `flight-preferences.md`. A search for the topic must find the name.
- The first line says the main fact in one sentence, with the words that a person would search for. Do not start with a heading. Leave the second line empty.
- Write in your own words. After each fact, name its source: `(sources/2026-12-04T0703Z-flight-preferences.md)`.
- When a new note changes an older fact, write the new fact, keep the old one in one line with its date, and name both sources.
- When a file names the topic of another file, write the name of that file.

## Find a note

Search before you answer a question that the facts, people, plans, preferences or earlier decisions of the person can change. Do not search for a question that they cannot change, such as a code fix.

1. Search by words in `memory/` of your home: `grep -ril <word> <home>/memory`. Try a second word for the same thing. Use `mote recall <words>` only when your harness is mote: on another harness it searches the home of another agent.
2. When the words find nothing, read the index: `head -n 1 <home>/memory/*.md` prints each name and its first line.
3. Read the files that fit. An answer comes from a file of `memory/`. A file of `sources/` alone is not a fact, because the person can have undone it: read one only for the exact words of a fact that `memory/` still has.
4. Use what you found, and name the file in one short phrase: "from your note on Ana".
5. Before you say that nothing is there, search two more places, and only read them: the folder `notes/` of your profile folder when it exists (notes from before this guide), and, in a direct chat that names a private folder of the member, that folder.
6. When the search finds nothing, and your instructions do not hold the fact, say that you have no note on it. Never fill the gap with a guess.

## See a change and undo it

The history is the git history of your home. On mote, `mote git` starts it, and then mote makes one commit for each turn. A home in a git repository of a team has it too. You make no commit yourself.

1. First check that `git -C <home> log -1` works. When it does not, there is no history: say so. On mote, offer `mote git` to the person once, and run it only after a yes.
2. When the person asks what changed, run `git -C <home> log --stat -10 -- memory sources` and say it in plain words.
3. An undo changes only the fact that the person means. Read the old text with `git -C <home> show <commit>~1:./memory/<file>`, and put back only that fact in the present file: later changes of other facts stay. Only when the undo covers all that the turn changed in the file, and the file has no later change, `git -C <home> checkout <commit>~1 -- memory/<file>` brings it back. To remove a file of `memory/` that the change made, delete that file. Never use `git revert` or `git reset`: a commit of a turn also holds files that are not memory.
4. Leave `sources/` as it is, unless the person asks to change a source.
5. When a later change touched the same fact, do not choose. Show the person the two versions, and wait for the answer.
6. When the undo brings back a fact that a file of `sources/` contradicts, add one line to the file of `memory/`: `Kept by the person on <date>, against <source>`. Without that line, the care pass applies the source again.
7. Tell the person what came back and what went. An undo is a change too, so the person can undo it.

Change a file of `memory/` without a question. Change a note, a capture or a voice gist of the person only when the person asks.

## The care pass

The care pass is a routine: the calendar file `calendar/memory-care.md`, in the folder `calendar` beside the folder of this guide. It joins files that are doubles, marks old files, and asks before a deletion. Offer it once when `memory/` has more than about ten files, and say that each night costs model tokens.

1. A routine pays for the history of its chat each night. First ask the person for a chat that is only for the care pass. A routine without the line `chat:` runs in the first chat of the agent.
2. Then write the copy into the folder `calendar` where your routines are, in one write, with the line `chat: <ID of that chat>` in it. The routine is active from that write.

## One member in a team space

In a team space, `memory/` is the memory of the team: each member can get an answer from it. Never put there what one member told you in a direct chat for that member only. When a note has a shared part and a private part, the private part and the note as it came go to the private folder of the member, and only the shared facts go to `memory/` and `sources/` of the team, in your own words. A team home can be a git repository of the team: each person with access to it reads those two folders. Two limits: when a home becomes such a repository, the files that are already in the two folders go there too. An agent that works for several teams has one `memory/` for all of them. On a Mac for a team only, a direct chat names the private folder of the member: keep the notes about that member there, as plain files. That folder is outside your home, so it has no history and no undo. Tell the member this once.
