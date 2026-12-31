# compact done (31/12/26)

## Goal
When a ticket's run is finished, its orchestrator runs one command that saves the summary, reports to the leader and then compacts the chat, safely and by itself.

## Read first
- `plans/261231-1610-ticket-compact/plan.md` (checked facts and the contract: follow them exactly)
- `.agent-system/tickets.py` (all), `.agent-system/kitstart.py` `start_connector` (how a background process is started)
- `.agent-system/scheduler.py`: `class Hc` (`agent_record`, `_run`, `runner`, `binary`), `finish_apply`, `_record_finish`, decision fields `status`/`consumed_by`/`kind`
- `.agent-system/tests/test_tickets.py`, `.agent-system/tests/test_tickets_flow.py` (fakes)
- `.agent-system/templates/ORCHESTRATOR.section.md` section "Ticket chats", `.agent-system/GUIDE.md` ticket parts

## Steps
1. `tickets.py`, `_blocking(ws, name) -> str | None`: why the ticket can't be closed off now, or None. Reads all its runs' `state.json`:
   - no run at all; a run that is `RUNNING`; a run that is `DONE` without `state["finish"]` ("its merge decision isn't carried out");
   - any decision with status `PENDING`, or `ANSWERED` without `consumed_by`, in a run that has no `finish`. In runs that have a `finish`, old answered decisions don't count,
     and neither do `question` decisions that are answered. An unreadable state.json of this ticket can't be recognised: ignore it as `_runs` does.
2. `ticket done [REF] --summary FILE [--report TEXT]`:
   - REF defaults to `AGENT_KIT_TICKET`; without both: error. Needs tickets enabled like the other commands (`require`).
   - Refuse with `_blocking`'s reason; refuse an unreadable or empty summary. Nothing is changed when it refuses.
   - Write `summary.md` atomically (FILE may be that same file). Over 60 lines: save it, print a warning.
   - Write `done.json` (contract) with the newest run and `compact: null`.
   - Tell the leader through the existing `_tell` path: "[ticket ABC-12] Run <id> is finished: <finish result>. <report> Summary: .orchestrator/tickets/<name>/summary.md".
     If that fails: print a warning and go on.
   - Start the helper in the background (own session, output to `<ticket folder>/compact.log`, stdin closed), and print that the chat is compacted when this reply ends, so
     the agent should end its turn now. If the ticket's chat isn't live: don't start it, `compact` = skipped "the chat is closed".
