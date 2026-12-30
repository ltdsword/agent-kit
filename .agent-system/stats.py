#!/usr/bin/env python3
"""agent-kit stats: tokens, cost, time and fix rounds of each run.

Python stdlib only. Reads the chat logs that Claude Code (~/.claude/projects) and Codex
(~/.codex/sessions) keep on this computer and prints numbers only, never chat text. Those logs are
deleted after a while, so the scheduler saves a run's numbers in its folder (stats.json) when the
run finishes. Costs are API prices from prices.json, not a subscription bill.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOKENS = ("input", "cache_read", "write_5m", "write_1h", "output")
ROLES = ("orchestrator", "scout", "workers", "checkers")
VERSION = 1


def ts(value) -> float | None:
    try:
        return _dt.datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def claude_home() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))


def load_prices(path: Path = HERE / "prices.json") -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {"as_of": None, "models": {}}


def request_cost(request: dict, prices: dict) -> float | None:
    """API price of one request; None when the model is not in the price table."""
    price = prices.get("models", {}).get(request["model"])
    if not price:
        return None
    context = sum(request[k] for k in TOKENS if k != "output")
    if price.get("long_over") and context > price["long_over"]:
        price = price["long"]
    return sum(request[k] * price[k] for k in TOKENS) / 1e6


# ---------------------------------------------------------------- reading the logs

def _records(path: Path, *needles: str):
    """JSON lines that contain one of the needles (a cheap filter: these files can be very large)."""
    try:
        with open(path, errors="ignore") as lines:
            for line in lines:
                if any(n in line for n in needles):
                    try:
                        record = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(record, dict):
                        yield record
    except OSError:
        return


def claude_requests(path: Path, start: float, end: float) -> dict[str, dict]:
    """Requests in the time window by message id: one reply is logged on several lines."""
    found = {}
    for record in _records(path, '"usage"'):
        message = record.get("message")
        if record.get("type") != "assistant" or not isinstance(message, dict):
            continue
        usage, at, mid = message.get("usage"), ts(record.get("timestamp")), message.get("id")
        if not isinstance(usage, dict) or not mid or at is None or not start <= at <= end:
            continue
        if message.get("model") == "<synthetic>":
            continue
        written = usage.get("cache_creation_input_tokens") or 0
        hour = (usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0
        found[mid] = {"model": message.get("model") or "unknown", "input": usage.get("input_tokens") or 0,
                      "cache_read": usage.get("cache_read_input_tokens") or 0, "write_1h": hour,
                      "write_5m": max(written - hour, 0), "output": usage.get("output_tokens") or 0}
    return found


def codex_requests(path: Path, start: float, end: float) -> list[dict]:
    """Requests in the time window. Codex repeats a token count, so only a changed total counts."""
    found, model, total = [], "unknown", None
    for record in _records(path, '"turn_context"', '"token_count"'):
        payload = record.get("payload") or {}
        if record.get("type") == "turn_context":
            model = payload.get("model") or model
            continue
        info = payload.get("info") or {}
        last, new_total, at = info.get("last_token_usage"), info.get("total_token_usage"), ts(record.get("timestamp"))
        if not last or new_total == total:
            continue
        total = new_total
        if at is None or not start <= at <= end:
            continue
        cached, written = last.get("cached_input_tokens") or 0, last.get("cache_write_input_tokens") or 0
        found.append({"model": model, "input": max((last.get("input_tokens") or 0) - cached - written, 0),
                      "cache_read": cached, "write_5m": written, "write_1h": 0,
                      "output": last.get("output_tokens") or 0})
    return found


def _mentions_run(path: Path, run_id: str) -> bool:
    """True when this chat ran a scheduler command for the run."""
    pattern = re.compile(r"--run[ =]+[\\\"']*" + re.escape(run_id) + r"(?![A-Za-z0-9-])")
    try:
        with open(path, errors="ignore") as lines:
            return any(pattern.search(line) for line in lines if "--run" in line)
    except OSError:
        return False


def request_start(path: Path, created: float) -> float:
    """When the user sent the message that led to `run create`, so planning is counted too."""
    start = None
    for record in _records(path, '"type":"user"', '"type": "user"'):
        at, content = ts(record.get("timestamp")), (record.get("message") or {}).get("content")
        if at is None or at > created or record.get("type") != "user" or record.get("isMeta"):
            continue
        if isinstance(content, list):  # tool results are logged as user messages too
            content = next((c.get("text") for c in content if isinstance(c, dict) and c.get("type") == "text"), None)
        if isinstance(content, str) and not content.lstrip().startswith("<task-notification>"):
            start = at if start is None else max(start, at)
    return created if start is None else start


def _recent(paths, start: float) -> list[Path]:
    """Files written after the run started; older ones cannot hold its requests."""
    out = []
    for path in paths:
        try:
            if path.stat().st_mtime >= start:
                out.append(path)
        except OSError:
            continue
    return sorted(out)


def _claude_dir(folder) -> Path:
    return claude_home() / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(folder))


def _codex_sessions(start: float, end: float) -> list[tuple[Path, str]]:
    """(file, folder) of the Codex chats started around the run; files are stored by local date."""
    root, out = codex_home() / "sessions", []
    day, last = _dt.date.fromtimestamp(start) - _dt.timedelta(days=1), _dt.date.fromtimestamp(end)
    while day <= last:
        for path in _recent((root / day.strftime("%Y/%m/%d")).glob("*.jsonl"), start):
            meta = next(_records(path, '"session_meta"'), None)
            cwd = ((meta or {}).get("payload") or {}).get("cwd")
            if cwd:
                out.append((path, cwd))
        day += _dt.timedelta(days=1)
    return out


# ---------------------------------------------------------------- one run

def window(state: dict, now: float | None = None) -> tuple[float, float]:
    """From `run create` to the finish or close event, or until now while the run is open."""
    events = [(ts(e.get("at")), e.get("kind")) for e in state.get("events") or []]
    times = [at for at, _ in events if at is not None]
    start = ts(state.get("created_at")) or (min(times) if times else 0.0)
    if state.get("status") == "RUNNING":
        return start, now if now is not None else _dt.datetime.now().timestamp()
    ends = [at for at, kind in events if at is not None and kind in ("finish", "run_closed")]
    return start, max(ends or times or [start])


def _union(spans) -> list[tuple[float, float]]:
    merged = []
    for a, b in sorted(s for s in spans if s[1] > s[0]):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def _overlap(left, right) -> float:
    return sum(max(0.0, min(b, d) - max(a, c)) for a, b in left for c, d in right)


def times(state: dict, start: float, end: float) -> dict:
    """Total time, and the part spent only waiting for the user (a decision open, no worker busy)."""
    open_, busy = {}, []
    for event in state.get("events") or []:
        at, task = ts(event.get("at")), event.get("task")
        if event.get("kind") != "task" or at is None:
            continue
        if event.get("new") == "RUNNING":
            open_[task] = at
        elif event.get("old") == "RUNNING" and task in open_:
            busy.append((open_.pop(task), at))
    busy += [(at, end) for at in open_.values()]
    asked = []
    for decision in (state.get("decisions") or {}).values():
        created = ts(decision.get("created_at"))
        if created is None or decision.get("status") == "DECIDED_BY_OPUS":
            continue
        answer = decision.get("answer")
        done = ts(answer.get("at")) if isinstance(answer, dict) else None
        if done is None and decision.get("status") != "PENDING":
            continue  # cancelled or expired: the end of the wait is not known
        asked.append((max(created, start), min(done if done is not None else end, end)))
    asked, workers = _union(asked), _union(busy)
    waiting = sum(b - a for a, b in asked) - _overlap(asked, workers)
    return {"total_s": round(end - start), "waiting_s": round(waiting),
            "working_s": round(end - start - waiting), "worker_s": round(sum(b - a for a, b in busy))}


def _role(requests: list[dict], prices: dict, chats: int) -> dict:
    out = {"chats": chats, "requests": len(requests), **{k: sum(r[k] for r in requests) for k in TOKENS}}
    costs = [request_cost(r, prices) for r in requests]
    out["cost"] = round(sum(c for c in costs if c is not None), 4)
    out["unpriced"] = sorted({r["model"] for r, c in zip(requests, costs) if c is None})
    out["models"] = sorted({r["model"] for r in requests})
    return out


def collect(ws: Path, state: dict, prices: dict | None = None, now: float | None = None) -> dict:
    """All numbers of one run, from the logs that still exist."""
    prices = prices if prices is not None else load_prices()
    start, end = window(state, now)
    run_id, tasks = state["run_id"], list((state.get("tasks") or {}).values())
    worktrees = {str(t["worktree"]) for t in tasks if t.get("worktree")}
    created, codex = start, _codex_sessions(start, end)
    roles = {role: {} for role in ROLES}  # role -> request key -> request
    chats = {role: 0 for role in ROLES}

    def add(role: str, path: Path, requests) -> None:
        if not isinstance(requests, dict):
            requests = {f"{path}:{i}": r for i, r in enumerate(requests)}
        seen = {key for known in roles.values() for key in known}
        new = {key: r for key, r in requests.items() if key not in seen}  # resumed chats copy old lines
        if new:
            roles[role].update(new)
            chats[role] += 1

    folder = _claude_dir(ws)
    for path in _recent(folder.glob("*.jsonl"), start):
        if claude_requests(path, created, end) and _mentions_run(path, run_id):
            asked = request_start(path, created)
            start = min(start, asked)
            add("orchestrator", path, claude_requests(path, asked, end))
            for sub in _recent((folder / path.stem / "subagents").glob("**/*.jsonl"), asked):
                add("scout", sub, claude_requests(sub, asked, end))
    for path, cwd in codex:
        if cwd == str(ws) and _mentions_run(path, run_id):
            add("orchestrator", path, codex_requests(path, created, end))
        elif cwd in worktrees:
            add("workers", path, codex_requests(path, created, end))
    for worktree in sorted(worktrees):
        for path in _recent(_claude_dir(worktree).glob("**/*.jsonl"), created):
            # The first words of prompts/check-review.md and check-test.md; else it is a Claude worker.
            head = next(_records(path, "independent read-only reviewer for run",
                                 "independent read-only test checker for run"), None)
            add("checkers" if head else "workers", path, claude_requests(path, created, end))

    missing = []
    started = [t for t in tasks if t.get("worktree") or t.get("dispatched_at")]
    checks = 2 * sum(e.get("kind") == "checks_started" for e in state.get("events") or [])
    if not chats["orchestrator"]:
        missing.append("orchestrator")
    if chats["workers"] < len(started):
        missing.append("workers")
    if chats["checkers"] < checks:
        missing.append("checkers")
    data = {role: _role(list(roles[role].values()), prices, chats[role]) for role in ROLES}
    return {"version": VERSION, "run_id": run_id, "title": state.get("title"), "status": state.get("status"),
            "start": _dt.datetime.fromtimestamp(start, _dt.timezone.utc).isoformat(timespec="seconds"),
            "tasks": len(tasks), "fix_rounds": sum(t.get("major_repairs") or 0 for t in tasks),
            "time": times(state, start, end), "roles": data, "missing": missing,
            "cost": round(sum(r["cost"] for r in data.values()), 4),
            "unpriced": sorted({m for r in data.values() for m in r["unpriced"]}),
            "prices_as_of": prices.get("as_of")}


# ---------------------------------------------------------------- saving

def runs_dir(ws: Path) -> Path:
    return ws / ".orchestrator" / "runs"


def _saved(ws: Path, run_id: str) -> dict | None:
    try:
        data = json.loads((runs_dir(ws) / run_id / "stats.json").read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("version") == VERSION else None


def save(ws: Path, state: dict, prices: dict | None = None) -> dict:
    """Save a finished run's numbers. Logs disappear, so an earlier, fuller copy is never replaced."""
    data, old = collect(ws, state, prices), _saved(ws, state["run_id"])
    if old and any(old["roles"][r]["requests"] > data["roles"][r]["requests"] for r in ROLES):
        return old
    target = runs_dir(ws) / state["run_id"] / "stats.json"
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(target)
    return data


