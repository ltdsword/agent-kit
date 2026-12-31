# Compact and ticket stats (run `compact`)

**Goal:** after each finished run the ticket's chat is compacted by the kit, and `agent-kit stats --ticket` shows a whole ticket.
Builds on `plans/261231-1413-ticket-chats/plan.md`. Not here: parallel tickets.

## Checked by hand (Claude Code + hc, 31/12/26)
- `hc send <name> "/compact <text>"` runs as a slash command only when `HC_TERMINAL_ID` is NOT in the environment (else hc wraps the text in a tag).
- A chat that finished its turn has the state `done` (or `idle`). `hc send --if idle` refuses `done`, so check the state first, then send without `--if`.
- The chat keeps its session id and log file. The log gets one line `{"type":"system","subtype":"compact_boundary","timestamp":...,
  "compactMetadata":{"trigger":"manual","preTokens":84765,"postTokens":24226,...}}`. The request that made the summary is NOT logged, so its cost is unknown.
- hc holds a send for at most 60 s after the person's last key; then it types even into a half-written draft. So the kit must look at the input line:
  in the text of `hc read <name>`, the last line starting with `❯` has nothing after it when the input is empty.

## Contract between the tasks
- `.orchestrator/tickets/<name>/done.json` (T1 writes, nobody else): `{"run": "<id>", "at": "<iso>", "compact": null | {"result": "ok|failed|skipped",
  "reason": "<text or null>", "before": <int or null>, "after": <int or null>, "at": "<iso>"}}`. Kept apart from `ticket.json` because the chat hook rewrites that one.
- `ticket.json` gets `"sessions": [<session id>, ...]` (T2, written by the chat hook): every chat id the ticket ever had, oldest first, no doubles.

| Task | Files | Depends |
| --- | --- | --- |
| T1 ticket done + compact | tickets.py, template, GUIDE.md, test_tickets.py, test_tickets_flow.py | - |
| T2 stats --ticket | stats.py, record-session.py, verify.sh, install.sh, README.md x2, test_stats.py | - |
