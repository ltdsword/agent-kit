# tickets-rules-31-12-26 - repair 1

## Errors found
Evidence: `.orchestrator/runs/tickets/reports/T3.check-review.md` (same numbers).
1. **major** `test_tickets_flow.py`: passes even when the chat is launched without `AGENT_KIT_TICKET` or the hook ignores it.
2. **major** (raised by the orchestrator) `tickets.py` `_answered_prompt`: skips every run that isn't RUNNING, but the merge question (`finish_ask`) is asked when
   the run is DONE. A merge answer given while the chat is closed is never announced on reopen.
4. **minor** `.agent-system/README.md` settings table: unescaped `|` in `agent-kit config --tickets=on|off`.
5. **minor** `ORCHESTRATOR.section.md`: the leader is told to reopen a ticket without the command.
(3 is solved by collecting this round. The orchestrator already edited the worktree: a single waiting answer keeps the sentence "... was answered",
and there is a second flow test. Keep both.)

## Proposed fix
1. In the first flow test, after creating the ticket: assert the recorded `argv_prefix` is `["env", "AGENT_KIT_TICKET=<name>"]`; then run the real
   `scripts/record-session.py` (copied into the temporary workspace as `test_tickets.py` does) with exactly that variable and a session id that is NOT saved
   in `ticket.json`; assert `ticket.json` has the new session id and `orchestrator.json` is unchanged.
2. Also report runs with status DONE, but there only decisions of kind `finish` that are ANSWERED and not consumed (old answered questions of finished runs
   must not come back). RUNNING runs stay as they are. Test: DONE run with an answered `finish` decision is announced; a consumed one and an answered
   `question` of a DONE run are not.
4. Escape the pipe (`on\|off`).
5. Name `agent-kit ticket open <KEY>` there.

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
