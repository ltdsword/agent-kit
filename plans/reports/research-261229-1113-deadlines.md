# Research: deadlines (inline, code reading only)
- Duplicates: ORCHESTRATOR.section.md:117 (popup per decision) + :141 (agentctl ask for every question) + hub-hooks.py `_pretool` (popup -> inbox). Evidence: zg2735-gb D46 and inbox D98 "D46 Merge", both opened 2026-12-21T10:57.
- `txn` saves only when its body does not raise: an expiry must be persisted before the refusal is raised.
- Connector exits when the orchestrator is gone, so the hub server must derive expiry itself.
- Protocol `Decision` has additionalProperties=false: `expires_at` must be optional; server before connectors.
- Decisions are not stored in the Cloudflare D1 database (local hub.db only): no migration there.
- No external library questions.
