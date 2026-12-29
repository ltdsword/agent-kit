# deadlines docs (29/12/26)

## Goal
A user can learn how to use Agent Hub from one guide, and no document still says it isn't built.

## Read first
- `plans/261229-1113-deadlines/plan.md`
- `README.md` sections 4, 7 ("Decisions"), 10, 11, 12; `.agent-system/README.md` (command table, `docs/` rows);
  `.agent-system/GUIDE.md` part 7; `docs/hub-api.md` sections 4 and 5.
- `.agent-system/scheduler.py` (`expire_due_decisions`, `inbox_ask`, `decision_wait`), `.agent-system/agentctl.py`
  (`_herdr_record_for_workspace`, `_deliver_command`, `_retry_hub_notices`), `.agent-system/scripts/record-session.py`,
  `.agent-system/hubctl.py`. Document what the code does; where it differs from this file, follow the code and report it.

## Steps
1. New `docs/agent-hub.md`, a user guide of at most 200 lines in plain, short English, in this order:
   - What it is and its parts (website, proxy, local backend, one connector per workspace), in a few lines.
   - Setup: log in, enable a workspace, start, status, autostart. Link to `README.md` for the full option list.
   - Questions vs decisions: a table (what each is for, who opens it, where it appears, id style Q/D).
   - Deadlines: 24h default and maximum, shorter ones possible; what happens on expiry (nothing approved, no message to
     the orchestrator, late answers refused); how to get asked again (tell the orchestrator in chat or by prompt).
   - Answering and prompting from the phone: what "Sent", "Delivered", "Applied", "Rejected", "Expired" mean. Say
     clearly that "Delivered" means the answer is saved on the computer, not that the orchestrator has read it.
   - Which terminal gets the message: a terminal with the orchestrator's name, else the one the session hook recorded
     (the chat in the workspace folder you last typed in), else the only Claude chat in that folder; with several, it is held.
   - Troubleshooting table: answer delivered but nothing happens; prompt fails after 10 minutes; wrong chat gets it;
     workspace offline; item expired. For each: cause, how to check, what to do.
2. `README.md`: link the guide from section 12 and from the `agent-kit hub enable` row; add `--deadline` and the 24h rule to
   the Decisions table, plus a row for `S ask`; fix the two "planned, not built" lines (keep `DECISION-HUB-PLAN.md` listed as the
   original design). Say that `decision wait` runs in the background for hub answers.
3. `.agent-system/README.md`: same `--deadline` and `ask` information in its command table; fix its "planned, not built" row.
4. `.agent-system/GUIDE.md`, part 7: one troubleshooting row for an expired decision.
5. `docs/hub-api.md`: section 5 gets the expiry row (pending, past `expires_at`, no answer in flight -> `CANCELLED`, reason
   "Expired: ...") and a sentence that `expires_at` is optional; section 4 gets one line saying expiry sends nothing.

## Boundaries
**You may edit** (must match owned_paths in tasks.json):
- `docs/agent-hub.md`
- `docs/hub-api.md`
- `README.md`
- `.agent-system/README.md`
- `.agent-system/GUIDE.md`

**You must not edit:**
- Any other file, the task file, `.orchestrator/`, other worktrees.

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
- [ ] `docs/agent-hub.md` covers every item in step 1 and matches the code.
- [ ] `grep -rn "not built" README.md .agent-system/README.md` finds nothing.
- [ ] Every command and flag mentioned exists.

## Run these
- `grep -rn "not built" README.md .agent-system/README.md`: expect no output (exit 1)
- `python3 .agent-system/scheduler.py ask --help` and `python3 .agent-system/scheduler.py decision ask --help`: expect `--deadline`
- `.agent-system/scripts/verify.sh --quick`: expect exit 0

## Notes
- No secrets, tokens, real usernames, company workspace names or personal paths in the docs; use neutral examples.

---
<!-- Do not edit above this line after dispatch. scheduler.py appends: Worker result, Review, Integration, Final gate. -->

## Worker result - attempt 1 (29/12/26 12:08)

