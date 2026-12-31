# compact-stats-31-12-26 - repair 1

## Errors found
Evidence: `.orchestrator/runs/compact/reports/T2.check-review.md` (same numbers).
1. **major** `stats.py`: when one user message leads to two runs of a ticket, run 2's window reaches back over run 1 (`request_start`), so requests, cost and time count twice in the total.
3. **minor** `stats.py`: between-run usage ignores the subagent logs of the ticket's chats (`<session>/subagents`), although runs count them.
4. **minor** `README.md` (stats row) and `.agent-system/README.md` (stats row): unescaped `|` inside a table cell.
(2 is dropped: the original Step 2 sentence "If none of those logs exists any more: today's rule, but without chats of other tickets" no longer applies.
Missing ticket logs must give `missing: ["orchestrator"]` and "incomplete", as now. Add a small test for exactly that: another chat mentions the run, it isn't counted.)

## Proposed fix
1. In `collect`, for a run whose ticket record exists: the start found by `request_start` may not go back before the end of any earlier run of the same ticket (earlier = created before
   this one; its end = `window(...)[1]`). Requests exactly at that border count in one run only. Runs without a ticket: unchanged. Already saved `stats.json` rows may still overlap: that is
   acceptable only if the ticket total still counts nothing twice, so check what is true for rows saved by this same code and test it: one chat, one user message, two runs -> request count,
   tokens, cost and time of the total equal the unique ones.
3. Include `<session>/subagents/**/*.jsonl` of the ticket's chats in the between-run requests, deduplicated by message id like the rest. Test it.
4. Escape both as `\|`.

## Boundaries
- Same as the original task file's Boundaries, except: none.

## Do not
- Rewrite earlier work or touch files not listed in Proposed fix.

## Run these
- `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests`: expect all pass
- `git diff --check`: expect no output
- `.agent-system/scripts/verify.sh --quick`: expect exit 0

## Deliver
- Same branch, keep earlier changes. Overwrite the report JSON at the same path;
  `commits` lists ALL task commits since base_sha (or [] if commits are blocked).
