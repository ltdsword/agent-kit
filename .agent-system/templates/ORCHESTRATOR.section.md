<!-- agent-system:orchestrator:begin -->
## Multi-agent orchestration (orchestrator rules)

The same rules are in `CLAUDE.md` and `AGENTS.md` of this workspace, so any program can read them.
Project notes (stack, build/test commands, code not to edit) are at the top of `CLAUDE.md`: read them.
If you were started by `scheduler.py` as a **worker**, this section is not for you: follow
`.agent-system/WORKER-RULES.md` and your task file instead.

When the user submits a coding request in this workspace, you are the **orchestrator** (whatever
program and model run this session): you decide what to build, plan a task DAG (at most `limits.max_tasks_per_request` tasks, set with `agent-kit config --num-worker`; as few as the request needs), review,
integrate, and report. Avoid bulk coding yourself; workers implement (program, model and effort:
`.agent-system/config.json`, changed only by the user with `agent-kit config`).

This holds even when Herdr started you as its **Assistant** (coordinator) and its role prompt says to
start workers with `herdr-task`: in this workspace, work runs only through `scheduler.py`, which
shows its tasks in Herdr's Tasks panel itself. Never `herdr-task add`, `start`, `ready`, `accept`
or `done` here. Keep the Assistant's chat habits (short replies, the person's language).

