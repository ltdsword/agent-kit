# tickets rules (31/12/26)

## Goal
Leader and ticket orchestrators know their roles, users can learn the feature from the docs, and one test covers the whole flow.

## Read first
- `plans/261231-1413-ticket-chats/plan.md` (the shared contract: follow it exactly)
- The merged code: `.agent-system/tickets.py`, `scheduler.py` (`ticket_records`, `find_ticket`, `create_run`, `next_ticket_run_id`), `agentctl.py` (ticket
  routing). Document what the code does; where it differs from this file, follow the code and report it.
- `.agent-system/templates/ORCHESTRATOR.section.md`, `README.md`, `.agent-system/README.md`, `.agent-system/GUIDE.md`, `docs/architecture.md`,
  `docs/flow.md`, `docs/agent-hub.md` ("Which terminal gets the message")

## Steps
1. `ORCHESTRATOR.section.md`: one new section "Ticket chats (only when `tickets.enabled` is true)", at most 35 lines:
   - Which am I: `AGENT_KIT_TICKET` set in the shell -> the orchestrator of that ticket; otherwise the leader.
   - Leader: small changes stay here. For a ticket, write a brief (goal, the user's decisions in their words, limits, file links) and run
     `agent-kit ticket new "<KEY title>" --brief <file>`; later changes with `ticket note`; status questions are answered from `summary.md` and
     `ticket list` without waking the chat. Reopen an existing ticket, never create a second one. Answer an orchestrator's question only from the
     user's words or files, else ask the user. Never answer a decision, approve or merge for the user, and don't create runs for a ticket here.
   - Orchestrator: read the brief first; create runs with `run create --ticket` (the id may be left out); ask the leader for missing context with
     `agent-kit ticket tell leader "..."`; merges, blocked tasks and scope go to the user as decisions as usual; after a run is finished and its
     merge decision carried out, rewrite `summary.md` (at most 60 lines: state, what changed per run, the user's decisions, open points) and send the
     leader a report of a few lines; do the same when stuck.
   - Only one run can be RUNNING in a workspace for now: if another ticket's run is active, wait and say so.
2. Docs, plain and short: `README.md` (feature section, `agent-kit ticket ...` and `config --tickets=on|off` in the command list),
   `.agent-system/README.md` (file row `tickets.py`, commands, `run create --ticket`), `.agent-system/GUIDE.md` (how to use it, step by step, and
   troubleshooting: chat closed, name clash, old chat deleted by Claude Code's cleanup and `cleanupPeriodDays` in the user's own settings),
   `docs/architecture.md` (three levels, where ticket files live, routing), `docs/flow.md` (flow with a ticket), `docs/agent-hub.md` (answers go to the
   ticket's chat; typed messages go to the leader).
3. `.agent-system/tickets.py`: if its own reader/finder of ticket files duplicates `scheduler.ticket_records`/`find_ticket`, make it use those. Behaviour same.
4. New `.agent-system/tests/test_tickets_flow.py`, using the real code with a temporary git repo and fake backends: create two tickets with tickets.py ->
   `run create --ticket` for the first -> open a decision -> deliver a hub answer -> only the first ticket's chat gets the text; close that chat ->
   a new answer goes to the leader with the reopen hint; reopen -> the chat gets the "was answered" prompt; `orchestrator.json` never changed.

## Boundaries
**You may edit** (must match owned_paths in tasks.json):
- `.agent-system/templates/ORCHESTRATOR.section.md`
- `README.md`
- `.agent-system/README.md`
- `.agent-system/GUIDE.md`
- `docs/architecture.md`
- `docs/flow.md`
- `docs/agent-hub.md`
- `.agent-system/tickets.py`
- `.agent-system/tests/test_tickets_flow.py`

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
- [ ] The rules tell both roles what to do without contradicting the existing orchestrator rules.
- [ ] Every command and flag mentioned exists.
- [ ] The flow test passes and fails if routing or the hook marker is broken.

## Run these
- `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests`: expect all pass
- `git diff --check`: expect no output
- `.agent-system/scripts/verify.sh --quick`: expect exit 0

## Notes
- Keep existing text; add, don't rewrite.
- Public repo: neutral examples only (`ABC-12 Sample feature`); no real ticket numbers, usernames, hosts or personal paths.

---
<!-- Do not edit above this line after dispatch. scheduler.py appends: Worker result, Review, Integration, Final gate. -->

## Worker result - attempt 1 (31/12/26 15:20)

- Status: **blocked** (worker worker-1, branch `agent/tickets-t3`)
- Commits: none, changes left uncommitted (orchestrator commits after review)
- Files: `.agent-system/GUIDE.md`, `.agent-system/README.md`, `.agent-system/templates/ORCHESTRATOR.section.md`, `.agent-system/tests/test_tickets_flow.py`, `.agent-system/tickets.py`, `README.md`, `docs/agent-hub.md`, `docs/architecture.md`, `docs/flow.md`
- Scope: OK
- Tests reported:
  - `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 1
- Risks:
  - A reopened ticket chat may announce an older unconsumed answer instead of the answer received while it was closed.
- Not done:
  - Stopped at the ticket spec's code/logic mismatch. The flow test expects the closed-chat answer to be reported on reopen, but tickets._answered_prompt selects the first unconsumed answered decision.
  - git diff --check and .agent-system/scripts/verify.sh --quick were not run after the blocking test failure.
  - Need the plan/orchestrator to specify whether to consume the earlier answer in the flow setup or change prompt selection; the latter exceeds Step 3's requested helper delegation.
- Full diff: `.orchestrator/runs/tickets/reports/T3.diff`

````text
 .agent-system/GUIDE.md                          |  19 +++
 .agent-system/README.md                         |   6 +-
 .agent-system/templates/ORCHESTRATOR.section.md |  26 ++++
 .agent-system/tests/test_tickets_flow.py        | 185 ++++++++++++++++++++++++
 .agent-system/tickets.py                        |  30 ++--
 README.md                                       |  15 +-
 docs/agent-hub.md                               |   4 +
 docs/architecture.md                            |   8 +
 docs/flow.md                                    |  10 ++
 9 files changed, 281 insertions(+), 22 deletions(-)
````

(diff is 453 lines; read the full diff file)

## Decision D3 needed (blocker) (31/12/26 15:20)

**Continue task C with a small fix?**

Task C (rules, docs, end-to-end test) stopped because its test found a gap: when several of your answers are waiting for a closed ticket chat, the reopened chat is told only about the first one. No answer is lost, but the chat might miss the others. The fix is a few lines in tickets.py, a file this task may edit. Everything else in task C is written; 393 other tests pass.

- `A`: Fix it and continue (recommended)
- `B`: Leave the gap and continue
- `C`: Stop here

Waiting for the user's answer in chat.

## Decision D3 answered by the user (31/12/26 15:21)

- Choice: **A**: Fix it and continue
- User's words (chat): "A"

## Worker result - attempt 2 (31/12/26 15:28)

- Status: **done** (worker worker-1, branch `agent/tickets-t3`)
- Commits: none, changes left uncommitted (orchestrator commits after review)
- Files: `.agent-system/GUIDE.md`, `.agent-system/README.md`, `.agent-system/templates/ORCHESTRATOR.section.md`, `.agent-system/tests/test_tickets_flow.py`, `.agent-system/tickets.py`, `README.md`, `docs/agent-hub.md`, `docs/architecture.md`, `docs/flow.md`
- Scope: OK
- Tests reported:
  - `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 1
  - `git diff --check` -> exit 0
  - `.agent-system/scripts/verify.sh --quick` -> exit 0
- Risks:
  - The full suite remains red only because two old wording assertions in the out-of-scope .agent-system/tests/test_tickets.py were not changed.
- Not done:
  - Did not edit the two stale assertions in .agent-system/tests/test_tickets.py because that file is outside the owned paths.
- Full diff: `.orchestrator/runs/tickets/reports/T3.diff`

````text
 .agent-system/GUIDE.md                          |  20 +++
 .agent-system/README.md                         |   6 +-
 .agent-system/templates/ORCHESTRATOR.section.md |  26 ++++
 .agent-system/tests/test_tickets_flow.py        | 190 ++++++++++++++++++++++++
 .agent-system/tickets.py                        |  51 ++++---
 README.md                                       |  15 +-
 docs/agent-hub.md                               |   4 +
 docs/architecture.md                            |   8 +
 docs/flow.md                                    |  10 ++
 9 files changed, 302 insertions(+), 28 deletions(-)
````

(diff is 494 lines; read the full diff file)

## Checks started (31/12/26 15:28)

- Review: `tickets-t3-rev`; model `claude-opus-5-6`; effort `medium`; Code Mode `False`
- Test: `tickets-t3-test`; model `claude-opus-5-6`; effort `medium`; Code Mode `True`

## Checks: FAIL (31/12/26 15:30)

- review: **FAIL** — FAIL on one unmet acceptance item: the new flow test does not fail when the hook marker is broken (proved with two mutations in a scratch copy), though test_tickets.py does catch both. Routing, helper delegation, the multi-answer reopen prompt, docs commands and scope otherwise look right. On the live worktree the full suite passes (395 passed), git diff --check is clean and verify.sh --quick exits 0. The live files are newer than the captured T3.diff, so it should be re-collected. Four minor findings are listed.
  - Report: `.orchestrator/runs/tickets/reports/T3.check-review.md`
- test: **PASS** — All four commands exited 0. Pytest reported 395 passed and 135 subtests passed; git diff --check printed nothing; both verify.sh --quick runs reported PASS (1 check each, git diff --check HEAD). Tracked diff, HEAD and git status were unchanged by the run. An extra pytest.log of unknown origin, not created by this checker, appeared in the log directory during the run and was not used for the verdict.
  - Report: `.orchestrator/runs/tickets/reports/T3.check-test.md`

## Review round 2: MAJOR_FIX (31/12/26 15:31)

- Verdict: **MAJOR_FIX** -> task is now FIX_REQUIRED (fix rounds used: 0/2)
- Reviewed HEAD: ad4c8ee83c52
- Notes: Flow test misses a broken marker; merge answers of DONE runs are not announced on reopen; small doc gaps

# T3 review: FAIL

**Summary:** FAIL on one unmet acceptance item: the new flow test does not fail when the hook marker is broken (proved with two mutations in a scratch copy), though test_tickets.py does catch both. Routing, helper delegation, the multi-answer reopen prompt, docs commands and scope otherwise look right. On the live worktree the full suite passes (395 passed), git diff --check is clean and verify.sh --quick exits 0. The live files are newer than the captured T3.diff, so it should be re-collected. Four minor findings are listed.

| Check | Result | Evidence |
|---|---|---|
| Done when: rules for both roles | met | Ticket section is 26 added lines, under the 35 limit; no contradiction found with the existing rules |
| Done when: commands and flags exist | met | Compared with tickets.py, kitconfig.py, scheduler.py and install.sh |
| Done when: flow test catches broken routing or marker | **not met** | Routing yes, marker no (finding 1) |
| Tests | full suite exit 0, 395 passed (re-run by reviewer, live worktree) | `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T3-c9d040de5cba2b4d/pytest.log` |
| `git diff --check`, `verify.sh --quick` | exit 0 | re-run by reviewer |
| Scope | OK | only the nine owned files changed |
| Correctness / security | one gap, no security issue found | finding 2 |

**Findings:**

1. **major** `.agent-system/tests/test_tickets_flow.py:117`: Done-when 'the flow test fails if routing or the hook marker is broken' is only half met. The test writes the transcript into ticket.json by hand, never runs record-session.py, and never asserts the recorded argv_prefix. In a scratch copy, launching without AGENT_KIT_TICKET and making the hook ignore AGENT_KIT_TICKET each left the flow test green (exit 0); disabling routing did fail it. The 'orchestrator.json never changed' assertion therefore cannot detect a broken hook. Mitigation: existing test_tickets.py fails on both marker mutations, so the full suite still catches them.
2. **minor** `.agent-system/tickets.py:132`: The reopen prompt skips every run that is not RUNNING, but finish_ask requires status DONE (scheduler.py:2593). A merge answer given while the ticket chat is closed is therefore never announced on reopen, although the leader was told not to carry it out. Found by reading the code, not by a run. The filter predates T3; the answer stays saved. Decide whether to fix it here or in a follow-up.
3. **minor** `.agent-system/tickets.py:148`: The worktree is newer than the captured T3.diff: tickets.py and test_tickets_flow.py were changed at 15:28:26, after the 15:28:13 capture. The live files add the single-answer 'was answered' wording and a second flow test, neither of which is in the diff or the worker report. Full suite on the live files: 395 passed; the worker reported 2 failures for the captured version. Re-collect so the recorded evidence matches what is committed.
4. **minor** `.agent-system/README.md:71`: Unescaped pipe in `agent-kit config --tickets=on|off` inside a table cell: GitHub Markdown splits the cell there, so the command and the rest of the description are cut off. Line 98 escapes it correctly as on\|off.
5. **minor** `.agent-system/templates/ORCHESTRATOR.section.md:155`: The leader is told to reopen an existing ticket, but the section never names the command, `agent-kit ticket open <KEY>`.

**Required fixes:** in the flow test, assert that the launch passes `AGENT_KIT_TICKET=<name>`, then run the real `record-session.py` with that launch environment (a copy in the temporary workspace, as test_tickets.py does), using a session id not already saved in `ticket.json` so the marker, not the session-id fallback, is what routes it. Check that `ticket.json` is updated and `orchestrator.json` is not.

**Recommended:** fix the README pipe and name the reopen command in the same round, then re-collect. Finding 2 is a behaviour decision for the orchestrator.

## Opus decision D4 (routine repair) (31/12/26 15:31)

- Action: repair
- Reason: Independent review FAIL: flow test does not catch a broken marker; merge answers are not announced on reopen

## Fix round 1/2: errors and proposed fix, sent to worker-1 (31/12/26 15:31)

- Fix file: `gen-tasks/tickets-rules-31-12-26-repair1.md` (same worker, branch and worktree)
### Errors found
Evidence: `.orchestrator/runs/tickets/reports/T3.check-review.md` (same numbers).
1. **major** `test_tickets_flow.py`: passes even when the chat is launched without `AGENT_KIT_TICKET` or the hook ignores it.
2. **major** (raised by the orchestrator) `tickets.py` `_answered_prompt`: skips every run that isn't RUNNING, but the merge question (`finish_ask`) is asked when
   the run is DONE. A merge answer given while the chat is closed is never announced on reopen.
4. **minor** `.agent-system/README.md` settings table: unescaped `|` in `agent-kit config --tickets=on|off`.
5. **minor** `ORCHESTRATOR.section.md`: the leader is told to reopen a ticket without the command.
(3 is solved by collecting this round. The orchestrator already edited the worktree: a single waiting answer keeps the sentence "... was answered",
and there is a second flow test. Keep both.)

### Proposed fix
1. In the first flow test, after creating the ticket: assert the recorded `argv_prefix` is `["env", "AGENT_KIT_TICKET=<name>"]`; then run the real
   `scripts/record-session.py` (copied into the temporary workspace as `test_tickets.py` does) with exactly that variable and a session id that is NOT saved
   in `ticket.json`; assert `ticket.json` has the new session id and `orchestrator.json` is unchanged.
2. Also report runs with status DONE, but there only decisions of kind `finish` that are ANSWERED and not consumed (old answered questions of finished runs
   must not come back). RUNNING runs stay as they are. Test: DONE run with an answered `finish` decision is announced; a consumed one and an answered
   `question` of a DONE run are not.
4. Escape the pipe (`on\|off`).
5. Name `agent-kit ticket open <KEY>` there.

## Worker result - attempt 3 (31/12/26 15:36)

- Status: **done** (worker worker-1, branch `agent/tickets-t3`)
- Commits: none, changes left uncommitted (orchestrator commits after review)
- Files: `.agent-system/GUIDE.md`, `.agent-system/README.md`, `.agent-system/templates/ORCHESTRATOR.section.md`, `.agent-system/tests/test_tickets_flow.py`, `.agent-system/tickets.py`, `README.md`, `docs/agent-hub.md`, `docs/architecture.md`, `docs/flow.md`
- Scope: OK
- Tests reported:
  - `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 0
  - `git diff --check` -> exit 0
  - `.agent-system/scripts/verify.sh --quick` -> exit 0
- Risks: none
- Not done: none
- Full diff: `.orchestrator/runs/tickets/reports/T3.diff`

````text
 .agent-system/GUIDE.md                          |  20 ++
 .agent-system/README.md                         |   6 +-
 .agent-system/templates/ORCHESTRATOR.section.md |  26 +++
 .agent-system/tests/test_tickets_flow.py        | 245 ++++++++++++++++++++++++
 .agent-system/tickets.py                        |  60 +++---
 README.md                                       |  15 +-
 docs/agent-hub.md                               |   4 +
 docs/architecture.md                            |   8 +
 docs/flow.md                                    |  10 +
 9 files changed, 365 insertions(+), 29 deletions(-)
````

(diff is 563 lines; read the full diff file)

## Checks started (31/12/26 15:36)

- Review: `tickets-t3-rev`; model `claude-opus-5-6`; effort `medium`; Code Mode `False`
- Test: `tickets-t3-test`; model `claude-opus-5-6`; effort `medium`; Code Mode `True`

## Checks: PASS (31/12/26 15:38)

- review: **PASS** — PASS. The round 1 fixes work: the flow test now fails when the AGENT_KIT_TICKET launch marker is removed, when the hook ignores it, or when ticket routing is disabled, and a merge answer on a DONE run is announced on reopen. The README pipe and the reopen command are fixed. The full suite passes (396 passed, 135 subtests), git diff --check is clean and verify.sh --quick exits 0 (quick mode only runs git diff --check). The captured diff matches the live worktree. One minor finding: a superseded merge answer on an already finished run is still announced on reopen.
  - Report: `.orchestrator/runs/tickets/reports/T3.check-review.md`
- test: **PASS** — All four commands exited 0. The pytest suite reported 396 passed and 135 subtests passed in 73.00s; git diff --check printed nothing; both verify.sh --quick runs reported PASS (1 checks run), which was only the whitespace check. Tracked changes were identical before and after the runs. One minor, non-failing note on verify.sh --quick coverage.
  - Report: `.orchestrator/runs/tickets/reports/T3.check-test.md`

## Review round 3: MINOR_FIX (31/12/26 15:38)

- Verdict: **MINOR_FIX** -> task is now REVIEW (fix rounds used: 1/2)
- Reviewed HEAD: ad4c8ee83c52
- Notes: Orchestrator applied the reviewer's suggestion: skip runs already finished, with a test

# T3 review (round 2): PASS

**Summary:** PASS. The round 1 fixes work: the flow test now fails when the AGENT_KIT_TICKET launch marker is removed, when the hook ignores it, or when ticket routing is disabled, and a merge answer on a DONE run is announced on reopen. The README pipe and the reopen command are fixed. The full suite passes (396 passed, 135 subtests), git diff --check is clean and verify.sh --quick exits 0 (quick mode only runs git diff --check). The captured diff matches the live worktree. One minor finding: a superseded merge answer on an already finished run is still announced on reopen.

| Check | Result | Evidence |
|---|---|---|
| Done when: rules for both roles | met | Section is 26 added lines (limit 35); no contradiction found with the existing rules |
| Done when: commands and flags exist | met | Compared with `tickets.py`, `kitconfig.py`, `scheduler.py`, `install.sh` |
| Done when: flow test catches broken routing or marker | met | Mutations in scratch copies, table below |
| Tests | exit 0, 396 passed, 135 subtests (re-run by reviewer: yes) | `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T3-b58f9e9b668abfcc/review-pytest.log` |
| `git diff --check`, `verify.sh --quick` | exit 0 (re-run by reviewer: yes) | `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T3-b58f9e9b668abfcc/review-verify.log` |
| Scope | OK | Only the nine owned files changed; captured diff matches the live files |
| Correctness / security | one minor gap; no security issue found | Finding 1 |

**Flow test under mutation** (scratch copies, worktree untouched):

| Change | Flow test |
|---|---|
| none | 3 passed |
| launch without `AGENT_KIT_TICKET` | fails |
| hook ignores `AGENT_KIT_TICKET` | fails |
| ticket routing disabled in `agentctl.py` | fails |
| DONE runs skipped on reopen | fails |
| every decision kind announced for DONE runs | fails |

**Earlier findings:** 1 (flow test), 2 (merge answers), 3 (stale diff), 4 (README pipe) and 5 (reopen command) are all resolved.

**Findings:**

1. **minor** `.agent-system/tickets.py:143`: The DONE branch does not check state['finish']. If a run was finished through a later decision (for example D1 was answered A without a branch, which finish_apply refuses with 'open a new one', then D2 was applied), D1 stays ANSWERED and unconsumed, so every reopen says 'D1 was answered ... carry it out'. Reproduced by calling _answered_prompt on a hand-made state.json with finish set. Limited harm: finish_apply refuses an already finished run (scheduler.py:2640), so nothing is merged twice. Suggested fix: skip DONE runs that have state['finish'].

**Required fixes:** none.

## Review round 3: PASS (31/12/26 15:38)

- Verdict: **PASS** -> task is now PASSED (fix rounds used: 1/2)
- Reviewed HEAD: c0422e02362b, commits c0422e02362b
- Notes: Second review PASS; suggestion applied with a test

# T3 review (round 2): PASS

**Summary:** PASS. The round 1 fixes work: the flow test now fails when the AGENT_KIT_TICKET launch marker is removed, when the hook ignores it, or when ticket routing is disabled, and a merge answer on a DONE run is announced on reopen. The README pipe and the reopen command are fixed. The full suite passes (396 passed, 135 subtests), git diff --check is clean and verify.sh --quick exits 0 (quick mode only runs git diff --check). The captured diff matches the live worktree. One minor finding: a superseded merge answer on an already finished run is still announced on reopen.

| Check | Result | Evidence |
|---|---|---|
| Done when: rules for both roles | met | Section is 26 added lines (limit 35); no contradiction found with the existing rules |
| Done when: commands and flags exist | met | Compared with `tickets.py`, `kitconfig.py`, `scheduler.py`, `install.sh` |
| Done when: flow test catches broken routing or marker | met | Mutations in scratch copies, table below |
| Tests | exit 0, 396 passed, 135 subtests (re-run by reviewer: yes) | `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T3-b58f9e9b668abfcc/review-pytest.log` |
| `git diff --check`, `verify.sh --quick` | exit 0 (re-run by reviewer: yes) | `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T3-b58f9e9b668abfcc/review-verify.log` |
| Scope | OK | Only the nine owned files changed; captured diff matches the live files |
| Correctness / security | one minor gap; no security issue found | Finding 1 |

**Flow test under mutation** (scratch copies, worktree untouched):

| Change | Flow test |
|---|---|
| none | 3 passed |
| launch without `AGENT_KIT_TICKET` | fails |
| hook ignores `AGENT_KIT_TICKET` | fails |
| ticket routing disabled in `agentctl.py` | fails |
| DONE runs skipped on reopen | fails |
| every decision kind announced for DONE runs | fails |

**Earlier findings:** 1 (flow test), 2 (merge answers), 3 (stale diff), 4 (README pipe) and 5 (reopen command) are all resolved.

**Findings:**

1. **minor** `.agent-system/tickets.py:143`: The DONE branch does not check state['finish']. If a run was finished through a later decision (for example D1 was answered A without a branch, which finish_apply refuses with 'open a new one', then D2 was applied), D1 stays ANSWERED and unconsumed, so every reopen says 'D1 was answered ... carry it out'. Reproduced by calling _answered_prompt on a hand-made state.json with finish set. Limited harm: finish_apply refuses an already finished run (scheduler.py:2640), so nothing is merged twice. Suggested fix: skip DONE runs that have state['finish'].

**Required fixes:** none.

## Integration: merged (31/12/26 15:38)

- On `agent/integration-tickets` at 34156f44db0e; `.agent-system/scripts/verify.sh --quick` passed (log `.orchestrator/runs/tickets/logs/post-merge-T3-a3.log`)

## Final gate: PASS (31/12/26 15:40)

- `.agent-system/scripts/verify.sh` exit 0 on agent/integration-tickets at 34156f44db0e (log `.orchestrator/runs/tickets/logs/verify-1798706335.log`)
- Task MERGED; run DONE

## Finished (31/12/26 15:50)

- merged into hub/plan, pushed to origin/hub/plan (decision D5)
