# The Spend page

The Spend page shows the person what the agents of this Mac cost: the total, each agent, each model and each day. It is an ordinary page of the Library. Make it when the person asks for it, or from a routine each morning.

## The recipe

1. Call `coconut_read_usage` (`coconut read_usage '{}'` on mote, Claude Code and Codex). `days` is 7 unless the person asks for another period.
2. Before the save, read the page with `coconut_read_document` and key `spend`. When its `audience` is `team`, do not save: ask the person with `coconut_ask`. The Spend page is private. Never share it unless the person asks.
3. Save one page with `coconut_save_document`: key `spend`, title `Spend`, format `markdown`. The same key replaces the page at each run.
4. For each morning, write the routine file `calendar/spend-page.md` (`references/routines.md`) with `when: 0 7 * * *` and the prompt "Update the Spend page. Follow references/spend-page.md of the coconut skill."

The answer of the tool: `start` and `end` (the dates of the period), `total` (`cost_usd`, `before_usd`, `change`, `turns`, `estimate_share`), `agents` (the most cost first: `agent`, `cost_usd`, `before_usd`, `change`, `turns`, `turn_cost_usd`, `cost`), `models` (`model`, `cost_usd`, `tokens`, `cost`), `daily` (`day`, `agent`, `cost_usd`), and `price_file` when a turn of mote, Claude Code or Codex used a model without a price. `change` is a percent against the period before. A `cost` is `exact`, `estimate` (from list prices), `partial` (only the known part: some usage has no price) or `unknown`. A model with a `cost_usd` of null, or an agent with a `cost` of `unknown`, has an unknown cost: never write $0.00 for it.

## The layout, from top to bottom

1. A lead sentence with the period and the total.
2. A metrics table with four tiles: Spend, Change, Turns, Estimate (`estimate_share` as a percent). Four tiles make two rows of two on a phone. The agent that spent most and the cost of one turn are in the table of agents. Leave out a tile whose number is null: a tile with text turns the row into a table.
3. `## Spend by day`: a bar chart of `daily`, `x` `day`, `y` `cost_usd`, `series` `agent`: put the rows of `daily` in `data` as they are. The bars stack by agent.
4. `## Agents`: a table with the columns Agent, Spend, Turns, Per turn, the most spend first.
5. `## Models`: a table with the columns Model, Spend, Tokens.
6. One callout, only when something needs attention. An agent with a `change` of 100 or more: name it with both amounts. A model with a `cost` of `unknown` or `partial`: name the model. With a `price_file`, say that its price goes in that file. Without it, say that Hermes prices that model. When both facts apply, write the unknown cost.

## The rules

- Use only these blocks. No HTML, no other heading, no other table.
- Copy each number from the answer of the tool. Never invent, guess or fill a number.
- Write "estimate" after an amount whose cost is an estimate, for example `$15.20 estimate`. Write "partial" after a partial amount. Leave the cell empty for an unknown cost.
- Money: two decimals from $1 up (`$46.10`), cents below $1 (`$0.14`), three decimals below one cent (`$0.004`). A change has a sign and no decimal (`+12%`, `-8%`). Tokens are short (`41.2M`, `830k`).
- At most 8 rows in a table. With more, show the first 7 and one row "Other" with the sum of the rest.
- Sentence case for the title, the headings and the headers. No emoji.
- With no turns in the period, save the lead sentence "Your agents had no turns from <start> to <end>." and nothing more.
- With turns but no known cost, the lead says that the cost of the period is unknown, and the callout names the models without a price.

## Example

````markdown
Your agents spent $46.10 from Nov 23 to Nov 29, up 12% from the week before.

| Spend | Change | Turns | Estimate |
|---|---|---|---|
| $46.10 | +12% | 337 | 33% |

## Spend by day

```chart
{"type": "bar", "x": "day", "y": "cost_usd", "series": "agent", "y_label": "US dollars", "title": "Nov 23 to Nov 29", "data": [
  {"day": "2026-11-23", "agent": "Coconut", "cost_usd": 3.10}, {"day": "2026-11-23", "agent": "Gumroad", "cost_usd": 1.20}, {"day": "2026-11-23", "agent": "Personal", "cost_usd": 0.40},
  {"day": "2026-11-24", "agent": "Coconut", "cost_usd": 4.20}, {"day": "2026-11-24", "agent": "Gumroad", "cost_usd": 1.80}, {"day": "2026-11-24", "agent": "Personal", "cost_usd": 0.20},
  {"day": "2026-11-25", "agent": "Coconut", "cost_usd": 2.80}, {"day": "2026-11-25", "agent": "Gumroad", "cost_usd": 2.10}, {"day": "2026-11-25", "agent": "Personal", "cost_usd": 0.60},
  {"day": "2026-11-26", "agent": "Coconut", "cost_usd": 5.60}, {"day": "2026-11-26", "agent": "Gumroad", "cost_usd": 1.50}, {"day": "2026-11-26", "agent": "Personal", "cost_usd": 0.30},
  {"day": "2026-11-27", "agent": "Coconut", "cost_usd": 4.90}, {"day": "2026-11-27", "agent": "Gumroad", "cost_usd": 2.60}, {"day": "2026-11-27", "agent": "Personal", "cost_usd": 0.50},
  {"day": "2026-11-28", "agent": "Coconut", "cost_usd": 3.30}, {"day": "2026-11-28", "agent": "Gumroad", "cost_usd": 2.90}, {"day": "2026-11-28", "agent": "Personal", "cost_usd": 0.20},
  {"day": "2026-11-29", "agent": "Coconut", "cost_usd": 4.40}, {"day": "2026-11-29", "agent": "Gumroad", "cost_usd": 3.10}, {"day": "2026-11-29", "agent": "Personal", "cost_usd": 0.40}]}
```

## Agents

| Agent | Spend | Turns | Per turn |
|---|---|---|---|
| Coconut | $28.30 | 210 | $0.13 |
| Gumroad | $15.20 estimate | 96 | $0.16 |
| Personal | $2.60 | 31 | $0.08 |

## Models

| Model | Spend | Tokens |
|---|---|---|
| claude-opus-5-5 | $38.90 | 41.2M |
| claude-sonnet-5-5 | $7.20 | 12.6M |

> [!WARNING] Gumroad doubled
> Gumroad spent $15.20 this week against $6.90 the week before. Its cost is an estimate.
````
