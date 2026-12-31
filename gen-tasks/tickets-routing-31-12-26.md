# tickets routing (31/12/26)

## Goal
A run can belong to a ticket, and an answer from Agent Hub reaches the chat that owns the run instead of always the leader.

## Read first
- `plans/261231-1413-ticket-chats/plan.md` (the shared contract: follow it exactly)
- `.agent-system/scheduler.py`: `create_run`, the `run` parser and its handler in `main`, `status`, `validate_state`, `Store.list_runs`
- `.agent-system/agentctl.py`: `_herdr_record`, `_herdr_record_for_workspace`, `_orchestrator_alive`, `_type_hub_notice`, `_deliver_command`,
  `_retry_hub_notices`, `_retry_hub_commands`, `_new_delivery_schedule`, `watch`
- `.agent-system/tests/test_agentctl.py` (delivery and watch tests), `.agent-system/tests/test_scheduler.py` (`create_run` tests)

## Steps
1. `.agent-system/scheduler.py`:
   - Module functions `ticket_records(ws) -> list[dict]` (reads `.orchestrator/tickets/*/ticket.json`, skips unreadable or non-dict files or ones without a
     string `name`, sorted by name) and `find_ticket(ws, ref)` (key in any case, or full name; SchedulerError if missing).
   - `create_run(..., ticket=None)`: resolve with `find_ticket`, store `state["ticket"] = name`; without a ticket the key is absent.
   - `next_ticket_run_id(ticket)`: base = lower-case key, else the name cut to 34 characters without a trailing `-`; result `<base>-<n>`, n = 1 +
     the highest n among existing run ids of the form `<base>-<digits>`.
   - CLI `run create`: `--ticket REF`; default from the environment variable `AGENT_KIT_TICKET`. `--run` becomes optional only when there is a ticket
     (else the same kind of error as today: `--run is required`). `run status` output includes `ticket` when set.
