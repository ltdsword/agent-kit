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