def for_run(ws: Path, state: dict, prices: dict | None = None) -> dict:
    """Saved numbers of an ended run (saved now if they never were), else the numbers so far."""
    if not (state.get("finish") or state.get("status") in ("BLOCKED", "FAILED")):
        return collect(ws, state, prices)
    saved = _saved(ws, state["run_id"])
    if saved:
        return saved
    try:
        return save(ws, state, prices)
    except OSError:
        return collect(ws, state, prices)


# ---------------------------------------------------------------- printing

def _tokens(n: int) -> str:
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k" if n >= 1e3 else str(n)


def _minutes(seconds: float) -> str:
    minutes = round(seconds / 60)
    return f"{minutes // 60}h{minutes % 60:02d}m" if minutes >= 60 else f"{minutes}m"


def _read(role: dict) -> int:
    return sum(role[k] for k in TOKENS if k != "output")


def _cost(value: float, unpriced: list, missing: bool = False) -> str:
    if unpriced and not value:
        return "unknown"
    return f"${value:.2f}" + ("+" if unpriced or missing else "")


def table(rows: list[dict]) -> str:
    lines = [f"{'run':24} {'status':8} {'tasks':>5} {'fixes':>5} {'time':>7} {'waiting':>7} {'read':>7} "
             f"{'written':>7} {'cost':>8}  note"]
    for r in rows:
        roles = r["roles"].values()
        lines.append(f"{r['run_id'][:24]:24} {str(r['status'])[:8]:8} {r['tasks']:>5} {r['fix_rounds']:>5} "
                     f"{_minutes(r['time']['total_s']):>7} {_minutes(r['time']['waiting_s']):>7} "
                     f"{_tokens(sum(map(_read, roles))):>7} {_tokens(sum(x['output'] for x in roles)):>7} "
                     f"{_cost(r['cost'], r['unpriced'], bool(r['missing'])):>8}  "
                     + ("incomplete" if r["missing"] else ""))
    return "\n".join(lines).rstrip()


