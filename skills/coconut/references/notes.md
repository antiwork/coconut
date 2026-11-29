# Notes from the person

A note is a message that the person sends to keep, not a task: a voice note, a quote, a link for later, or a mixed list of thoughts. The person can start it with "note". Your own folder is your profile folder: your Hermes home on Hermes, and the parent folder of your home on mote, Claude Code and Codex. The paths below are in that folder.

## Save it first

1. Before you do anything else, save the note exactly as you got it as a new file `notes/raw/<UTC date and time>-<short-name>.md`, for example `notes/raw/2026-11-29T1430Z-book-ideas.md`.
2. Never change or delete a file in `notes/raw/`.

## Sort each part

- A fact, a quote, an idea or a link goes to a page of `notes/wiki/`. Use one Markdown file for each subject. Make a new page only when no page fits.
- Keep `notes/wiki/index.md` current: one line for each wiki page, sorted by category.
- For each note, append one line to `notes/wiki/log.md`: `## [date] note | title`.
- A thing that the person must do goes to `notes/wiki/todo.md` as one line with the date. Coconut has no personal to-do yet.
- A part that is work for another agent of this Mac goes to that agent with `coconut_message_bot`. On mote, Claude Code and Codex, run `coconut message_bot '<json>'` (skill coconut-tools). Send only that part of the text. Never send a personal part to a work agent.
- When a part is not clear, ask the person one short question with `coconut_ask` (`coconut ask` on the other harnesses). Do not guess.

## Answer

Tell the person in one or two lines what went where. Always answer: never stay silent after a note.

## Find a note later

1. Read `notes/wiki/index.md` first.
2. Read the pages that it names.
3. The index works up to some hundreds of pages. With more pages, search the files, for example with `grep -ril <word> notes/wiki`.
