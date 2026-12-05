# The People and agents page

The People and agents page is the map of this Mac. It shows who owns which agent, what each agent is for, its model, its routines, its pages and its folder. The tool `coconut_read_agents` reads the records and does the sums; this guide says what the page shows. The page is an ordinary page of the Library. Make it when the person asks for it, or from a routine.

## The recipe

The Coconut agent keeps this page, so it has one owner and one key. In another chat, hand the request to Coconut with `coconut_message_bot`.

1. Call `coconut_read_agents` (`coconut read_agents '{}'` on mote, Claude Code and Codex). It has no fields.
2. For each agent of this Mac with a `folder`, read the first paragraph of `<folder>/SOUL.md`. Write what the agent is for in at most five words. Leave the cell empty when the file is missing or says nothing about the work.
3. Before the save, read the page with `coconut_read_document` and key `people`. When its `audience` is `team`, do not save: ask the person with `coconut_ask`. The page is private. Never share it unless the person asks.
4. Save one page with `coconut_save_document`: key `people`, title `People and agents`, format `markdown`. The same key replaces the page at each run.
5. For a weekly update, write the routine file `calendar/people-page.md` (`references/routines.md`) with `when: 0 7 * * 1` and the prompt "Update the People and agents page. Follow references/people-page.md of the coconut skill."

The answer of the tool:

- `harness`: the harness of every agent of this Mac: `mote`, `claude-code` or `codex`.
- `days`: 30, the period of `turns` and `models`.
- `totals`: `agents`, `routines` and `pages` of the agents of this Mac that are not archived; `people` (the people of the spaces); `team_agents` (the agents of other Macs that a space shares).
- `agents`: the agents of this Mac, the busiest first. Each has `name`, `archived`, `folder` (null when Coconut cannot find it), `models` (the models of its turns, the most tokens first), `turns` (null when Coconut cannot read the usage of the agent now), `last_turn_days` (0 is today, null is no turn in 30 days), `routines` (`name`, `when`, `paused`) and `pages` (`key`, `title`, `audience`).
- `teams`: each space of this Mac with `name`, `people` (`name`, `this_mac`, `team_only`) and `agents` (`name`, `member`, `this_mac`, `open`). A member with `team_only` true is a Mac that runs Coconut for the team only, with no person at it. `open` true means that the agent answers every member in the chat of the space.

## Who owns an agent

- An agent of this Mac belongs to the person of this Mac. Name that person by the member of a space with `this_mac` true. Without a space, write "You".
- An agent of a space from a member with `team_only` false belongs to that person.
- An agent of a space from a member with `team_only` true belongs to the space. Write "<team name> team".
- Leave out an agent of a space with `this_mac` true: it is already an agent of this Mac.

## The layout, from top to bottom

1. The lead. With an agent of a space: "You own 3 agents on this Mac, and the Antiwork team owns 2 more. Your agents run on Codex." Name each owner that has agents of a space. Without one: "You own 3 agents on this Mac. They run on Codex." Write the harness as mote, Claude Code or Codex.
2. A metrics table: People (`totals.people`, or 1 without a space), Agents (`totals.agents` plus `totals.team_agents`), Routines, Pages. Leave out Routines or Pages when it is 0.
3. `## Who owns what`: a Mermaid `flowchart LR`. Each owner is a round node `p1([Name])` on the left. Each agent is a box `a1[Name]` on the right, with one arrow from its owner. No labels on the arrows, no colors, no subgraphs. Draw it only with 2 to 12 agents in all. With more, leave out the section: the tables below name each owner.
4. `## Your agents`: a table with the columns Agent, For, Model, Last turn. The name is in bold. Model is the first of `models`. Last turn is `last_turn_days`. Leave a cell empty when it has no value.
5. One section for each other owner, with the name of the owner as its heading, for example `## Antiwork team`: a table with the columns Agent, Mac, Team chat. Mac is the `member`. Team chat is "open" or "private". Under the last of these tables, name in one plain line each person of a space who shares no agent: "Sahil shares no agent with the team."
6. `## Routines`: a table with the columns Routine, Agent, When, State. State is "paused" or empty. Leave out State when no routine is paused. Leave out the section when no agent has a routine.
7. `## Pages`: a table with the columns Page (the `title`), Agent, Shared. Shared is "team" for an `audience` of `team`, else empty. Leave out Shared when no page is shared. Leave out the section when no agent has a page.
8. `## Folders`: a list with one item for each agent of this Mac: "Coconut: `~/.hermes/profiles/coconut`". Write the home folder as `~`. Leave out an agent with a `folder` of null.
9. At most one callout, about the most important fact, in this order:
   - An agent with a `folder` of null: a warning. "Coconut cannot find the folder of Gumroad. Restore the folder, or ask Coconut to remove the agent."
   - An agent with a routine that is not paused and `turns` 0: a warning. "Gumroad has the routine New issues, but it had no turn in 30 days. Check the routine in the app."
   - An agent with no routine and `turns` 0: a note. "Personal had no turn in 30 days and has no routine." Name each such agent.

