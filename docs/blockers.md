# Blockers

An agent does the work. What it cannot finish itself is one file, `blockers/<YYYY-MM-DD>-<short-name>.md`, in the
folder of the agent. The folder is the list of what waits for a person. The person sees each blocker as a card under
"Needs you" in the app.

The file is a rule of the agent, not a record of Coconut. The service of Coconut reads no file in the folder of an agent
(`backend/coconut/service.py`). It also parses no `## Options`. The program that runs the agent reads the files and
sends each one to Coconut as a question (see "Send a file" below). For a direct chat, the service makes the folder
`<data>/members/<member ID>/blockers/` for the notes of that member (`team_turns.member_rules`). It reads no file there.

## The file

The first line is `# ` and one plain sentence that says what waits. Then: what the agent tried to do, what stops it with
the real output, the one thing that unblocks it, and what the agent does the moment it is unblocked. The line
`For: <name>` names the one member who can unblock it. The optional lines `Kind:` and `Priority:` give the kind and the
priority of the question (docs/team-log.md, "A kind and a priority").

When the person must choose between ways, the file ends with a section `## Options`:

```markdown
# Choose how to ship the fix of the login loop

I fixed the loop in #812. CI is green, and the review found nothing.

## Options

- Merge now: The fix goes out with the next release.
- Merge after the release (recommended): The release stays as tested; the fix goes out on Monday.
- Close the PR: The loop stays.
```

- Each item is one choice: `- <label>` or `- <label>: <explanation>`. The section runs to the next heading or to the end.
- A label that ends with `(recommended)` is the recommended choice.
- A file without the section has the one choice "Unblocked".

## Send a file

The program that runs the agent sends each file to the member of its `For:` line with `POST /v1/gateway/messages`:
`ask` with a title, the options as texts and the file name as `key`, and `person`. The route takes 1 to 8 options of
at most 300 characters each (`team_asks.py`). The person's Mac keeps one card for each key, so a send of a changed file
changes that card. When the file is gone, the program sends `close` with the key, one line of reason and `person`. The
close resolves the card with "Handled: <reason>.".

In a turn, the agent can ask without a file: `coconut_ask` and `coconut_close_card` on `POST /v1/gateway/tools`
(`team_turns.TeamTurns.gateway_tool`). Only `coconut_ask` can give an option a task for the person's own agent
(docs/team-log.md, "A choice with a task").

A tap on an option writes "Chose: <option>" as the member's direct reply to the question (`team_asks.CHOSE`). A typed
reply writes the text without a choice. Each answer starts the next turn of the agent in its direct chat with that
member. Before a typed reply to a question with options, the turn gets one line that says the member chose no option.
A question with the one option "Unblocked" gets no such line. The agent deletes the file when the thing is done.

A phone member of a Mac with no person gets the card on the phone (docs/team-log.md, "Phones of a Mac with no person").
`person` is a name or a member ID. A name of one member with a Mac names that member, also when a phone member has the
same name. A phone that the operator linked to that member (`coconut pair ... --of`) shows the card too, and its answer
closes the card on the member's Mac.

### Reassign

A key is open for one member at a time. When an agent sends `ask` with a key to a member, each open question with the
same key of the same agent for another member of the space closes at once with "Handled: Reassigned to <name>." and
the name of the new member (`team_phone_cards.TeamPhoneCards._card_reassign`). A question that its member already
answered stays, and so does an expired question. Before it closes the card of a member with a Mac, the service reads the
log once more, so an answer that the Mac of that member already sent stops the close. Only a question older than the new
one closes, so two asks of one key at the same moment never close each other. A phone member linked to a member of the log
(`of`), and two phone members with the same `of`, are the same person, so that group closes nothing. The
service writes the close as a line of the same form as a `close` of the agent, so no Mac needs an update.

A member reassigns a blocker in the app, which lists the other members of the space ("Reassign to") and sends the typed
reply `Reassign this blocker to <name>.` as the answer. The agent then changes `For:` of the blocker file to that member.
The next send of the file asks the new member and closes the card of the first member. The agent answers the
first member with one short line, `Reassigned to <name>.`, because a turn with no message tells the member to try again.
When the name fits more than one member, the agent does not change `For:` and asks the first member which one.
A phone member gets the list in `members` of its space (docs/team-log.md, "Phones of a Mac with no person"). A member with a Mac gets it from `members` of `GET /v1/team/rooms`.

## Blocker files as to-dos

Coconut does not list blocker files as to-dos: the to-do lists left the code on 2026-12-04. The agent can show them on a
page that it writes.
