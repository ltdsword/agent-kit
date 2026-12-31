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
