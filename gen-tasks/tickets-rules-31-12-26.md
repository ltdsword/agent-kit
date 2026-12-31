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
