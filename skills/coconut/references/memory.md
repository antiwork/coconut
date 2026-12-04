# The memory of a space

A space is one agent and its home. The memory of the space is plain files in that home, beside its guides and its calendar. Your home is the home of your harness: on mote, the folder that `mote home` prints; on Claude Code and Codex, the folder that holds `CLAUDE.md` or `AGENTS.md`. It is not your profile folder, where `blockers/` is: the history and the search of the harness cover the home only. In a team space, the home of the team agent holds the memory of the team.

```
<your home>/
  memory/     one file for one topic. You write these files and keep them current.
  sources/    each note, capture and voice gist as it came. You add files. You never change one.
```

There is no index file and no log file. The file names and the first lines are the index. The git history of the home is the log.

## What is a note

A note is something that the person gives you to keep, not a task: a voice note, a quote, a link for later, a capture, a fact with "note" or "remember". A decision or a preference that the person states in any conversation is a note too.

## Save a note

1. Save the note exactly as you got it as a new file `sources/<UTC date and time>-<short-name>.md`, for example `sources/2026-12-04T0703Z-flight-preferences.md`. `date -u +%Y-%m-%dT%H%MZ` prints the time.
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

1. Search by words: `mote recall <words>` where that command exists, else `grep -ril <word> memory`. Try a second word for the same thing.
2. When the words find nothing, read the index: `head -n 1 memory/*.md` prints each name and its first line.
3. Read the files that fit. Read a file of `sources/` only when you need the exact words.
4. Use what you found, and name the file in one short phrase: "from your note on Ana".
5. When the search finds nothing, say that you have no note on it. Never fill the gap with a guess.

## See a change and undo it

The history is the git history of your home. On mote, `mote git` starts it, and then mote makes one commit for each turn. A home in a git repository of a team has it too. You make no commit yourself.

1. First check that `git -C <home> log -1` works. When it does not, there is no history: say so. On mote, offer `mote git` to the person once, and run it only after a yes.
2. When the person asks what changed, run `git -C <home> log --stat -10 -- memory sources` and say it in plain words.
3. To bring one file back, run `git -C <home> checkout <commit>~1 -- memory/<file>`. To remove a file that the change made, delete the file.
4. To undo one whole turn, run `git -C <home> revert --no-commit <commit>`. Always give `--no-commit`.
5. When git reports a conflict, run `git -C <home> revert --abort`. Then bring the old text back by hand, and tell the person what you did.
6. When the undo brings back a fact that a file of `sources/` contradicts, add one line to the file of `memory/`: `Kept by the person on <date>, against <source>`. Without that line, the care pass applies the source again.
7. Tell the person what came back and what went. An undo is a change too, so the person can undo it.

Change a file of `memory/` without a question. Change a note, a capture or a voice gist of the person only when the person asks.

## The care pass

The care pass is a routine: the calendar file `calendar/memory-care.md`, in the folder `calendar` beside the folder of this guide. It joins files that are doubles, marks old files, and asks before a deletion. Offer it once when `memory/` has more than about ten files, and say that each night costs model tokens.

1. Copy that file to the folder `calendar` where your routines are.
2. In the copy, replace each `HOME` with the full path of your home.
3. A routine pays for the history of its chat each night. Ask the person for a chat that is only for the care pass, and add the line `chat: <ID of that chat>` to the copy.

## One member in a team space

In a team space, `memory/` is the memory of the team: each member can get an answer from it. Never put there what one member told you in a direct chat for that member only. On a Mac for a team only, a direct chat names the private folder of the member: keep the notes about that member there, as plain files. That folder is outside your home, so it has no history and no undo. Tell the member this once.
