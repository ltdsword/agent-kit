# deadlines kit (29/12/26)

## Goal
Every question and decision expires at most 24 hours after it was opened, silently and without approving anything, and a
run decision can no longer be copied into the questions inbox.

## Read first
- `plans/261229-1113-deadlines/plan.md`
- `.agent-system/scheduler.py`: `finish_ask`, `decision_ask`, `ensure_inbox`, `inbox_ask`, `prune_inbox_decisions`,
  `decision_answer`, `decision_cancel`, `decision_wait`, `decision_list`, `_write_decision_file`, `build_parser` (`ask`,
  `decision ask`, `finish ask`), `_decision_cli`, `main`.
- `.agent-system/agentctl.py`: `make_decisions`, `prune_inbox` inside `watch`, the `ask` parser and its forwarding in `main`.
- `.agent-system/scripts/hub-hooks.py`; `.agent-system/templates/ORCHESTRATOR.section.md` ("Finish", "Asking", "Agent Hub messages").

## Steps
1. `scheduler.py`: add `MAX_DEADLINE_HOURS = 24` and module helpers:
   - `expires_at(d)`: aware UTC datetime = `d["expires_at"]`, else `d["created_at"]` + 24h; naive values are UTC;
     `None` when neither parses.
   - `is_expired(d, at=None)`: status is `PENDING`, `expires_at(d)` is not `None` and is `<= at` (default: current UTC time).
2. `decision_ask(..., deadline_hours: float | None = None)`: `None` means 24. Raise
   `SchedulerError("--deadline must be more than 0 and at most 24 hours")` for NaN, `<= 0` or `> 24`. Take one creation
   time; store `created_at` and `expires_at` in the same format as `now()`. Add `expires_at` to the returned dict.
   `inbox_ask` and `finish_ask` take and pass on `deadline_hours`.
3. Add `--deadline HOURS` (float, optional, help says default and maximum 24) to `ask`, `decision ask`, `finish ask` and
   `agentctl ask`, and pass it through. `agentctl ask` forwards it only when given.
4. `_expire(state, d)`: set `status="CANCELLED"`, `expired=True`, `cancel_reason=f"Expired: no answer by {expiry}"`,
   `cancelled_at=now()`; write the decision file; `log_event(state, "decision_expired", id=did)`. It must not change any
   task, append to a task file, alert, or type anything to the orchestrator.
5. `expire_due_decisions() -> int`: scan `store.list_runs()` without the lock; for each run with an expired decision open a
   `txn`, re-check under the lock and `_expire` it. Never write a run that has nothing due. One broken run must not stop the
   others. Call it at the start of `decision_ask`, `decision_list`, and in `agentctl.watch`'s `prune_inbox()` helper.
6. `decision_answer`: if the decision `is_expired`, persist the expiry and then raise
   `SchedulerError(f"{did} expired at {expiry}; nothing was approved. Open a new decision if it is still needed")`.
   `txn` does not save when its body raises, so finish the expiring `txn` before raising.
7. `decision_wait`: never return early because of an expiry. While the decision `is_expired` or has `expired: True`, keep
   sleeping until the wait's own timeout, then return `{"decision": did, "status": "EXPIRED", "result": "timeout"}`.
   Answered and manually cancelled decisions still return at once.
8. `_write_decision_file`: add `- Deadline: <expires_at>` after `- Opened:` when set, and `- Cancelled: <cancel_reason>`
   when there is one.
9. `open_run_decision(text) -> tuple[str, str] | None`: the first `(run_id, did)` of a non-inbox run whose decision is
   PENDING, not expired, and whose id occurs in `text` as a whole word (`\bD[0-9]+\b`, case-sensitive).
   `inbox_ask` raises when title or question matches:
   `SchedulerError(f"{did} is already open as a decision in run {run}: don't ask it again as a question. Wait with "
   f"`scheduler.py decision wait --run {run} --id {did}`")`.
10. `hub-hooks.py`, `_pretool`: before creating anything, check header + question of every item with `open_run_decision`.
    If any matches, create no question at all and return a deny whose reason carries the same pointer. Other calls: unchanged.
11. `agentctl.make_decisions`: add `"expires_at"` (ISO string from `expires_at(item)`, or `None`).
12. `hub/protocol/schemas/protocol.schema.json`, `$defs.Decision.properties`: add `expires_at` = Timestamp or null, with a
    description; do NOT add it to `required`. Regenerate with `npm run gen` (updates `types.gen.ts` and the kit's schema
    copy; never edit those by hand). Add fixture `Decision.expired.json` (`local_status` CANCELLED, `expires_at` set,
    `cancel_reason` "Expired: ...") and register it wherever the fixture list requires.