## The rules

- Use only these blocks. No HTML, no other heading, no other table.
- Copy each name, model and number from the answer of the tool. Never invent, guess or fill a value.
- Leave out an archived agent. Under the table of your agents, write one plain line with the count: "1 archived agent is not shown."
- At most 8 rows in a table. With more, show the first 7 and one row "Other" with the count of the rest in the first cell, for example "4 more".
- Sentence case for the title, the headings and the headers. No emoji.
- A folder path is a fact of this Mac. Never put the page in a space.

How to write each value:

| Value | Write |
|---|---|
| `last_turn_days` 0 | today |
| `last_turn_days` 1 | 1 day |
| `last_turn_days` 6 | 6 days |
| `when` `0 7 * * *` | Daily 07:00 |
| `when` `0 8 * * 1-5` | Weekdays 08:00 |
| `when` `0 9 * * 1` | Mondays 09:00 |
| `when` `every 30m` | Every 30 min |
| Another `when` | Copy it |
| A count | 1,204 |

## Example

A Mac on Codex with three agents, in a space with Sahil and a Mac for the team only. This page follows each rule. A save of it gets no notes.

````markdown
You own 3 agents on this Mac, and the Antiwork team owns 2 more. Your agents run on Codex.

| People | Agents | Routines | Pages |
|---|---|---|---|
| 2 | 5 | 3 | 3 |

## Who owns what

```mermaid
flowchart LR
  p1([Gianfranco]) --> a1[Gumroad]
  p1 --> a2[Coconut]
  p1 --> a3[Personal]
  t1([Antiwork team]) --> a4[Gumclaw]
  t1 --> a5[Finance]
```

## Your agents

| Agent | For | Model | Last turn |
|---|---|---|---|
| **Gumroad** | Gumroad support and code | gpt-6.1-sol | 3 days |
| **Coconut** | Coconut app and service | gpt-6.1-sol | today |
| **Personal** | Notes and errands | | |

## Antiwork team

| Agent | Mac | Team chat |
|---|---|---|
| **Gumclaw** | Gumclaw | open |
| **Finance** | Gumclaw | private |

Sahil shares no agent with the team.

## Routines

| Routine | Agent | When | State |
|---|---|---|---|
| New issues | Gumroad | Weekdays 08:00 | |
| Weekly payouts | Gumroad | Mondays 09:00 | paused |
| Spend page | Coconut | Daily 07:00 | |

## Pages

| Page | Agent | Shared |
|---|---|---|
| Refunds | Gumroad | team |
| Signups | Gumroad | |
| Spend | Coconut | |

## Folders

- Gumroad: `~/.hermes/profiles/gumroad`
- Coconut: `~/.hermes/profiles/coconut`
- Personal: `~/.hermes`

> [!NOTE] Personal is idle
> Personal had no turn in 30 days and has no routine.
````
