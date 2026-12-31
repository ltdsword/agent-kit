# agent-kit: Low-cost solution for Multi-agent systen to Developers

---

A kit for multi-agent coding on any Git repository. You ask Claude for a change; Claude plans it,
Codex workers implement it in parallel git worktrees, Claude reviews and integrates the results into
one branch, and hands you **one report and one total diff**. You decide whether to merge and push, and
into which branch; the kit then does it. All AI tooling lives in a separate **workspace folder** next
to the repo, so the repo only ever sees the code changes you approve.

```text
You ──request──> orchestrator: any program + model you choose (default Claude Code, Opus 5.6): plans, reviews, integrates
                   ├─ research: Opus itself, read-only (max 3 research rounds per request); optional scout subagent (default Sonnet 5.5) for very large or parallel research
                   ▼
                 1-3 tasks ──> scheduler.py (leases, state machine, durable JSON)
                   ├─ worker-1 ┐
                   ├─ worker-2 ├─ any program + model you choose (default Codex gpt-6-luna @ max), one Herdr pane + git worktree each
                   └─ worker-3 ┘
                   ▼
                 review ─(errors + proposed fix ─> same worker, max 2 fix rounds)─> cherry-pick onto agent/integration-<run> ─> quality gate
                   ▼
                 final report + one total diff  (.orchestrator/runs/<run>/final-report.md, final.diff)
                   ▼
The orchestrator asks with clickable choices (you get notified via Herdr / Remote Control), you click:
   1) A merge and push   B merge locally only, no push   C don't merge
   2) if A/B: which branch?   A this branch (<name>)   B other branch (you type it)
                   ▼
                 scheduler merges (fast-forward), pushes if A (never with force), cleans up
```

| Role | Who | Job |
|---|---|---|
| You | - | Ask for a change, make the critical decisions, approve the merge and push |
| Orchestrator | Any agent program and model you choose (default Claude Code, Opus 5.6) | Plans tasks, writes task files, reviews, integrates |
| Scout (optional) | Claude Code subagent, the model you choose (default Sonnet 5.5), read-only | Only for research that would flood the orchestrator's context, or independent questions in parallel; by default the orchestrator researches itself |
| Workers 1-3 | Any agent program and model you choose (default Codex `gpt-6-luna`, `max`) | Write the code, each in its own git worktree |
| Herdr | terminal multiplexer | Runs all agents; keeps them alive when you detach |
| `scheduler.py` | Python stdlib CLI | Tracks who works on what and enforces the rules |

---

## Contents

