# Ticket chats (run `tickets`)

**Goal:** one kept orchestrator chat per ticket. The leader (the workspace's orchestrator today) creates it, it can be
reopened later, and each decision answer reaches the chat that owns the run. Off by default.

Structure: leader (one per workspace) -> orchestrator (one chat per ticket) -> workers (unchanged).
Not here: compacting after a run, `stats --ticket`, parallel runs (later runs). One RUNNING run at a time stays.

## Shared contract (T1 writes it, T2 reads it)

Ticket name: `KEY` = `^[A-Z][A-Z0-9]*-[0-9]+` at the start of the title, optional. The name is a slug of the whole title:
Vietnamese accents removed (`đ/Đ` -> `d`), lower case, other characters -> `-`, at most 32 characters, no `-` at the ends.
"ABC-12 Lộc Xuân" -> `abc-12-loc-xuan`, key `ABC-12`. No key -> `key: null`.

Folder `.orchestrator/tickets/<name>/`: `ticket.json`, `brief.md` (written by the leader), `summary.md` (written by the
orchestrator after each run).

`ticket.json`:
```json
{"schema_version": 1, "name": "abc-12-loc-xuan", "key": "ABC-12", "title": "ABC-12 Lộc Xuân",
 "kind": "claude", "backend": "hc", "session_id": "<uuid>", "transcript": null, "terminal": null,
 "created_at": "<iso>", "updated_at": "<iso>"}
```
- The Herdr terminal name of the chat is exactly `name`. Its cwd is the workspace. A terminal with that name but another
  cwd belongs to another workspace: never use it.
- The chat's program gets the environment variable `AGENT_KIT_TICKET=<name>`; its label is `agentkit.ticket=<name>`.
- A lookup by the user accepts the key (any case), or the full name.
- Runs of a ticket carry `state["ticket"] = <name>`; the key is absent in other runs.

## Decisions
- Marker = environment variable first (survives `/clear` and `/resume`), saved `session_id` second.
- Claude + Herdr app (`hc`) only for now; anything else is refused with a clear message.
- Setting `tickets.enabled` in config.json, missing = false; `agent-kit config --tickets=on|off`.
- Old transcripts: Claude Code's `cleanupPeriodDays` sweep uses the settings of whichever session starts, so a workspace
  setting would not protect them. A chat whose transcript is gone starts again from the brief and the summary.

| Task | Files | Depends |
| --- | --- | --- |
| T1 chats | tickets.py, kitstart.py, kitconfig.py, record-session.py, install.sh, tests | - |
| T2 routing | scheduler.py, agentctl.py, tests | - |
| T3 rules, docs, end-to-end test | template, docs, test_tickets_flow.py | T1, T2 |