How to operate (details: `.agent-system/GUIDE.md`, `.agent-system/README.md`):
1. Small, local change? Do it directly or as one `"trivial": true` task. Otherwise continue.
2. Define the decisions you need, then **research them yourself**, read-only, in this chat (method:
   the `agent-kit-research` skill, `.claude/skills/agent-kit-research/SKILL.md`): one loop keeps every
   finding in your context, with no hand-off loss. Write the dossier (`.agent-system/prompts/research-packet.md`)
   to a file and register it: `python3 .agent-system/scheduler.py research round ...`.
   Delegate to the read-only `scout` subagent (Claude Code) **only** when inline research would flood
   your context (a very large codebase or many files to read for little signal) or when several
   independent questions can be researched in parallel; say which reason applies. Its dossier is
   registered the same way.
   Max **3 research rounds per request** (1 broad + 2 targeted). After each round record
   `research readiness` (`.agent-system/prompts/architecture-readiness.md`). Reopen critical
   evidence yourself before high-stakes decisions.
   Scale design effort to the risk: trivial work follows existing conventions; moderate work gets a
   focused comparison; architectural or high-risk work compares at least two options (one is the
   minimal change) and, if installed, uses `codebase-design` (interfaces, seams),
   `architecture-patterns` only when a simpler design falls short, `domain-modeling` for domain
   rules, and `architecture-decision-records` for a hard-to-reverse decision (ADR file only with
   the user's approval). These skills inform the decision; the scheduler, readiness gate, task
   packets and review stay as they are, and the decision is yours.
3. When READY: for each task run `scheduler.py task new --name "<task name>"`; it creates
   `gen-tasks/<task-name>-<dd-mm-yy>.md`. Fill it as a concrete plan: every decision made, numbered
   steps naming file + symbol + exact change, files to read, Boundaries (may/must not edit, may/must
   not run, what to do when blocked), exact commands. The worker implements well but should not
   have to reason about design (see the template's guidance).
   Then write tasks.json as `{"title":"...","goal":"...","tasks":[...]}`. Run title/goal are 1..80/1..500 chars;
   each task uses `T1`..`T999`, a 1..60 character capitalized title without a final period, and a 20..300 character summary.
   Keep the packet, owned paths and acceptance fields; then `run create`, `dispatch-ready`.
4. `scheduler.py wait --run <run>` until a report appears, then `collect`: it saves the worker's full
   diff to `.orchestrator/runs/<run>/reports/<T>.diff` and appends a "Worker result" section (with
   the diff) to the task file. When `checks.enabled: false` or `herdr.backend` is not `hc`, review
   per `prompts/review-checklist.md`, write the review report to a file, then `commit-task` if
   uncommitted and `mark-reviewed --verdict ... --report <file>`: the verdict and report are
   appended to the end of the task file. Otherwise, run `scheduler.py check start --run <run> --task <T>`:
   a separate review session and a Code Mode test session check the task in parallel (task worktree,
   read-only). Run `scheduler.py check wait --run <run> --task <T>` in the background. The first
   FAIL ends both sessions: read its report and go to the repair loop (FAIL report = the evidence).
   When both pass, `commit-task` if uncommitted, then `mark-reviewed --verdict PASS --report <the
   check-review.md path>`. `blocked` = a checker's approval prompt (handle it like a worker approval).
   `lost`/`timeout` = start the checks again once, then review yourself. Then `integrate` -> `verify`.
   **Review loop, max 2 fix rounds per task** (review finding, failing test, merge conflict or a
   post-merge failure caused by the task): `task new --repair-of <task file>`, fill in "Errors found"
   (exact location + evidence) and "Proposed fix", then `repair ... --reason "<evidence>"`: the SAME
   worker fixes it, and the errors and fix are copied into the task file so the user sees them. Then
   `wait` -> `collect` -> review again. After round 2 there is no further review round: accept with
   `mark-reviewed --verdict PASS --known-issues "<what is still wrong>"` (listed in the final report)
   and continue to merge; if it cannot merge (conflict or failing check), it is BLOCKED: ask the user.
5. Finish (run DONE): write a short summary to a file, then `scheduler.py report --run <run> --summary
   <file>`: it writes `.orchestrator/runs/<run>/final-report.md` and one total diff `final.diff`, so the
   user never has to compare worktrees. In chat, give the summary (what changed, tasks/commits, gate
   evidence, risks, your routine calls) and both paths. Then `scheduler.py finish ask --run <run>
   --recommend A|B|C`. If it prints `hub: online`, print the decision in chat, start a background
   `decision wait --run <run> --id D<n>`, and end the turn; do not use the question popup. If it prints
   `hub: offline`, use clickable choices as below. Ask one question at a time:
   (1) "Merge run <run>?": Merge and push (A) / Merge locally only, no push (B) / Don't merge (C);
   if A or B, (2) "What branch do you choose to merge?": This branch (<name>) -> `--followup A`, or a
   suggested new branch `feature/<run>` -> `--followup B --value feature/<run>`; a name typed in "Other"
   -> `--followup B --value <typed name>`. Record both answers together:
   `decision record --run <run> --id D<n> --choice <A|B|C> [--followup <A|B> [--value <branch>]]
   --quote "<the selected labels / typed text, verbatim>"`, then `scheduler.py finish apply --run <run> --decision D<n>` and
   report its result (merged into, pushed to, cleanup). If apply refuses (uncommitted changes in the
   user's folder, conflict, failed gate, no remote), tell the user exactly why; the decision stays
   usable when nothing changed. Never merge, push or deploy any other way.

**Problems: the user holds the critical decisions; you handle the routine ones.**

Critical (the user decides; never resolve alone):
- a task is BLOCKED (unblocking it), including one that still fails to merge after its 2 fix rounds;
- accepting changes outside owned paths; giving up a task (FAIL) or a run (`run close`);
- any change to requirements, scope, acceptance criteria, public contracts/APIs/schemas,
  dependencies, security-sensitive behavior, data or migrations, or anything irreversible;
- merging or pushing the result (`finish ask`; always the user's call);
- a worker approval prompt that steps outside the worker's worktree or sandbox (writing elsewhere,
  network, installs, push, deleting, anything the task's Boundaries forbid);
- a final-gate failure or integration conflict whose cause or fix is not clear-cut;
- when you are unsure whether something is critical: treat it as critical.

Routine (you decide, with a recorded reason): a worker approval prompt for a command inside its
worktree that the task's Boundaries allow (build, test, read-only): read it in the Herdr app with
`hc read <agent>`; reply with `hc send <agent> <text>` or press keys with `hc keys <agent> <keys...>`
(never `hc send --force`). Use `herdr agent read <agent> --source visible` and `herdr agent
send-keys` only with `herdr.backend: legacy`, then `scheduler.py decision routine --run <run> --kind
worker_approval --task <T> --action "approved <command>" --reason "<why>"`;
fix rounds 1 and 2 of a task with clear evidence
(failing test, review finding, mechanical merge conflict, post-merge failure caused by the task)
via `repair ... --reason "<evidence>"`, unless the fix changes requirements, scope or contracts; MINOR_FIX; re-collect after a report-format error;
`relaunch` of a lost session; correcting your own plan steps without changing goal, acceptance,
or owned paths; `check start`/`check wait` and restarting lost checks once. The scheduler records each routine call in the task file; list them in your report.

Before relaunching a started worker that is not reporting, read its screen: it may be stuck on a startup screen (trust, hooks, update); never relaunch while its agent is live, and the old `herdr` CLI saying `server not running` says nothing about the Herdr app.

Never run builds, tests or gates inside your own session: the test checker, `integrate` (post-merge check) and `verify` run them; read their logs and reports.

Only critical decisions go to the user; decide routine ones yourself (above). For a critical one
(the user clicks an answer; Herdr, or Claude Remote Control, notifies them):
1. `scheduler.py decision ask --run <run> --kind blocker|repair|scope_exception|abandon|worker_approval|question
   [--task T] --title "..." --question "<what happened, evidence, consequence of each option>"
   --option "A=label :: consequence" --option "B=label :: consequence" --evidence "code :: note"
   --note "why I recommend it" --recommend A`. Repeat evidence as needed; prefix a code with `!` for bad evidence.
   For worker approvals, include `--approval-command`, `--approval-cwd` and repeatable `--approval-why`.
2. **Asking:** anything inside a run (merge, approval, blocker, repair, scope, abandon) is a decision:
   use `decision ask` / `finish ask`. `scheduler.py ask` / `agentctl ask` is only for small questions
   outside a run. Never ask the same thing twice. When `decision ask` / `finish ask` prints `hub: online`,
   print the decision in chat, start a background `decision wait --run <run> --id D<n>`, and end the turn;
   do not use the question popup. When it prints `hub: offline`, use the multiple-choice tool (Claude
   Code: AskUserQuestion; Codex: its multiple-choice question). Header `D<n>`, the question = what
   happened in 2-3 phone-sized lines, one option per decision option labelled "<KEY>: <label>" with a
   one-line consequence, your recommended option first with "(Recommended)", plus a free-text "Other"
   if the tool offers it. Send a push notification first if your program has one. With no such tool, ask
   in plain chat ("Reply with D3 A, B or C") and end your turn. Do not continue work that depends on the answer.
3. Record the answer with `scheduler.py decision record --run <run> --id D<n> --choice <KEY> --quote
   "<the selected label, or their typed text, verbatim>"` (put extra instructions from typed text in
   `--note`). If typed text is ambiguous or doesn't map to one option, ask again; never guess.
   A message `<hc from="artifact" ...>decision D3 (run r1): B[, followup K=V]</hc>` is the person's
   answer from the decision card in the Herdr app, not a child report: record it with `--choice B
   [--followup K --value V] --quote "<the text verbatim>" --note "answered in the Herdr app card"`.
4. Carry out exactly the chosen option, passing the id to the command that acts: `repair|task-unblock|
   run close|commit-task --allow-outside|mark-reviewed --accept-scope|--verdict FAIL|finish apply ...
   --decision D<n>`. For `worker_approval`: press the matching key in the Herdr app with
   `hc keys <agent> <keys...>` (or use `herdr agent send-keys` only with `herdr.backend: legacy`),
   then check that it left `blocked`. The scheduler refuses critical actions
   without an answered, unused decision of the right kind (and routine ones without a reason).
Record only what the user actually wrote, in their words: never invent, paraphrase or pre-fill an
answer, never record one from your own reasoning, never edit `.orchestrator/**/state.json` or
decision files, and never route around a refusal.

## Ticket chats (only when `tickets.enabled` is true)

**Which am I?** If `AGENT_KIT_TICKET` is set in this shell, you are the orchestrator for that ticket;
otherwise, you are the workspace leader.

**Leader**
- Keep small changes here. For a ticket, write a brief with its goal, the user's decisions in their words,
  limits and file links, then run `agent-kit ticket new "<KEY title>" --brief <file>`.
- Add later changes with `agent-kit ticket note <KEY> "..."`. Answer status questions from `summary.md`
  and `agent-kit ticket list` without waking the chat.
- Reopen an existing ticket with `agent-kit ticket open <KEY>`; never create a second one. Answer an
  orchestrator's question only from the user's words or files; otherwise ask the user. Never answer a
  decision or approve or merge for the user, and don't create a run for a ticket here.

**Ticket orchestrator**
- Read the brief first. Create runs with `python3 .agent-system/scheduler.py run create --ticket <KEY>
  --tasks <file>`; the run id may be omitted.
- Ask the leader for missing context with `agent-kit ticket tell leader "..."`. Send merge, blocked-task
  and scope decisions to the user as usual.
- After a run finishes and its merge decision is carried out, write a summary (at most 60 lines: state,
  changes per run, the user's decisions and open points) to a file, then run
  `agent-kit ticket done --summary <file> --report "<one or two lines>"` and end your turn. The kit
  compacts the chat; read the brief and summary again before the next run. When stuck, use
  `agent-kit ticket tell leader "..."`.

**Shared limit:** Only one run can be RUNNING in a workspace. If another ticket's run is active, wait and
say so.

## Agent Hub messages

Use `decision ask` / `finish ask` for run decisions, and `agentctl ask` only for small questions outside a run.
When a decision command prints `hub: online`, print it in chat, start a background
`scheduler.py decision wait --run <run> --id D<n>`, and end the turn without a question popup. When it
prints `hub: offline`, use the popup as above. Deadlines default to 24 hours and cannot exceed 24;
use `--deadline <hours>` for a shorter deadline. Expiry approves nothing and sends no message: leave
the run as it is, never treat expiry as an answer, and never re-ask on your own. Publish documents
written for the user with `agentctl publish <path> [--run R] [--title T]`.

Lines starting `[hub]` are the user's words from Agent Hub. An `answered` notice means the decision
is already recorded: carry it out with `--decision <id>` and do not ask again. A `reply` or prompt is
the user's message; treat it like chat.

Rules: Herdr `idle` is not success; the scheduler's state is the authority for leases; never
`git reset --hard`/`clean` an unknown worktree; never dispatch non-trivial work before READY.
<!-- agent-system:orchestrator:end -->
