# Work queues and parallel work

Coconut has no board and no queue of its own for an agent. An agent does the work, and what it cannot finish is one
blocker file (`docs/blockers.md` of `antiwork/coconut`).

## What exists

| Piece | Where |
|---|---|
| Dispatch | The service starts each queued turn at once (`service._dispatch_pending_locked`). Card follow-ups, mail from other agents and card checks start as plain turns (`plain_turns._start_contexts`). The person's turn goes first (`work_capacity.person_turn`) |
| One turn per chat | An agent's chat runs one turn at a time; work sessions run in their own chats |
| Limits | None per agent and no total limit. One card check runs at a time: the person does not see a check and cannot stop it |
| Stop | The person stops any running turn from its chat (`POST /v1/tasks/<id>/cancel`) |
| Helpers per task | Older harness only: `delegation.max_concurrent_children` per profile (`parallel_work.py`). The Coconut global value does not reach profiles that inherit it. A mote service has no such setting: nothing limits the helpers (see Helpers) |
| Where to change | No screen. On the older harness, the Coconut chat changes helpers per task with `coconut_settings` (`helpers_per_task`). On mote, `coconut_settings` refuses it |

## Read Coconut's task data

The service database is `~/Coconut/.runtime/host/coconut.sqlite3`. Tables store JSON in a `data` column, so query with `json_extract`. Open it read-only:

```
sqlite3 -readonly ~/Coconut/.runtime/host/coconut.sqlite3 "select json_extract(b.data,'$.name'), json_extract(t.data,'$.status'), count(*) from tasks t join bots b on b.id=json_extract(t.data,'$.bot_id') group by 1,2"
```

Do not run broad `find ~` searches for it; they time out.

## Start a Coconut code change from an agent's chat

1. Check open PRs in `antiwork/coconut` that touch the same code, and find a clean clone (`~/Developer/coconut`). Never work in `~/Coconut`, which is the live install.
2. Make a worktree off `origin/main` and do the change yourself: Coconut has no board to hand it to. Follow `AGENTS.md` of the repository for the PR.
3. When the person must choose or act, write one blocker file (your instructions say where and how), and go on with what you can do.
4. Report the PR and what you checked.

## Realistic limits

Every conversation works at once, so model rate limits, not the Mac, are the first ceiling. On the older harness, helpers per task = 2 keeps one task at 3 processes at most.

## Helpers

A helper is a part of your work that another run does for you, on a cheaper model. Only its answer comes back to you.

1. Use a helper for a part that stands alone, needs much reading or many steps, and has a short answer. Examples: a search over many files, a check of one claim, a summary of a long source, parts that can run at the same time.
2. Do not use a helper for a small step, a step that needs the conversation, or a decision for the person. Do not use one for a write to a place that another helper writes to.
3. Choose a model that costs less than yours, unless the part needs the strong model. On mote, a helper is a second `mote "<task>"` in your shell, and `mote -m <alias>` chooses its model. The alias must be under `models` in your `mote/config.json`. On Claude Code, use the Agent tool and its model. Check that the alias exists. Never add one.
4. The helper knows nothing of the conversation. Give the goal, the place of the files, what done looks like, and the form of the answer. Tell it to change nothing, unless the part is a change.
5. The answer is a report, not proof. Check what matters before you tell the person.
6. Start at most a few helpers at once. On mote, several `mote` calls in one reply run at the same time. A helper starts no helper. Give a helper no private fact of one member when it works for another purpose.
7. On mote, Coconut does not record the usage of a helper. After the run, record it with `/Applications/Coconut.app/Contents/Helpers/coconut usage record --agent <name> --from-mote-session <the session .jsonl>` (`references/cli.md`). If the command is not there, go on, and say in the report of the turn that the usage is missing.
