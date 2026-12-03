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
| Helpers per task | the harness `delegation.max_concurrent_children` per profile (`parallel_work.py`). The Coconut global value does not reach profiles that inherit it |
| Where to change | No screen. The Coconut chat changes helpers per task with `coconut_settings` (`helpers_per_task`) |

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

Every conversation works at once, so model rate limits, not the Mac, are the first ceiling. Helpers per task = 2 keeps one task at 3 processes at most.
