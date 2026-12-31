# compact stats (31/12/26)

## Goal
`agent-kit stats --ticket ABC-12` shows what a whole ticket used: each run, the work between runs, and the total.

## Read first
- `plans/261231-1610-ticket-compact/plan.md` (checked facts and the contract)
- `.agent-system/stats.py` (all), `.agent-system/tests/test_stats.py`
- `.agent-system/scripts/record-session.py`; its tests in `.agent-system/tests/test_tickets.py` (read only: they must keep passing)
- `.agent-system/scheduler.py`: `ticket_records`, `find_ticket`
- `.agent-system/scripts/install.sh`: the usage comments, `STATS_ARGS`, `cmd_stats`; `.agent-system/scripts/verify.sh` "Orchestration scaffold self-test"

## Steps
1. `record-session.py`: when it updates a ticket record, keep `sessions` (contract): add the current session id if it isn't there; if the list is missing, start it with the previously
   saved `session_id` (when there was one and its transcript was saved) and then the new id. The early "nothing changed" return must still add a missing id. Errors stay silent.
2. `stats.py`, `collect`: when `state["ticket"]` is set and that ticket's record exists, the orchestrator chats (and their subagents) are only the logs of that ticket's sessions
   (`sessions` plus `session_id`), with requests in the run's window. Other chats that merely mention the run id (the leader gets reports about it) are not counted. If none of those
   logs exists any more: today's rule, but without chats of other tickets. Runs without a ticket: exactly today's code path and numbers.
   Don't import scheduler at module level if stats.py avoids it today; a small reader is fine.
3. `stats --ticket REF` (key in any case or full name; unknown -> error, exit 1; not together with `--run`):
   - rows: every run of the ticket through `for_run` (saved numbers are used as today), oldest first;
   - `between runs`: requests in the ticket's own chats that lie outside all counted windows of its runs (use each row's real `start` and the run's end, so nothing counts twice: exclude by
     request id as well), from the ticket's `created_at` until now;
   - compacts: from `compact_boundary` lines in those chats: count, and before -> after sizes. Their cost isn't logged by Claude Code: say so in one short line, only when there was a compact;
   - total: tokens, cost, time (sum of the runs' times) and fix rounds of runs + between runs. "+" and "incomplete" as today when something is missing or unpriced.
   - text output: title line, the existing table for the runs, a `between runs` line, a `total` line, the price note. `--json`: `{"ticket", "key", "title", "runs": [...], "between": {...},
     "compacts": [{"at", "before", "after"}], "total": {...}}`. A ticket without runs: show between and total, no crash.
4. `install.sh`: accept `--ticket=REF` / `--ticket REF` for stats the way `--run` is accepted, update the usage comment (`stats`, and one line `agent-kit ticket done [REF] --summary FILE
   [--report TEXT]`), and the "only apply to stats" message. It must not change how arguments of `agent-kit ticket ...` are passed on.
5. `verify.sh`: add `-u AGENT_KIT_TICKET` to the env call of the self-test, nothing else.
6. README.md (both): `stats --ticket` in the existing stats rows; `ticket done` in the existing ticket command list/table (saves the summary, reports to the leader, compacts the chat; refused while
   a run or decision is open).
7. Tests in `test_stats.py`: two runs + between + total adds up with no double count; leader chat that mentions the run isn't counted; `/clear` (two sessions) both counted; missing logs ->
   incomplete; compacts listed; key in lower case; unknown ticket; ticket without runs; JSON shape; run without ticket unchanged; hook writes `sessions` (new, /clear, old record without the
   list, unchanged session); install.sh passes `--ticket` for stats and leaves `ticket` arguments alone; verify.sh unsets the marker.

## Boundaries
**You may edit** (must match owned_paths in tasks.json):
- `.agent-system/stats.py`
- `.agent-system/scripts/record-session.py`
- `.agent-system/scripts/verify.sh`
- `.agent-system/scripts/install.sh`
- `README.md`
- `.agent-system/README.md`
- `.agent-system/tests/test_stats.py`

**You must not edit:**
- Any other file, `.agent-system/config.json`, the task file, `.orchestrator/`, other worktrees.

**You may run:**
- The commands in "Run these"; read-only git; `git add` / `git commit` on your task branch; reading any file.

**You must not run:**
- Installs or downloads; `git push`, `merge`, `rebase`, `reset --hard`, `checkout`/`switch`, `clean`; `systemctl`, `wrangler`,
  `vercel`; real `herdr`, `hc`, `herdr-app`, `claude`, `agentctl watch`, or `agent-kit` against a real workspace; anything touching
  `~/.herdr`, `~/.claude`, `~/.config/agent-hub`, `~/.local/share/agent-hub` or `~/.config/herdr-app`.
  In tests, use temporary folders and the fake runners/backends that the existing tests use. No real sleeping: inject clock and sleep.

**When to ask** (approval prompt or "blocked" report), and only then:
- a step doesn't match the code, or a test fails for a reason the plan doesn't cover -> report "blocked";
- a command needs to go outside your worktree or sandbox -> ask, or report "blocked" with the error.
Everything else allowed above: just do it. Never work around a block.

## Do not
- Refactor, rename, reformat or touch anything not listed in Steps. No new dependencies. No internal names, links or real ticket numbers (public repo): use `ABC-12`.

## Done when
- [ ] Ticket total = runs + between, with no request counted twice.
- [ ] Only the ticket's own chats count as its runs' orchestrator.
- [ ] Runs without a ticket: same numbers and text as before (existing tests pass unchanged).

## Run these
- `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests`: expect all pass
- `git diff --check`: expect no output
- `.agent-system/scripts/verify.sh --quick`: expect exit 0

## Notes
- T1 (tickets.py, `ticket done`) runs at the same time: never edit its files; in tests write `ticket.json` yourself.
- Commits are optional: leave changes uncommitted if commits are blocked; `commits` is then [].

---
<!-- Do not edit above this line after dispatch. scheduler.py appends: Worker result, Review, Integration, Final gate. -->
