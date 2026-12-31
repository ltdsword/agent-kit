# tickets chats (31/12/26)

## Goal
`agent-kit ticket new|list|open|note|tell` create, find and reopen one kept Claude chat per ticket, and that chat is never
mistaken for the workspace's leader.

## Read first
- `plans/261231-1413-ticket-chats/plan.md` (the shared contract: follow it exactly)
- `.agent-system/kitstart.py` (all), `.agent-system/scripts/record-session.py`, `.agent-system/kitconfig.py` (`main`, `describe`)
- `.agent-system/scheduler.py`: `class Hc` (`agent_start`, `agent_record`, `agent_list`, `agent_prompt`, `workspace_create`), `_hc_record`, `make_herdr`
- `.agent-system/agentctl.py`: `_herdr_record_for_workspace`, `_deliverable`, `_send_notice`, `_type_hub_notice` (use, don't edit)
- `.agent-system/scripts/install.sh`: argument loop, `copy_kit`, `cmd_start`, `cmd_stats`, usage text
- `.agent-system/tests/test_scheduler.py` tests around `KS.` (kitstart) and `record-session.py` for the fakes to reuse

## Steps
1. New `.agent-system/tickets.py` (import scheduler as S, models as M, kitstart as KS; import agentctl inside functions).
   - `KEY_RE`, `slug(title)`, `parse(title) -> (key, name)`; refuse an empty slug and a title over 80 characters.
   - `records(ws)` (sorted by name; skips unreadable files), `find(ws, ref)` (key in any case, or full name; SchedulerError listing
     known tickets if missing), `save(ws, rec)` (atomic: temp file + replace; sets `updated_at`), `ticket_dir(ws, name)`.
   - `enabled(cfg)` = `(cfg.get("tickets") or {}).get("enabled") is True`.
   - `require(cfg, env)`: refuse when not enabled ("turn it on with: agent-kit config --tickets=on"), when the orchestrator kind is not
     claude, or when `S.make_herdr(cfg, env)` is not the `hc` backend. `list` works even when disabled.
   - `live(ws, rec, herdr)`: `agent_record(name)`; a record whose resolved cwd is not the workspace counts as a name clash -> SchedulerError
     naming the clash; state `unknown` -> SchedulerError ("cannot reach Herdr"), so a second copy of a chat is never started by mistake.
   - `launch(ws, cfg, rec, herdr, focus)`: model arguments as in `KS.plan` (`M.launch_args` with the orchestrator role). If `rec["transcript"]`
     exists on disk: `--resume <session_id>`, else a new uuid with `--session-id`, saved to the record BEFORE starting. Call
     `herdr.workspace_create(str(ws), rec["title"])`, then `herdr.agent_start(name, pane, args, timeout, kind="claude",
     labels={"agentkit.ticket": name}, argv_prefix=["env", f"AGENT_KIT_TICKET={name}"])`. Handle `agent_not_ready` like `KS.launch`
     (message, exit 0, record kept). A new chat then gets the start prompt with `herdr.agent_prompt`; a resumed chat gets a prompt only if one
     of its RUNNING runs has a decision `ANSWERED` and not consumed: "[agent-kit] While this chat was closed, <run> <D> was answered. Run
     scheduler.py resume --run <run> and carry it out."
   - Start prompt (one constant): it is the orchestrator for this ticket; read `brief.md`, and `summary.md` if it exists (give both relative
     paths); follow the workspace's orchestrator rules; ask the leader for missing context with `agent-kit ticket tell leader "..."`.
   - Commands (argparse, `--workspace` required): `new TITLE [--brief FILE] [--no-start]` (refuse if the key or name exists: tell the user to use
     `ticket open`; copy the brief, else write one holding the title and "No brief yet."; don't focus the new chat; then `KS.start_connector`),
     `list [--json]` (name, key, title, state open/working/closed/unknown, number of runs, last run and its status; read runs from
     `.orchestrator/runs/*/state.json` where `state["ticket"] == name`), `open REF` (focus if live, else `launch` and focus, then
     `KS.start_connector`), `note REF TEXT` (append to brief.md under a "## Later changes" heading with date and time; if the chat is live also
     send it "[leader] The brief changed: ..." ), `tell leader|REF TEXT` (to the leader: target via `agentctl._herdr_record_for_workspace` with the
     leader's name; prefix "[ticket <key or name>] " when `AGENT_KIT_TICKET` is set; to a ticket: prefix "[leader] "; use `agentctl._deliverable`
     and `agentctl._send_notice`; if it can't be delivered exit 1 and say it was not sent). `main(argv=None, herdr=None, env=None)` returns an exit code;
     SchedulerError/ModelError -> `error: ...` on stderr, exit 1.
2. `.agent-system/scripts/record-session.py`: a ticket chat is one with `AGENT_KIT_TICKET` in the environment naming an existing ticket folder,
   else one whose `session_id` equals a ticket's saved `session_id`. For it, update that ticket's `session_id`, `transcript`, `terminal` and
   `updated_at` (atomic, only when changed) and never touch `orchestrator.json`. If the variable is set but the folder is missing: do nothing.
   Keep the script standalone (it must not import the kit) and silent on any error.
3. `.agent-system/kitstart.py`:
   - `find_orchestrator`: in the cwd fallback skip records whose name is a ticket name of this workspace, or whose `pane_id` is a
     ticket's saved `terminal` while the record has no other name. Read ticket files with a small helper here (`ticket_names(ws)`), no import of tickets.py.
   - The leader must not inherit the marker: in `launch`, when the backend is `hc`, pass `argv_prefix=["env", "-u", "AGENT_KIT_TICKET"]` ONLY if
     `AGENT_KIT_TICKET` is in `os.environ`, so today's start command stays identical otherwise.
4. `.agent-system/kitconfig.py`: `--tickets on|off` writes `cfg["tickets"] = {"enabled": bool}`; `describe`/`--show` prints "ticket chats: on|off".
   It works without prompting and doesn't change other keys.
5. `.agent-system/scripts/install.sh`: `--tickets=...`/`--tickets ...` added to the model/config options; command `ticket` that passes all its remaining
   arguments (except `--folder`, `--dry-run`) to `$dest/.agent-system/tickets.py --workspace "$dest" ...`, resolving the folder like `cmd_stats`
   (a folder that itself holds the kit works too); titles with spaces, accents and leading dashes in later arguments must arrive unchanged; if the
   workspace has no tickets.py: "run agent-kit update first". `tickets.py` added to `copy_kit`. Usage text: one line per ticket command.
6. New `.agent-system/tests/test_tickets.py`: slug (accents, `Đ`, long title, no key), new/duplicate/disabled/not hc/codex, launch arguments and
   environment prefix, open when live, open when closed (resume vs transcript missing), name clash with another workspace, unknown state never
   launches, note, tell (leader, ticket, undeliverable), list with runs; the hook: ticket by env, by session id, `/clear` (new session id
   with the env), missing folder, leader chat unchanged; `find_orchestrator` ignores ticket chats; config on/off; install.sh passes a title
   with spaces through (stub tickets.py in a temp workspace).

## Boundaries
**You may edit** (must match owned_paths in tasks.json):
- `.agent-system/tickets.py`
- `.agent-system/kitstart.py`
- `.agent-system/kitconfig.py`
- `.agent-system/scripts/record-session.py`
- `.agent-system/scripts/install.sh`
- `.agent-system/tests/test_tickets.py`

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
- [ ] Two tickets can be open at once; each keeps its own chat id, also after `/clear`.
- [ ] No ticket chat ever changes `orchestrator.json` or is returned by `find_orchestrator`.
- [ ] With the setting missing or off, start/continue/config behave exactly as before (existing tests unchanged and passing).
- [ ] A chat is never started twice; a missing transcript starts a new chat from brief and summary.

## Run these
- `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests`: expect all pass
- `bash -n .agent-system/scripts/install.sh`: expect exit 0
- `.agent-system/scripts/verify.sh --quick`: expect exit 0

## Notes
- Task T2 edits scheduler.py and agentctl.py at the same time: don't touch them; `state["ticket"]` is written by T2.
- Public repo: neutral examples only (`ABC-12 Sample feature`); no real ticket numbers, usernames, hosts or personal paths.

---
<!-- Do not edit above this line after dispatch. scheduler.py appends: Worker result, Review, Integration, Final gate. -->

## Worker result - attempt 1 (31/12/26 14:39)

- Status: **done** (worker worker-1, branch `agent/tickets-t1`)
- Commits: none, changes left uncommitted (orchestrator commits after review)
- Files: `.agent-system/kitconfig.py`, `.agent-system/kitstart.py`, `.agent-system/scripts/install.sh`, `.agent-system/scripts/record-session.py`, `.agent-system/tests/test_tickets.py`, `.agent-system/tickets.py`
- Scope: OK
- Tests reported:
  - `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 1
  - `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 0
  - `bash -n .agent-system/scripts/install.sh` -> exit 0
  - `.agent-system/scripts/verify.sh --quick` -> exit 0
- Risks:
  - Changes are uncommitted for orchestrator capture and review.
- Not done: none
- Full diff: `.orchestrator/runs/tickets/reports/T1.diff`

````text
 .agent-system/kitconfig.py              |   7 +-
 .agent-system/kitstart.py               |  28 ++-
 .agent-system/scripts/install.sh        |  39 +++-
 .agent-system/scripts/record-session.py |  86 +++++--
 .agent-system/tests/test_tickets.py     | 377 ++++++++++++++++++++++++++++++
 .agent-system/tickets.py                | 392 ++++++++++++++++++++++++++++++++
 6 files changed, 901 insertions(+), 28 deletions(-)
````

(diff is 1082 lines; read the full diff file)

## Checks started (31/12/26 14:39)

- Review: `tickets-t1-rev`; model `claude-opus-5-6`; effort `medium`; Code Mode `False`
- Test: `tickets-t1-test`; model `claude-opus-5-6`; effort `medium`; Code Mode `True`

## Checks: FAIL (31/12/26 14:42)

- review: **FAIL** — FAIL: three major defects, each reproduced with fakes. find_orchestrator can return a ticket chat that runs in an unnamed hc terminal, `ticket list` reports live finished-turn chats as closed and never-started tickets as open, and a failed `ticket new --brief` leaves a folder that blocks the ticket until it is deleted by hand. The rest of the change follows the task: launch arguments, resume or fresh start, hook routing, config switch and install.sh pass-through. Scope is limited to the six owned files. The full test suite passes (363 tests), but it misses these cases, and one assertion encodes a wrong state.
  - Report: `.orchestrator/runs/tickets/reports/T1.check-review.md`
- test: **PASS** — All four commands exited 0. Pytest: 363 passed, 133 subtests passed in 79.51s. bash -n on install.sh gave no output. verify.sh --quick passed both times, running one check each (git diff --check HEAD). One minor note: that check does not cover the two untracked files. git status was the same before and after the commands.
  - Report: `.orchestrator/runs/tickets/reports/T1.check-test.md`

## Review round 1: MAJOR_FIX (31/12/26 14:42)

- Verdict: **MAJOR_FIX** -> task is now FIX_REQUIRED (fix rounds used: 0/2)
- Reviewed HEAD: 7a2314fe9238
- Notes: find_orchestrator can return an unnamed ticket terminal; wrong list states; failed --brief blocks the ticket

# T1 review: FAIL

**Summary:** FAIL: three major defects, each reproduced with fakes. find_orchestrator can return a ticket chat that runs in an unnamed hc terminal, `ticket list` reports live finished-turn chats as closed and never-started tickets as open, and a failed `ticket new --brief` leaves a folder that blocks the ticket until it is deleted by hand. The rest of the change follows the task: launch arguments, resume or fresh start, hook routing, config switch and install.sh pass-through. Scope is limited to the six owned files. The full test suite passes (363 tests), but it misses these cases, and one assertion encodes a wrong state.

| Check | Result | Evidence |
|---|---|---|
| Two tickets, own chat id, also after `/clear` | met | hook test routes by marker and by session id |
| Ticket chat never the leader | **not met** | hook part is right; `find_orchestrator` fails for unnamed hc terminals (finding 1) |
| Setting off: behavior as before | met | existing tests pass; `describe` gains the requested line |
| Never started twice; missing transcript starts fresh | met for `open`; `new` relies on hc refusing the name | finding 4 |
| Tests | full suite exit 0, 363 passed (re-run by reviewer: yes) | `review-full-tests.log` |
| `bash -n install.sh` | exit 0 (re-run: yes) | |
| `verify.sh --quick` | not re-run by this review | worker reports exit 0 |
| Scope | OK, six owned files | `git status` |

**Findings:**

1. **major** `.agent-system/kitstart.py:136`: find_orchestrator can still return a ticket chat. The guard needs an empty name (`not rec.get('name') and pane_id in terminals`), but S._hc_record sets name = raw name or address, so an unnamed hc terminal always has name == pane_id and the guard never fires. Reproduced with the real Hc adapter and a fake runner: unnamed terminal term-9, saved as a ticket's `terminal`, was returned as the leader. `agent-kit start` would focus the ticket chat instead of starting the leader. Breaks 'Done when' 2. The test only passes because it uses name=None, which Hc never produces. Line 125 has the same condition. Fix: also treat name == pane_id as unnamed, and test through S.Hc.
2. **major** `.agent-system/tickets.py:222`: `ticket list` reports wrong states. Line 222 maps Herdr state `done` to `closed`, but scheduler.READY_STATES defines `done` as a live chat whose finished turn nobody has looked at yet. Line 219 reports an absent chat with no session id (e.g. created with --no-start) as `open`. Reproduced: live `done` chat -> closed; never-started ticket -> open. test_tickets.py:273 asserts the second wrong result. Fix: absent -> closed, idle/done -> open.
3. **major** `.agent-system/tickets.py:255`: A failed `ticket new` leaves the ticket unusable. The folder is made before the brief is copied and is not removed on error. Reproduced: `new 'ABC-20 Typo' --brief /nonexistent.md` fails; the corrected retry fails with 'File exists'; `open ABC-20` says ticket not found. Only manual deletion of the folder recovers it. Fix: read the brief before mkdir, or remove the newly made folder on failure; add a test.
4. **minor** `.agent-system/tickets.py:271`: `new` launches without calling live(), so a name clash or unreachable Herdr is not detected first. Reproduced with the fake: both cases reached agent_start. `hc run --help` says names are unique among live terminals, so a real clash should be refused by hc, but with a raw error and after the ticket was saved.
5. **minor** `.agent-system/tickets.py:310`: With no leader running, `tell leader` from the only live ticket chat sends the message to that same chat and prints 'sent to leader' (reproduced). The cause is the cwd fallback in agentctl._herdr_record_for_workspace, which T1 may not edit. T2's in-progress worktree skips ticket names there (worker-2 agentctl.py:486-504); confirm after integration.
6. **minor** `.agent-system/tickets.py:287`: `note` writes brief.md before checking the chat. If Herdr is unknown or the chat is blocked, it exits 1 without saying the brief was already updated, so a retry adds the note twice.
7. **minor** `.agent-system/tickets.py:183`: After agent_not_ready (e.g. the trust prompt) the start prompt is never sent, and a later `open` only focuses the live chat, so it is never told to read its brief. This follows the KS.launch behavior the task asked for, but the returned message should tell the user.
8. **minor** `.agent-system/tickets.py:63`: records() and kitstart.ticket_names() (line 101) catch OSError and JSONDecodeError but not UnicodeDecodeError, so a non-UTF-8 ticket.json would crash ticket commands and `agent-kit start` instead of being skipped. By code reading, not run.
9. **minor** `.agent-system/tickets.py:362`: main() repeats the three checks already in require() for an injected herdr. One shared check would avoid drift.

**Required fixes:** findings 1, 2 and 3, each with a test that fails without the fix.

**Logs:**
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T1-9701dda64a885427/review-full-tests.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T1-9701dda64a885427/review-test-tickets.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T1-9701dda64a885427/review-repro.py`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T1-9701dda64a885427/review-repro.log`

## Opus decision D2 (routine repair) (31/12/26 14:42)

- Action: repair
- Reason: Independent review FAIL with 3 reproduced major defects (leader lookup, list states, failed brief) plus small gaps

## Fix round 1/2: errors and proposed fix, sent to worker-1 (31/12/26 14:42)

- Fix file: `gen-tasks/tickets-chats-31-12-26-repair1.md` (same worker, branch and worktree)
### Errors found
Evidence for all: `.orchestrator/runs/tickets/reports/T1.check-review.md` (same numbers) and its `review-repro.log`.
1. **major** `kitstart.py` `find_orchestrator` (both conditions): an unnamed hc terminal has `name == pane_id` (see `_hc_record`), so the "no name" guard never fires.
2. **major** `tickets.py` `_ticket_state`: `done` is a live, finished turn (`READY_STATES`), not closed; an absent chat is always closed.
3. **major** `tickets.py` `_new`: an unreadable `--brief` leaves a folder that blocks the ticket.
4. **minor** `_new` starts without `live()`; a name clash is found only by hc, after the ticket is saved.
6. **minor** `_note`: the brief is written, then an undeliverable message exits 1 without saying so; a retry adds the note twice.
7. **minor** `launch`, `agent_not_ready`: the start prompt is never sent and the user isn't told.
8. **minor** `records()`, `_runs`, `_answered_prompt`, `kitstart.ticket_names()`, `record-session.py`: a non-UTF-8 file raises UnicodeDecodeError.
9. **minor** `main()` repeats the checks of `require()`.

### Proposed fix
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

## Worker result - attempt 2 (31/12/26 14:55)

- Status: **done** (worker worker-1, branch `agent/tickets-t1`)
- Commits: none, changes left uncommitted (orchestrator commits after review)
- Files: `.agent-system/kitconfig.py`, `.agent-system/kitstart.py`, `.agent-system/scripts/install.sh`, `.agent-system/scripts/record-session.py`, `.agent-system/tests/test_tickets.py`, `.agent-system/tickets.py`
- Scope: OK
- Tests reported:
  - `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 1
  - `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests` -> exit 0
  - `bash -n .agent-system/scripts/install.sh` -> exit 0
  - `.agent-system/scripts/verify.sh --quick` -> exit 0
- Risks:
  - Finding 5 remains T2-owned, per the repair packet.
  - Changes are uncommitted for orchestrator capture and review.
- Not done: none
- Full diff: `.orchestrator/runs/tickets/reports/T1.diff`

````text
 .agent-system/kitconfig.py              |   7 +-
 .agent-system/kitstart.py               |  32 ++-
 .agent-system/scripts/install.sh        |  39 ++-
 .agent-system/scripts/record-session.py |  86 ++++--
 .agent-system/tests/test_tickets.py     | 488 ++++++++++++++++++++++++++++++++
 .agent-system/tickets.py                | 417 +++++++++++++++++++++++++++
 6 files changed, 1041 insertions(+), 28 deletions(-)
````

(diff is 1222 lines; read the full diff file)

## Checks started (31/12/26 14:55)

- Review: `tickets-t1-rev`; model `claude-opus-5-6`; effort `medium`; Code Mode `False`
- Test: `tickets-t1-test`; model `claude-opus-5-6`; effort `medium`; Code Mode `True`

## Checks: PASS (31/12/26 14:58)

- review: **PASS** — PASS: the change implements ticket chats as the task describes, and all three major defects from round 1 are fixed. Unnamed ticket terminals are no longer returned as the leader (tested through the real S.Hc), list states are right, and a failed --brief leaves nothing behind so the retry works. The round 1 minors assigned to T1 are also addressed, apart from one uncaught decode error in `note`. The full suite passes with the marker unset (369 tests). Six minor findings remain, mostly about messages and recovery after a failed prompt, plus tests that fail when run inside a ticket chat.
  - Report: `.orchestrator/runs/tickets/reports/T1.check-review.md`
- test: **PASS** — All four commands exited 0. pytest: 369 passed, 133 subtests passed in 83.24s. bash -n on install.sh printed nothing. Both verify.sh --quick runs (listed twice in the brief, run once each) reported PASS, 1 check run (git diff --check HEAD). That check does not cover the untracked files .agent-system/tickets.py and .agent-system/tests/test_tickets.py. Worktree status and tracked diff were unchanged by the run.
  - Report: `.orchestrator/runs/tickets/reports/T1.check-test.md`

## Review round 2: MINOR_FIX (31/12/26 14:59)

- Verdict: **MINOR_FIX** -> task is now REVIEW (fix rounds used: 1/2)
- Reviewed HEAD: 7a2314fe9238
- Notes: Orchestrator fixed the reviewer's minor findings 1-5 and the test half of 6, with 4 tests; verify.sh follow-up is outside the task's files

# T1 review: PASS

**Summary:** PASS: the change implements ticket chats as the task describes, and all three major defects from round 1 are fixed. Unnamed ticket terminals are no longer returned as the leader (tested through the real S.Hc), list states are right, and a failed --brief leaves nothing behind so the retry works. The round 1 minors assigned to T1 are also addressed, apart from one uncaught decode error in `note`. The full suite passes with the marker unset (369 tests). Six minor findings remain, mostly about messages and recovery after a failed prompt, plus tests that fail when run inside a ticket chat.

| Check | Result | Evidence |
|---|---|---|
| Two tickets, own chat id, also after `/clear` | met | hook test routes by marker and by session id |
| Ticket chat never the leader | met | `kitstart.py:112` helper used in both places; `record-session.py` returns before `orchestrator.json` for ticket chats |
| Setting off: behavior as before | met | existing tests pass unchanged; `describe` gains the requested line |
| Never started twice; missing transcript starts fresh | met | `live()` runs before `new` and `open` launch; clash, unknown and fresh-start tests |
| Round 1 findings 1-4, 6, 7, 9 | fixed | code read, tests in `test_tickets.py` |
| Round 1 finding 8 | fixed at the listed places | same error remains in `_note` (finding 3) |
| Round 1 finding 5 | not in T1 | assigned to T2; not checked here |
| Full test suite | exit 0, 369 passed (re-run by reviewer: yes) | `review-full-tests.log` |
| `bash -n install.sh` | exit 0 (re-run: yes) | |
| `verify.sh --quick` | not re-run by this review | worker reports exit 0 |
| Scope | OK, six owned files | `git status`; captured diff matches the worktree for the four tracked files |

**Findings:**

1. **minor** `.agent-system/tickets.py:192`: If the start prompt fails after the chat has started (reproduced: 'prompt not acknowledged'), `new` or `open` exits 1 without saying that the chat is running. The next `open` only focuses it, so the chat may never be told to read its brief. The agent_not_ready path has a hint for this case; this path has none, and `new` also skips start_connector.
2. **minor** `.agent-system/tickets.py:182`: When a resumed chat stops at a startup prompt, the 'While this chat was closed, <run> <D> was answered' notice is dropped and the message does not mention it (reproduced). Later `open` calls only focus the live chat. The answered decision stays unconsumed in the run state, so nothing is lost there, but the chat is not told.
3. **minor** `.agent-system/tickets.py:311`: _note catches only OSError around reading brief.md, so a non-UTF-8 brief ends in a UnicodeDecodeError traceback instead of `error: ...` (reproduced). Same class as round 1 finding 8, at a place that finding did not list.
4. **minor** `.agent-system/tickets.py:381`: `note REF` and `tell REF` with no text are accepted (argparse.REMAINDER allows none). Reproduced: note adds an empty dated entry to the brief and tell sends just '[leader] ', both with exit 0.
5. **minor** `.agent-system/tickets.py:117`: A live chat whose state is `unknown` (Hc.agent_record returns a record with that state when hc reports no known status) gives 'cannot reach Herdr', although Herdr answered. Refusing to launch is what the task asks for; only the message is misleading, and `open` cannot focus such a chat. Reproduced with the fake.
6. **minor** `.agent-system/tests/test_tickets.py:375`: The hook test passes the outer AGENT_KIT_TICKET to its subprocesses, so it fails when the suite runs inside a ticket chat (reproduced). With the marker set, 3 existing TestStart tests in test_scheduler.py also fail. verify.sh:117 (full mode) unsets HC_TERMINAL_ID and HERDR_ENV but not this variable, so a full self-test of the kit repo from a ticket chat would fail. T1 can fix its own test; verify.sh and test_scheduler.py are outside its owned paths, so unsetting the variable in verify.sh needs a follow-up.

**Required fixes:** none.

**Logs:**
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T1-1acc22daa7f780d7/review-full-tests.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T1-1acc22daa7f780d7/review-test-tickets.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T1-1acc22daa7f780d7/review-repro.py`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T1-1acc22daa7f780d7/review-repro.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T1-1acc22daa7f780d7/review-tests-marker-set.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T1-1acc22daa7f780d7/review-related-marker-set.log`

## Review round 2: PASS (31/12/26 14:59)

- Verdict: **PASS** -> task is now PASSED (fix rounds used: 1/2)
- Reviewed HEAD: 771b90223a28, commits 771b90223a28
- Notes: Second review PASS; minor findings fixed, 23 ticket tests pass

# T1 review: PASS

**Summary:** PASS: the change implements ticket chats as the task describes, and all three major defects from round 1 are fixed. Unnamed ticket terminals are no longer returned as the leader (tested through the real S.Hc), list states are right, and a failed --brief leaves nothing behind so the retry works. The round 1 minors assigned to T1 are also addressed, apart from one uncaught decode error in `note`. The full suite passes with the marker unset (369 tests). Six minor findings remain, mostly about messages and recovery after a failed prompt, plus tests that fail when run inside a ticket chat.

| Check | Result | Evidence |
|---|---|---|
| Two tickets, own chat id, also after `/clear` | met | hook test routes by marker and by session id |
| Ticket chat never the leader | met | `kitstart.py:112` helper used in both places; `record-session.py` returns before `orchestrator.json` for ticket chats |
| Setting off: behavior as before | met | existing tests pass unchanged; `describe` gains the requested line |
| Never started twice; missing transcript starts fresh | met | `live()` runs before `new` and `open` launch; clash, unknown and fresh-start tests |
| Round 1 findings 1-4, 6, 7, 9 | fixed | code read, tests in `test_tickets.py` |
| Round 1 finding 8 | fixed at the listed places | same error remains in `_note` (finding 3) |
| Round 1 finding 5 | not in T1 | assigned to T2; not checked here |
| Full test suite | exit 0, 369 passed (re-run by reviewer: yes) | `review-full-tests.log` |
| `bash -n install.sh` | exit 0 (re-run: yes) | |
| `verify.sh --quick` | not re-run by this review | worker reports exit 0 |
| Scope | OK, six owned files | `git status`; captured diff matches the worktree for the four tracked files |

**Findings:**

1. **minor** `.agent-system/tickets.py:192`: If the start prompt fails after the chat has started (reproduced: 'prompt not acknowledged'), `new` or `open` exits 1 without saying that the chat is running. The next `open` only focuses it, so the chat may never be told to read its brief. The agent_not_ready path has a hint for this case; this path has none, and `new` also skips start_connector.
2. **minor** `.agent-system/tickets.py:182`: When a resumed chat stops at a startup prompt, the 'While this chat was closed, <run> <D> was answered' notice is dropped and the message does not mention it (reproduced). Later `open` calls only focus the live chat. The answered decision stays unconsumed in the run state, so nothing is lost there, but the chat is not told.
3. **minor** `.agent-system/tickets.py:311`: _note catches only OSError around reading brief.md, so a non-UTF-8 brief ends in a UnicodeDecodeError traceback instead of `error: ...` (reproduced). Same class as round 1 finding 8, at a place that finding did not list.
4. **minor** `.agent-system/tickets.py:381`: `note REF` and `tell REF` with no text are accepted (argparse.REMAINDER allows none). Reproduced: note adds an empty dated entry to the brief and tell sends just '[leader] ', both with exit 0.
5. **minor** `.agent-system/tickets.py:117`: A live chat whose state is `unknown` (Hc.agent_record returns a record with that state when hc reports no known status) gives 'cannot reach Herdr', although Herdr answered. Refusing to launch is what the task asks for; only the message is misleading, and `open` cannot focus such a chat. Reproduced with the fake.
6. **minor** `.agent-system/tests/test_tickets.py:375`: The hook test passes the outer AGENT_KIT_TICKET to its subprocesses, so it fails when the suite runs inside a ticket chat (reproduced). With the marker set, 3 existing TestStart tests in test_scheduler.py also fail. verify.sh:117 (full mode) unsets HC_TERMINAL_ID and HERDR_ENV but not this variable, so a full self-test of the kit repo from a ticket chat would fail. T1 can fix its own test; verify.sh and test_scheduler.py are outside its owned paths, so unsetting the variable in verify.sh needs a follow-up.

**Required fixes:** none.

**Logs:**
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T1-1acc22daa7f780d7/review-full-tests.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T1-1acc22daa7f780d7/review-test-tickets.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T1-1acc22daa7f780d7/review-repro.py`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T1-1acc22daa7f780d7/review-repro.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T1-1acc22daa7f780d7/review-tests-marker-set.log`
- `/home/lap17124/Code/agent-kit/.orchestrator/runs/tickets/logs/checks-T1-1acc22daa7f780d7/review-related-marker-set.log`

## Integration: merged (31/12/26 14:59)

- On `agent/integration-tickets` at ad4c8ee83c52; `.agent-system/scripts/verify.sh --quick` passed (log `.orchestrator/runs/tickets/logs/post-merge-T1-a2.log`)

## Final gate: PASS (31/12/26 15:40)

- `.agent-system/scripts/verify.sh` exit 0 on agent/integration-tickets at 34156f44db0e (log `.orchestrator/runs/tickets/logs/verify-1798706335.log`)
- Task MERGED; run DONE

## Finished (31/12/26 15:50)

- merged into hub/plan, pushed to origin/hub/plan (decision D5)
