# deadlines hub (29/12/26)

## Goal
The hub shows how long each open question or decision has left, treats it as expired once the deadline passes even when the
connector is offline, and doesn't accept an answer after that.

## Read first
- `plans/261229-1113-deadlines/plan.md`
- `hub/server/src/status.ts`, `hub/server/src/user-api.ts` (answer and reply routes), `hub/server/src/notifier.ts` (`itemFor`).
- `hub/web/src/api/types.ts` (`Decision`), `hub/web/src/api/http/adapter.ts` (`mapDecision`), `hub/web/src/lib/time.ts`,
  `hub/web/src/lib/status.ts`, `hub/web/src/features/decision/DecisionPage.tsx`, `DecisionStatusCard.tsx`,
  `hub/web/src/features/workspace/QuestionsSection.tsx`, `NeedsYouSection.tsx`, `hub/web/src/api/mock/`.

## Steps
1. `status.ts`: `decisionStatus` and `hubDecision` take a current time in ms (default `Date.now()`). For
   `local_status === "PENDING"` with `expires_at` set and `<=` now, return `{ status: "CANCELLED", reason: "Expired: no answer
   by <expires_at>" }`, except while the latest answer command is QUEUED, HELD or DELIVERED: that stays `SENT` until the
   connector accepts or rejects it. A missing or null `expires_at` never expires.
2. `user-api.ts`: pass the API's own `clock()` time to `hubDecision` in the answer, reply, list and detail routes, so an expired
   item gets the existing `decision_not_answerable` error. Pass a time through `workspaceSummary` / `workspaceDetail` /
   `historyItems` only where a clock is already at hand; otherwise the default is fine.
3. `notifier.ts`, `itemFor`: skip a decision whose `expires_at` has passed.
4. Web model: `Decision` gets `expiresAt?: number` (mapped from `expires_at`) and `expired: boolean`-style information
   derived in `mapDecision`: status is CANCELLED and `status_reason` or `cancel_reason` starts with "Expired". Use the
   `status_reason` as `cancelReason` when the source has none.
5. `lib/time.ts`: `timeLeft(expiresAt, now)` -> "due in 5h", "due in 12m", "due now" (under a minute or past). Round down.
6. Show it: next to "opened ..." on `DecisionPage` while open, and in the meta row of open items in `QuestionsSection` and
   `NeedsYouSection`. Under one hour left, use the existing warning/needs colour token. Show nothing without `expiresAt`.
7. Expired items show the chip "Expired" instead of "Cancelled by Opus", and `DecisionStatusCard` says
   "No answer by <local time>. Nothing was approved." If it expires while the page is open, the interrupt banner says
   "<id> expired while you were reading. Nothing was sent." Use `questionLabel`-style Q ids for inbox items if that
   helper is already available there; otherwise keep the id as is.
8. `DecisionPage`: once `expiresAt <= now` the form, footer and confirm sheet are gone, even before the next update from the
   server; a SENT/REPLY_SENT item keeps its status card.
9. Mock data: give open mock decisions an `expiresAt` within 24h.
10. Tests: server (pending past deadline -> CANCELLED and not counted in `open_decisions`; answer refused; in-flight answer stays
    SENT; no `expires_at` stays OPEN); adapter mapping; `timeLeft`; DecisionPage shows time left, and hides the form when expired.

## Boundaries
**You may edit** (must match owned_paths in tasks.json):
- `hub/server/src/**`
- `hub/server/test/**`
- `hub/web/src/**`

**You must not edit:**
- Any other file, the task file, `.orchestrator/`, other worktrees.
- `hub/protocol/**` (done in T1), `hub/proxy/**`, any package.json or lock file.\n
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
- [ ] An open item shows its remaining time in the lists and on its page.
- [ ] An expired item reads "Expired", isn't counted as open, and can't be answered.
- [ ] Items without `expires_at` behave exactly as before.

## Run these
- `cd hub/server && source ~/.nvm/nvm.sh && nvm use 24 && npx vitest run && npx tsc --noEmit -p .`: expect all pass
- `cd hub/web && source ~/.nvm/nvm.sh && nvm use 24 && npx vitest run && npm run typecheck`: expect all pass

## Notes
- T1 is merged into your base: `expires_at` is already in `@agent-hub/protocol`.
- `hub/node_modules` is installed in your worktree by the orchestrator; if it is missing, report "blocked".
- The website is deployed separately from the local server, so it must also work with a server that sends no `expires_at`.

---
<!-- Do not edit above this line after dispatch. scheduler.py appends: Worker result, Review, Integration, Final gate. -->
