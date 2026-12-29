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

## Worker result - attempt 1 (29/12/26 11:41)

- Status: **done** (worker worker-1, branch `agent/deadlines-t1`)
- Commits: none, changes left uncommitted (orchestrator commits after review)
- Files: `.agent-system/agentctl.py`, `.agent-system/hub-protocol.schema.json`, `.agent-system/scheduler.py`, `.agent-system/scripts/hub-hooks.py`, `.agent-system/templates/ORCHESTRATOR.section.md`, `.agent-system/tests/test_agentctl.py`, `.agent-system/tests/test_hub_hooks.py`, `.agent-system/tests/test_scheduler.py`, `hub/protocol/fixtures/Decision.expired.json`, `hub/protocol/schemas/protocol.schema.json`, `hub/protocol/src/types.gen.ts`
- Scope: OK
- Tests reported:
  - `python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 1
  - `python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 0
  - `cd hub/protocol && source ~/.nvm/nvm.sh && nvm use 24 && npm run gen && npm test` -> exit 0
  - `python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 0
  - `python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 0
  - `cd hub/protocol && source ~/.nvm/nvm.sh && nvm use 24 && npm run gen && npm test` -> exit 0
  - `.agent-system/scripts/verify.sh --quick` -> exit 0
- Risks: none
- Not done: none
- Full diff: `.orchestrator/runs/deadlines/reports/T1.diff`

````text
 .agent-system/agentctl.py                       |  10 +-
 .agent-system/hub-protocol.schema.json          |   2 +
 .agent-system/scheduler.py                      | 225 +++++++++++++++++++-----
 .agent-system/scripts/hub-hooks.py              |  23 +++
 .agent-system/templates/ORCHESTRATOR.section.md |  32 ++--
 .agent-system/tests/test_agentctl.py            |   8 +-
 .agent-system/tests/test_hub_hooks.py           |  35 ++++
 .agent-system/tests/test_scheduler.py           | 126 +++++++++++++
 hub/protocol/fixtures/Decision.expired.json     |  24 +++
 hub/protocol/schemas/protocol.schema.json       |   2 +
 hub/protocol/src/types.gen.ts                   |   4 +
 11 files changed, 429 insertions(+), 62 deletions(-)
````

(diff is 835 lines; read the full diff file)

## Checks started (29/12/26 11:42)

- Review: `deadlines-t1-rev`; model `claude-opus-5-5`; effort `high`; Code Mode `False`
- Test: `deadlines-t1-test`; model `claude-opus-5-5`; effort `high`; Code Mode `True`

## Checks: PASS (29/12/26 11:45)

- review: **PASS** — T1 does all 14 task steps. Decisions get 24h default/maximum deadlines with --deadline on ask, decision ask, finish ask and agentctl ask. A quiet expiry sweep runs in decision_ask, decision_list and agentctl watch. Late answers are refused after the expiry is saved. decision_wait runs to its own timeout and returns EXPIRED. Decision files show Deadline/Cancelled lines. open_run_decision blocks duplicate questions in both inbox_ask and the AskUserQuestion hook, which creates nothing when any item matches. make_decisions emits expires_at, and the schema, generated types and fixture are updated (fixtures are picked up by glob). The orchestrator rules are rewritten so a decision is shown once. I re-ran the kit test suite: 340 passed, exit 0. All changes are in owned paths. There are three minor robustness/maintainability notes and no blocker or major issues.
  - Report: `.orchestrator/runs/deadlines/reports/T1.check-review.md`
- test: **PASS** — All four commands exited 0 in worktree worker-1. 1) .agent-system/tests pytest: 340 passed, 133 subtests passed (80.43s). 2) hub/protocol on node v24.22.1: npm run gen, then npm test (check-gen plus vitest) passed 78/78 tests in 1 file. 3) and 4) verify.sh --quick: PASS both times (1 check run, git diff --check). gen produced no new working-tree changes. No findings.
  - Report: `.orchestrator/runs/deadlines/reports/T1.check-test.md`

## Review round 1: PASS (29/12/26 11:45)

- Verdict: **PASS** -> task is now PASSED (fix rounds used: 0/2)
- Reviewed HEAD: d2b1513949c3, commits d2b1513949c3

# T1 independent review (check 96f1fd0290aeb7b3)

**Verdict: PASS**

**Summary:** T1 adds 24h deadlines to decisions. The new pieces are `MAX_DEADLINE_HOURS`, `expires_at`/`is_expired`, `--deadline` on `ask`/`decision ask`/`finish ask`/`agentctl ask`, a quiet `_expire` and `expire_due_decisions` sweep, refusal of late answers, an expiry-aware `decision_wait`, and Deadline/Cancelled lines in decision files. It also adds `open_run_decision`, which blocks duplicate questions in both `inbox_ask` and the AskUserQuestion hook, emits `expires_at` in `make_decisions`, and updates the protocol schema, generated types and fixture. The orchestrator rules are rewritten too. All 14 steps are done and match the task file. No blocker or major issues. Three minor robustness/maintainability notes follow.

