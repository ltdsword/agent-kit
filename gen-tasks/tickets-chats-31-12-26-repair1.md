# tickets-chats-31-12-26 - repair 1

## Errors found
Evidence for all: `.orchestrator/runs/tickets/reports/T1.check-review.md` (same numbers) and its `review-repro.log`.
1. **major** `kitstart.py` `find_orchestrator` (both conditions): an unnamed hc terminal has `name == pane_id` (see `_hc_record`), so the "no name" guard never fires.
2. **major** `tickets.py` `_ticket_state`: `done` is a live, finished turn (`READY_STATES`), not closed; an absent chat is always closed.
3. **major** `tickets.py` `_new`: an unreadable `--brief` leaves a folder that blocks the ticket.
4. **minor** `_new` starts without `live()`; a name clash is found only by hc, after the ticket is saved.
6. **minor** `_note`: the brief is written, then an undeliverable message exits 1 without saying so; a retry adds the note twice.
7. **minor** `launch`, `agent_not_ready`: the start prompt is never sent and the user isn't told.
8. **minor** `records()`, `_runs`, `_answered_prompt`, `kitstart.ticket_names()`, `record-session.py`: a non-UTF-8 file raises UnicodeDecodeError.
9. **minor** `main()` repeats the checks of `require()`.

## Proposed fix
1. One helper in `kitstart.py`: ticket chat = name in ticket names, or (`name` missing or equal to `pane_id`) and `pane_id` in ticket terminals. Use it
   in both places. Test through the real `S.Hc` with a fake runner.
2. `absent` -> `closed`; `working`/`blocked` -> `working`; `idle`/`done` -> `open`; error -> `unknown`. Correct the test that asserts the wrong state.
3. Read the brief (UTF-8 text) before making the folder; on any later failure before `ticket.json` is saved, remove only the files and folder this
   call made. Test: failed brief, then the corrected retry succeeds.
4. Unless `--no-start`, call `live()` before creating anything: a clash, an already live chat of that name or an unreachable Herdr refuses the
   command and leaves nothing behind. With `--no-start` don't start the connector.
6. After the brief is written, a failed or impossible delivery prints "updated brief for <name>; the open chat was not told: <reason>" and exits 0. A
   closed chat is only "updated brief for <name>".
7. Add to that message for a new chat: "then type: Read .orchestrator/tickets/<name>/brief.md and start".
8. Catch `ValueError` too (it covers JSONDecodeError and UnicodeDecodeError) at each place.
9. `require(cfg, env, herdr=None)` does all checks once, for an injected backend too; `main` just calls it.
(Finding 5 is fixed by task T2; nothing to do here.)
Each of 1-4 and 6 gets a test that fails without the fix.

## Boundaries
- Same as the original task file's Boundaries, except: none.

## Do not
- Rewrite earlier work or touch files not listed in Proposed fix.

## Run these
- `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests`: expect all pass
- `bash -n .agent-system/scripts/install.sh`: expect exit 0
- `.agent-system/scripts/verify.sh --quick`: expect exit 0

## Deliver
- Same branch, keep earlier changes. Overwrite the report JSON at the same path;
  `commits` lists ALL task commits since base_sha (or [] if commits are blocked).