2. `.agent-system/agentctl.py`:
   - `_run_ticket(ws, run_id)`: the ticket record of that run, or None (no run, no ticket, unreadable: None).
   - `_ticket_record(ws, ticket, cfg, runner)` -> (record, state, target, backend) by the ticket's terminal name on the `hc` backend only; a record whose
     resolved cwd isn't the workspace -> state "absent". It never falls back to the leader's terminal or a cwd match.
   - One function decides the target for a notice: for a command with a `run_id` whose run has a ticket (answers, question replies, and other replies
     to that run's decisions) -> the ticket chat. If it is deliverable, send there. If it is `absent`: send the leader
     "<notice> The chat of ticket <key or name> is closed; the answer is saved. Open it with: agent-kit ticket open <key or name>. Don't carry it out here."
     (a non-answer reply says "the message was not delivered there" instead of "the answer is saved"). `unknown` or not deliverable -> held and retried
     like today, and the target is decided again at each retry. Everything else, including typed prompts and runs without a ticket -> exactly today's path.
   - Retry entries keep what is needed to decide again (the run id); entries without it behave as today.
   - `_herdr_record_for_workspace` cwd fallback: skip agents whose name is a ticket name of this workspace. The recorded-terminal step: skip it if the
     found record's name is a ticket name.
   - `watch`: the leader being gone ends the connector only if no ticket chat of this workspace is live either. Look tickets up only when the leader is
     absent, so the normal loop makes no extra calls. While only a ticket chat is live the leader is reported absent as today and typed prompts are held.
3. Tests in `test_scheduler.py` (ticket stored / absent, unknown ticket refused, run id numbering with gaps and 10+, long names stay valid run ids, env
   default, `--run` still required without a ticket) and `test_agentctl.py` (answer and question reply to the owning chat, two tickets each get their own,
   closed chat -> leader text, chat closes between retries, unknown -> retried and not sent to the leader, run without ticket unchanged,
   same terminal name in another workspace ignored, cwd fallback ignores ticket chats, watch stays while a ticket chat is live and ends after it closes).

## Boundaries
**You may edit** (must match owned_paths in tasks.json):
- `.agent-system/scheduler.py`
- `.agent-system/agentctl.py`
- `.agent-system/tests/test_scheduler.py`
- `.agent-system/tests/test_agentctl.py`

**You must not edit:**
- Any other file, `.agent-system/config.json`, the task file, `.orchestrator/`, other worktrees.

**You may run:**
- The commands in "Run these"; read-only git; `git add` / `git commit` on your task branch; reading any file.

**You must not run:**
- Installs or downloads; `git push`, `merge`, `rebase`, `reset --hard`, `checkout`/`switch`, `clean`; `systemctl`, `wrangler`,
  `vercel`; real `herdr`, `hc`, `herdr-app`, `claude`, `agentctl watch`, or `agent-kit` against a real workspace; anything touching
  `~/.herdr`, `~/.claude`, `~/.config/agent-hub`, `~/.local/share/agent-hub` or `~/.config/herdr-app`.
  In tests, use temporary folders and the fake runners/backends that the existing tests use.

**When to ask** (approval prompt or "blocked" report), and only then:
- a step doesn't match the code, or a test fails for a reason the plan doesn't cover -> report "blocked";
- a command needs to go outside your worktree or sandbox -> ask, or report "blocked" with the error.
Everything else allowed above: just do it. Never work around a block.

## Do not
- Refactor, rename, reformat or touch anything not listed in Steps. No new dependencies.

## Done when
- [ ] An answer for a ticket's run is typed only into that ticket's chat, or, if it is closed, reported to the leader; never into another ticket's chat.
- [ ] Runs without a ticket and workspaces without tickets behave exactly as before (existing tests pass unchanged).
- [ ] The answer itself is always recorded, whatever happens to the notice.
- [ ] The connector stays connected while any ticket chat is live.

## Run these
- `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests`: expect all pass
- `.agent-system/scripts/verify.sh --quick`: expect exit 0

## Notes
- Task T1 writes the ticket files at the same time (tickets.py, kitstart.py): don't create or edit those; tests write `ticket.json` themselves.
- Only one RUNNING run at a time stays the rule: don't change that check.
- Public repo: neutral examples only (`ABC-12 Sample feature`); no real ticket numbers, usernames, hosts or personal paths.

---
<!-- Do not edit above this line after dispatch. scheduler.py appends: Worker result, Review, Integration, Final gate. -->

## Worker result - attempt 1 (31/12/26 14:36)

- Status: **done** (worker worker-2, branch `agent/tickets-t2`)
- Commits: none, changes left uncommitted (orchestrator commits after review)
- Files: `.agent-system/agentctl.py`, `.agent-system/scheduler.py`, `.agent-system/tests/test_agentctl.py`, `.agent-system/tests/test_scheduler.py`
- Scope: OK
- Tests reported:
  - `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 1
  - `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 0
  - `.agent-system/scripts/verify.sh --quick` -> exit 0
- Risks: none
- Not done: none
- Full diff: `.orchestrator/runs/tickets/reports/T2.diff`

````text
 .agent-system/agentctl.py             | 109 +++++++++++---
 .agent-system/scheduler.py            |  61 +++++++-
 .agent-system/tests/test_agentctl.py  | 267 ++++++++++++++++++++++++++++++++++
 .agent-system/tests/test_scheduler.py |  75 +++++++++-
 4 files changed, 485 insertions(+), 27 deletions(-)
````

(diff is 718 lines; read the full diff file)

## Checks started (31/12/26 14:37)

- Review: `tickets-t2-rev`; model `claude-opus-5-6`; effort `medium`; Code Mode `False`
- Test: `tickets-t2-test`; model `claude-opus-5-6`; effort `medium`; Code Mode `True`

## Checks: FAIL (31/12/26 14:39)

- review: **FAIL** — Answers and replies for a ticket's run go to the owning chat, closed chats are reported to the leader, retries choose the target again, and the scheduler changes match the task. The full suite passes (367 tests, 133 subtests) and only owned files changed. The verdict is FAIL for one reproduced major defect: the connector disconnects while a ticket chat is live if the leader's state is 'unknown' rather than 'absent'. Two minor gaps also concern 'unknown' terminals.
  - Report: `.orchestrator/runs/tickets/reports/T2.check-review.md`
- test: **PASS** — All three commands exited 0. The full pytest suite reported 367 passed and 133 subtests passed in 70.75s; both verify.sh --quick runs reported PASS with 1 check run each. In this repository quick mode ran only git diff --check, so test coverage comes from the pytest command alone. No findings.
  - Report: `.orchestrator/runs/tickets/reports/T2.check-test.md`

## Review round 1: MAJOR_FIX (31/12/26 14:40)

- Verdict: **MAJOR_FIX** -> task is now FIX_REQUIRED (fix rounds used: 0/2)
- Reviewed HEAD: 7a2314fe9238
- Notes: Connector can end while a ticket chat is live when the leader is unknown

# T2 review: FAIL

**Summary:** Answers and replies for a ticket's run go to the owning chat, closed chats are reported to the leader, retries choose the target again, and the scheduler changes match the task. The full suite passes (367 tests, 133 subtests) and only owned files changed. The verdict is FAIL for one reproduced major defect: the connector disconnects while a ticket chat is live if the leader's state is 'unknown' rather than 'absent'. Two minor gaps also concern 'unknown' terminals.

| Check | Result | Evidence |
|---|---|---|
| Done when: answers reach only the owning chat, or the leader if closed | met | `_notice_target`, `.agent-system/agentctl.py:1329`; delivery tests pass |
| Done when: runs without a ticket behave as before | met | existing tests pass; without a ticket, `_notice_target` uses the previous leader lookup |
| Done when: the answer is always recorded | met | `decision_answer` runs before the notice is sent |
| Done when: connector stays while a ticket chat is live | **not met** | finding 1, `review-repro.log` |
| Tests | full suite exit 0; `verify.sh --quick` exit 0 (both re-run by reviewer) | `review-pytest.log`, `review-verify.log` |
| Scope | OK | only the four owned files; captured diff matches the worktree |
| Correctness / security | finding 1; no security issue found | `.agent-system/agentctl.py:1728` |

**Findings:**

1. **major** `.agent-system/agentctl.py:1728`: watch checks ticket chats only when orch_state == 'absent'. When the leader is 'unknown' for two loops, it says goodbye 'orchestrator_gone' even though a ticket chat is live. Reproduced with ticket-a 'working' in two cases: the leader closed plus two other Claude chats in the folder, and the leader terminal live without a readable status. Both ended after 1 sleep; the control with an absent leader stayed connected. This breaks Done-when 'The connector stays connected while any ticket chat is live'. Step 2 says to look tickets up only when the leader is absent, but this branch already treats 'unknown' as gone. Fix: also look tickets up for 'unknown', at least before ending, and add a test.
2. **minor** `.agent-system/agentctl.py:467`: _ticket_record checks cwd only for known states, because _herdr_record drops the record when the state is 'unknown'. A live same-name terminal in another workspace with no reported status therefore returns 'unknown' instead of the required 'absent'. Reproduced with cwd /elsewhere and status null. The notice is held and, if that lasts, dropped after 10 minutes without telling the leader; the answer itself stays recorded.
3. **minor** `.agent-system/agentctl.py:490`: The recorded-terminal step skips a ticket chat only when a record is returned. If orchestrator.json points at a ticket chat whose state is 'unknown', the record is None, so the function returns 'unknown' with the ticket terminal as the leader target instead of skipping it. Found by reading the code; not reproduced. Fix: also compare the recorded terminal itself with the ticket names, and handle an address whose name cannot be read.

**Required fixes:** finding 1. Findings 2 and 3 are not blocking.

**Logs:**

- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T2-f3c6193314d7a67a/review-pytest.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T2-f3c6193314d7a67a/review-verify.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T2-f3c6193314d7a67a/review-repro.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T2-f3c6193314d7a67a/review-repro.py`

## Opus decision D1 (routine repair) (31/12/26 14:40)

- Action: repair
- Reason: Independent review FAIL: connector ends while a ticket chat is live if the leader is unknown (reproduced), plus two related unknown-state gaps

## Fix round 1/2: errors and proposed fix, sent to worker-2 (31/12/26 14:40)

- Fix file: `gen-tasks/tickets-routing-31-12-26-repair1.md` (same worker, branch and worktree)
### Errors found
1. **major** `.agent-system/agentctl.py`, `watch`: ticket chats are looked up only when the leader's state is `absent`. A leader that is `unknown` for
   two loops ends the connector although a ticket chat is live. Evidence: `.orchestrator/runs/tickets/logs/checks-T2-f3c6193314d7a67a/review-repro.log`
   (leader closed plus two other Claude chats in the folder; leader terminal without a readable status).
2. **minor** `_ticket_record`: the cwd is compared only for known states, because `_herdr_record` drops the record when the state is `unknown`. A
   same-name terminal of another workspace without a reported status gives `unknown` instead of `absent`; its notice is dropped after 10 minutes.
3. **minor** `_herdr_record_for_workspace`, recorded-terminal step: if the recorded terminal is a ticket chat whose state is `unknown`, the record is
   None and the ticket's terminal is returned as the leader's target.

### Proposed fix
1. In `watch`, look tickets up whenever the leader's state is `absent` or `unknown` (still never in the normal loop with a live leader). A live
   ticket chat resets `gone_count`.
2. In `_ticket_record`, read the record straight from `S.Hc(runner=runner).agent_record(name)` with the same exception handling as `_herdr_record`, keep the
   record even when the state is `unknown`, and return `absent` when it has a cwd that isn't this workspace. No record at all and `unknown` stays `unknown`.
   Don't change `_herdr_record` itself.
3. In the recorded-terminal step, skip the terminal when it equals the saved `terminal` of one of this workspace's tickets AND either no record came
   back or the record's name is a ticket name. A record with another name is the leader (terminal ids can be reused after a restart).
4. Tests for each: leader unknown + ticket live stays, and ends after the ticket closes; other-workspace same name with null status -> leader gets the
   closed-chat notice; recorded terminal belonging to an unknown ticket chat is not used as the leader.

## Worker result - attempt 2 (31/12/26 14:48)

- Status: **done** (worker worker-2, branch `agent/tickets-t2`)
- Commits: none, changes left uncommitted (orchestrator commits after review)
- Files: `.agent-system/agentctl.py`, `.agent-system/scheduler.py`, `.agent-system/tests/test_agentctl.py`, `.agent-system/tests/test_scheduler.py`
- Scope: OK
- Tests reported:
  - `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 0
  - `.agent-system/scripts/verify.sh --quick` -> exit 0
  - `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 0
  - `.agent-system/scripts/verify.sh --quick` -> exit 0
- Risks: none
- Not done: none
- Full diff: `.orchestrator/runs/tickets/reports/T2.diff`

````text
 .agent-system/agentctl.py             | 127 +++++++++++---
 .agent-system/scheduler.py            |  61 ++++++-
 .agent-system/tests/test_agentctl.py  | 307 ++++++++++++++++++++++++++++++++++
 .agent-system/tests/test_scheduler.py |  75 ++++++++-
 4 files changed, 543 insertions(+), 27 deletions(-)
````

(diff is 776 lines; read the full diff file)

## Checks started (31/12/26 14:48)

- Review: `tickets-t2-rev`; model `claude-opus-5-6`; effort `medium`; Code Mode `False`
- Test: `tickets-t2-test`; model `claude-opus-5-6`; effort `medium`; Code Mode `True`

## Checks: PASS (31/12/26 14:51)

- review: **PASS** — All three round 1 findings are fixed in the cases that were reported, checked by re-running the earlier reproduction script and by the new tests. The full suite passes (369 tests, 133 subtests), verify.sh --quick exits 0, and only the four owned files changed. One new minor gap came with fix 3: if the recorded leader terminal is a ticket chat but that ticket's saved terminal is null or different, the chat is used as the leader. It is reproduced but rated minor because it needs an unusual saved state, and the condition matches the fix packet. A redundant condition is the only other finding.
  - Report: `.orchestrator/runs/tickets/reports/T2.check-review.md`
- test: **PASS** — All three commands exited 0. Pytest: 369 passed, 133 subtests passed in 71.09s. Both verify.sh --quick runs executed only git diff --check (1 check each); they ran no unit tests, so test coverage comes from command 1 alone. Git status and tracked diff hash were identical before and after the runs.
  - Report: `.orchestrator/runs/tickets/reports/T2.check-test.md`

## Review round 2: MINOR_FIX (31/12/26 14:52)

- Verdict: **MINOR_FIX** -> task is now REVIEW (fix rounds used: 1/2)
- Reviewed HEAD: 7a2314fe9238
- Notes: Orchestrator fixed review findings 1 and 2 (leader lookup when a ticket's saved terminal is missing or stale; redundant condition) with a test

# T2 review: PASS

**Summary:** All three round 1 findings are fixed in the cases that were reported, checked by re-running the earlier reproduction script and by the new tests. The full suite passes (369 tests, 133 subtests), verify.sh --quick exits 0, and only the four owned files changed. One new minor gap came with fix 3: if the recorded leader terminal is a ticket chat but that ticket's saved terminal is null or different, the chat is used as the leader. It is reproduced but rated minor because it needs an unusual saved state, and the condition matches the fix packet. A redundant condition is the only other finding.

| Check | Result | Evidence |
|---|---|---|
| Round 1, finding 1 (connector ends while the leader is unknown) | fixed | `review-repro.log`: both failing cases now stay connected for all 6 loops |
| Round 1, finding 2 (same name in another workspace, no status) | fixed | `review-repro.log`: `_ticket_record` returns `absent` |
| Round 1, finding 3 (recorded ticket terminal, unknown state) | fixed when the saved terminal matches | new test passes; see finding 1 for other cases |
| Done when: answers reach only the owning chat, or the leader if closed | met, except the unusual state in finding 1 | delivery tests; `review-cross.log` |
| Done when: runs without a ticket behave as before | met | existing tests pass; `_notice_target` uses the previous leader lookup |
| Done when: the answer is always recorded | met | `decision_answer` runs before the notice is sent |
| Done when: connector stays while a ticket chat is live | met | `review-repro.log`, two watch tests |
| Tests | full suite exit 0; `verify.sh --quick` exit 0 (both re-run by reviewer) | `review-pytest.log`, `review-verify.log` |
| Scope | OK | only the four owned files; captured diff matches the worktree |
| Security | no issue found | notices are still scrubbed before sending |

`verify.sh --quick` ran only `git diff --check`, so the test evidence comes from pytest.

**Findings:**

1. **minor** `.agent-system/agentctl.py:506`: The recorded-terminal step skips a ticket chat only if ticket.json's saved terminal equals the recorded one. Step 2 says to skip it whenever the found record's name is a ticket name. Reproduced with orchestrator.json pointing at a ticket chat and the ticket's terminal null (its initial value) or stale: a typed prompt went to the ticket chat, and the closed-chat notice for ticket-a went to ticket-b. With a matching saved terminal, neither was sent there. The condition follows fix packet item 3, which narrowed Step 2. Reach is limited: the hook in T1's worktree writes ticket chats to ticket.json, not orchestrator.json, so this needs a leftover record or a reused terminal id before the ticket's hook has run. Fix: skip if the record's name is a ticket name, or if no record came back and the terminal equals a ticket's saved terminal; add a test with a null saved terminal.
2. **minor** `.agent-system/agentctl.py:1746`: `if orch_state in ("absent", "unknown")` is always true here, because it sits in the else branch of `if orch_state not in ("absent", "unknown")`. No effect on behavior; remove the condition.

**Required fixes:** none. Finding 1 is a small local change worth making before integration.

**Logs:**

- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T2-7a061cda583b9499/review-pytest.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T2-7a061cda583b9499/review-verify.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T2-7a061cda583b9499/review-repro.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T2-7a061cda583b9499/review-recorded.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T2-7a061cda583b9499/review-cross.log`

## Review round 2: PASS (31/12/26 14:52)

- Verdict: **PASS** -> task is now PASSED (fix rounds used: 1/2)
- Reviewed HEAD: 0cc821f9b046, commits 0cc821f9b046
- Notes: Second review PASS; both minor findings fixed, 76 connector tests pass

# T2 review: PASS

**Summary:** All three round 1 findings are fixed in the cases that were reported, checked by re-running the earlier reproduction script and by the new tests. The full suite passes (369 tests, 133 subtests), verify.sh --quick exits 0, and only the four owned files changed. One new minor gap came with fix 3: if the recorded leader terminal is a ticket chat but that ticket's saved terminal is null or different, the chat is used as the leader. It is reproduced but rated minor because it needs an unusual saved state, and the condition matches the fix packet. A redundant condition is the only other finding.

| Check | Result | Evidence |
|---|---|---|
| Round 1, finding 1 (connector ends while the leader is unknown) | fixed | `review-repro.log`: both failing cases now stay connected for all 6 loops |
| Round 1, finding 2 (same name in another workspace, no status) | fixed | `review-repro.log`: `_ticket_record` returns `absent` |
| Round 1, finding 3 (recorded ticket terminal, unknown state) | fixed when the saved terminal matches | new test passes; see finding 1 for other cases |
| Done when: answers reach only the owning chat, or the leader if closed | met, except the unusual state in finding 1 | delivery tests; `review-cross.log` |
| Done when: runs without a ticket behave as before | met | existing tests pass; `_notice_target` uses the previous leader lookup |
| Done when: the answer is always recorded | met | `decision_answer` runs before the notice is sent |
| Done when: connector stays while a ticket chat is live | met | `review-repro.log`, two watch tests |
| Tests | full suite exit 0; `verify.sh --quick` exit 0 (both re-run by reviewer) | `review-pytest.log`, `review-verify.log` |
| Scope | OK | only the four owned files; captured diff matches the worktree |
| Security | no issue found | notices are still scrubbed before sending |

`verify.sh --quick` ran only `git diff --check`, so the test evidence comes from pytest.

**Findings:**

1. **minor** `.agent-system/agentctl.py:506`: The recorded-terminal step skips a ticket chat only if ticket.json's saved terminal equals the recorded one. Step 2 says to skip it whenever the found record's name is a ticket name. Reproduced with orchestrator.json pointing at a ticket chat and the ticket's terminal null (its initial value) or stale: a typed prompt went to the ticket chat, and the closed-chat notice for ticket-a went to ticket-b. With a matching saved terminal, neither was sent there. The condition follows fix packet item 3, which narrowed Step 2. Reach is limited: the hook in T1's worktree writes ticket chats to ticket.json, not orchestrator.json, so this needs a leftover record or a reused terminal id before the ticket's hook has run. Fix: skip if the record's name is a ticket name, or if no record came back and the terminal equals a ticket's saved terminal; add a test with a null saved terminal.
2. **minor** `.agent-system/agentctl.py:1746`: `if orch_state in ("absent", "unknown")` is always true here, because it sits in the else branch of `if orch_state not in ("absent", "unknown")`. No effect on behavior; remove the condition.

**Required fixes:** none. Finding 1 is a small local change worth making before integration.

**Logs:**

- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T2-7a061cda583b9499/review-pytest.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T2-7a061cda583b9499/review-verify.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T2-7a061cda583b9499/review-repro.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T2-7a061cda583b9499/review-recorded.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T2-7a061cda583b9499/review-cross.log`

## Integration: merged (31/12/26 14:52)

- On `agent/integration-tickets` at e31dc4541e4e; `.agent-system/scripts/verify.sh --quick` passed (log `.orchestrator/runs/tickets/logs/post-merge-T2-a2.log`)

## Final gate: PASS (31/12/26 15:40)

- `.agent-system/scripts/verify.sh` exit 0 on agent/integration-tickets at 34156f44db0e (log `.orchestrator/runs/tickets/logs/verify-1798706335.log`)
- Task MERGED; run DONE

## Finished (31/12/26 15:50)

- merged into hub/plan, pushed to origin/hub/plan (decision D5)
