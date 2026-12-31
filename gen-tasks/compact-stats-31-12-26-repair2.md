# compact-stats-31-12-26 - repair 2

## Errors found
Evidence: `.orchestrator/runs/compact/reports/T2.check-review.md` and the `repro.py` / `repro.log` it names.
1. **major** `stats.py`: a ticket's run can finish (merge answer) after a later run of the same ticket was created or even finished. Their windows then overlap: requests, workers in the
   same worktree slot, cost and time count twice, or a run gets a start after its end.
2. **minor** `stats.py`: with two chats in one run, each chat is counted from its own last user message but the row stores the earliest start: a request can be lost.
4. **minor** `stats.py`: `_ticket_request_entries` copies the parsing of `claude_requests`.
(3 is accepted as it is.)

## Proposed fix
1. Split the ticket's timeline so windows can never overlap. One helper gives a ticket run's counted window, used by BOTH `collect` and `ticket_stats`:
   - order the ticket's runs by (created_at, run_id);
   - end = min(`window(state, now)[1]`, created_at of the next run); never before the run's own created_at;
   - earliest allowed start = the end of the previous run in that order (as counted here); the start found by `request_start` is limited by it, and is never after created_at;
   - a request exactly on a border belongs to one run only.
   This replaces `_previous_ticket_end`. The result must be the same whichever run is saved first. All roles (orchestrator, scout, workers, checkers) and `times` use this window.
   Work after the cut (e.g. carrying out run 1's merge while run 2 is active) counts for the later run or as between runs: that is fine.
2. For a ticket run: first find the start over all its chats, then collect every chat (and subagents) from that one start.
4. One parser: let `claude_requests` build on the function that also returns the timestamp. Its results stay exactly the same.
Runs without a ticket: same numbers as before.

Tests: r1 10:10-10:45 and r2 10:30-10:40 with 3 unique requests plus a worker request in the shared slot during r2: saved in both orders and not saved -> unique counts, cost, and total
time equal to the covered span, no negative time, no false "incomplete"; two chats interleaved before `run create` -> no request lost; the earlier tests keep passing.

## Boundaries
- Same as the original task file's Boundaries, except: none.

## Do not
- Rewrite earlier work or touch files not listed in Proposed fix: only `stats.py` and `tests/test_stats.py` this round.

## Run these
- `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests`: expect all pass
- `git diff --check`: expect no output
- `.agent-system/scripts/verify.sh --quick`: expect exit 0

## Deliver
- Same branch, keep earlier changes. Overwrite the report JSON at the same path;
  `commits` lists ALL task commits since base_sha (or [] if commits are blocked).