def detail(r: dict) -> str:
    t = r["time"]
    lines = [f"{r['run_id']}: {r['title'] or ''}".rstrip(": "),
             f"{r['status']}, {r['tasks']} task(s), {r['fix_rounds']} fix round(s)",
             f"time {_minutes(t['total_s'])}: working {_minutes(t['working_s'])}, only waiting for you "
             f"{_minutes(t['waiting_s'])}; workers {_minutes(t['worker_s'])} added together", "",
             f"{'role':13} {'chats':>5} {'requests':>8} {'read':>7} {'cached':>7} {'written':>7} {'cost':>8}  model"]
    for name, role in r["roles"].items():
        if not role["requests"] and name not in r["missing"]:
            continue
        if not role["requests"]:
            lines.append(f"{name:13} no logs found")
            continue
        lines.append(f"{name:13} {role['chats']:>5} {role['requests']:>8} {_tokens(_read(role)):>7} "
                     f"{_tokens(role['cache_read']):>7} {_tokens(role['output']):>7} "
                     f"{_cost(role['cost'], role['unpriced'], name in r['missing']):>8}  {', '.join(role['models'])}")
    lines.append(f"{'total':13} {'':38} {_cost(r['cost'], r['unpriced'], bool(r['missing'])):>8}")
    if r["missing"]:
        lines.append(f"incomplete: some chat logs are gone for {', '.join(r['missing'])}; the real total is higher")
    if r["unpriced"]:
        lines.append(f"no price known for {', '.join(r['unpriced'])}: add it to .agent-system/prices.json")
    lines.append(f"API prices from {r['prices_as_of']}, not your bill. Counted from your message that led to the run.")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="agent-kit stats", description="Tokens, cost, time and fix rounds of runs.")
    ap.add_argument("--workspace", type=Path, required=True, help=argparse.SUPPRESS)
    ap.add_argument("--run", help="show one run in detail")
    ap.add_argument("--json", action="store_true", help="print JSON")
    a = ap.parse_args(argv)
    ws = a.workspace.resolve()
    states = []
    for path in sorted(runs_dir(ws).glob("*/state.json")):
        try:
            state = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        # The inbox only holds questions asked outside a run.
        if isinstance(state, dict) and state.get("run_id") and isinstance(state.get("tasks"), dict) and state["tasks"]:
            states.append(state)
    if a.run:
        states = [s for s in states if s["run_id"] == a.run]
        if not states:
            print(f"error: no run {a.run!r} in {ws}", file=sys.stderr)
            return 1
    prices = load_prices()
    rows = [for_run(ws, s, prices) for s in sorted(states, key=lambda s: str(s.get("created_at")))]
    if a.json:
        print(json.dumps(rows[0] if a.run else rows, indent=2))
    elif not rows:
        print("no runs yet")
    else:
        print(detail(rows[0]) if a.run else table(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