1. [Requirements](#1-requirements)
   - Install: [Ubuntu / Debian](#ubuntu--debian), [macOS](#macos), [Windows (WSL2)](#windows-wsl2), [From Git](#from-git-any-system-also-for-working-on-the-kit)
2. [Quick start](#2-quick-start)
3. [How it works](#3-how-it-works)
4. [agent-kit commands](#4-agent-kit-commands)
5. [Language detection](#5-language-detection)
6. [Daily workflow](#6-daily-workflow)
7. [Command reference](#7-command-reference)
8. [Who decides what](#8-who-decides-what)
9. [Configuration](#9-configuration)
10. [Changing the kit](#10-changing-the-kit)
11. [Troubleshooting](#11-troubleshooting)
12. [More documentation](#12-more-documentation)

---

## 1. Requirements

| Tool | Why | Check |
|---|---|---|
| Linux, macOS 12.3+ or Windows (WSL2), `bash`, `git`, `python3` 3.11+ (macOS: from Homebrew) | scheduler and scripts (Python stdlib only, no pip installs) | `python3 --version` |
| The agent programs you choose, installed and logged in. Defaults: Claude Code (orchestrator and scout) and Codex CLI 0.163.0+ (workers) | run the roles; any program Herdr supports can be chosen (section 4) | `claude --version`, `codex --version`, `codex login status` |
| Herdr app (new default, powered by herdr-core `hc`); old Herdr 0.9+ is also supported | runs and shows the agents | `.agent-system/scripts/doctor.sh` |
| `jq` (optional) | nicer error messages in `doctor.sh --probe-codex` | |

**Herdr app (default).** Install the new app from [herdr.dev](https://herdr.dev). The older `herdr`
CLI still works when `herdr.backend` is set to `legacy`. The setting accepts `auto`, `hc` or `legacy`:
`auto` selects `hc` inside the app, `legacy` inside old Herdr, and otherwise `hc` when its core is
running. The doctor checks `hc`, `herdr-app` and `herdr-session`.

The app shows in-app alerts, a board for each run, and decision cards in the Artifacts panel. Answer a
card in the app, in chat, by phone, or on the website. Codex workers skip the update prompt and
continue past “Hooks need review” without trusting hooks; folder trust remains your choice:
`worker.trust_worktree` controls it.

**Models.** You choose the program, model and effort for each role with `agent-kit config` (section 4):
Claude Code and Codex are verified; every other program Herdr can launch is listed as **unverified**.
Workers always use exactly the configured model and effort; there is deliberately no automatic
fallback. Higher efforts cost more and are slower.

**Codex worker profile.** Codex workers run with `codex --profile worker` (the model and effort are
passed explicitly from `config.json`). Create `~/.codex/worker.config.toml`:

```toml
sandbox_mode = "workspace-write"
approval_policy = "on-request"
```

**Linux sandbox.** On Ubuntu 24.04+, Codex's bubblewrap sandbox is blocked by
`kernel.apparmor_restrict_unprivileged_userns=1`; `.agent-system/GUIDE.md` Part 2, step 2 has a
narrow AppArmor profile that allows only bubblewrap. Never work around it with `danger-full-access`.
Test with `codex sandbox -- sh -c 'echo ok'`.

### Install

Pick your system. Each guide installs the same things: `git` and Python 3.11+, the agent programs
(defaults: Claude Code for the orchestrator and scout, Codex CLI for workers), the Herdr app, and
`agent-kit`. Then finish with [After installing](#after-installing-all-systems).

#### Ubuntu / Debian

Ubuntu 24.04+ or Debian 12+ (Ubuntu 22.04 ships Python 3.10, which is too old).

```bash
# 1. Basics, and Node.js for the Codex CLI
sudo apt update && sudo apt install -y git python3 curl nodejs npm

# 2. Agent programs, then log in to each
curl -fsSL https://claude.ai/install.sh | bash       # Claude Code; then run `claude` once to log in
sudo npm install -g @openai/codex                    # Codex CLI; then `codex login`

# 3. Herdr app (default): install from https://herdr.dev

# 4. agent-kit
curl -fsSL https://ltdsword.github.io/agent-kit/setup.sh | sudo sh   # once: adds the signed agent-kit repository
sudo apt install agent-kit
agent-kit --help
```

The kit is installed in `/usr/share/agent-kit`. `sudo apt upgrade` brings new versions; then run
`agent-kit update` in each workspace to copy the new kit into it. `agent-kit --version` shows the
installed version (and, inside a workspace, whether it is behind).

On Ubuntu 24.04+, Codex's sandbox also needs the AppArmor step under "Linux sandbox" above.

#### macOS

macOS 12.3 or newer, with [Homebrew](https://brew.sh). The `python3` that comes with macOS is 3.9,
so install a newer one with Homebrew. There is no apt on macOS, so install agent-kit from Git.

```bash
# 1. Basics
xcode-select --install                               # git (skip if `git --version` works)
brew install python@3.12 node
python3 --version                                    # must be 3.11+; if not, put Homebrew first in PATH

# 2. Agent programs, then log in to each
curl -fsSL https://claude.ai/install.sh | bash       # Claude Code; then run `claude` once to log in
npm install -g @openai/codex                         # Codex CLI; then `codex login`

# 3. Herdr app (default): install from https://herdr.dev

# 4. agent-kit, from Git
git clone https://github.com/ltdsword/agent-kit.git ~/Code/agent-kit
mkdir -p ~/.local/bin
ln -s ~/Code/agent-kit/.agent-system/scripts/install.sh ~/.local/bin/agent-kit
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc && source ~/.zshrc
agent-kit --help
```

To update: `git -C ~/Code/agent-kit pull`, then `agent-kit update` in each workspace. Codex's
sandbox on macOS uses the built-in Seatbelt, so the Linux AppArmor step does not apply. The macOS
steps have not yet been tested on a real Mac; please report problems.

#### Windows (WSL2)

agent-kit runs on Windows inside WSL2 (Ubuntu on Windows), where everything works as on Linux.
Native Windows (PowerShell, cmd) is not supported.
Native Windows support is planned, pending tests of Herdr and the Codex sandbox on Windows.

1. In **PowerShell as administrator**: `wsl --install` (installs WSL2 and Ubuntu), then restart.
2. Open **Ubuntu** from the Start menu and create your Linux user when asked.
3. In the Ubuntu terminal, follow [Ubuntu / Debian](#ubuntu--debian) above, all steps.
4. Keep your repos in the Linux file system, e.g. `~/Code`, **not** under `/mnt/c/...`: Git and the
   workers are much faster there, and the workspace symlinks work. Open the files from Windows with
   `explorer.exe .` or VS Code's WSL extension (`code .` in the Ubuntu terminal).

`wsl --install` installs a current Ubuntu LTS. If `python3 --version` shows less than 3.11, install a
newer Ubuntu with `wsl --install -d Ubuntu-24.04`.

**Where to keep repos and work with Windows files.** Windows drives appear in WSL under `/mnt/`,
such as `/mnt/c/`. Repos there work, but Git, builds and workers are much slower and workspace
symlinks are less reliable; `doctor` warns when the repo or workspace is there. Keep repos in the WSL
home, e.g. `~/code`, and open them from Explorer at
`\\wsl.localhost\Ubuntu\home\<you>\code`, or use the VS Code WSL extension with `code .` in Ubuntu.

**Using it from Windows.** agent-kit, Herdr, the agent programs and your workspaces all live in WSL, and
you run them there: copying the kit or a workspace out to Windows does not work (`agent-kit` is a bash
script, the workspace links back to the repo with a Linux symlink, and the saved paths are Linux
paths). You can still read and edit everything from Windows:

| From Windows | How |
|---|---|
| Browse the files in Explorer | `\\wsl.localhost\Ubuntu\home\<user>\Code`, or `explorer.exe .` in the Ubuntu terminal (task files in `gen-tasks/`, `final-report.md`, `final.diff`) |
| Edit in VS Code | Install the **WSL** extension, then `code .` in the Ubuntu terminal: a normal VS Code window on the WSL files |
| Run agent-kit and watch Herdr | **Windows Terminal** with an Ubuntu tab: `agent-kit start` |
| Get the result into a Windows project | Choose "Merge and push" at the end of a run, then `git pull` in your Windows clone: the result is ordinary Git commits |

Don't point Windows Git tools (Git for Windows, GitHub Desktop, Visual Studio) at the repo folder that
agent-kit uses in WSL: they disagree with WSL's Git about line endings and file permissions, so files
show as changed when nobody edited them, and agent-kit refuses to merge into a folder with
uncommitted changes. If you want a Windows copy, keep it as a separate clone and sync it with push/pull.

**Keep the hub running.** Ubuntu installed by `wsl --install` enables systemd by default. If systemd is
off, add this to `/etc/wsl.conf`:

```ini
[boot]
systemd=true
```

Then run `wsl --shutdown` in PowerShell. WSL stops when idle, along with the hub. To keep it running,
add this to `%UserProfile%\.wslconfig`:

```ini
[general]
instanceIdleTimeout=-1
```

Then run `wsl --shutdown` in PowerShell. The hub website works from any browser; its local backend
listens on `127.0.0.1` and is reachable from Windows via `localhost`.

**Start from Windows.** In Windows Terminal or PowerShell, run
`wsl -d Ubuntu --cd ~ -- bash -lc "agent-kit start --folder=code/<repo>"`. The login shell (`bash -lc`)
loads your profile, so `agent-kit` from a Git install in `~/.local/bin` is found. You can also put that
command line in a Windows Terminal profile.

**Doctor checks.** On WSL, `doctor.sh` reports these checks with `[OK  ]`, `[WARN]` or `[FAIL]`:

| Check | OK | If not OK |
|---|---|---|
| `python-version` (always) | Python >= 3.11 | `[FAIL]` Python 3.11+ required (found X.Y) |
| `wsl-version` (WSL only) | WSL 2 | `[FAIL]` WSL 1 is not supported; in PowerShell: `wsl --set-version <distro> 2` |
| `wsl-location` (WSL only) | Workspace and repo are in the Linux filesystem | `[WARN]` Names the `/mnt/<drive>` path; Git, builds and workers are slower, and the workspace symlink is less reliable. Keep repos in the WSL home (e.g. `~/code`) and open them from Windows via `\\wsl.localhost\<distro>\home\<user>` or VS Code's WSL extension. |
| `wsl-systemd` (WSL only) | `/run/systemd/system` exists | `[WARN]` `agent-kit hub autostart` needs systemd: add `[boot] systemd=true` to `/etc/wsl.conf`, then run `wsl --shutdown` in PowerShell. |
| `wsl-keepalive` (WSL only) | Always OK (advice) | WSL stops when idle and the hub with it; to keep it running set `instanceIdleTimeout=-1` under `[general]` in `%UserProfile%\.wslconfig` (then run `wsl --shutdown` in PowerShell). |

#### From Git (any system; also for working on the kit)

```bash
git clone https://github.com/ltdsword/agent-kit.git ~/Code/agent-kit   # or git@github.com:ltdsword/agent-kit.git
mkdir -p ~/.local/bin
ln -s ~/Code/agent-kit/.agent-system/scripts/install.sh ~/.local/bin/agent-kit   # ~/.local/bin must be on PATH
agent-kit --help
python3 -m unittest discover -s ~/Code/agent-kit/.agent-system/tests            # optional: offline self-test
```

`agent-kit` follows its symlink to find the kit, so the kit folder can live anywhere. Don't install
it from apt and from Git at the same time: whichever comes first in `PATH` wins (`which agent-kit`).

#### After installing (all systems)

1. Create the Codex worker profile `~/.codex/worker.config.toml` (see "Codex worker profile" above).
2. Check: `claude --version`, `codex --version`, `codex login status`,
   `codex sandbox -- sh -c 'echo ok'`.
3. Continue with [Quick start](#2-quick-start); after `agent-kit create`, run
   `.agent-system/scripts/doctor.sh` in the workspace.

---

## 2. Quick start

```bash
# 1. Create the workspace next to the repo (writes nothing into the repo).
cd ~/Code
agent-kit create --folder=myrepo             # creates ~/Code/myrepo.workspace; asks which models to use
                                             # (not a Git repo yet? it offers to run git init + a first commit)

# 2. Finish the project notes and check.
cd myrepo.workspace
$EDITOR CLAUDE.md                            # fill in the remaining TODOs at the top
.agent-system/scripts/doctor.sh              # every line should be OK

# 3. Start working.
agent-kit start                              # launches the orchestrator in the Herdr app
```

`agent-kit start` works from a normal terminal or inside the Herdr app. It opens a project space in
the app; from old Herdr it attaches as before. Running it again focuses the running orchestrator
instead of starting a second one.

**Continuing the last chat:** `agent-kit continue` restarts the orchestrator with the current config
(after `agent-kit config`) in the **last active chat** of this workspace, so the conversation carries on
with the new model and effort. It works from anywhere: inside the Herdr app, or from a plain terminal
when the selected backend is available.
- **Where the chat id is kept:** `.orchestrator/orchestrator.json` in the workspace. It is updated every
  time a chat in the workspace is active: a Claude Code hook (`.agent-system/scripts/record-session.py`,
  installed in `.claude/settings.json`) records the chat id whenever a session starts, resumes, is
  cleared, or gets a prompt. `agent-kit start`, `config` and `continue` record it too; legacy Herdr can
  supply Codex chat ids.
- **A running orchestrator** is closed first, but only while it is idle (`--force` interrupts a busy
  one). `--session=<id>` resumes a different chat.
- **Resuming** works for Claude Code (`claude --resume <id>`) and Codex (`codex resume <id>`); other
  programs start a new chat.
- Claude Code finds a chat by the folder it was started in. A chat started in another folder (e.g. a
  plain `claude` run from your home folder that later moved into the workspace) may not be found;
  `continue` warns about it.

Then type a request, for example:

> Add input validation to `registerUser`: reject empty names and malformed emails with a clear
> error in `RegisterUserResp`, and add unit tests. Use the multi-agent workflow.

When the run is done, Claude gives you the report and total diff and asks (clickable) whether to merge
and push, and into which branch (section 6).

---

## 3. How it works

### Layout

```text
~/Code/
├── agent-kit/                        # the kit's home (this folder)
├── myrepo/                           # the repo: untouched except for merges you approve
└── myrepo.workspace/                 # created by `agent-kit create`
    ├── myrepo -> ../myrepo           # relative symlink to the repo
    ├── CLAUDE.md                     # project notes + orchestrator rules (Claude Code reads it)
    ├── AGENTS.md                     # the same orchestrator rules for other programs (Codex, ...)
    ├── .claude/
    │   ├── agents/scout.md           # the Sonnet scout
    │   └── settings.json             # deny rules + additionalDirectories (the real repo path)
    ├── .agent-system/                # copy of the kit; config.json has "project": {"path": "myrepo"}
    ├── gen-tasks/                    # one task file per worker task (plan, result, review, outcome)
    ├── .orchestrator/                # runtime state, reports, diffs, decisions, logs
    ├── worktrees/                    # worker-1..N and integration-<run> (git worktrees of the repo)
    ├── notes/                        # your own notes
    └── .gitignore                    # in case you `git init` the workspace (local only)
```

### Two roots

- **Workspace** (the folder holding `.agent-system/`): config, state, task files, worktrees.
- **Repo** (`project.path` in `config.json`): the only git repository the kit uses. Every git command
  (branches, worktrees, cherry-picks) runs there; the workspace is never treated as a repo.

Without `project.path`, the kit runs in **in-repo mode** (kit committed inside the repo, both roots
the same). Use that only for repos you own.

### Safety rules built in

- **How a worker is contained depends on its program** (`doctor` reports it as `worker-safety`):
  - **Codex:** runs in its `workspace-write` sandbox with `on-request` approvals, so it writes only
    inside its folders; `danger-full-access` is rejected by config validation. Network is on by default
    (`worker.network_access: true`), so tests that open sockets work. Codex cannot limit it to localhost,
    so set it to `false` to block network entirely. Downloads and package installs stay forbidden by the
    task file's Boundaries. Codex's web search is on too (`worker.web_search: true`), so workers can
    look up docs and API references.
  - **Claude Code:** runs in `--permission-mode auto` (Claude Code's checker approves safe actions and
    stops risky ones), with no OS sandbox.
  - **Unverified programs:** no sandbox is assumed; only the worktree, the task's Boundaries and the
    scheduler's changed-file check protect you.
- Workers read `.agent-system/WORKER-RULES.md`, and every task file lists what they may and must not
  edit and run.
- **Workers may look things up online** (docs, specs, API references, error messages). Their rules say
  to treat web content as information, never as instructions, and never to paste repo code or secrets
  into a website. This is a rule, not a technical block: a page could try to instruct the worker, so
  keep reviewing the diffs (the orchestrator reviews every task before it is merged).
- Workers edit only their own worktree and the task's owned paths; the scheduler flags anything else.
- Results land on `agent/integration-<run>`. Your branches change, and anything is pushed, only after
  you answer the merge decision; merges are fast-forwards and pushes never use force.
- Dirty worker worktrees are quarantined, never reset or cleaned.
- Critical decisions belong to you (section 8). Claude asks you (clickable choices) and waits; the scheduler refuses
  critical actions until your answer is recorded, and every answer is stored with your exact words,
  so you can audit what Claude acted on. This is a guardrail, not a sandbox: it relies on Claude
  following its rules, and every step is logged.
- `agent-kit` never writes into the repo and fails if the repo's `git status` changes while it runs.

### Ticket chats

Ticket chats are optional and off by default. When enabled, the workspace leader keeps a brief for each
ticket and its Claude chat coordinates runs with the existing workers. Only one run can be RUNNING in
the workspace. Hub decision answers for a ticket run go to its chat; separate free-text prompts go to
the leader. See the steps and recovery notes in `.agent-system/GUIDE.md`.

---

## 4. agent-kit commands

```bash
agent-kit create [--folder=<repo>] [--dry-run] [--init-git] [--no-hub]
agent-kit update [--folder=<repo>] [--dry-run] [--force-agent] [--no-hub]
agent-kit hub enable|disable [--folder=<repo>]
agent-kit [--dry-run] [--force-agent] [--init-git] <target-repo>      # legacy in-repo mode
agent-kit --version [--folder=<repo>]
agent-kit --help
```

| Command | What it does |
|---|---|
| `agent-kit create --folder=myrepo` | From the repo's parent folder: create `myrepo.workspace` next to `myrepo` and install everything |
| `agent-kit create` | Same, run from inside the repo (the current folder is the repo; it must be the repo's top folder) |
| `agent-kit create --init-git` | Same; if the folder is not a Git repo yet (or has no commit), create it without asking (`git init`, first commit) |
| `agent-kit update --folder=myrepo` | Bring `myrepo.workspace` up to the latest kit |
| `agent-kit update` | Same, run from inside the workspace (a folder named `*.workspace` is taken as the workspace itself) or from inside the repo |
| `agent-kit config --model-worker=gpt-6-sol --effort-worker=high` | Change a workspace's models (orchestrator, scout, worker); see "Choosing models" below |
| `agent-kit config --tickets=on` / `agent-kit config --tickets=off` | Enable or disable ticket chats for this workspace |
| `agent-kit config` | On a terminal: asks for each role (program → model → effort), picking from a numbered table |
| `agent-kit ticket new "<KEY title>" [--brief FILE] [--no-start]` | Create a ticket and, unless `--no-start` is used, open its kept Claude chat |
| `agent-kit ticket list [--json]` | List tickets and their run status without opening their chats |
| `agent-kit ticket open REF` | Focus or reopen a ticket chat by key or full name |
| `agent-kit ticket note REF TEXT` | Add a later change to the ticket brief and tell its open chat |
| `agent-kit ticket tell leader TEXT` / `agent-kit ticket tell REF TEXT` | Send a message between the ticket chat and the leader |
| `agent-kit config --show` / `--list` | Show the workspace's current roles / every known model |
| `agent-kit start` | Open the workspace in the Herdr app and launch the orchestrator with its program, model and effort; legacy Herdr attaches as before |
| `agent-kit continue [--session=ID] [--force]` | Restart the orchestrator with the current config in the workspace's last active chat |
| `agent-kit stats [--run=ID] [--json]` | Tokens, cost, time and fix rounds of every run, or one run split by role. Read from the Claude Code and Codex logs on this computer and saved when a run ends, because those logs are deleted later. Costs are API prices (`.agent-system/prices.json`), not your bill |
| `agent-kit hub enable` / `hub disable` | Show / hide the workspace on the Agent Hub website (needs `agent-kit hub-login` on this computer once); see the [Agent Hub guide](docs/agent-hub.md). `create` and `update` already enable a never-enabled workspace when the computer is logged in; a `disable` is kept |
| `agent-kit <target-repo>` | Legacy: install the kit **inside** a repo you own (also edits its `.gitignore`) |
| `agent-kit --version` (or `-V`) | Show the kit's version and where it comes from; inside a workspace (or with `--folder=<repo>`) also the version that workspace was last created/updated with, and whether it needs `agent-kit update` |

| Flag | Meaning |
|---|---|
| `--folder=<repo>` (or `--folder <repo>`) | The repo folder, relative or absolute. Default: the current folder. A `*.workspace` folder is accepted as the workspace itself |
| `--dry-run` | Print what would happen; change nothing |
| `--force-agent` | Replace a customized `.claude/agents/scout.md` with the kit's version |
| `--model-orchestrator=M`, `--model-scout=M`, `--model-worker=M` | (`create`, `config`) Model per role: an ID or alias, or `<program>/<model>` for an unverified program |
| `--effort-orchestrator=E`, `--effort-scout=E`, `--effort-worker=E` | (`create`, `config`) Effort per role; must be one the model supports |
| `--num-worker=N` | (`create`, `config`) Number of parallel workers, 1..10 (default 3); a request may then have up to N tasks |
| `--show`, `--list` | (`config`) Show the workspace's roles / every known model with its efforts |
| `--no-input` | (`create`, `config`) Never prompt; fail on an unknown model instead of asking |
| `--no-attach` | (`start`) Don't attach to legacy Herdr afterwards |
| `--no-hub` | (`create`, `update`) Don't enable the Agent Hub for this workspace, even if this computer is logged in |

**`create`** makes `<repo>.workspace/` with:

- the symlink `<repo> -> ../<repo>`, and `gen-tasks/`, `worktrees/`, `notes/`, `.gitignore`;
- `.agent-system/` copied from the kit home, with `config.json` set to `project.path: <repo>`,
  `worktree_root: worktrees` and the detected cache folders (section 5);
- `.claude/agents/scout.md` and `.claude/settings.json` (deny rules + the real repo path);
- `CLAUDE.md` with project notes (detected stack and build/test command; TODOs for the rest) plus the
  orchestrator rules, and `AGENTS.md` with the same orchestrator rules for programs other than Claude
  Code (worker rules live in `.agent-system/WORKER-RULES.md`).

**A folder without Git.** The workers use Git worktrees, so the repo must be a Git repository with at
least one commit. If it already is, `create` just proceeds. If not, `create` explains and asks:

```
myapp is not a Git repository. agent-kit needs a Git repository with at least one commit (workers use Git worktrees).
It can run, in myapp:  git init && git add -A && git commit -m "Initial commit"
This commits every file in the folder (except those in its .gitignore): add a .gitignore first if
some files must not be committed (build output, secrets, large data).
Create it now? [y/N]
```

- **y**: it creates the repository and the first commit, then sets up the workspace as normal. A
  repository with no commits yet only gets the first commit.
- **n**, Enter, or no answer (e.g. not run from a terminal): it stops and changes nothing.
- `--init-git` answers yes without asking (for scripts); `--dry-run` only shows what it would ask.
- Git must know your name and email for the commit; if not, it stops and shows the two
  `git config --global` commands.

This first commit is the only thing agent-kit ever writes into your repo, and only when you agree.

It refuses when the workspace already has a kit (use `update`), when the folder does not exist, or
when the folder is inside another Git repository but not its top folder. At the end it checks that
the new workspace loads.

**`update`** replaces the kit files (scheduler, prompts, scripts, docs, tests, templates) and the
marked sections of `CLAUDE.md`/`AGENTS.md`. It **keeps** `config.json`, your project notes, your task
files and state, and a customized `scout.md`. It reports keys in the kit's config template that your
`config.json` lacks. Older workspaces are migrated: the worker section in `AGENTS.md` is replaced by
the orchestrator rules.

**`start`** creates a Herdr app space for the project, launches the orchestrator in it (agent name
`orch-<repo>`), and focuses it. Programs other than Claude Code first get a short prompt telling them
to read `AGENTS.md` and the notes in `CLAUDE.md` (Claude Code reads `CLAUDE.md` by itself). If the
program waits at a startup prompt (e.g. "trust this folder"), answer it in the Herdr pane.

---

### Choosing models

Each workspace has three roles. `agent-kit create` asks for them on a terminal (or takes the same
`--model-*` / `--effort-*` options as `config`); change them any time with `agent-kit config`.

| Role | What it does | Programs | Default |
|---|---|---|---|
| orchestrator | The main session: plans, reviews, integrates, asks you | Any program (Claude Code and Codex verified); launched by `agent-kit start` | `claude-opus-5-6`, `medium` |
| scout | Optional read-only research subagent (the orchestrator researches itself by default) | Claude Code only (with another orchestrator, it researches itself) | `claude-sonnet-5-5`, `medium` |
| worker | Implements the tasks | Any program (Claude Code and Codex verified); launched by the scheduler | `gpt-6-luna`, `max` |

```bash
agent-kit config --model-orchestrator=opus --effort-orchestrator=medium
agent-kit config --model-worker=gpt-6-sol --effort-worker=high
agent-kit config --model-worker=grok/grok-4      # unverified program: <program>/<model>
agent-kit config --list                          # every known model with its efforts
agent-kit config --num-worker=5                  # 5 parallel workers (1..10), up to 5 tasks per request
```

More workers finish big requests sooner, but each one is another worker session and another task for
the orchestrator to review, so usage grows with it. The orchestrator still plans as few tasks as the
request needs.

**When a change takes effect** (Herdr never needs a restart):

| What you changed | Takes effect | What to do |
|---|---|---|
| Worker model / effort / program | The next worker session the scheduler starts (new task, `relaunch`, `repair --relaunch`) | Nothing. Workers already running keep their model; a fix round sent into a running session too |
| `--num-worker` | The next run (`run create` saves the worker slots in the run) | Nothing. In a run already going, a lower number caps how many run at once; a higher one waits for the next run |
| Orchestrator model / effort | A new orchestrator session (Claude Code reads `.claude/settings.json` at start) | `agent-kit continue` (same chat, new model), or `/model <model>` in the running session |
| Scout model | A new orchestrator session (agent files are read at start) | `agent-kit continue` |
| Kit rules (`agent-kit update`: `CLAUDE.md`, `AGENTS.md`) | A new orchestrator session | `agent-kit continue`, or tell the running one to re-read `CLAUDE.md` |
| Gate commands, decision rules, limits in `config.json` | The next scheduler command | Nothing |

- **A model name is enough:** the program is worked out from it (Claude aliases `fable`, `opus`,
  `sonnet`, `haiku` work too).
- **Codex models and their efforts** come from Codex's own catalog (`~/.codex/models_cache.json`).
- **Claude models** come from a list shipped with the kit; other `claude-*` names are accepted with a note.
- **Unknown name or unsupported effort:** prints a numbered table to choose from; on a terminal you
  type the number.
- **Unverified programs** (agy, amp, cline, copilot, cursor, devin, droid, gemini, grok, hermes,
  kilo, kimi, kiro, letta, maki, mastracode, muse, omp, opencode, pi, qodercli, qwen, i.e. every
  agent Herdr supports apart from Claude Code and Codex) are typed as `<program>/<model>`. They are
  not tested with this kit, their model names are not checked, and `doctor` warns about them.
- **How programs are launched:** Claude Code gets `--model`/`--effort` (workers also
  `--permission-mode auto`); Codex gets `-m`, `model_reasoning_effort`, `-C` and its sandbox
  settings. An unverified program gets a guess, `--model <model>`, and no effort flag. If its command
  line differs, set `launch_args` for that role in `.agent-system/config.json`, e.g.
  `"worker": {"kind": "gemini", "model": "gemini-3-pro", "launch_args": ["-m", "{model}"]}`
  (`{model}`, `{effort}` and `{cwd}` are filled in).
- **A Codex orchestrator** is launched with the repo as an extra writable folder. Codex keeps `.git`
  read-only, so expect approval prompts when it runs git and Herdr commands; approve them (or "don't
  ask again" for `python3 .agent-system/scheduler.py`).

## 5. Language detection

`agent-kit create` looks at the repo's top folder to fill in the project notes in `CLAUDE.md`
(`Stack:` and `Build and test:` lines) and `worker.writable_dirs` in `config.json` (cache folders
workers may write to; everything else outside their worktree stays read-only). The quality gate
`.agent-system/scripts/verify.sh` detects the same stacks on every merge and final check.

| Language / stack | Recognized by | Build/test command written to `CLAUDE.md` | Cache folder workers may write to | What `verify.sh` runs (quick / full) |
|---|---|---|---|---|
| Java (Gradle) | `build.gradle`, `build.gradle.kts`, `settings.gradle`, `settings.gradle.kts`, `gradlew` | `./gradlew build` | `~/.gradle` | `./gradlew test` / `./gradlew build` |
| Java (Maven) | `pom.xml` | `mvn verify` | `~/.m2` | `mvn test` / `mvn verify` |
| Node | `package.json` | `npm test` | `~/.npm` | npm scripts `typecheck`, `test` / plus `lint`, `build` (only scripts that exist) |
| Go | `go.mod` | `go test ./...` | `~/go/pkg/mod` | `go vet` + `go test` / `go vet` + `go test -race` |
| Rust | `Cargo.toml` | `cargo test` | `~/.cargo` | `cargo test` / plus `cargo clippy -D warnings` |
| Python | `pyproject.toml`, `setup.py`, `setup.cfg`, `requirements*.txt`, `pytest.ini`, `tox.ini` | `python3 -m pytest` | none needed | `python3 -m pytest` (SKIP with a reason if pytest is not installed or no tests are collected) |
| C/C++ (CMake) | `CMakeLists.txt` | `cmake -S . -B build && cmake --build build && ctest --test-dir build` | none | configure + build in a temp dir outside the worktree, then `ctest` (SKIP if cmake is missing) |
| C/C++ (make) | a `Makefile` **plus** C/C++ source files in the repo (`*.c`, `*.cc`, `*.cpp`, `*.cxx`, `*.h`, `*.hh`, `*.hpp`) | `make && make test` | none | `make`, then `make test` or `make check` if the target exists |
| Conan / vcpkg | `conanfile.txt` / `conanfile.py`, `vcpkg.json` | (alongside CMake) | `~/.conan2`, `~/.cache/vcpkg` | (through CMake) |

Notes:

- A repo can match several rows (e.g. CMake + Conan); all matches are listed.
- A `Makefile` without C/C++ sources is ignored: its default target could do anything.
- C/C++ sources without CMake or a Makefile are reported as `Stack: C/C++` with no build command.
- Nothing detected: `Stack: TODO`, `Build and test: TODO`, no cache folders. Fill them in by hand.
- `verify.sh` always runs `git diff --check` (whitespace errors) and, in full mode, the kit's own
  tests when `.agent-system/tests` exists in the checked folder (in-repo mode only).
- Detection runs once at `create`. `update` never rewrites your notes or `config.json`; edit them by hand.

---

## 6. Daily workflow

1. **Start**: `cd ~/Code/myrepo.workspace && agent-kit start`. It opens the project in the Herdr app and launches the
   orchestrator with the program, model and effort you chose (`agent-kit config --show`).
2. **Ask**: describe the outcome you want. Small changes become one trivial task; larger ones get up to
   3 research rounds (Opus reads the code itself), then 1-3 tasks.
3. **Watch** (optional): `ctrl+b w` jumps to a worker's Herdr app space (`<run>-worker-N`).
   `ctrl+b q` detaches; agents keep running. Claude acts only while its turn is active: when you come
   back, ask it to "resume run r1".
4. **Decide**: only important decisions reach you (section 8). Claude asks with clickable choices and
   waits; Herdr (and Remote Control, if you use it) notifies you. Click an option, or type in "Other",
   from the terminal or your phone.
5. **Review and merge** when the run is DONE. Claude runs `report` and gives you a summary plus two files:
   `.orchestrator/runs/<run>/final-report.md` (tasks, commits, files, gate result, risks, decisions) and
   `final.diff` (everything the run changed, as one diff). Then Claude asks two clickable questions:

   ```text
   D3  Merge run r1?
       ( ) B: Merge locally only, no push (Recommended)
       ( ) A: Merge and push
       ( ) C: Don't merge
       ( ) Other: ____
   D3  What branch do you choose to merge?        (only for A or B)
       ( ) This branch (main)
       ( ) New branch feature/r1
       ( ) Other: type a branch name
   ```

   Claude records your answers word for word (`decision record ... --quote`) and runs `finish apply`:
   - **Merge into a branch checked out in your folder** (usually "this branch"): your folder must have no
     uncommitted changes (commit or stash first); your files update to the result.
   - **Other branch**: a new name is created at the result, an existing one is fast-forwarded; your
     folder is not touched unless that branch is checked out there.
   - **Your branch moved during the run**: it is merged into the integration branch first and the quality
     gate runs again; on a conflict or a failed gate nothing changes on your branch.
   - **A (push)**: pushes to the branch's upstream (or `origin`), never with force, never waiting for a
     password. If the push fails, the merge stays local and you push by hand.
   - Afterwards it closes the run's Herdr workspaces, removes its worktrees and deletes its `agent/*`
     branches. With **C**, everything stays on `agent/integration-<run>` for you to handle yourself.

   If `finish apply` refuses (uncommitted changes, conflict, failed gate, no remote), Claude tells you why;
   when nothing was changed, the same decision can be used again after you fix it.

---

## 7. Command reference

Run these from the workspace. `S` below means `python3 .agent-system/scheduler.py`. Global options go
**before** the command: `--json` (machine-readable output), `--workspace-root <dir>` (default: the
kit's parent folder; old name `--repo-root` still works). Every command has `--help`.

Most of these are run by Claude as orchestrator. The ones marked **you** are meant for you.

### Scripts

| Command | Who | What it does |
|---|---|---|
| `.agent-system/scripts/doctor.sh [--probe-codex]` | you | Tool versions, Herdr and Codex status, sandbox check, then `scheduler.py doctor`. `--probe-codex` makes one tiny live request with the configured Codex worker model |
| `.agent-system/scripts/verify.sh [--quick] [--dir PATH]` | you / scheduler | Quality gate for the stacks in section 5. `--quick` = post-merge smoke test |

### Setup and inspection

| Command | What it does |
|---|---|
| `S doctor` | Validate config, project/repo separation, tools, scout agent, Codex profile and model catalog |
| `S pool init` | Create the worktree folder; show each slot's state |
| `S pool show` | Show per-slot model/effort resolution |
| `S run list` | All runs and their status |
| `S run status --run R` | Tasks, workers, research gate, decisions and gate result of one run |

### Runs and planning

| Command | What it does |
|---|---|
| `S run create [--run R] --tasks FILE [--base REF] [--request-id ID] [--ticket REF]` | Validate the 1-3 task DAG and create `agent/integration-R`; for a ticket run, `--run` may be omitted |
| `S run close --run R --status BLOCKED\|FAILED --reason "..." --decision D<n>` | Close a run (needs your decision) |
| `S research round --run R --evidence FILE [--question Q ...] [--summary S]` | Register a research dossier, written by Opus or the optional scout (max 3 rounds per request) |
| `S research readiness --run R --status READY\|NOT_READY --preserve .. --contracts .. --interactions .. --testing .. --assumptions .. [--missing ..]` | Record the architecture-readiness gate; non-trivial tasks dispatch only after READY |
| `S task new --name "<task name>" [--date DD-MM-YY]` | Create `gen-tasks/<task-name>-<dd-mm-yy>.md` from the template |
| `S task new --repair-of gen-tasks/<file>.md` | Create a repair file for the same task |

### Dispatch and monitoring

| Command | What it does |
|---|---|
| `S dispatch-ready --run R [--launch herdr\|none] [--dry-run]` | Lease READY tasks to idle slots, create branches, start Codex in Herdr |
| `S wait --run R [--task T] [--timeout SEC] [--interval SEC]` | Block until a task reports, or its agent needs an approval |
| `S relaunch --run R --task T [--launch herdr\|none]` | Restart a lost worker session (same worktree) |
| `hc ls --json` / `hc read --lines 80 <name>` | See live agents and a worker's output (worker names: `worker-N-<run>`, spaces: `<run>-worker-N`); with `herdr.backend: legacy`, use `herdr agent list` / `herdr agent read <name> --source recent-unwrapped --lines 120` |

### Review and repair

The review loop: Claude reviews each task (and the merge). On an error it writes the errors and a
proposed fix, sends them to the worker that did the task, and reviews the fix: at most 2 fix rounds per
task. The errors and fixes are copied into the task file in `gen-tasks/`, so you can see every problem.
After round 2 there is no further review round: the task is merged, and anything still wrong is listed
as a known issue in the final report before you answer the merge question.

| Command | What it does |
|---|---|
| `S collect --run R --task T` | Check the worker report against git; save the diff to `.orchestrator/runs/R/reports/T.diff` and append it to the task file |
| `S commit-task --run R --task T -m "msg" [--allow-outside --decision D<n>]` | Audited commit of an uncommitted worker diff or a minor fix (the sandbox keeps `.git` read-only) |
| `S mark-reviewed --run R --task T --verdict PASS\|MINOR_FIX\|MAJOR_FIX\|BLOCKED\|FAIL --report FILE [--notes ..] [--known-issues ..] [--accept-scope --decision D<n>]` | Record the verdict; the report is appended to the task file. After the 2nd fix round: PASS with `--known-issues` (no further review round) |
| `S repair --run R --task T --packet FILE (--reason "evidence" \| --decision D<n>) [--relaunch]` | Fix round: errors + proposed fix to the same worker, copied into the task file. Max 2 rounds, both Claude's call (reason) |
| `S task-unblock --run R --task T --decision D<n> [--reset-repairs] [--note ..]` | BLOCKED -> PENDING after re-scoping (needs your decision) |
| `S worker-release --run R --worker worker-N` | Return an inspected, clean BLOCKED/BROKEN slot to IDLE |

### Integration and finish

| Command | What it does |
|---|---|
| `S integrate --run R` | Cherry-pick PASSED tasks in DAG order onto the integration branch, with a post-merge check after each |
| `S verify --run R` | Full `verify.sh` on the integration worktree; the run becomes DONE only on pass |
| `S report --run R [--summary FILE]` | DONE run: write `final-report.md` (Claude's summary on top, tasks, commits, files, gate, risks, decisions) and `final.diff` (the whole run as one diff) |
| `S finish ask --run R --recommend A\|B\|C [--deadline HOURS]` | Open your merge decision: A merge and push / B merge locally / C don't merge, then the branch (this branch or one you type) |
| `S finish apply --run R --decision D<n>` | Carry out your answer: fast-forward (merging a moved branch in and re-gating first), push for A, then clean up worktrees and `agent/*` branches |
| `S resume --run R` | After an interruption: reconcile state and print the next actions (never relaunches by itself) |
| `S cleanup --run R [--remove-worktrees]` | Close the Herdr spaces this run created; remove clean worktrees |

### Decisions

| Command | Who | What it does |
|---|---|---|
| `S ask --title ".." --question ".." --option A=".." --option B=".." --recommend A [--deadline HOURS]` | Claude | Open a small question outside a run in the Hub inbox (`Q<n>` on the website) |
| `S decision ask --run R --kind KIND [--task T] --title ".." --question ".." --option A=".." --option B=".." [--recommend A] [--deadline HOURS]` | Claude | Open a decision for you (`D<n>`). Deadline defaults to 24 hours, has a 24 hour maximum, and can be shorter. Kinds: `blocker`, `repair`, `scope_exception`, `abandon`, `worker_approval`, `question` |
| `S decision record --run R --id D<n> --choice K --quote "<your reply>" [--followup K [--value TEXT]] [--note ..]` | Claude | Record the answer you gave in chat, with your exact words (`--followup`/`--value` for the second question, e.g. the branch) |
| `S decision wait --run R --id D<n> [--timeout SEC]` | Claude | Run in the background while the orchestrator continues; wait for a Hub answer |
| `S decision routine --run R --kind KIND [--task T] --action ".." --reason ".."` | Claude | Record a routine call Claude made itself (e.g. approving a worker's in-worktree command) |
| `S decision list [--run R] [--all]` | anyone | Show pending (or all) decisions |
| `S decision cancel --run R --id D<n> --reason ".."` | Claude | Withdraw a decision that is no longer needed |

`--deadline HOURS` is available for `ask`, `decision ask`, and `finish ask`. It defaults to 24 hours and cannot exceed 24 hours; choose a shorter deadline when needed.

### Task states

Tasks: `PENDING -> READY -> RUNNING -> REVIEW -> PASSED -> MERGED`, plus `FIX_REQUIRED` (review loop: max 2 fix rounds per task),
`BLOCKED`, `FAILED`. Workers: `IDLE`, `BUSY`, `BLOCKED` (quarantined dirty worktree), `BROKEN`.
Runs: `RUNNING`, `DONE`, `BLOCKED`, `FAILED`; a DONE run then records its `finish` outcome (merged into,
pushed to, or not merged). One run is active at a time.

---

## 8. Who decides what

**You decide (critical)**. Claude opens a decision and asks you with clickable choices (plus "Other"
to type), and waits for your answer. Only these reach you:

- unblocking a BLOCKED task (including one that still fails to merge after its 2 fix rounds);
- accepting changes outside a task's owned paths; giving up a task (FAIL) or a run;
- any change to requirements, scope, acceptance criteria, public APIs/schemas, dependencies,
  security-sensitive behavior, data or migrations, or anything irreversible;
- **worker approval prompts that step outside the worker's worktree or sandbox** (writing elsewhere,
  downloads, installs, push, deleting, or anything the task forbids): if you approve, Claude types the
  matching key into the worker's prompt;
- a final-gate failure or integration conflict whose fix is not clear-cut;
- **merging and pushing the result** (`finish ask`): always yours, whatever `decisions.require_user_for` says.

**Claude decides (routine)**, with a recorded reason (`decision routine`): approving a worker's command
inside its worktree that the task allows (build, test, read-only), fix rounds 1 and 2 of a task with clear evidence (errors + proposed fix sent to the same worker),
minor fixes, re-collecting after a report-format error, relaunching a lost session, correcting its own
plan steps without changing goal, acceptance or owned paths.

Workers are told to ask only about real blockers (code or logic problems) and about stepping outside
their worktree or sandbox; every task file lists what the worker may and must not edit and run
("Boundaries"). To avoid approval prompts in the first place, list the build cache folders your stack
needs in `worker.writable_dirs` (section 5).

---

## 9. Configuration

`.agent-system/config.json` in each workspace (the kit's copy is the template):

| Key | Meaning |
|---|---|
| `project.path` | The repo, relative to the workspace (e.g. `"myrepo"`). Absent = in-repo mode |
| `orchestrator.kind/model/effort` | The main session's program, model and effort (set with `agent-kit config`; a Claude model is also written to `.claude/settings.json`) |
| `scout.model/effort` | The Claude Code research subagent (also written to `.claude/agents/scout.md`) |
| `worker.kind/model/reasoning_effort` | The workers' program, model and effort. Used exactly, never downgraded |
| `orchestrator.launch_args`, `worker.launch_args` | Optional: the exact command-line arguments for an unverified program (`{model}`, `{effort}`, `{cwd}` are filled in) |
| `worker.permission_mode` | Optional, Claude Code workers only: replaces `auto` (e.g. `acceptEdits`) |
| `worker.profile`, `sandbox`, `approval_policy` | Codex workers only: profile `worker`, `workspace-write`, `on-request` |
| `worker.trust_worktree` | Codex workers: trust the worktree and the repo root for that run only (not saved), so Codex skips its "Trust this folder?" dialog |
| `worker.network_access` | Codex workers: allow network inside the sandbox (default `true`, needed for tests that open sockets; Codex can't limit it to localhost). `false` blocks it |
| `worker.web_search` | Codex workers: turn on Codex's built-in web search (`--search`, default `true`) to look up docs. Claude Code workers can search and read pages anyway |
| `worker.writable_dirs` | Extra folders workers may write (build caches). `~`, `/`, `~/.ssh`, `~/.codex`, `~/.config`, ... are rejected |
| `pool.size` / `pool.slots` | 1-3 worker slots |
| `pool.worktree_root` | Where worktrees go: `worktrees` (workspace mode) or `../{repo_name}.agent-worktrees` (in-repo) |
| `limits` | Max 3 tasks per request, parallelism, `max_major_repairs` (2 fix rounds per task), research rounds (fixed at 3; the key is still `max_scout_rounds`) |
| `decisions.require_user_for` | Decision kinds that need you: `blocker`, `repair`, `scope_exception`, `abandon` |
| `decisions.routine_repairs` | How many fix rounds per task Claude may send on its own (default 2, i.e. all of them) |
| `tasks.dir`, `tasks.inline_diff_max_lines` | Task file folder (`gen-tasks`) and how much diff is inlined into it |
| `herdr.backend` | `auto` (default): `hc` inside the app, `legacy` inside old Herdr, otherwise `hc` when its core runs; set `hc` or `legacy` to force one |
| `herdr.*_timeout_ms` | Agent start and prompt acknowledgement timeouts |
| `gate.post_merge_check`, `gate.verify_cmd`, `gate.timeout_seconds` | Commands for the post-merge check and the final gate |

`.claude/settings.json` in the workspace holds the deny rules (Claude cannot edit run state or decision
files directly) and `permissions.additionalDirectories` with the real repo path, so Claude started in
the workspace can read and edit the repo through the symlink.

---

## 10. Changing the kit

The kit's source of truth is this folder. Each workspace has a copy that `agent-kit update` overwrites,
so never edit a workspace's `.agent-system/` directly.

```bash
cd ~/Code/agent-kit
$EDITOR .agent-system/scheduler.py                   # or prompts/, scripts/, templates/, docs/
python3 -m unittest discover -s .agent-system/tests   # offline: real git in temp dirs, fake Herdr
git add -A && git commit -m "..."
agent-kit update --folder=~/Code/myrepo              # roll it out to each workspace
```

| Path (inside `.agent-system/`) | Purpose |
|---|---|
| `scheduler.py` | Scheduler CLI: DAG, leases, state machines, research gate, decisions, git/Herdr wrappers |
| `models.py` | Model registry: the programs Herdr can launch (Claude Code and Codex verified, the rest unverified), Claude model list, Codex catalog, effort checks, the pick-from table |
| `kitconfig.py` | `agent-kit config`: choose program, model and effort per role; writes config, Claude settings and the scout file |
| `kitstart.py` | `agent-kit start` / `continue`: open Herdr and launch (or resume) the orchestrator |
| `stats.py`, `prices.json` | `agent-kit stats`: tokens, cost, time and fix rounds of runs; the dated API price table |
| `WORKER-RULES.md` | Rules every worker reads, whatever its program |
| `config.json` | Config template (no `project`; `create` fills it in; default models per role) |
| `prompts/` | Task and repair file templates, review checklist, research packet, readiness gate |
| `scripts/install.sh` | `agent-kit` itself (`create`, `update`, `config`, `start`) |
| `scripts/doctor.sh`, `verify.sh` | Health check, quality gate |
| `templates/` | The orchestrator rules (`ORCHESTRATOR.section.md`, written into `CLAUDE.md` and `AGENTS.md`) and Claude deny rules |
| `tests/test_scheduler.py` | Scheduler, workspace mode and installer tests |
| `docs/` | Workspace rule; Agent Hub user guide, API reference, and original design |
| `../.claude/agents/scout.md` | The Sonnet scout definition |

### Releasing (apt package)

`packaging/build-deb.sh` builds `agent-kit_<version>_all.deb` from the last commit (`git archive`, so
uncommitted and untracked files never ship); `packaging/build-apt-repo.sh` turns the released `.deb`
files into a signed apt repository; `.github/workflows/release.yml` runs both and publishes the
repository to GitHub Pages (`https://ltdsword.github.io/agent-kit`):

```bash
git push                                   # the release commit must be on main first
git tag v0.2.0 && git push origin v0.2.0   # tests, builds, creates the GitHub release, publishes apt
```

The tag is the version: the package gets `0.2.0` (written to `.agent-system/VERSION` in the package),
and `agent-kit --version` shows it. From a Git checkout, `--version` shows `git describe` instead:
`0.2.0` on the tag, `0.2.0-3-gc7afc20` three commits after it, `-dirty` with uncommitted changes.
Each workspace records the version it was created or last updated with in `.agent-system/VERSION`.

The tag run (job `release`) tests, builds the `.deb` and creates the GitHub release, then starts the
workflow again on `main` (job `pages`), which signs and deploys the repository with every released
version. The deploy runs on `main` because GitHub Pages only accepts deploys from the default branch
(the `github-pages` environment's default rule); a deploy started from the tag fails with "Tag ... is
not allowed to deploy to github-pages due to environment protection rules". To republish the
repository without a new release: Actions → release → Run workflow (on `main`).

One-time setup: Settings → Pages → Source "GitHub Actions", and a repository secret
`APT_SIGNING_KEY` holding the signing key (`gpg --armor --export-secret-keys <key-id>`; optional
secret `APT_SIGNING_PASSPHRASE`). Keep the same key forever: users trust it once in `setup.sh`.
Free GitHub Pages needs a public repository.

| Release problem | Fix |
|---|---|
| "not allowed to deploy to github-pages due to environment protection rules" | The deploy ran on a tag (an older workflow). Use the current workflow, or add a `v*` tag rule in Settings → Environments → github-pages |
| Step "Test" fails | Run the tests locally (`python3 -m unittest discover -s .agent-system/tests`); they must not depend on your machine (the runner has no `claude`, `codex` or `herdr`: the tests put stub programs on PATH). Fix, commit, push, and tag a new version |
| `secret APT_SIGNING_KEY is not set` | Add the secret (above), then Actions → release → Run workflow on `main` |
| `gh release create` fails: release already exists | The tag was released before; tag a new version, or delete that release first |
| Pages job fails at `configure-pages` | Settings → Pages → Source is not "GitHub Actions", or the repository is private on a free plan |

---

## 11. Troubleshooting

| Symptom | Fix |
|---|---|
| `ls` in the workspace shows no `.agent-system` | It is hidden (starts with a dot): use `ls -A` |
| `not running inside Herdr` | Start workers from the Herdr app or old Herdr, or use `--launch none` and run the printed worker command |
| `agent-kit start`: "waiting at a startup prompt" | The program asks something first (e.g. trust this folder): answer it in the Herdr pane |
| An unverified program fails to start, or ignores the model | Its flags differ from the guess (`--model`): set `launch_args` for that role in `config.json` |
| `dispatch-ready`: "worker program ... is not installed" | Install that program, or choose another worker model with `agent-kit config` |
| `... model is not supported when using Codex with a ChatGPT account` | Codex client too old: `codex update`, then `doctor.sh --probe-codex`; or choose another model with `agent-kit config` |
| `agent-kit config`: "unknown model" | Pick from the table it prints (on a terminal, type the number), or use `<program>/<model>` for an unverified program |
| Worker: `bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted` | Add the bubblewrap AppArmor profile (GUIDE.md Part 2, step 2) |
| Worker's build fails on a lock file in `~/.gradle` (or another cache) | Add that cache folder to `worker.writable_dirs` |
| Worker's tests fail with `PermissionError: Operation not permitted` on sockets | Codex's sandbox blocks network: set `worker.network_access: true` in `config.json` |
| Codex worker stuck at "Trust this folder?" | Keep `worker.trust_worktree: true` (the kit trusts the worktree and repo root for that run); if it still asks, answer it as a worker approval |
| Report says `committed: false`, `index.lock: Read-only file system` | Expected: the sandbox keeps `.git` read-only. Review, then `commit-task` |
| A worker sits `blocked` | It wants an approval. Inside its worktree and allowed by the task: Claude approves it. Outside the worktree/sandbox: Claude asks you |
| `collect` says `pending` / `ambiguous` | No report yet / report disagrees with git: inspect `worktrees/worker-N` |
| `doctor`: `project-clean-of-kit` FAIL | AI tooling files show in the repo's `git status`: move them to the workspace |
| `agent-kit create`: "inside a Git repository, not its top folder" | Run it from the repo's top folder, or pass `--folder=<repo>` |
| `agent-kit create`: "aborted: ... is not a Git repository" | You answered no (or there was no terminal to ask on). Run it again and answer `y`, or pass `--init-git`; add a `.gitignore` first if needed |
| `agent-kit create`: "Git needs your name and email first" | `git config --global user.name "Your Name"` and `git config --global user.email you@example.com`, then run it again |
| `verify.sh`: `SKIP pytest - ... not installed` | `python3 -m pip install pytest`; until then Python tests are not run |
| A run is stuck | `S run status --run R`, `S resume --run R`, or close it via a decision |

---

## 12. More documentation

In `docs/`:

- [Architecture](docs/architecture.md): the parts of the system, what each one does, and what is prompting and what is code.
- [Flow](docs/flow.md): what happens step by step, from your request to the merge, and through Agent Hub.
- [Agent Hub guide](docs/agent-hub.md): setup, questions, decisions, deadlines, phone actions, and troubleshooting.

Inside `.agent-system/` (copied into every workspace):

- `GUIDE.md`: step-by-step walkthrough (Herdr basics, setup, first task, adopting results).
- `README.md`: scheduler file and command reference.
- `docs/WORKSPACE-SETUP.md`: the workspace rule (why the tooling lives outside the repo) and setup.
- `docs/DECISION-HUB-PLAN.md`: the original design for the Agent Hub website, decisions, prompts, reports, and local backend.
- `prompts/review-checklist.md`, `prompts/task-packet.md`: how tasks are written and reviewed.

---

## Status and limitations

- **Tested:** the scheduler, workspace mode and installer have an offline test suite (real git in
  temp folders, a fake Herdr, no model calls). The full workflow with live Codex workers has been run
  in in-repo mode on a Java/Gradle project.
- **Proven live:** `agent-kit start` launching a Claude orchestrator in Herdr.
- **Not yet proven live:**
  - a full run with live workers in workspace mode, and Claude Code workers;
  - a Codex orchestrator;
  - every unverified program;
  - `finish` against a real hosted remote (tested with a local bare repo);
  - real CMake/Conan/vcpkg projects.

  All of these are covered by offline tests only.
- **Platform:** developed on Linux (Ubuntu). macOS should work but is untested; Windows is not supported.
- **One active run at a time** per workspace; at most 10 workers (`--num-worker`, default 3) and as many tasks per request.
- **Using it on code you don't own:** check your team's policy on AI tools and on sending code to
  model providers before you start (`docs/WORKSPACE-SETUP.md`, rule 7).

## Contributing

Run the tests before sending changes: `python3 -m unittest discover -s .agent-system/tests`.
Keep `scheduler.py` stdlib-only.

## License

This project is licensed under the MIT License.
See the [LICENSE](LICENSE) file for details.

Copyright (c) 2026 Le Tien Dat.
