# deadlines: 24h limit on questions and decisions, no duplicated decisions, docs (29/12/26)

## Why
- Nothing expires: 32 items sat PENDING for 8 to 33 days (cleared 29/12 with `decision cancel`).
- Run decisions appear twice, e.g. zg2735-gb D46 (finish) and inbox D98 "D46 Merge". Three causes:
  1. `templates/ORCHESTRATOR.section.md:117` tells Opus to show each run decision with AskUserQuestion, header `D<n>`.
  2. `scripts/hub-hooks.py` turns every AskUserQuestion into an inbox question.
  3. `templates/ORCHESTRATOR.section.md:141` says to ask "every question" with `agentctl ask` (inbox) on the hub.
  `decision ask` already prints the opposite when the hub is online: "do not use AskUserQuestion".
- No user-facing doc covers questions, deadlines or how hub messages find the orchestrator; README.md:762, README.md:838
  and .agent-system/README.md:47 still call the Agent Hub "planned, not built".

## Decisions
User (inbox D20): "A, but send nothing back to the orchestrator." = expire, approve nothing, stay silent.

Deadlines
- Every decision stores `expires_at`. Default and maximum: 24h after creation. `--deadline <hours>` (0 < h <= 24) on
  `ask`, `decision ask`, `finish ask` and `agentctl ask`; anything longer is refused.
- Open items from before this change: `created_at` + 24h.
- Expired = local status CANCELLED, `cancel_reason` "Expired: no answer by <time>". No new status value; the website
  shows it as "Expired".
- `decision_answer` checks the deadline itself, so a late answer is refused even if no sweep has run. Expiry never
  authorizes anything; the task or run stays exactly where it was, and Opus may open a new decision later.
- Sweep: in the connector loop and at the start of `ask`, `decision ask|list|wait|record`. The hub server also applies
  `expires_at` when reading, so the website is right while a connector is offline.
- Silent: no `[hub]` notice and no alert on expiry. `decision wait` does not return early on expiry; it runs to its own
  `--timeout` and then reports the expiry.

Questions and decisions
- Question = small, outside a run (`scheduler.py ask`, inbox). Decision = anything in a run: merge, approval, blocker,
  repair, scope, abandon (`decision ask`, `finish ask`).
- Hook: AskUserQuestion naming an open run decision (`D<n>` in header or question) creates nothing and points Opus to
  `decision wait --run <run> --id D<n>`. Other AskUserQuestion calls go to the inbox as today.
- `inbox_ask` refuses a title or question that names an open run decision, with the same pointer.
- Orchestrator rules: hub connected -> `decision ask` / `finish ask`, print it in chat, wait in the background, no popup.
  Hub off -> popup as today. Never ask the same thing twice.
- Limit: a run choice asked as a question without a `D<n>` can't be detected reliably; the rules cover that case.

Protocol: `expires_at` is an optional field on Decision. The schema rejects unknown fields, so the hub server must be
updated before the connectors.

## Tasks
- T1 kit: scheduler, agentctl, hub-hooks, orchestrator rules, protocol schema + generated copies, Python tests.
- T2 hub (after T1): server applies `expires_at`; web shows "due in 5h" and "Expired", blocks answering expired items; tests.
- T3 docs (after T2): new `docs/agent-hub.md` user guide (questions vs decisions, deadlines, phone prompts, which terminal
  receives them, troubleshooting); command reference; `docs/hub-api.md`; remove the "planned, not built" lines.

## After
- Restart the hub server, then `agent-kit update` + connector restart in the registered workspaces.
- Website deploy is the user's step.