- Status: **done** (worker worker-1, branch `agent/deadlines-t3`)
- Commits: none, changes left uncommitted (orchestrator commits after review)
- Files: `.agent-system/GUIDE.md`, `.agent-system/README.md`, `README.md`, `docs/agent-hub.md`, `docs/hub-api.md`
- Scope: OK
- Tests reported:
  - `grep -rn "not built" README.md .agent-system/README.md` -> exit 1
  - `python3 .agent-system/scheduler.py ask --help` -> exit 0
  - `python3 .agent-system/scheduler.py decision ask --help` -> exit 0
  - `.agent-system/scripts/verify.sh --quick` -> exit 0
- Risks:
  - Fallback terminal selection follows the configured orchestrator kind (Claude by default).
- Not done: none
- Full diff: `.orchestrator/runs/deadlines/reports/T3.diff`

````text
 .agent-system/GUIDE.md  |  1 +
 .agent-system/README.md |  9 +++---
 README.md               | 18 ++++++-----
 docs/agent-hub.md       | 82 +++++++++++++++++++++++++++++++++++++++++++++++++
 docs/hub-api.md         |  5 +++
 5 files changed, 104 insertions(+), 11 deletions(-)
````

````diff
diff --git a/.agent-system/GUIDE.md b/.agent-system/GUIDE.md
index 88d192d..214c544 100644
--- a/.agent-system/GUIDE.md
+++ b/.agent-system/GUIDE.md
@@ -335,6 +335,7 @@ mode, commit the kit before the first run, since worktrees are created from a co
 | Worker finished but Opus says `ambiguous` | Report and git disagree; Opus will ask the worker to fix or inspect it |
 | Slot shows `BLOCKED` (dirty worktree) | Look in `worktrees/worker-N` in the workspace; keep/commit what matters; `worker-release` |
 | A run got stuck | `run status` / `resume`; close it with `run close --status BLOCKED --reason ...` |
