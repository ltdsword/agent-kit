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
