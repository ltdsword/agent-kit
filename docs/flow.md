# Flows

What happens inside agent-kit, step by step. For the parts and the rules they enforce, read
[architecture.md](architecture.md) first. Commands are listed in the
[kit reference](../.agent-system/README.md).

Checked against the code on 2026-12-29. In the examples, `S` means `python3 .agent-system/scheduler.py`.

**Contents**

1. [Overview: from request to merge](#1-overview-from-request-to-merge)
2. [Starting a session](#2-starting-a-session)
3. [Research and planning](#3-research-and-planning)
4. [Dispatch: giving a task to a worker](#4-dispatch-giving-a-task-to-a-worker)
5. [Collect: checking the worker's claims](#5-collect-checking-the-workers-claims)
6. [Checks, review and commit](#6-checks-review-and-commit)
7. [Repair loop](#7-repair-loop)
8. [Integration and final gate](#8-integration-and-final-gate)
9. [Finish: your merge decision](#9-finish-your-merge-decision)
10. [Decisions and questions](#10-decisions-and-questions)
11. [Agent Hub: from workspace to website](#11-agent-hub-from-workspace-to-website)
12. [Agent Hub: an answer from your phone](#12-agent-hub-an-answer-from-your-phone)
13. [Agent Hub: a prompt from your phone](#13-agent-hub-a-prompt-from-your-phone)
14. [Notifications](#14-notifications)
15. [Failure and recovery](#15-failure-and-recovery)
16. [A worked example](#16-a-worked-example)

---

## 1. Overview: from request to merge

```mermaid
flowchart TD
  A["You ask for a change"] --> B["Orchestrator researches<br/>max 3 rounds"]
  B --> C{"Ready to plan?"}
  C -->|"no"| B
  C -->|"yes"| D["Write task files<br/>run create"]
  D --> E["dispatch-ready<br/>workers start in parallel"]
  E --> F["wait, then collect<br/>report compared with Git"]
  F --> G["Review and test checks<br/>run in parallel"]
  G -->|"fail"| H["repair<br/>same worker, max 2 rounds"]
  H --> F
  G -->|"pass"| I["commit-task, mark-reviewed"]
  I --> J["integrate<br/>cherry-pick, quick check"]
  J -->|"conflict or failure"| H
  J --> K{"More tasks?"}
  K -->|"yes"| E
  K -->|"no"| L["verify<br/>full build and tests"]
  L --> M["report<br/>one summary, one diff"]
  M --> N{"You decide"}
  N -->|"A"| O["Merge and push"]
  N -->|"B"| P["Merge locally"]
  N -->|"C"| Q["Keep on the integration branch"]
```

You are needed at the start, at the merge question, and in between only for critical problems.

A small change can skip research: its task is marked `trivial`, or the orchestrator edits directly.

### Ticket chat flow

With `tickets.enabled`, the workspace leader creates a ticket brief and opens its kept Claude chat.
That ticket orchestrator reads the brief and creates a run with `run create --ticket <KEY>`; the run id
can be omitted. Ticket runs still share one RUNNING slot across the workspace. Hub answers and replies
attached to that run route to its ticket chat; separate free-text Hub prompts go to the leader. If the
ticket chat is closed, an answer stays saved and the leader gets a reopen hint. After the run's merge
decision is carried out, or when stuck, the ticket orchestrator updates `summary.md` and reports to the
leader.

## 2. Starting a session

`agent-kit start` runs `kitstart.py`:

1. Read `config.json`: which program, model and effort the orchestrator uses.
2. If an orchestrator is already running for this workspace, focus it and stop here.
3. For Claude, choose a chat id first and save it, so the chat can be resumed later.
4. Open a space in Herdr and start the program there. It reads its rules from `CLAUDE.md` or `AGENTS.md`.
5. If the hub is enabled, start the connector in the background.

From then on, the `record-session.py` hook runs when a Claude chat starts or receives a prompt. It saves the chat id
and terminal in `.orchestrator/orchestrator.json`. Two features depend on that file:

- `agent-kit continue` reopens the last chat, for example with a new model.
- The hub connector knows which terminal to type into.

## 3. Research and planning

```mermaid
sequenceDiagram
  actor U as You
  participant O as Orchestrator
  participant S as scheduler.py
  participant R as Repo
  U->>O: Request
  O->>R: Read code and docs (read-only)
  O->>O: Write down findings, decide the design
  O->>S: task new, once per task
  O->>O: Fill in goal, steps, boundaries, commands
  O->>S: run create, with tasks.json
  S->>R: Create the integration branch and worktree
  loop At most 3 rounds
    O->>S: research round, with questions and evidence
    O->>S: research readiness, READY or NOT_READY
  end
```

Research is stored inside the run, so the run is created before its research is registered. If the result is
`NOT_READY`, the orchestrator looks for the missing evidence and updates the task files. Nothing is dispatched
until it is `READY`.

**The readiness gate.** `READY` requires an answer to five points: what must be *preserved*, which *contracts*
apply, how parts *interact*, how it will be *tested*, and which *assumptions* remain. Without `READY`, the
scheduler won't dispatch a non-trivial task.

(The scheduler stores research inside a run, so in practice `run create` comes before the research is
registered. The diagram shows the order of thinking.)

**What `run create` checks**

- The task list has no cycles, and isn't longer than `limits.max_tasks_per_request`.
- Every task file exists. In in-repo mode, it must also be committed.
- No other run is `RUNNING` in this workspace.

It then creates `agent/integration-<run>` from the current commit and saves the first `state.json`.

**Why detailed task files?** Workers are cheaper models. The orchestrator makes the design decisions once, and the
worker follows numbered steps that name the files and symbols to change.

## 4. Dispatch: giving a task to a worker

```mermaid
sequenceDiagram
  participant O as Orchestrator
  participant S as scheduler.py
  participant G as Git
  participant H as Herdr
  participant W as Worker
  O->>S: dispatch-ready
  S->>S: Lock state, find READY tasks and IDLE slots
  S->>G: Create task branch in the slot's worktree
  S->>S: Save task RUNNING and slot BUSY
  S->>H: Open a space, start the worker program
  S->>H: Send the prompt
  H->>W: Task file, rules, limits, report path
  W->>W: Edit code, run tests
  W->>S: Write reports/T1.json
```

- A task is `READY` only when all its dependencies are merged **and** passed their check.
- The number started is the smallest of: ready tasks, free slots, and the parallel limit.
- Each new task starts from the latest integration commit, so it includes earlier tasks.
- State is saved **before** the agent starts. If the start fails, the task stays `RUNNING` and can be relaunched.
- A slot whose folder has unexplained changes is set to `BLOCKED` and skipped.

The orchestrator then runs `S wait`. It returns when a report appears or a worker is stuck on an approval prompt.

## 5. Collect: checking the worker's claims

`S collect` never accepts a report just because it says "done".

```mermaid
flowchart TD
  A["collect"] --> B{"Report exists and is newer<br/>than the last dispatch?"}
  B -->|"no"| P["pending: keep waiting"]
  B -->|"yes"| C{"Valid JSON, right task,<br/>right base commit?"}
  C -->|"no"| X["ambiguous: not accepted"]
  C -->|"yes"| D{"Worker says blocked?"}
  D -->|"yes"| E["Task BLOCKED"]
  D -->|"no"| F{"Commits and files<br/>match Git?"}
  F -->|"no"| X
  F -->|"yes"| G["Save the real diff<br/>flag files outside the plan"]
  G --> H["Task REVIEW"]
```

The diff includes commits, uncommitted edits and new files. It is saved as `reports/T1.diff` and copied into
the task file if it is short enough.

Uncommitted work is normal: Codex's sandbox keeps `.git` read-only, so the worker can't commit. The scheduler
commits after the review.

## 6. Checks, review and commit

`S check start` opens two separate Claude sessions on the task's worktree:

| Session | Job |
|---|---|
| **Review** | Reads the task file and diff, and follows the review checklist |
| **Test** | Runs the task's own commands plus the quick gate |

`S check wait` then returns one of these:

| Result | Meaning | Next step |
|---|---|---|
| `pass` | Both passed and the worktree is unchanged | Commit and mark reviewed |
| `fail` | One failed, or a checker changed files. The other session is stopped | Repair (section 7) |
| `blocked` | A checker waits on an approval prompt | Handle the prompt |
| `lost`, `timeout` | A session disappeared or took too long | Start the checks once more, then review by hand |

Every report must carry the current check's random id, so an old report can't be mistaken for a new one.

After a pass:

1. `S commit-task` commits the worker's changes, with a line naming the run and task. It refuses secret-like files, and
   files outside the plan need your decision.
2. `S mark-reviewed --verdict PASS` moves the task to `PASSED`. It refuses if anything is uncommitted or the
   branch moved since collection.

If checks are disabled or the Herdr app isn't used, the orchestrator reviews the diff itself.

## 7. Repair loop

```mermaid
sequenceDiagram
  participant O as Orchestrator
  participant S as scheduler.py
  participant W as Same worker
  O->>S: mark-reviewed MAJOR_FIX, with the report
  O->>S: task new --repair-of (creates the repair file)
  O->>O: Write the errors and a proposed fix
  O->>S: repair, with the evidence as reason
  S->>S: Archive the old report, count the round
  S->>W: Prompt the same session, branch and folder
  W->>S: New report
  O->>S: collect and check again
```

The same worker does the fix because it already knows the task.

**After 2 fix rounds there is no third.** The orchestrator either:

- accepts the task and lists what is still wrong as **known issues** in the final report, or
- if it can't merge because of a conflict or failing check, the task becomes `BLOCKED` and you decide.

## 8. Integration and final gate

`S integrate` handles `PASSED` tasks one at a time, in dependency order:

1. Go to the last good integration commit, without moving the branch.
2. Cherry-pick the task's commits.
3. Run the quick check (`verify.sh --quick`).
4. If it passes, move the integration branch forward, mark the task `MERGED` and free the worker.
5. If there is a conflict or failure, leave the branch as it was and send the task to repair.

The integration branch therefore only ever contains work that passed. Merging a task can make others `READY`,
so the orchestrator dispatches again until none are left.

`S verify` then runs the full gate on the combined result. The run becomes `DONE` only if the gate passes and
every task is merged.

## 9. Finish: your merge decision

```mermaid
sequenceDiagram
  actor U as You
  participant O as Orchestrator
  participant S as scheduler.py
  participant G as Git
  O->>S: report
  S->>S: Write final-report.md and final.diff
  O->>S: finish ask, with a recommendation
  S-->>U: Merge? A push, B local, C no
  U->>O: Your answer and the target branch
  O->>S: decision record, with your exact words
  O->>S: finish apply --decision D1
  S->>S: Check the decision is answered and unused
  alt Your branch moved during the run
    S->>G: Merge it into integration, run the full gate again
  end
  S->>G: Fast-forward your branch
  opt You chose A
    S->>G: Push, never with force
  end
  S->>G: Remove worktrees and agent branches
```

If you answer on the hub, the connector records the answer and `decision record` isn't needed.

`finish apply` stops **without changing your branch** if:

- the target branch is checked out with uncommitted changes;
- merging your newer commits causes a conflict;
- the gate fails after that merge;
- you chose to push but there is no remote.

If only the push fails, the local merge stays and the result says so.

> **Control:** `finish apply` refuses to run without a recorded decision. But only instructions stop the orchestrator from
> recording a wrong answer or merging another way. Details:
> [security model](architecture.md#11-security-model).

## 10. Decisions and questions

```mermaid
flowchart TD
  A["Something needs a choice"] --> B{"Inside a run?"}
  B -->|"no, small question"| C["agentctl ask<br/>stored in the inbox"]
  B -->|"yes"| D{"Critical?"}
  D -->|"no"| E["Orchestrator decides<br/>reason recorded"]
  D -->|"yes"| F["decision ask<br/>evidence, options, recommendation"]
  C --> G["You answer<br/>chat, Herdr card or hub"]
  F --> G
  G --> H["Answer stored with your exact words"]
  H --> I["Critical command runs with<br/>--decision D1"]
  I --> J["Decision marked as used"]
```

**Three ways to answer, one record.** They all end in `decision_answer()`:

| Where | How it is recorded |
|---|---|
| Chat | The orchestrator runs `decision record --quote "<your words>"` |
| Decision card in the Herdr app | Your choice arrives in the chat, then the orchestrator records it |
| Agent Hub | The connector records it directly (section 12) |

The first answer wins. A later one is refused because the decision is no longer `PENDING`.

**The question hook.** If Claude opens its multiple-choice popup while the connector is running, `hub-hooks.py` cancels
the popup and puts the question in the inbox, so you can answer it remotely. If the hub is off, the
popup appears as usual.

**Waiting.** The orchestrator starts `S decision wait` in the background. When it ends, the orchestrator continues,
even if the hub's typed message was missed.

**Deadlines.** Every question and decision expires after 24 hours, or sooner if the orchestrator set a shorter deadline.
Expiry approves nothing and sends nothing to the orchestrator, and a late answer is refused. If you still want to answer,
ask the orchestrator to open it again.

**No duplicates.** A question that names a decision still open in a run (for example `D3`) is refused, and the
orchestrator is pointed to that decision.

## 11. Agent Hub: from workspace to website

The connector repeats this loop, about every 5 seconds:

```mermaid
sequenceDiagram
  participant F as .orchestrator files
  participant C as Connector
  participant B as Backend
  participant P as Proxy
  participant V as Website
  C->>B: hello
  B-->>C: What I already have (hashes, event numbers)
  loop Every 5 seconds, or when state changes
    C->>F: Read run states
    C->>C: Build snapshot, remove secrets, compare hashes
    C->>B: Send only what changed
    B->>B: Save to hub.db
    B-->>P: Event: this item changed
    P-->>V: Live event
    V->>P: Fetch the item
    P->>B: Relay the request
    B-->>V: Data, through the proxy
  end
```

- `hello` returns hashes of everything the backend has, so a restart doesn't upload everything again.
- Live events carry only a reference. The website then requests the data.
- The connector stops when the orchestrator's terminal has been gone for two checks in a row, and the workspace is shown as
  stopped. A connector started by `agent-kit hub start` keeps running instead.
- **Uploaded:** run and task status, decisions, events, plans, reviews, reports, final diffs, the orchestrator's screen, and
  Markdown files that Claude writes in `plans/` or `docs/` (published by the `hub-hooks.py` hook).
  **Not uploaded:** worker screens, task files and source files.

> **Privacy:** the proxy is not end-to-end encrypted, so whoever runs it could read content passing through. Check company
> policy before using the hub with work code. Uploads can be reduced with `hub.upload` in `config.json`.

**How a website request reaches your computer**

1. The proxy checks the session token and that the workspace belongs to this user.
2. It signs an assertion for this one request.
3. The computer's Durable Object sends the request down the open connection.
4. The backend verifies the assertion, handles the request, and answers with the same request id.
5. If there is no connection, the website gets `computer_offline`. After 30 seconds without a reply, it gets
   `computer_timeout`.

## 12. Agent Hub: an answer from your phone

```mermaid
sequenceDiagram
  actor U as You (phone)
  participant P as Proxy
  participant B as Backend
  participant C as Connector
  participant S as Scheduler state
  participant O as Orchestrator
  U->>P: Choose option A
  P->>B: Relay with signed assertion
  B->>B: Validate the option, save as QUEUED
  B-->>U: Status: sent
  C->>B: Any messages? (long poll)
  B-->>C: Answer for D3
  C->>S: decision_answer(D3, A)
  alt Already answered or cancelled
    C->>B: REJECTED, with the reason
  else Recorded
    C->>O: Type "[hub] D3 answered by ..."
    C->>B: DELIVERED
  end
  O->>S: Command with --decision D3
  C->>B: Next sync: D3 was used
  B-->>U: Status: applied
```

**The order matters.** The answer is saved in the run state first, and the orchestrator is told second. If typing the
message fails, the answer is still safe: the connector retries for 10 minutes, and the background
`decision wait` also sees it.

If the computer is on but the workspace's connector is stopped, the answer waits in the backend and is delivered when
the connector returns. If the computer itself is offline, the website can't send it.

**What the statuses mean**

| Status on the hub | Meaning |
|---|---|
| Open | Waiting for you |
| Sent | Saved by the backend, not yet recorded in the workspace |
| Waiting for your computer | Sent, but the workspace is offline |
| Reply sent | You typed a reply instead of choosing an option |
| Delivered | Recorded in the workspace |
| Applied | A command used it. For a question: the answer was recorded |
| Rejected | The workspace refused it, for example because it was already answered |
| Answered in the terminal | You answered in chat |
| Cancelled by Opus | The orchestrator withdrew it |
| Expired | The deadline passed without an answer. Nothing was approved |

**Replies.** Typing a reply to a *question* counts as its answer. A reply to a *decision* is only a message to the
orchestrator: the decision stays pending until an option is recorded.

## 13. Agent Hub: a prompt from your phone

A prompt is a message for the orchestrator. The workspace must be online to accept it.

**Finding the right terminal.** The connector tries, in order:

1. the orchestrator's name (`orch-<repo>`);
2. the terminal saved by the `record-session.py` hook;
3. the only matching agent in the workspace folder.

If several chats match and none is recorded, it doesn't guess. The message is held.

**Delivering it**

| Orchestrator is | Herdr app | Old Herdr |
|---|---|---|
| Idle or finished | Typed now | Typed now |
| Working | Typed now; the program reads it when it can | Held |
| Waiting on an approval prompt | Held, so the text can't answer the prompt by accident | Held |
| Not found | Held | Held |

A held prompt is retried with growing pauses (1, 2, 4, 8, 16, then 32 seconds). After 10 minutes it is marked
`FAILED` and you are notified. Every handled message is written to `hub-log.jsonl`, so if the backend sends it again, the
connector repeats the result instead of typing it twice.

## 14. Notifications

```mermaid
flowchart LR
  A["New pending decision<br/>or question"] --> C["Backend outbox"]
  B["Prompt failed"] --> C
  C -->|"wait 20 s, group items"| D["Proxy"]
  E["Computer offline<br/>for 10 min"] --> D
  D --> F["Zalo Bot"]
  F --> G["Your linked chats"]
```

- Something answered or cancelled during the 20 seconds is dropped.
- Only decisions opened within the last hour are announced, so reconnecting an old workspace doesn't flood you.
- Failed sends are retried every minute, for up to an hour.
- Herdr also shows a local alert for new decisions, workers waiting for approval and finished runs.

## 15. Failure and recovery

After any interruption, `S resume --run <run>` compares the saved state with Git, the report files and Herdr, and
prints the next action for each task. It never relaunches anything by itself.

| What went wrong | What the system does | What happens next |
|---|---|---|
| Orchestrator chat closed | Workers continue; state is on disk | `agent-kit continue`, then `resume` |
| Worker session died | Task stays `RUNNING` | `relaunch`: new session, same folder |
| Worker is stuck and says so | Task `BLOCKED`, its diff is saved | You decide; `task-unblock` keeps partial work |
| Report disagrees with Git | `ambiguous`, not accepted | Inspect, or ask the worker to correct it |
| Slot folder has unexplained changes | Slot `BLOCKED`, nothing deleted | Inspect, then `worker-release` |
| Merge conflict or failed check | Integration branch unchanged | Repair round, or your decision |
| Two commands at once | The second waits for the lock, up to 30 s | It continues or reports an error |
| Computer restarted | State, reports and worktrees remain | `agent-kit start`, then `resume` |
| Hub backend offline | Runs continue; the connector retries with longer pauses, up to 60 s | It syncs what changed when it reconnects |
| Internet or proxy down | The local backend keeps working and reconnects by itself | The website shows the computer as offline |
| Connector killed without a goodbye | A new one may be refused for up to 90 s | It waits by itself, for up to 2 minutes |

## 16. A worked example

Request: *"Reject invalid emails when a user registers, and add tests."*

| # | Who | What happens | State |
|---|---|---|---|
| 1 | Orchestrator | Reads the register code and plans two tasks: T1 the validator, T2 use it in registration | - |
| 2 | Scheduler | `run create`: makes `agent/integration-email` | T1 `READY`, T2 `PENDING` |
| 3 | Scheduler | `dispatch-ready`: starts worker-1 on T1. T2 waits because it depends on T1 | T1 `RUNNING` |
| 4 | Worker 1 | Writes the validator and tests, then its report | T1 `RUNNING` |
| 5 | Scheduler | `collect`: the report matches Git, and the diff is saved | T1 `REVIEW` |
| 6 | Checkers | Tests pass. Review fails: an address without a domain is accepted | - |
| 7 | Orchestrator | Writes the error and proposed fix. `mark-reviewed MAJOR_FIX`, then `repair` | T1 `RUNNING`, round 1 |
| 8 | Worker 1 | Fixes it; collected again; both checks pass | T1 `PASSED` |
| 9 | Scheduler | `integrate`: cherry-pick, quick check passes | T1 `MERGED`, T2 `READY` |
| 10 | All | T2 goes through steps 3 to 9 | T2 `MERGED` |
| 11 | Scheduler | `verify`: the full build and tests pass | Run `DONE` |
| 12 | Orchestrator | Sends the report and asks: "Merge run email?" | D2 `PENDING` |
| 13 | You | Answer **A** on your phone, "this branch" | D2 `ANSWERED` |
| 14 | Scheduler | `finish apply`: fast-forwards your branch, pushes, cleans up | D2 used |

You made one request and one decision. The fix round is D1, a routine decision the orchestrator recorded with its
reason. Everything else is in the two task files, if you want to audit it.