+| A Hub decision expired | Its deadline passed without an answer; ask Opus in chat or by Hub prompt to open a new decision |
 | Scout not available | Restart Claude once (new `.claude/agents/` directory) |
 
 More detail: [README.md](README.md#troubleshooting).
diff --git a/.agent-system/README.md b/.agent-system/README.md
index 1f85083..f6c48cf 100644
--- a/.agent-system/README.md
+++ b/.agent-system/README.md
@@ -44,7 +44,7 @@ User request -> orchestrator: configured program + model (default Claude Code, O
 | `scripts/install.sh` | `agent-kit create/update/config/start`: create a workspace with one or more linked repos, refresh it, configure models/repos, or start it (`docs/WORKSPACE-SETUP.md` section 4). `agent-kit <repo>`: legacy in-repo install. `agent-kit --version`: kit version (and the workspace's, in `.agent-system/VERSION`) |
 | `docs/WORKSPACE-SETUP.md` | Rule for work projects: tooling in `<repo>.workspace/`, repo via symlink (workspace mode) |
 | `docs/SKILLS.md` | Optional engineering skills per role (scout research, Opus architecture, Codex worker discipline): inventory, install, update, removal |
-| `docs/DECISION-HUB-PLAN.md` | Agent Hub plan (planned, not built): web dashboard, decisions, prompts and reports per workspace, local backend |
+| `docs/DECISION-HUB-PLAN.md` | Original Agent Hub design: web dashboard, decisions, prompts and reports per workspace, local backend |
 | `templates/claude-settings.json` | Deny rules: Claude can't edit run state or decision files directly |
 | `tests/test_scheduler.py` | Offline tests (real git in temp dirs, fake Herdr, no model calls) |
 | `../.claude/agents/scout.md` | Sonnet scout definition |
@@ -92,6 +92,7 @@ Prefix every command with `python3 .agent-system/scheduler.py`. Add `--json` bef
 | `agent-kit hub enable\|disable [--folder=<repo>]` | Show or hide a workspace on the hub website. `enable` needs `hub-login` on this computer; it starts the backend if needed, enables the connector and connects now if the orchestrator is live. `disable` stops the connector; the choice survives `agent-kit update`. `create`/`update` enable a never-enabled workspace on a logged-in computer by themselves (`--no-hub` skips it), and doctor warns when one is missing |
 | `agent-kit hub autostart on\|off\|status` | Install, remove, or inspect the systemd user service for Agent Hub |
 | `agent-kit proxy-setup [--rotate-admin-key] [--origins ...]` | Provision the shared Agent Hub proxy |
+| `ask --title .. --question .. --option 'A=label' --option 'B=label' --recommend A [--deadline HOURS]` | Open a question in the inbox, outside a run; `--deadline` defaults to 24 hours and cannot exceed 24 hours |
 | `pool init` / `pool show` | Create the worktree root, show slot paths/state; show per-slot model resolution |
 | `run create --run ID --tasks FILE [--base REF] [--request-id ID]` | Validate run title/goal and task DAG (1..`max_tasks_per_request`), create `agent/integration-ID` worktree |
 | `run status --run ID` / `run list` / `run close --run ID --status BLOCKED\|FAILED --reason ...` | Inspect or close runs |
@@ -101,8 +102,8 @@ Prefix every command with `python3 .agent-system/scheduler.py`. Add `--json` bef
 | `research readiness --run ID --status READY\|NOT_READY --preserve .. --contracts .. --interactions .. --testing .. --assumptions .. [--missing ..]` | Record the gate after each round |
 | `dispatch-ready --run ID [--launch herdr\|none] [--dry-run]` | Lease READY tasks to IDLE slots, create branches, start Codex in the selected Herdr backend |
 | `relaunch --run ID --task T` | Restart a lost session for a RUNNING task (same worktree) |
-| `decision ask --run ID --kind K [--task T] --title .. --question .. --option 'A=label :: consequence' --option 'B=label :: consequence' [--evidence 'code :: note'] [--note ..]` | Opus asks the user with evidence and consequences; worker approvals also accept `--approval-command`, `--approval-cwd`, `--approval-why` |
-| `decision wait --run ID --id D1` / `decision list [--all]` / `decision cancel` | Wait for / list / withdraw decisions |
+| `decision ask --run ID --kind K [--task T] --title .. --question .. --option 'A=label :: consequence' --option 'B=label :: consequence' [--deadline HOURS] [--evidence 'code :: note'] [--note ..]` | Opus asks the user with evidence and consequences; deadline defaults to 24 hours and cannot exceed 24 hours; worker approvals also accept `--approval-command`, `--approval-cwd`, `--approval-why` |
+| `decision wait --run ID --id D1` / `decision list [--all]` / `decision cancel` | Run `decision wait` in the background for Hub answers; list or withdraw decisions |
 | `decision record --run ID --id D<n> --choice K --quote "<user's reply>" [--followup K --value V]` | Record the user's answer (clicked or typed) with their exact words |
 | `decision routine --run ID --kind K [--task T] --action ".." --reason ".."` | Record a routine call Opus made itself, e.g. approving a worker's in-worktree command |
 | `wait --run ID [--task T] [--timeout 540]` | Block until a worker writes its report or shows an approval prompt; exit 3 on timeout |
@@ -116,7 +117,7 @@ Prefix every command with `python3 .agent-system/scheduler.py`. Add `--json` bef
 | `integrate --run ID` | Cherry-pick PASSED tasks in DAG order; post-merge check; MERGED; unlock dependents |
 | `verify --run ID` | Full `verify.sh` on the integration worktree; run becomes DONE only on pass |
 | `report --run ID [--summary FILE]` | DONE run: `final-report.md` + `final.diff` (the whole run as one diff) for the user |
-| `finish ask --run ID [--recommend A\|B\|C]` | User decision: A merge+push / B merge locally / C don't, then the branch (this one or typed) |
+| `finish ask --run ID [--recommend A\|B\|C] [--deadline HOURS]` | User decision: A merge+push / B merge locally / C don't, then the branch (this one or typed); deadline defaults to 24 hours and cannot exceed 24 hours |
 | `finish apply --run ID --decision D<n>` | Carry it out: fast-forward (moved branch merged in + re-gated), push if A (never force), cleanup |
 | `resume --run ID` | Reconcile after interruption; prints next actions; never relaunches by itself |
 | `worker-release --run ID --worker W` | Return an inspected, clean BLOCKED/BROKEN slot to IDLE |
diff --git a/README.md b/README.md
index 318446e..239d03d 100644
--- a/README.md
+++ b/README.md
@@ -385,7 +385,7 @@ agent-kit --help
 | `agent-kit config --show` / `--list` | Show the workspace's current roles / every known model |
 | `agent-kit start` | Open the workspace in the Herdr app and launch the orchestrator with its program, model and effort; legacy Herdr attaches as before |
 | `agent-kit continue [--session=ID] [--force]` | Restart the orchestrator with the current config in the workspace's last active chat |
-| `agent-kit hub enable` / `hub disable` | Show / hide the workspace on the Agent Hub website (needs `agent-kit hub-login` on this computer once). `create` and `update` already enable a never-enabled workspace when the computer is logged in; a `disable` is kept |
+| `agent-kit hub enable` / `hub disable` | Show / hide the workspace on the Agent Hub website (needs `agent-kit hub-login` on this computer once); see the [Agent Hub guide](docs/agent-hub.md). `create` and `update` already enable a never-enabled workspace when the computer is logged in; a `disable` is kept |
 | `agent-kit <target-repo>` | Legacy: install the kit **inside** a repo you own (also edits its `.gitignore`) |
 | `agent-kit --version` (or `-V`) | Show the kit's version and where it comes from; inside a workspace (or with `--folder=<repo>`) also the version that workspace was last created/updated with, and whether it needs `agent-kit update` |
 
@@ -648,7 +648,7 @@ as a known issue in the final report before you answer the merge question.
 | `S integrate --run R` | Cherry-pick PASSED tasks in DAG order onto the integration branch, with a post-merge check after each |
 | `S verify --run R` | Full `verify.sh` on the integration worktree; the run becomes DONE only on pass |
 | `S report --run R [--summary FILE]` | DONE run: write `final-report.md` (Claude's summary on top, tasks, commits, files, gate, risks, decisions) and `final.diff` (the whole run as one diff) |
-| `S finish ask --run R [--recommend A\|B\|C]` | Open your merge decision: A merge and push / B merge locally / C don't merge, then the branch (this branch or one you type) |
+| `S finish ask --run R [--recommend A\|B\|C] [--deadline HOURS]` | Open your merge decision: A merge and push / B merge locally / C don't merge, then the branch (this branch or one you type) |
 | `S finish apply --run R --decision D<n>` | Carry out your answer: fast-forward (merging a moved branch in and re-gating first), push for A, then clean up worktrees and `agent/*` branches |
 | `S resume --run R` | After an interruption: reconcile state and print the next actions (never relaunches by itself) |
 | `S cleanup --run R [--remove-worktrees]` | Close the Herdr spaces this run created; remove clean worktrees |
@@ -657,13 +657,16 @@ as a known issue in the final report before you answer the merge question.
 
 | Command | Who | What it does |
 |---|---|---|
-| `S decision ask --run R --kind KIND [--task T] --title ".." --question ".." --option A=".." --option B=".." [--recommend A]` | Claude | Open a decision for you. Kinds: `blocker`, `repair`, `scope_exception`, `abandon`, `worker_approval`, `question` |
+| `S ask --title ".." --question ".." --option A=".." --option B=".." --recommend A [--deadline HOURS]` | Claude | Open a small question outside a run in the Hub inbox (`Q<n>` on the website) |
+| `S decision ask --run R --kind KIND [--task T] --title ".." --question ".." --option A=".." --option B=".." [--recommend A] [--deadline HOURS]` | Claude | Open a decision for you (`D<n>`). Deadline defaults to 24 hours, has a 24 hour maximum, and can be shorter. Kinds: `blocker`, `repair`, `scope_exception`, `abandon`, `worker_approval`, `question` |
 | `S decision record --run R --id D<n> --choice K --quote "<your reply>" [--followup K [--value TEXT]] [--note ..]` | Claude | Record the answer you gave in chat, with your exact words (`--followup`/`--value` for the second question, e.g. the branch) |
-| `S decision wait --run R --id D<n> [--timeout SEC]` | Claude | Block until a decision is answered (rarely needed: Claude simply stops and waits for your reply) |
+| `S decision wait --run R --id D<n> [--timeout SEC]` | Claude | Run in the background while the orchestrator continues; wait for a Hub answer |
 | `S decision routine --run R --kind KIND [--task T] --action ".." --reason ".."` | Claude | Record a routine call Claude made itself (e.g. approving a worker's in-worktree command) |
 | `S decision list [--run R] [--all]` | anyone | Show pending (or all) decisions |
 | `S decision cancel --run R --id D<n> --reason ".."` | Claude | Withdraw a decision that is no longer needed |
 
+`--deadline HOURS` is available for `ask`, `decision ask`, and `finish ask`. It defaults to 24 hours and cannot exceed 24 hours; choose a shorter deadline when needed.
+
 ### Task states
 
 Tasks: `PENDING -> READY -> RUNNING -> REVIEW -> PASSED -> MERGED`, plus `FIX_REQUIRED` (review loop: max 2 fix rounds per task),
@@ -759,7 +762,7 @@ agent-kit update --folder=~/Code/myrepo              # roll it out to each works
 | `scripts/doctor.sh`, `verify.sh` | Health check, quality gate |
 | `templates/` | The orchestrator rules (`ORCHESTRATOR.section.md`, written into `CLAUDE.md` and `AGENTS.md`) and Claude deny rules |
 | `tests/test_scheduler.py` | Scheduler, workspace mode and installer tests |
-| `docs/` | Workspace rule; Agent Hub plan (planned, not built) |
+| `docs/` | Workspace rule; Agent Hub user guide, API reference, and original design |
 | `../.claude/agents/scout.md` | The Sonnet scout definition |
 
 ### Releasing (apt package)
@@ -830,13 +833,14 @@ Free GitHub Pages needs a public repository.
 
 ## 12. More documentation
 
+The [Agent Hub guide](docs/agent-hub.md) covers setup, questions, decisions, deadlines, phone actions, and troubleshooting.
+
 Inside `.agent-system/` (copied into every workspace):
 
 - `GUIDE.md`: step-by-step walkthrough (Herdr basics, setup, first task, adopting results).
 - `README.md`: scheduler file and command reference.
 - `docs/WORKSPACE-SETUP.md`: the workspace rule (why the tooling lives outside the repo) and setup.
-- `docs/DECISION-HUB-PLAN.md`: the Agent Hub, planned (not built): a web dashboard for running
-  workspaces, multiple-choice decisions, prompts, job reports and history, with a local backend.
+- `docs/DECISION-HUB-PLAN.md`: the original design for the Agent Hub website, decisions, prompts, reports, and local backend.
 - `prompts/review-checklist.md`, `prompts/task-packet.md`: how tasks are written and reviewed.
 
 ---
diff --git a/docs/agent-hub.md b/docs/agent-hub.md
new file mode 100644
index 0000000..005208e
--- /dev/null
+++ b/docs/agent-hub.md
@@ -0,0 +1,82 @@
+# Agent Hub guide
+
+Agent Hub lets you see workspace activity, answer questions and decisions, and send prompts from the website.
+The website connects to a shared proxy. A local backend on your computer connects the proxy to your workspaces.
+Each enabled workspace has one connector that syncs its state and delivers your commands.
+
+## Setup
+
+Log in on this computer once, then enable the workspace you want to see:
+
+```sh
+agent-kit hub-login --name=<user>
+agent-kit hub enable
+```
+
+Start the local backend and enabled workspace connectors, then check their connection:
+
+```sh
+agent-kit hub start
+agent-kit hub status
+```
+
+On Linux with systemd, start them automatically at login:
+
+```sh
+agent-kit hub autostart on
+```
+
+See [README.md, section 4](../README.md#4-agent-kit-commands) for all options.
+
+## Questions and decisions
+
+| Item | What it is for | Who opens it | Where it appears | ID in the website |
+|---|---|---|---|---|
+| Question | A small question outside a run | The orchestrator, with `S ask` | Questions inbox | `Q<n>` |
+| Decision | A choice inside a run, such as approval, scope, repair, blocker, or merge | The orchestrator, with `S decision ask` or `S finish ask` | That run's decision card | `D<n>` |
+
+The inbox question's terminal command ID is `D<n>`; use it with `--run inbox` in `decision wait` or `decision record`.
+
+## Deadlines
+
+Questions and decisions have a 24 hour default deadline and a 24 hour maximum. Set a shorter deadline with
+`--deadline HOURS` when opening one. When it expires, nothing is approved. The item is marked Expired, no message
+is sent to the orchestrator, and a late answer is refused. To try again, tell the orchestrator in chat or send it
+a prompt from the Hub so it can open a new item.
+
+## Answering and prompting from your phone
+
+For an answer to a question or decision:
+
+| Status | Meaning |
+|---|---|
+| Sent | The Hub has a pending answer command; the computer has not synced the recorded answer yet. |
+| Delivered | The answer is saved on the computer. This does not mean the orchestrator has read it. |
+| Applied | The run has consumed the answer and acted on it. |
+| Rejected | The scheduler refused the answer; read the reason shown and follow up with the orchestrator. |
+| Expired | The deadline passed before an answer was recorded. The item can no longer be answered. |
+
+A prompt is a separate free-text message to the orchestrator; it does not answer a decision. The connector sends it
+to the orchestrator's terminal when that agent is idle. If the agent stays busy or blocked, delivery is retried for
+up to 10 minutes, then the prompt fails with a reason.
+
+## Which terminal receives a message
+
+The connector selects a terminal in this order:
+
+1. A terminal named for the orchestrator.
+2. The terminal recorded by the session hook: the workspace chat where you last typed.
+3. The only chat of the configured orchestrator kind (Claude by default) whose working folder is the workspace.
+
+If several chats of that kind match and neither of the first two choices is available, the connector holds the message
+instead of guessing.
+
+## Troubleshooting
+
+| Problem | Cause | How to check | What to do |
+|---|---|---|---|
+| Answer says Delivered, but nothing happens | The answer is saved, but its notice may not have reached or been read by the orchestrator. | Check the card status and open the orchestrator chat. Run `agent-kit hub status` to check the local connection. | In that chat, ask the orchestrator to check the decision ID and continue. Do not submit the choice again. |
+| A prompt fails after 10 minutes | The orchestrator stayed busy or blocked, or no matching terminal was available. | Read the prompt's failure reason and check the orchestrator chat and `agent-kit hub status`. | When the orchestrator is available, send the prompt again or write in its chat. |
+| A message reaches the wrong chat | The named orchestrator or the terminal recorded by the session hook points to another chat. | Check the chat name and which workspace chat you last typed in. | Open the intended orchestrator chat and send a message there, then retry. |
+| Workspace is offline | The local backend or that workspace's connector is stopped or disconnected. | Run `agent-kit hub status`; check whether the website lists the workspace as offline. | Run `agent-kit hub start`. If it is not enabled yet, run `agent-kit hub enable` from that workspace. |
+| An item expired | Its deadline passed without an answer being recorded. | Check for the Expired status on the item. | Tell the orchestrator in chat or by prompt to open a new question or decision. |
diff --git a/docs/hub-api.md b/docs/hub-api.md
index ff65488..8560273 100644
--- a/docs/hub-api.md
+++ b/docs/hub-api.md
@@ -124,12 +124,17 @@ Answer notices use the same retry schedule, but the answer itself remains delive
 notice is logged and dropped after 10 minutes. Delivered commands are appended to local
 `.orchestrator/hub-log.jsonl` with their username and body for recovery.
 
+Decision expiry sends no command or notice to the orchestrator.
+
 ## 5. Decision status in the hub (`HubDecision.hub_status`)
 
+The `expires_at` field on a `Decision` is optional.
+
 The backend derives status from the synced decision and its latest answer or reply command:
 
 | Condition | `hub_status` |
 |---|---|
+| Pending, `expires_at` is in the past, and no answer is in flight | `CANCELLED` (reason `Expired: ...`) |
 | `local_status = DECIDED_BY_OPUS` | `ROUTINE` |
 | `local_status = CANCELLED` | `CANCELLED` (`cancel_reason`) |
 | `local_status = ANSWERED` and `consumed_by` is set | `APPLIED` |
````

## Checks started (29/12/26 12:08)

- Review: `deadlines-t3-rev`; model `claude-opus-5-5`; effort `high`; Code Mode `False`
- Test: `deadlines-t3-test`; model `claude-opus-5-5`; effort `high`; Code Mode `True`

## Checks: FAIL (29/12/26 12:09)

- review: no valid report
  - Report: `.orchestrator/runs/deadlines/reports/T3.check-review.md`
- test: **FAIL** — Ran 4 commands once each in worker-1. Command 1 (grep -rn "not built" README.md .agent-system/README.md) exited 1 with no output, so grep found no matches. The checker rules count any non-zero exit as FAIL, though no matches is probably what the task wanted (the "not built" wording is removed). Command 2 (scheduler.py ask --help) exited 0 and shows --deadline DEADLINE "deadline in hours (default: 24; maximum: 24)". Both verify.sh --quick runs exited 0 with "verify.sh result: PASS (1 checks run)". That one check is git diff --check only, so no tests ran.
  - Report: `.orchestrator/runs/deadlines/reports/T3.check-test.md`

## Review round 1: MINOR_FIX (29/12/26 12:09)

- Verdict: **MINOR_FIX** -> task is now REVIEW (fix rounds used: 0/2)
- Reviewed HEAD: 31efb682eb1b

**Summary:** Adds the Agent Hub user guide and corrects the README, kit README, GUIDE and hub API reference. Right after the orchestrator's fixes below.

Reviewed by the orchestrator, not by an independent session. The automated checks ended FAIL because the test checker
treats any non-zero exit as a failure, and `grep "not built"` exits 1 when it finds nothing, which is what the task file
expects. That failure also closed the independent review session before it wrote a report. A rerun would fail the same way.

| Check | Result | Evidence |
|---|---|---|
| Done when: guide covers step 1 and matches the code | met after fixes | compared with `agentctl.py`, `record-session.py`, `hubctl.py`, `hub/web/src/lib/status.ts` |
| Done when: no "not built" | met | grep finds nothing (exit 1, expected) |
| Done when: commands and flags exist | met | `--help` of ask, decision and finish; hubctl and install.sh parsers |
| Tests | `verify.sh --quick` exit 0 (re-run by Opus: yes) | only runs `git diff --check`; docs change, no behaviour tests |
| Scope | OK | 5 owned files |
| Correctness / security | OK | no private names, paths or keys in the guide |

**Findings (all minor, fixed by the orchestrator in the task worktree):**
1. `docs/agent-hub.md` and `docs/hub-api.md` said messages are sent only when the orchestrator is idle; in the Herdr app they are also sent while it is working (`agentctl.py` `_deliverable`).
2. `docs/agent-hub.md` left out the statuses "Waiting for your computer", "Reply sent" and "Answered in the terminal".
3. `README.md` and `.agent-system/README.md` showed `finish ask --recommend` as optional; it is required.

**Required fixes:** none left.

## Review round 1: PASS (29/12/26 12:09)

- Verdict: **PASS** -> task is now PASSED (fix rounds used: 0/2)
- Reviewed HEAD: 562b432045ca, commits 562b432045ca

**Summary:** Adds the Agent Hub user guide and corrects the README, kit README, GUIDE and hub API reference. Right after the orchestrator's fixes below.

Reviewed by the orchestrator, not by an independent session. The automated checks ended FAIL because the test checker
treats any non-zero exit as a failure, and `grep "not built"` exits 1 when it finds nothing, which is what the task file
expects. That failure also closed the independent review session before it wrote a report. A rerun would fail the same way.

| Check | Result | Evidence |
|---|---|---|
| Done when: guide covers step 1 and matches the code | met after fixes | compared with `agentctl.py`, `record-session.py`, `hubctl.py`, `hub/web/src/lib/status.ts` |
| Done when: no "not built" | met | grep finds nothing (exit 1, expected) |
| Done when: commands and flags exist | met | `--help` of ask, decision and finish; hubctl and install.sh parsers |
| Tests | `verify.sh --quick` exit 0 (re-run by Opus: yes) | only runs `git diff --check`; docs change, no behaviour tests |
| Scope | OK | 5 owned files |
| Correctness / security | OK | no private names, paths or keys in the guide |

**Findings (all minor, fixed by the orchestrator in the task worktree):**
1. `docs/agent-hub.md` and `docs/hub-api.md` said messages are sent only when the orchestrator is idle; in the Herdr app they are also sent while it is working (`agentctl.py` `_deliverable`).
2. `docs/agent-hub.md` left out the statuses "Waiting for your computer", "Reply sent" and "Answered in the terminal".
3. `README.md` and `.agent-system/README.md` showed `finish ask --recommend` as optional; it is required.

**Required fixes:** none left.

## Integration: merged (29/12/26 12:09)

- On `agent/integration-deadlines` at 43e9c59bb323; `.agent-system/scripts/verify.sh --quick` passed (log `.orchestrator/runs/deadlines/logs/post-merge-T3-a1.log`)

## Final gate: PASS (29/12/26 12:12)

- `.agent-system/scripts/verify.sh` exit 0 on agent/integration-deadlines at 43e9c59bb323 (log `.orchestrator/runs/deadlines/logs/verify-1798521082.log`)
- Task MERGED; run DONE

## Finished (29/12/26 13:48)

- merged into hub/plan (decision D1)
