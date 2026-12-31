# Architecture

How agent-kit is built: its parts, where each piece of data lives, the rules each part enforces, and the
limits of the design. For what happens over time, step by step, read [flow.md](flow.md). To install and use
the kit, read the [README](../README.md).

Checked against the code on 2026-12-29. Function names are given instead of line numbers, so you can search for them.

**Contents**

1. [The system in one page](#1-the-system-in-one-page)
2. [Design principles](#2-design-principles)
3. [The two halves: kit and Agent Hub](#3-the-two-halves-kit-and-agent-hub)
4. [Actors](#4-actors)
5. [Kit modules](#5-kit-modules)
6. [Workspace, repo and worktrees](#6-workspace-repo-and-worktrees)
7. [State and storage](#7-state-and-storage)
8. [State machines](#8-state-machines)
9. [Decisions: how the user stays in control](#9-decisions-how-the-user-stays-in-control)
10. [Agent Hub components](#10-agent-hub-components)
11. [Security model](#11-security-model)
12. [Limits and trade-offs](#12-limits-and-trade-offs)
13. [Where to change things](#13-where-to-change-things)
14. [Glossary](#14-glossary)

---

## 1. The system in one page

You ask for a change. One strong model (the **orchestrator**) plans it and reviews the result. Cheaper
models (the **workers**) write the code in parallel, each in its own copy of the repo. A plain Python program
(the **scheduler**) tracks the work and refuses steps that break the rules. You approve the merge.

**Agent Hub** is an optional second half: a website where you follow the work and answer questions from
your phone.

```mermaid
flowchart TB
  user(["You"])

  subgraph pc["Your computer"]
    subgraph ws["Workspace folder"]
      orch["Orchestrator<br/>default: Claude Code"]
      sched["scheduler.py<br/>rules, state, git"]
      state[(".orchestrator/<br/>state.json per run")]
      conn["Connector<br/>agentctl.py watch"]
    end
    herdr["Herdr<br/>runs every agent terminal"]
    w1["Worker 1..N<br/>default: Codex"]
    chk["Review and test checkers<br/>Claude Code"]
    repo[("Your Git repo<br/>+ worktrees")]
    back["Hub backend<br/>Node + SQLite, port 7420"]
  end

  subgraph cloud["Cloud"]
    proxy["Hub proxy<br/>Cloudflare Worker"]
    web["Hub website<br/>Vercel"]
  end

  user -->|"chat"| orch
  orch -->|"commands"| sched
  sched --> state
  sched -->|"start, prompt, read"| herdr
  herdr --> w1
  herdr --> chk
  sched -->|"branches, cherry-pick, merge"| repo
  w1 -->|"edits"| repo
  chk -->|"reads"| repo
  conn -->|"reads"| state
  conn <-->|"HTTP on localhost"| back
  back <-->|"outgoing WebSocket"| proxy
  web <-->|"HTTPS"| proxy
  user -->|"phone or browser"| web
```

The kit works without Agent Hub. If the hub is off or offline, questions are asked in the terminal and runs continue.

## 2. Design principles

| Principle | What it means in the code |
|---|---|
| **Models decide, a program enforces** | The orchestrator chooses what to do. Only `scheduler.py` changes run state, and it rejects any transition that isn't in its table. |
| **Trust Git, not claims** | A worker's report is compared with the real branch, commits and changed files (`collect`). The diff shown to you comes from Git. |
| **"Idle" is not "done"** | A quiet terminal proves nothing. A task is finished only when its report file exists and matches the latest dispatch. |
| **Your branch is untouched until you say so** | Work happens in worktrees and on `agent/*` branches. Merging needs your recorded answer. |
| **Never destroy unknown work** | A dirty worker folder is quarantined (`BLOCKED`), not reset. Pushes never use force. |
| **Recover from disk** | State is saved before an agent starts, so a crash can be reconciled with `resume`. |
| **The hub is a window, not the engine** | The hub can't start a run or execute commands. It shows data and passes on your answers and messages. |

### Is it all prompting?

The agents' **behaviour** comes from prompting. No model is trained or fine-tuned: each one reads its role, rules and
task as text when it works, and that text is all that makes it a "worker" or a "reviewer". This is often called
**context engineering**. It relies on the models' ability to follow instructions given in their context (in-context
learning).

The **process** is ordinary code. A prompt can ask, but only code can refuse.

| Part | Prompting | Code |
|---|---|---|
| Research, design, writing code, judging a review | Yes | - |
| Roles and working rules | `CLAUDE.md` / `AGENTS.md`, `WORKER-RULES.md`, task files, checker prompts | - |
| Order of steps, dependencies, limits on rounds | The rules explain them | The scheduler enforces them |
| "Is the work really done?" | The worker writes a report | Compared with Git, then the build and tests run |
| Merge and push | The orchestrator asks you | `finish apply` needs your recorded answer |

The reason for this split: a model may forget or misread an instruction, so rules that matter most are moved into code
where possible. Section 11 lists the ones that still depend on instructions.

**Who triggers each step?** If the model has to remember to do it, the step depends on prompting. If it happens whatever
the model does, it is code. The usual pattern is: a prompt makes the model run a command, and code does the rest.

| Step | What triggers it | What does the work |
|---|---|---|
| Send a decision | Prompting: the rules tell the orchestrator when to run `decision ask` | Code: the scheduler saves it, the connector sends it to the hub |
| Send a question | Prompting: the rules say to use `agentctl ask` | Code: same path as a decision |
| Claude opens a question popup instead | Code: a hook catches it if the hub connector is running | Code: the hook cancels the popup and sends the question to the hub |
| Install the hooks | You run `agent-kit create` or `update` | Code: `install.sh` writes them into `.claude/settings.json` |
| Run the hooks | Code: Claude Code runs them on events such as "chat started" or "file written" | Code: Python scripts |
| Deliver your phone answer | Code: the connector keeps checking for new messages | Code: it records the answer, then types a message into the chat |
| Act on your answer | Prompting: the orchestrator reads the message and runs the next command | Code: the scheduler checks that the decision is answered and unused |

The popup hook shows why both are needed: the rules already say to use `agentctl ask`, but a model can forget. These hooks
work only in Claude Code. With another orchestrator, such as Codex, sending questions to the hub depends on prompting
alone. The scheduler's own checks work with any program.

## 3. The two halves: kit and Agent Hub

| | Kit | Agent Hub |
|---|---|---|
| Purpose | Plan, build, check and merge code | See the work and answer from anywhere |
| Lives in | `.agent-system/`, copied into every workspace | `hub/`, one backend per computer |
| Language | Python standard library, Bash | TypeScript (Node 24, Cloudflare Workers, React) |
| Required? | Yes | No |
| Source of truth for | Runs, tasks, decisions | Accounts, computers, messages waiting for delivery |

They meet in one place: the **connector** (`agentctl.py watch`). It reads the kit's files, sends changes to the
backend, and brings back your answers and prompts.

## 4. Actors

| Actor | Default program | May do | May not do |
|---|---|---|---|
| **You** | - | Request work, make critical decisions, approve the merge and push | - |
| **Orchestrator** | Claude Code | Research, plan, write task files, review, run scheduler commands | Edit state files, answer its own decisions, merge outside `finish apply` |
| **Worker** (1 to 10, default 3) | Codex | Edit the files its task owns, run the listed commands | Push, merge, start agents, install packages unless the task allows it |
| **Review checker** | Claude Code | Read the diff and code, report PASS or FAIL | Change the worktree |
| **Test checker** | Claude Code in Code Mode | Run the task's test commands, report PASS or FAIL | Change the worktree |
| **Scout** (optional) | Claude Code subagent | Read-only research | Write anything |

Programs, models and effort are set per role with `agent-kit config`. Claude Code and Codex are verified. Other
programs supported by Herdr are available but marked unverified (`models.py`).

Some of these limits are enforced by code and some are instructions in the prompts. Section 11 says which.

When `tickets.enabled` is true, work has three levels: the workspace leader, one kept Claude
orchestrator chat per ticket, and the existing workers. `AGENT_KIT_TICKET` marks a ticket chat; its
runs save the ticket name in `state.json`. The Hub connector routes run answers and replies to that
ticket's chat, and separate free-text prompts to the leader. Runs still share one RUNNING slot across
the workspace.

## 5. Kit modules

```mermaid
flowchart LR
  cli["install.sh<br/>the agent-kit command"] --> cfg["kitconfig.py<br/>models, workers, repos"]
  cli --> start["kitstart.py<br/>start / continue"]
  cli --> hubctl["hubctl.py<br/>hub accounts, start, stop"]
  start --> sched["scheduler.py"]
  start --> agentctl["agentctl.py<br/>connector"]
  hubctl --> agentctl
  hooks["hub-hooks.py<br/>record-session.py"] --> agentctl
  hooks --> sched
  agentctl --> sched
  sched --> models["models.py"]
  cfg --> models
  sched --> tasks["herdr_tasks.py<br/>Tasks panel"]
  sched --> art["artifacts.py<br/>boards, decision cards"]
  agentctl --> schema["hubschema.py<br/>message validation"]
```

| File in `.agent-system/` | Responsibility |
|---|---|
| `scheduler.py` | The core. `Scheduler` holds the run logic, `Store` handles locking and saving, `Hc` and `Herdr` talk to the terminal manager |
| `agentctl.py` | The connector: builds snapshots, syncs changes, delivers answers and prompts, publishes documents |
| `hubctl.py` | Hub accounts, computer registration, backend start/stop, autostart, proxy setup |
| `kitstart.py` | Opens the orchestrator with the configured model, or resumes its last chat |
| `tickets.py` | Creates, lists, reopens and messages kept ticket chats |
| `stats.py`, `prices.json` | Counts tokens, cost, time and fix rounds per run; the dated API price table |
| `kitconfig.py`, `models.py` | Settings and the list of known programs and models |
| `herdr_tasks.py`, `artifacts.py` | Show runs inside the Herdr app. Best effort: a failure here never stops a run |
| `hubschema.py`, `hub-protocol.schema.json` | Check hub messages against the shared protocol |
| `scripts/install.sh` | The `agent-kit` command: create, update, start and configure workspaces |
| `scripts/verify.sh` | The quality gate. Detects the project type and runs its build and tests |
| `scripts/record-session.py` | Claude hook: remembers the current chat and its terminal |
| `scripts/hub-hooks.py` | Claude hook: sends questions to the hub and publishes new documents |
| `templates/ORCHESTRATOR.section.md` | The orchestrator's rules, written into the workspace's `CLAUDE.md` and `AGENTS.md` |
| `WORKER-RULES.md`, `prompts/` | Worker rules, checker prompts, and task and repair templates |

**Herdr** is the terminal manager that hosts every agent. The scheduler hides its two versions behind one
interface: `Hc` for the current Herdr app and `Herdr` for the old command line. `herdr.backend` in the
configuration selects one, and `auto` detects it.

## 6. Workspace, repo and worktrees

AI tooling stays out of the team's repo. It lives in a separate **workspace** folder that links to the repo.

```text
~/Code/
├── my-repo/                         the team repo: only approved code changes reach it
└── my-repo.workspace/
    ├── my-repo -> ../my-repo        link to the repo
    ├── CLAUDE.md, AGENTS.md         project notes + orchestrator rules
    ├── .claude/settings.json        hooks and deny rules
    ├── .agent-system/               a copy of the kit + this workspace's config.json
    ├── .orchestrator/               run state, reports, logs (see section 7)
    ├── gen-tasks/                   one file per task: plan, result, review, outcome
    └── worktrees/
        ├── worker-1/  worker-2/ ... one Git worktree per worker
        └── integration-<run>/       where accepted work is combined
```

The code keeps two roots separate:

- `workspace_root`: configuration, state, task files and worktrees.
- `project_root`: the Git repo. In workspace mode, every Git command runs there or in one of its worktrees.

**Branches in a run**

| Branch | Created by | Purpose |
|---|---|---|
| `agent/integration-<run>` | `run create` | Collects accepted tasks one at a time |
| `agent/<run>-<task>` | `dispatch-ready` | One worker's work on one task |
| Your branch | You | Changes only in `finish apply`, after your answer |

**Other layouts.** One workspace can link several repos (`project.repos`), but a run uses only the active one.
There is also an older *in-repo* mode, with the kit committed inside the repo. In that mode, task files must be
committed before the run starts.

## 7. State and storage

### On your computer, per workspace: `.orchestrator/`

| Path | Content |
|---|---|
| `runs/<run>/state.json` | The truth about a run: tasks, workers, decisions, research, events |
| `tickets/<name>/` | `ticket.json`, the leader-written `brief.md`, and the ticket orchestrator's `summary.md` |
| `runs/<run>/reports/` | Worker reports (`T1.json`), real diffs (`T1.diff`) and checker reports |
| `runs/<run>/decisions/D1.md` | One readable file per decision |
| `runs/<run>/research/`, `packets/`, `logs/` | Research notes, generated task headers, gate and check logs |
| `runs/<run>/final-report.md`, `final.diff` | What you review before merging |
| `runs/inbox/` | A reserved, never-active run that holds questions asked outside a run |
| `orchestrator.json` | The current chat id and the terminal it runs in |
| `hub.json`, `hub-connector.pid`, `hub-connector.log` | Connector status, process id and log |
| `hub-log.jsonl` | Every hub message handled, so none is delivered twice |
| `scheduler.lock` | The lock file for all state changes |

### How state is saved safely

Every change goes through `Scheduler.txn()`:

1. Take an exclusive file lock (`flock`), waiting up to 30 seconds.
2. Load `state.json` and validate it.
3. Make the change in memory.
4. Validate again, write a temporary file, flush it to disk, then rename it over the old one.

A reader therefore never sees a half-written file, and two commands can't overwrite each other. The connector
and the orchestrator use the same lock.

### Per computer

| Path | Content |
|---|---|
| `~/.config/agent-hub/connector.key` | Lets connectors talk to the local backend |
| `~/.config/agent-hub/computer.json` | This computer's identity and key for the proxy |
| `~/.config/agent-hub/workspaces.json` | Workspaces that `agent-kit hub start` should connect |
| `~/.local/share/agent-hub/hub.db` | Backend database (SQLite) |

### In the cloud: Cloudflare D1

D1 stores users (hashed passwords), login sessions, computers, a small workspace index (name, status, last
seen) and notification links. **Runs, decisions, documents and code are not stored there.** They stay in
`hub.db` on your computer and pass through the proxy when you open them.

## 8. State machines

### Task

```mermaid
stateDiagram-v2
  [*] --> PENDING
  PENDING --> READY: dependencies merged
  READY --> RUNNING: dispatch
  RUNNING --> REVIEW: report matches Git
  REVIEW --> PASSED: review passed
  REVIEW --> FIX_REQUIRED: major fix
  FIX_REQUIRED --> RUNNING: repair, same worker
  PASSED --> MERGED: integrated, check passed
  PASSED --> FIX_REQUIRED: conflict or failed check
  RUNNING --> BLOCKED: worker is stuck
  REVIEW --> BLOCKED
  PASSED --> BLOCKED: no fix rounds left
  BLOCKED --> PENDING: user decision
  REVIEW --> FAILED: user decision
  MERGED --> [*]
  FAILED --> [*]
```

The diagram shows the usual paths. The full table is `TASK_TRANSITIONS` in `scheduler.py`; anything not listed
there is rejected.

### Worker slot

| State | Meaning |
|---|---|
| `IDLE` | Free |
| `BUSY` | Holds exactly one task, from dispatch until that task is merged. The same worker does the fixes |
| `BLOCKED` | Its folder has unexplained changes. A person or the orchestrator must inspect it, then run `worker-release` |
| `BROKEN` | Not usable until released |

### Run

`RUNNING` becomes `DONE` only when every task is `MERGED` and the final gate passes. `BLOCKED` and `FAILED` are
set by `run close`, which by default needs your decision. **A workspace has one `RUNNING` run at a time**, because runs
share the worker slots.

### Decision

```mermaid
stateDiagram-v2
  [*] --> PENDING: decision ask
  PENDING --> ANSWERED: your answer, in your words
  PENDING --> CANCELLED: withdrawn, or deadline passed
  ANSWERED --> Used: one command consumes it
  [*] --> DECIDED_BY_OPUS: routine call, reason recorded
```

`Used` isn't a separate status: the decision stays `ANSWERED` and its `consumed_by` field is filled in.

**Deadlines.** Every question and decision has a deadline: 24 hours by default, which is also the maximum, or less with
`--deadline HOURS`. An expired one becomes `CANCELLED` with the reason "Expired: ...". It approves nothing, sends nothing
to the orchestrator, and a late answer is refused. The website shows it as "Expired".

## 9. Decisions: how the user stays in control

Problems are split into two groups.

| | Critical: you decide | Routine: the orchestrator decides |
|---|---|---|
| Examples | Merge or push, unblock a task, accept files outside the plan, abandon a task or run | Fix rounds 1 and 2, small fixes, restarting a lost session |
| Record | Your exact words | The orchestrator's reason |
| Enforced by | The command refuses to run without `--decision D<n>` | The command refuses to run without a reason |

`_require_decision()` is the gate. It checks that the decision:

1. is of the right **kind** for the action (`blocker`, `repair`, `scope_exception`, `abandon` or `finish`);
2. is about the same **task**;
3. was **answered** by the user;
4. was **not used before**, so one approval can't be reused.

`finish` is always yours. The other kinds can be changed in `config.json` under `decisions`. Two more kinds,
`worker_approval` and `question`, are recorded but have no command to block, so only the orchestrator's
rules cover them.

**Question or decision?** Questions are for small choices outside a run and live in the `inbox` run. Choices
inside a run are decisions of that run. Code refuses a
question that names a decision still open in a run, such as `D3`. A duplicate that doesn't name the decision can't be
detected by code, so only the orchestrator's rules cover it.

## 10. Agent Hub components

```mermaid
flowchart LR
  subgraph pc["Your computer"]
    c1["Connector<br/>workspace A"]
    c2["Connector<br/>workspace B"]
    be["Backend<br/>hub/server"]
    db[("hub.db")]
    c1 --> be
    c2 --> be
    be --- db
  end
  subgraph cf["Cloudflare"]
    wk["Worker<br/>hub/proxy"]
    do["Durable Object<br/>one per computer"]
    d1[("D1")]
    wk --- d1
    wk --> do
  end
  ui["Website<br/>hub/web"] --> wk
  be ==>|"dials out"| do
  wk --> zalo["Zalo Bot<br/>notifications"]
```

| Component | Code | Responsibility |
|---|---|---|
| **Connector** | `.agent-system/agentctl.py` | One per workspace. Sends status, decisions and documents. Receives answers, replies and prompts |
| **Backend** | `hub/server` | One per computer. Stores hub data, queues messages for connectors, computes what the website shows, sends live updates |
| **Relay client** | `hub/server/src/relay.ts` | Keeps the connection from the backend to the proxy |
| **Proxy** | `hub/proxy` | Login, accounts, routing each request to the right computer, notifications |
| **ComputerRelay** | `hub/proxy/src/computer-relay.ts` | A Durable Object that holds one computer's connection and matches replies to requests |
| **Website** | `hub/web` | React app. Talks only to the proxy |
| **Protocol** | `hub/protocol` | JSON Schema for all messages. TypeScript types and the kit's copy are generated from it (`npm run gen`) |

**Why the backend dials out.** Your computer opens the connection to the proxy, so it needs no public address
or open port. It tries a WebSocket first, then long polling directly, then long polling through the company
HTTP proxy. A method that fails within 5 minutes of connecting is moved to the back of the list for 15 minutes.

**Why data stays local.** Browsing the hub is a live request to your computer. When the computer is offline, the
website can show only workspace names and last-seen times.

**Main time limits**

| What | Value |
|---|---|
| Connector heartbeat; workspace shown as offline after | 30 s; 90 s without activity |
| Proxy waits for a computer to answer | 30 s |
| A prompt waiting for a stopped connector expires after | 30 min |
| The connector keeps trying a prompt for | 10 min, then it is marked failed |
| Notifications are grouped for | 20 s |
| "Computer offline" notification after | 10 min |
| Finished runs stay in the hub for | 60 days |

Routes, message formats and limits are in [hub-api.md](hub-api.md).

## 11. Security model

### Credentials

| Credential | Held by | Proves |
|---|---|---|
| Session token | Browser | "I am this user", to the proxy |
| Computer key | Backend | "I am this computer", to the proxy |
| Connector key | Connectors | "I am a local connector", to the backend |
| Admin key | Admin's computer | May create users and reset passwords |
| Assertion | Signed by the proxy for each request | "This user sent this request to this computer" |

The proxy stores hashes of tokens and keys. Passwords use PBKDF2-SHA256 with a salt.

**The assertion** protects your computer from forged requests. The proxy signs each one with Ed25519, and the
backend checks it with the public key saved at login. It must match the user, the computer and the exact
request, and it can be valid for at most 120 seconds.

### Enforced by code, or only by instructions?

| Rule | How it is held |
|---|---|
| Critical scheduler commands need your decision | Code: `_require_decision()` |
| Worker writes only in allowed folders | Codex's sandbox (`workspace-write`). `danger-full-access` is refused by config validation |
| Worker changes only its planned files | Code, after the fact: `collect` flags other files and accepting them needs your decision |
| Secret-like files (`.env`, `*.pem`, ...) are not committed | Code: `scope_check()` |
| Checkers don't change the worktree | Code, after the fact: a before/after fingerprint; a change fails the check |
| Claude doesn't edit state or decision files | Deny rules in `.claude/settings.json`, plus instructions |
| Orchestrator records only what you really said | Instructions. Every answer is logged with your words, so it can be audited |
| Orchestrator merges only through `finish apply` | Instructions |

> **Control: know the limit.** The scheduler blocks its critical commands when no decision is recorded. But only
> instructions stop the orchestrator from recording a wrong answer, or from merging another way, such as running
> `git merge` itself. It runs with your user account, so these are guardrails that make work auditable, not a sandbox.

To reduce this risk: read the final diff before you approve, check the recorded words in the decision file, and protect
important branches on the Git server.

### What leaves your computer

- **Model providers** receive the code and prompts that the agents read. This is true of any coding agent.
- **The hub**, if enabled, can show documents, final diffs and the orchestrator's screen. Each can be turned off
  under `hub.upload`. Common secret formats are replaced with `[REDACTED]` before upload, but pattern matching
  can't catch every secret.

> **Privacy: the hub proxy is not end-to-end encrypted.** Traffic uses HTTPS, but it is decrypted inside the proxy, so
> whoever runs the proxy could read content passing through, including documents and diffs. Check company policy before
> your team uses the hub with work code.

The hub is optional. With it off, nothing goes through the proxy, but the model providers still receive code and prompts.

## 12. Limits and trade-offs

| Limit | Reason or effect |
|---|---|
| One running run per workspace | Runs share the worker slots |
| Fixed maximum of 10 workers and 3 research rounds; 2 fix rounds by default | Keeps cost and loops bounded |
| Tasks are integrated one at a time | Each merge is tested alone, so a failure points to one task. It is slower than merging together |
| The orchestrator acts only while its chat is active | If it stops, workers can finish, but nothing is reviewed until it continues |
| A small change still pays the planning cost | Mark it `trivial`, or ask the orchestrator to do it directly |
| Two chats in one folder | The hub uses the chat that was typed in last. If none is recorded and several match, it holds the message |
| Hub needs the computer to be on | Data is local by design |
| The parallel checks need the Herdr app and Claude Code | Otherwise the orchestrator reviews by itself |

## 13. Where to change things

| To change | Start at |
|---|---|
| A rule about task or run states | `TASK_TRANSITIONS`, `validate_state()` in `scheduler.py` |
| What needs your approval | `decisions` in `config.json`; `_is_critical()` |
| How workers are instructed | `WORKER-RULES.md`, `prompts/task-packet.md`, `_prompt_text()` |
| How the orchestrator behaves | `templates/ORCHESTRATOR.section.md` |
| The build and test gate | `scripts/verify.sh`, or `gate` in `config.json` |
| Support for another agent program | `models.py` |
| What the hub receives | `make_snapshot()`, `make_decisions()`, `make_documents()` in `agentctl.py` |
| A hub message format | `hub/protocol/schemas/protocol.schema.json`, then `npm run gen` |
| Statuses shown on the website | `decisionStatus()` in `hub/server/src/status.ts`, `hub/web/src/lib/status.ts` |

Edit the kit in its own repo, then run `agent-kit update` in each workspace. Edits inside a workspace's
`.agent-system/` are overwritten by the next update, except `config.json`.

## 14. Glossary

| Term | Meaning |
|---|---|
| **Run** | One request being carried out, from plan to merge |
| **Task** | One piece of a run, given to one worker (`T1`, `T2`, ...) |
| **Task file / packet** | The Markdown file in `gen-tasks/` that tells a worker exactly what to do and records what happened |
| **Slot** | A reusable place for one worker (`worker-1`) |
| **Lease** | A slot's hold on a task |
| **Worktree** | A Git feature: another folder with its own branch, sharing the same repo |
| **Integration branch** | Where accepted tasks are combined and tested before you merge |
| **Gate** | The build and test command that must pass (`verify.sh`) |
| **Decision** | A recorded choice, made by you or, if routine, by the orchestrator |
| **Inbox** | Where questions outside a run are stored |
| **Snapshot** | The connector's summary of a workspace for the hub |
| **Relay** | The connection that carries website requests to your computer |
| **Opus** | The name used for the orchestrator in code and messages, whatever model is configured |