3. The helper: hidden subcommand `ticket compact NAME --run ID` of the same file, logic in a function with injectable `clock` and `sleep`:
   - A non-blocking file lock (`compact.lock` in the ticket folder): a second helper exits at once.
   - Up to 15 minutes, every 2 seconds: the ticket's chat (`live`) must be `idle` or `done` in two checks in a row, and its input line empty (`hc read`, see the plan;
     no `❯` line = not ready). `blocked` or `unknown` = not ready. Closed = skipped.
   - Then check again: `_blocking` is None, and the newest run is still ID and still the one in `done.json`; otherwise result skipped, without a note to the leader (a new run started).
   - Count the `compact_boundary` lines in the chat's log (path re-read from `ticket.json`), then send ONCE, with `HC_TERMINAL_ID` removed from the environment of that call and a
     timeout above hc's 60 s wait: `/compact Keep the ticket's goal, the user's decisions in their own words, limits and open points. Before the next run, read
     .orchestrator/tickets/<name>/brief.md and summary.md again.` (one line). Never `--force`, never a second send, whatever happens after.
   - Wait up to 5 minutes for a new `compact_boundary`; store before/after from `preTokens`/`postTokens` (missing or odd values -> null) in `done.json`, result ok.
   - Not ready in 15 minutes, send failed, no log, or no new line: result failed with a short reason, and one note to the leader: "[agent-kit] The chat of ticket <key or name> was
     not compacted (<reason>). Run <id> is complete; nothing else is affected." If the note fails, log it. The helper never raises out of main.
   - Take care that the call that removes `HC_TERMINAL_ID` doesn't change `os.environ` for other calls, and that `Hc.runner` fakes still work.
4. `ticket list`: when the newest run has a `finish` and `done.json` is missing or names another run, add "summary missing" (JSON: `"summary": "missing"|"ok"|null`); after a
   compact with numbers add "compacted 85k -> 24k". Without finished runs nothing changes in the text output.
5. Template, ticket orchestrator part: replace the last bullet (after a finished run) by: write the summary (at most 60 lines: state, changes per run, the user's decisions, open
   points) to a file, run `agent-kit ticket done --summary <file> --report "<one or two lines>"`, then end the turn: the kit compacts the chat; read brief and summary again before
   the next run. When stuck: `ticket tell leader`. Keep it as short as today. GUIDE.md: the command, what is refused, `compact.log`, and a troubleshooting row for a chat that wasn't compacted.
6. Tests: every refusal of step 1 and that nothing changed; summary saved and leader told; leader unreachable; closed chat; busy then idle; draft in the input line, later cleared; draft that
   stays until the deadline; blocked dialog; new run or new decision while waiting -> nothing sent; exactly one send with the exact argv and without `HC_TERMINAL_ID`; no boundary ->
   failed + note; an OLD boundary in the log isn't taken as success; second helper exits; list output; tickets off. In the flow test: two runs of one ticket, `done` after each.

## Boundaries
**You may edit** (must match owned_paths in tasks.json):
- `.agent-system/tickets.py`
- `.agent-system/templates/ORCHESTRATOR.section.md`
- `.agent-system/GUIDE.md`
- `.agent-system/tests/test_tickets.py`
- `.agent-system/tests/test_tickets_flow.py`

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
- [ ] `/compact` can reach only this ticket's own idle chat with an empty input line, at most once per `ticket done`, never during a run or with an open decision.
- [ ] A refusal changes no file; a failed compact leaves the run and the summary as they are and the leader is told.
- [ ] Existing tests pass unchanged, except where the template text is asserted.

## Run these
- `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests`: expect all pass
- `git diff --check`: expect no output
- `.agent-system/scripts/verify.sh --quick`: expect exit 0

## Notes
- T2 (stats, chat hook) runs at the same time: never edit its files. Write `sessions` nowhere; ignore it if present.
- Commits are optional: leave changes uncommitted if commits are blocked; `commits` is then [].

---
<!-- Do not edit above this line after dispatch. scheduler.py appends: Worker result, Review, Integration, Final gate. -->

## Worker result - attempt 1 (31/12/26 16:33)

- Status: **done** (worker worker-1, branch `agent/compact-t1`)
- Commits: none, changes left uncommitted (orchestrator commits after review)
- Files: `.agent-system/GUIDE.md`, `.agent-system/templates/ORCHESTRATOR.section.md`, `.agent-system/tests/test_tickets.py`, `.agent-system/tests/test_tickets_flow.py`, `.agent-system/tickets.py`
- Scope: OK
- Tests reported:
  - `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 1
  - `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 1
  - `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 0
  - `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 0
  - `git diff --check` -> exit 0
  - `.agent-system/scripts/verify.sh --quick` -> exit 0
- Risks:
  - Compaction uses POSIX fcntl file locking; no live hc/Claude chat was exercised, only fake runners.
- Not done: none
- Full diff: `.orchestrator/runs/compact/reports/T1.diff`

````text
 .agent-system/GUIDE.md                          |  11 +-
 .agent-system/templates/ORCHESTRATOR.section.md |   8 +-
 .agent-system/tests/test_tickets.py             | 408 ++++++++++++++++++++++++
 .agent-system/tests/test_tickets_flow.py        |  23 ++
 .agent-system/tickets.py                        | 356 ++++++++++++++++++++-
 5 files changed, 798 insertions(+), 8 deletions(-)
````

(diff is 908 lines; read the full diff file)

## Checks started (31/12/26 16:34)

- Review: `compact-t1-rev`; model `claude-opus-5-6`; effort `medium`; Code Mode `False`
- Test: `compact-t1-test`; model `claude-opus-5-6`; effort `medium`; Code Mode `True`

## Checks: PASS (31/12/26 16:36)

- review: **PASS** — The change adds `ticket done` and a background compact helper that follow the task and the plan's contract. Every refusal happens before any write. The helper sends /compact at most once, after two consecutive idle/done checks with an empty input line and a re-check of runs and decisions, with HC_TERMINAL_ID removed only from that call's environment. Failures are saved in done.json and noted to the leader. All three required commands were re-run and exit 0 (415 tests passed). Six minor findings, no blocker or major. Not verified: behaviour against a real hc/Claude chat (only fakes were used).
  - Report: `.orchestrator/runs/compact/reports/T1.check-review.md`
- test: **PASS** — All four listed commands exited 0. Pytest: 415 passed, 151 subtests passed in 80.57s. git diff --check printed nothing. verify.sh --quick was listed twice and passed both times; in quick mode it ran only one check (git diff --check HEAD), so pytest is the only behavioural evidence here. Git status and the tracked diff hash were identical before and after the commands.
  - Report: `.orchestrator/runs/compact/reports/T1.check-test.md`

## Review round 1: MINOR_FIX (31/12/26 16:39)

- Verdict: **MINOR_FIX** -> task is now REVIEW (fix rounds used: 0/2)
- Reviewed HEAD: 6860c39aebad
- Notes: Orchestrator fixed all six minor findings with tests

# T1 review (check 2278ee559f3ad093)

**Verdict:** PASS

**Summary:** The change adds `ticket done` and a background compact helper that follow the task and the plan's contract. Every refusal happens before any write. The helper sends /compact at most once, after two consecutive idle/done checks with an empty input line and a re-check of runs and decisions, with HC_TERMINAL_ID removed only from that call's environment. Failures are saved in done.json and noted to the leader. All three required commands were re-run and exit 0 (415 tests passed). Six minor findings, no blocker or major. Not verified: behaviour against a real hc/Claude chat (only fakes were used).

| Check | Result | Evidence |
|---|---|---|
| Done when 1: only own idle chat, empty input, at most one send | met | `.agent-system/tickets.py` `_compact`, `live`, `_blocking`; send test asserts exact argv and environment |
| Done when 2: refusal changes nothing; failed compact is reported | met | `_done` checks before its first write; `_compact_failed` saves the result and notes the leader |
| Done when 3: existing tests unchanged | met | the test diff only adds lines |
| pytest `.agent-system/tests` | exit 0, 415 passed (re-run: yes) | `/home/lap17124/Code/agent-kit/.orchestrator/runs/compact/logs/checks-T1-2278ee559f3ad093/pytest.log` |
| `git diff --check` | exit 0 (re-run: yes) | `/home/lap17124/Code/agent-kit/.orchestrator/runs/compact/logs/checks-T1-2278ee559f3ad093/diffcheck.log` |
| `verify.sh --quick` | exit 0 (re-run: yes); from the repo root it only ran the whitespace check | `/home/lap17124/Code/agent-kit/.orchestrator/runs/compact/logs/checks-T1-2278ee559f3ad093/verify.log` |
| Scope | OK | five owned files; worktree diff equals the captured diff |
| Correctness / security | OK, minor findings below | commands are argument lists, no shell |

**Findings:**

1. **minor** `.agent-system/tickets.py:589`: `ticket list` truncates token counts instead of rounding: the plan's own measured values 84765/24226 print as "compacted 84k -> 24k", while the task's example is "85k -> 24k" (probe2.log). The test uses exact thousands, so it doesn't show this.
2. **minor** `.agent-system/tickets.py:354`: `_compact_boundaries` returns [] on any read or decode error, and that also feeds the count taken before sending. If that one read fails (e.g. a partly written UTF-8 character; probe2.log shows 0 boundaries for a log holding one), an old boundary is later taken as success. Unlikely because the chat is idle; a failed first read should be a failure, or decode with errors="replace".
3. **minor** `.agent-system/tickets.py:508`: A BLOCKED or FAILED newest run without `finish` passes `_blocking` (as the task specifies), and the leader is then told "Run run-2 is finished: finished." (probe2.log). Using the run's status as the fallback would not hide that it was blocked.
4. **minor** `.agent-system/tests/test_tickets.py:876`: The "new decision while waiting" case doesn't test that alone: both subtests share one workspace, so the RUNNING `run-new` from the first is still there in the second. With the PENDING check disabled for that situation the test still passes (probe2.log). The code itself is right: `_blocking` finds the pending decision D9 (probe.log). Use a fresh workspace per case and assert the reason.
5. **minor** `.agent-system/tests/test_tickets.py:814`: This assertNotIn can never fail: the real line is "abc-13-pending-run [ABC-13]: ABC-13 Pending run ...", which never contains the asserted string. The "no text change without finished runs" requirement is therefore untested.
6. **minor** `.agent-system/GUIDE.md:155`: Wrong order: says the kit waits for an idle chat, then tells the leader, then compacts. `_done` tells the leader at once, before the helper starts; the helper only notes the leader on failure.

**Required fixes:** none

Probe logs: `/home/lap17124/Code/agent-kit/.orchestrator/runs/compact/logs/checks-T1-2278ee559f3ad093/probe.log`, `/home/lap17124/Code/agent-kit/.orchestrator/runs/compact/logs/checks-T1-2278ee559f3ad093/probe2.log`

## Review round 1: PASS (31/12/26 16:39)

- Verdict: **PASS** -> task is now PASSED (fix rounds used: 0/2)
- Reviewed HEAD: 29a5f0162b54, commits 29a5f0162b54
- Notes: Review PASS; minor findings fixed; real hc/Claude check passed (idle, draft, closed, running)

# T1 review (check 2278ee559f3ad093)

**Verdict:** PASS

**Summary:** The change adds `ticket done` and a background compact helper that follow the task and the plan's contract. Every refusal happens before any write. The helper sends /compact at most once, after two consecutive idle/done checks with an empty input line and a re-check of runs and decisions, with HC_TERMINAL_ID removed only from that call's environment. Failures are saved in done.json and noted to the leader. All three required commands were re-run and exit 0 (415 tests passed). Six minor findings, no blocker or major. Not verified: behaviour against a real hc/Claude chat (only fakes were used).

| Check | Result | Evidence |
|---|---|---|
| Done when 1: only own idle chat, empty input, at most one send | met | `.agent-system/tickets.py` `_compact`, `live`, `_blocking`; send test asserts exact argv and environment |
| Done when 2: refusal changes nothing; failed compact is reported | met | `_done` checks before its first write; `_compact_failed` saves the result and notes the leader |
| Done when 3: existing tests unchanged | met | the test diff only adds lines |
| pytest `.agent-system/tests` | exit 0, 415 passed (re-run: yes) | `/home/lap17124/Code/agent-kit/.orchestrator/runs/compact/logs/checks-T1-2278ee559f3ad093/pytest.log` |
| `git diff --check` | exit 0 (re-run: yes) | `/home/lap17124/Code/agent-kit/.orchestrator/runs/compact/logs/checks-T1-2278ee559f3ad093/diffcheck.log` |
| `verify.sh --quick` | exit 0 (re-run: yes); from the repo root it only ran the whitespace check | `/home/lap17124/Code/agent-kit/.orchestrator/runs/compact/logs/checks-T1-2278ee559f3ad093/verify.log` |
| Scope | OK | five owned files; worktree diff equals the captured diff |
| Correctness / security | OK, minor findings below | commands are argument lists, no shell |

**Findings:**

1. **minor** `.agent-system/tickets.py:589`: `ticket list` truncates token counts instead of rounding: the plan's own measured values 84765/24226 print as "compacted 84k -> 24k", while the task's example is "85k -> 24k" (probe2.log). The test uses exact thousands, so it doesn't show this.
2. **minor** `.agent-system/tickets.py:354`: `_compact_boundaries` returns [] on any read or decode error, and that also feeds the count taken before sending. If that one read fails (e.g. a partly written UTF-8 character; probe2.log shows 0 boundaries for a log holding one), an old boundary is later taken as success. Unlikely because the chat is idle; a failed first read should be a failure, or decode with errors="replace".
3. **minor** `.agent-system/tickets.py:508`: A BLOCKED or FAILED newest run without `finish` passes `_blocking` (as the task specifies), and the leader is then told "Run run-2 is finished: finished." (probe2.log). Using the run's status as the fallback would not hide that it was blocked.
4. **minor** `.agent-system/tests/test_tickets.py:876`: The "new decision while waiting" case doesn't test that alone: both subtests share one workspace, so the RUNNING `run-new` from the first is still there in the second. With the PENDING check disabled for that situation the test still passes (probe2.log). The code itself is right: `_blocking` finds the pending decision D9 (probe.log). Use a fresh workspace per case and assert the reason.
5. **minor** `.agent-system/tests/test_tickets.py:814`: This assertNotIn can never fail: the real line is "abc-13-pending-run [ABC-13]: ABC-13 Pending run ...", which never contains the asserted string. The "no text change without finished runs" requirement is therefore untested.
6. **minor** `.agent-system/GUIDE.md:155`: Wrong order: says the kit waits for an idle chat, then tells the leader, then compacts. `_done` tells the leader at once, before the helper starts; the helper only notes the leader on failure.

**Required fixes:** none

Probe logs: `/home/lap17124/Code/agent-kit/.orchestrator/runs/compact/logs/checks-T1-2278ee559f3ad093/probe.log`, `/home/lap17124/Code/agent-kit/.orchestrator/runs/compact/logs/checks-T1-2278ee559f3ad093/probe2.log`

## Integration: merged (31/12/26 16:39)

- On `agent/integration-compact` at 6da5be632567; `.agent-system/scripts/verify.sh --quick` passed (log `.orchestrator/runs/compact/logs/post-merge-T1-a1.log`)

## Final gate: PASS (31/12/26 17:06)

- `.agent-system/scripts/verify.sh` exit 0 on agent/integration-compact at 6da5be632567 (log `.orchestrator/runs/compact/logs/verify-1798711509.log`)
- Task MERGED; run RUNNING