| Check | Result | Evidence |
|---|---|---|
| Done when: no decision open past 24h; expired never answered/used | met | `decision_ask` validates 0<h<=24 and stores `expires_at`. `decision_answer` expires inside the txn, then raises after it commits. `finish_apply` refuses a CANCELLED decision (`test_finish_apply_refuses_an_expired_decision`). |
| Done when: expiry silent, wait not ended early | met | `_expire` only updates the decision, writes its file and logs `decision_expired`. Nothing touches tasks, alerts or the orchestrator, which the sweep test checks (`alert.assert_not_called`, tasks/packet unchanged). `decision_wait` sleeps until its own timeout, then returns `EXPIRED`/`timeout` (`test_expired_decision_waits_until_its_own_timeout`). A hub answer to an expired decision is acked REJECTED in `agentctl._deliver_command`, and no notice is typed. |
| Done when: question naming open run decision refused by ask and hook | met | `inbox_ask` checks `open_run_decision` before `ensure_inbox`. The hook checks every item first and creates nothing when one matches (`test_pretool_preflights_all_questions_for_open_run_decisions`). |
| Done when: rules no longer show a decision twice | met | ORCHESTRATOR.section.md Finish step 5, Asking step 2 and Agent Hub messages now say: hub online means print in chat, run a background `decision wait`, and no popup. Deadline rules were added. |
| Tests | `python3 -m pytest -q -p no:cacheprovider .agent-system/tests`: exit 0, 340 passed, 133 subtests (I re-ran it) | log: `.orchestrator/runs/deadlines/logs/checks-T1-96f1fd0290aeb7b3/review-pytest.log`. npm gen/test not re-run here: the parallel test check covers it, and the worker reported exit 0. |
| Scope | OK | All 11 files are owned paths. Schema copy matches source (same blob hashes `26b6bc0..e5f20d3`). The new fixture is picked up by directory glob in `contract.test.ts` and `test_hubschema.py`, so it needs no registration. |
| Concurrency | OK | The sweep scans without the lock and checks again inside `txn`. It raises `_NoDueDecisions` so `txn` does not save. `decision_ask` is never called inside a `txn`, so the sweep at its start cannot lock against itself. |
| Correctness / security | OK (minor notes below) | |

**Findings:**
1. **minor**: `.agent-system/scheduler.py:2864`: `expire_due_decisions` silently swallows every exception with `except Exception: continue` and logs nothing. This hides programming errors as well as broken runs. The separate `except _NoDueDecisions: continue` at :2862 does the same thing and is redundant. Also, `_expire` writes the decision `.md` file before `txn` saves state. If `store.save` fails, the file says CANCELLED/Expired while the state stays PENDING.
2. **minor**: `.agent-system/scheduler.py:2823`: `open_run_decision` loops over `store.list_runs()`, which returns state JSON unvalidated, and calls `state.get` without a guard. One malformed `state.json` (valid JSON but not a dict, like the `[]` used in the sweep test) raises AttributeError. That breaks `scheduler.py ask`, `agentctl ask`, and every AskUserQuestion routed by the hook, which falls back to the generic "Could not route" deny. `decision_list` has the same fragility already, but this check now sits on the question path.
3. **minor**: `.agent-system/scripts/hub-hooks.py:105`: `_pretool` tells the duplicate refusal from other `SchedulerError`s by matching a substring of the message (`"is already open as a decision in run"`). It also repeats the generic deny dict that the `except Exception` branch already returns. Rewording the message in `scheduler.py` would quietly turn the pointer back into the generic deny. A dedicated exception subclass or a returned match would be sturdier.

**Required fixes:** none (PASS).

**Unresolved questions:** none.

### Known issues (accepted: no fix rounds left)

Minor, from the review: (1) expire_due_decisions skips unreadable runs without logging, and a decision file is written before the state is saved; (2) open_run_decision fails on a state.json that is valid JSON but not an object; (3) the hook recognises a duplicate refusal by its message text.

## Integration: merged (29/12/26 11:45)

- On `agent/integration-deadlines` at 00fc6716de6e; `.agent-system/scripts/verify.sh --quick` passed (log `.orchestrator/runs/deadlines/logs/post-merge-T1-a1.log`)

## Final gate: PASS (29/12/26 12:12)

- `.agent-system/scripts/verify.sh` exit 0 on agent/integration-deadlines at 43e9c59bb323 (log `.orchestrator/runs/deadlines/logs/verify-1798521082.log`)
- Task MERGED; run DONE

## Finished (29/12/26 13:48)

- merged into hub/plan (decision D1)