13. `ORCHESTRATOR.section.md`, keeping its style and length:
    - Decision vs question: anything inside a run (merge, approval, blocker, repair, scope, abandon) is a decision,
      opened with `decision ask` / `finish ask`; `scheduler.py ask` / `agentctl ask` is only for small questions outside a run.
      Never ask the same thing twice.
    - "Asking" (step 2) and "Finish" (step 5): when `decision ask` / `finish ask` prints `hub: online`, print the decision in
      chat, start a background `decision wait --run <run> --id D<n>`, end the turn, and do not use the question popup.
      When it prints `hub: offline`, use the clickable popup as today.
    - "Agent Hub messages": replace "ask every question with `agentctl ask`" by the rule above.
    - Deadlines: default and maximum 24h, `--deadline <hours>` for shorter. Expiry approves nothing and sends no message;
      leave the run as it is, never treat it as an answer, never re-ask on your own.
14. Tests (inject times by editing `expires_at` in saved state; no real sleeping):
    - default 24h; 0, 25 and NaN refused; a shorter deadline is stored; an old decision without `expires_at` uses created + 24h;
    - the sweep expires only due items, leaves task states unchanged, and does not rewrite runs with nothing due;
    - a late answer is refused and the expiry is saved; `finish apply` with an expired decision is refused;
    - `decision_wait` on an expired decision returns only at its own timeout; a manual cancel still returns at once;
    - `inbox_ask` refuses a title naming an open run decision, and accepts it once that decision is answered;
    - the hook creates no question when one of several questions names an open run decision; an ordinary one still goes to the
      inbox (extend the existing fake scheduler with `open_run_decision`);
    - `make_decisions` emits `expires_at` and validates against the schema; `agentctl ask --deadline` is forwarded.

## Boundaries
**You may edit** (must match owned_paths in tasks.json):
- `.agent-system/scheduler.py`
- `.agent-system/agentctl.py`
- `.agent-system/scripts/hub-hooks.py`
- `.agent-system/templates/ORCHESTRATOR.section.md`
- `.agent-system/hub-protocol.schema.json`
- `.agent-system/tests/test_scheduler.py`
- `.agent-system/tests/test_agentctl.py`
- `.agent-system/tests/test_hub_hooks.py`
- `hub/protocol/**`

**You must not edit:**
- Any other file, the task file, `.orchestrator/`, other worktrees.
- In `hub/protocol`: only the schema, generated types, fixtures and their registration.\n
**You may run:**
- The commands in "Run these"; read-only git; `git add` / `git commit` on your task branch; reading any file.

**You must not run:**
- Installs or downloads (`npm install`, `npm ci`, `pip`); `git push`, `merge`, `rebase`, `reset --hard`, `checkout`/`switch`,
  `clean`; `wrangler`, `vercel`, `systemctl`, `install.sh`, `agent-kit`; `herdr`/`hc`/`agentctl` against real sessions;
  anything touching `~/.herdr`, `~/.config/agent-hub`, `~/.local/share/agent-hub` or `~/.config/herdr-app`.

**When to ask** (approval prompt or "blocked" report), and only then:
- a step doesn't match the code, or a test fails for a reason the plan doesn't cover -> report "blocked";
- a command needs to go outside your worktree or sandbox -> ask, or report "blocked" with the error.
Everything else allowed above: just do it. Never work around a block.

## Do not
- Refactor, rename, reformat or touch anything not listed in Steps.

## Done when
- [ ] No decision can stay open past 24h, and an expired one can never be answered or used.
- [ ] Expiry sends nothing to the orchestrator and does not end a wait early.
- [ ] A question naming an open run decision is refused by both `ask` and the hook.
- [ ] The orchestrator rules no longer tell Opus to show a decision twice.

## Run these
- `python3 -m pytest -q -p no:cacheprovider .agent-system/tests`: expect all pass
- `cd hub/protocol && source ~/.nvm/nvm.sh && nvm use 24 && npm run gen && npm test`: expect all pass
- `.agent-system/scripts/verify.sh --quick`: expect exit 0

## Notes
- `hub/node_modules` is installed in your worktree by the orchestrator; if it is missing, report "blocked".
- Status stays `CANCELLED` on purpose: the hub needs no new status value. `expired` is local state only, never synced.
- `decision_ask` is also used by tests that compare returned dicts; adjust only those broken by the new key.

---
<!-- Do not edit above this line after dispatch. scheduler.py appends: Worker result, Review, Integration, Final gate. -->
