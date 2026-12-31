#!/usr/bin/env python3
"""Agent Hub v2 connector for an agent-kit workspace (stdlib only)."""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import hashlib
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hubschema  # noqa: E402
import kitstart  # noqa: E402
import scheduler as S  # noqa: E402

CONNECTOR_VERSION = "0.1.0"
PROTOCOL_VERSION = 2
LEGACY_RUN_LOGGED = set()
# The backend holds a workspace for 90 s after a session that never said goodbye (e.g. killed during a
# restart); a clash that outlasts this is a real duplicate (a copied workspace).
DUPLICATE_GRACE_S = 120
ID_ALPHABET = "abcdefghijklmnopqrstuvwxyz234567"
MAX_DOCUMENT_BYTES = 1024 * 1024
MAX_SNAPSHOT_BYTES = 256 * 1024
MAX_BATCH_BYTES = 5 * 1024 * 1024
MAX_PUBLISHED_BYTES = 512 * 1024
HUB_RETRY_DELAYS = (1, 2, 4, 8, 16, 16, 16, 16)
HUB_RETRY_INTERVAL = 32
HUB_DELIVERY_TIMEOUT = 10 * 60
HUB_HELD_REASON = "waiting for Opus to finish its current step"
# Herdr states that mean the agent waits for input: "done" is a finished turn nobody has looked at yet
# (the usual state while the user is away on the phone), so it is as ready as "idle".
READY_STATES = S.READY_STATES
HUB_FAILED_REASON = "Opus stayed busy for 10 minutes; not delivered"
SECRET_RE = re.compile(
    r"sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|Bearer [A-Za-z0-9._~+/-]{16,}=*|"
    r"(?i:(?:password|passwd|secret|token)\s*[=:]\s*\S+)"
)
PEM_RE = re.compile(r"-----BEGIN [A-Z0-9 ]+-----[\s\S]*?-----END [A-Z0-9 ]+-----")


class HubError(Exception):
    """An HTTP or protocol error returned by the backend."""

    def __init__(self, status: int, code: str, message: str):
        message = scrub(message)
        super().__init__(f"HTTP {status} {code}: {message}")
        self.status, self.code, self.message = status, code, message


class DuplicateWorkspace(HubError):
    """The backend has another live connector using this workspace id."""


def now() -> str:
    """Return an ISO 8601 UTC timestamp accepted by the protocol."""
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def new_id(prefix: str) -> str:
    """Generate a protocol id from sixteen base32 alphabet characters."""
    return prefix + "".join(secrets.choice(ID_ALPHABET) for _ in range(16))


def canonical_bytes(obj) -> bytes:
    """Serialize canonical JSON for protocol hashes."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def snapshot_digest(snapshot: dict) -> str:
    """Hash snapshot content without its volatile capture timestamp."""
    stable = {key: value for key, value in snapshot.items() if key != "taken_at"}
    return digest(canonical_bytes(stable))


def scrub(value):
    """Redact common credential forms recursively from every uploaded value."""
    if isinstance(value, str):
        return PEM_RE.sub("[REDACTED]", SECRET_RE.sub("[REDACTED]", value))
    if isinstance(value, list):
        return [scrub(item) for item in value]
    if isinstance(value, dict):
        return {key: scrub(item) for key, item in value.items()}
    return value


def validate(def_name: str, body):
    """Validate a protocol message and return it unchanged."""
    hubschema.validate(def_name, body)
    return body


def default_workspace() -> Path:
    return Path(__file__).resolve().parent.parent


def key_file(env=None) -> Path:
    env = os.environ if env is None else env
    return Path(env.get("AGENT_HUB_CONFIG", "~/.config/agent-hub")).expanduser() / "connector.key"


def workspace_registry_path(env=None) -> Path:
    env = os.environ if env is None else env
    return Path(env.get("AGENT_HUB_CONFIG", "~/.config/agent-hub")).expanduser() / "workspaces.json"


def load_workspace_registry(env=None) -> list[Path]:
    path = workspace_registry_path(env)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as error:
        raise ValueError(f"could not read workspace registry: {path}") from error
    if not isinstance(value, dict) or not isinstance(value.get("workspaces"), list) or \
            not all(isinstance(item, str) for item in value["workspaces"]):
        raise ValueError(f"invalid workspace registry: {path}")
    return [Path(item).expanduser().resolve() for item in value["workspaces"]]


def update_workspace_registry(ws: Path, enabled: bool) -> None:
    path = workspace_registry_path()
    workspaces = load_workspace_registry()
    target = ws.resolve()
    remaining = []
    seen = set()
    for workspace in workspaces:
        key = str(workspace)
        if workspace == target or key in seen:
            continue
        seen.add(key)
        remaining.append(key)
    if enabled:
        remaining.append(str(target))
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"workspaces": remaining}, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.chmod(temp, 0o600)
        os.replace(temp, path)
        os.chmod(path, 0o600)
    finally:
        try:
            temp.unlink()
        except FileNotFoundError:
            pass


def read_key(env=None) -> str:
    """Read the connector key without ever including it in diagnostics."""
    path = key_file(env)
    try:
        key = path.read_text().strip()
    except OSError as e:
        raise RuntimeError(f"connector key missing or unreadable at {path}") from e
    if not key:
        raise RuntimeError(f"connector key is empty at {path}")
    return key


def display_url(url: str) -> str:
    """Return a URL safe for human-readable status output."""
    parsed = urllib.parse.urlsplit(url)
    host = parsed.hostname or ""
    if parsed.port:
        host += f":{parsed.port}"
    return scrub(parsed._replace(netloc=host).geturl())


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temp.write_text(content, encoding="utf-8")
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def load_config(ws: Path) -> dict:
    cfg = S.load_config(ws)
    hub = cfg.get("hub")
    if isinstance(hub, dict):
        upload = hub.get("upload")
        if isinstance(upload, dict) and "agent_screens" in upload:
            upload.setdefault("orchestrator_screen", upload["agent_screens"])
            del upload["agent_screens"]
            save_config(ws, cfg)
    return cfg


def save_config(ws: Path, cfg: dict) -> None:
    """Update only the hub object so unrelated config formatting stays stable."""
    path = ws / ".agent-system" / "config.json"
    source = path.read_text(encoding="utf-8")
    decoder = json.JSONDecoder()
    index = 0

    def skip_space(position):
        while position < len(source) and source[position].isspace():
            position += 1
        return position

    index = skip_space(index)
    if index >= len(source) or source[index] != "{":
        raise ValueError("config.json must contain a JSON object")
    index += 1
    hub_start = hub_end = None
    hub_key_start = None
    while True:
        index = skip_space(index)
        if index >= len(source) or source[index] == "}":
            break
        if source[index] == ",":
            index = skip_space(index + 1)
        key_start = index
        key, index = decoder.raw_decode(source, index)
        index = skip_space(index)
        if index >= len(source) or source[index] != ":":
            raise ValueError("invalid config.json object")
        value_start = skip_space(index + 1)
        _, value_end = decoder.raw_decode(source, value_start)
        if key == "hub":
            hub_key_start, hub_start, hub_end = key_start, value_start, value_end
            break
        index = value_end

    hub = cfg.get("hub")
    if not isinstance(hub, dict):
        raise ValueError("hub config must be an object")
    pretty = json.dumps(hub, ensure_ascii=False, indent=2)
    if hub_start is not None:
        line_start = source.rfind("\n", 0, hub_key_start) + 1
        leading = source[line_start:hub_key_start]
        base_indent = leading if not leading.strip() else ""
        if "\n" in source[hub_start:hub_end]:
            lines = pretty.splitlines()
            replacement = lines[0] + "\n" + "\n".join(base_indent + line for line in lines[1:])
        else:
            replacement = json.dumps(hub, ensure_ascii=False, separators=(",", ": "))
        updated = source[:hub_start] + replacement + source[hub_end:]
    else:
        root_end = source.rfind("}")
        if root_end < 0:
            raise ValueError("invalid config.json object")
        top_indents = [line[:len(line) - len(line.lstrip())] for line in source.splitlines()
                       if line.lstrip().startswith('"') and ":" in line]
        indent = next((value for value in top_indents if value), "  ")
        before = source[:root_end].rstrip()
        comma = "," if any(key != "hub" for key in cfg) else ""
        addition = f'{comma}\n{indent}"hub": ' + pretty.replace("\n", "\n" + indent) + "\n"
        updated = before + addition + source[root_end:]
    atomic_write(path, updated)


def config_hub(cfg: dict) -> dict:
    hub = cfg.get("hub") or {}
    if not isinstance(hub, dict):
        raise ValueError("hub config must be an object")
    upload = hub.get("upload")
    if isinstance(upload, dict) and "agent_screens" in upload:
        upload.setdefault("orchestrator_screen", upload["agent_screens"])
        del upload["agent_screens"]
    return hub


def http_request(url: str, method="GET", body=None, key=None, timeout=10):
    """Make a protocol request without consulting proxy environment variables."""
    headers = {"X-Agent-Hub-Protocol": str(PROTOCOL_VERSION)}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as response:
            raw = response.read()
            status = response.status
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            err = json.loads(raw.decode("utf-8"))
            code = err.get("error", {}).get("code", "http_error")
            message = err.get("error", {}).get("message", "request failed")
        except (ValueError, AttributeError):
            code, message = "http_error", "request failed"
        error = DuplicateWorkspace if e.code == 409 and code == "duplicate_workspace" else HubError
        raise error(e.code, code, message) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise RuntimeError(f"backend request failed: {e}") from e
    if not raw:
        return status, None
    try:
        return status, json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise RuntimeError("backend returned invalid JSON") from e


def ping(url: str, key=None, timeout=10) -> dict:
    """Check the backend and validate its PingResponse."""
    _, response = http_request(url.rstrip("/") + "/api/v1/agent/ping", key=key, timeout=timeout)
    response = validate("PingResponse", response)
    if not response["min_protocol"] <= PROTOCOL_VERSION <= response["protocol"]:
        raise RuntimeError(f"Agent Hub protocol 2 is required; update agent-kit (server supports {response['protocol']})")
    return response


class HubClient:
    """Small typed client for the v2 connector routes."""

    def __init__(self, url: str, key: str, workspace_id: str, timeout=10):
        self.base = url.rstrip("/") + "/api/v1/agent"
        self.key, self.workspace_id, self.timeout = key, workspace_id, timeout
        self.workspace = self.base + "/workspaces/" + urllib.parse.quote(workspace_id, safe="")

    def call(self, suffix: str, method: str, def_name: str | None = None, body=None, timeout=None, query=None):
        if def_name:
            validate(def_name, body)
        url = self.base + suffix if suffix.startswith("/") else self.workspace + "/" + suffix
        if query:
            url += "?" + urllib.parse.urlencode(query)
        _, response = http_request(url, method, body, self.key, timeout or self.timeout)
        return response

    def hello(self, hello: dict) -> dict:
        response = self.call("/hello", "POST", "HelloRequest", hello)
        return validate("HelloResponse", response)

    def snapshot(self, body: dict) -> None:
        self.call("snapshot", "PUT", "Snapshot", body)

    def decisions(self, body: dict) -> None:
        self.call("decisions", "PUT", "DecisionsBatch", body)

    def events(self, body: dict) -> dict:
        return validate("EventsResponse", self.call("events", "POST", "EventsBatch", body))

    def documents(self, body: dict) -> None:
        self.call("documents", "PUT", "DocumentsBatch", body)

    def delete_document(self, path: str) -> None:
        self.call("documents", "DELETE", query={"path": path})

    def heartbeat(self) -> None:
        self.call("heartbeat", "POST")

    def commands(self, wait=25) -> list[dict]:
        response = self.call("commands", "GET", timeout=wait + 5, query={"wait": wait})
        return validate("CommandsResponse", response)["commands"]

    def ack_command(self, command_id: str, status: str, reason: str | None = None) -> None:
        body = validate("AckRequest", {"status": status, "reason": reason})
        self.call(f"commands/{urllib.parse.quote(command_id, safe='')}/ack", "POST", "AckRequest", body)

    def goodbye(self, session_id: str, reason: str) -> None:
        self.call("goodbye", "POST", "GoodbyeRequest", {"session_id": session_id, "reason": reason}, timeout=3)


def load_runs(ws: Path) -> list[dict]:
    """Read each valid run state in stable newest-first order."""
    runs = []
    for path in (ws / ".orchestrator" / "runs").glob("*" + "/state.json"):
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(state, dict) and state.get("run_id"):
            runs.append(state)
    ordered = sorted(runs, key=lambda state: str(state.get("created_at") or ""), reverse=True)
    inbox = [state for state in ordered if state.get("run_id") == "inbox"]
    return inbox[:1] + [state for state in ordered if state.get("run_id") != "inbox"][:199]


def _backend(kind: str, runner):
    return S.Hc(runner=runner) if kind == "hc" else S.Herdr(runner=runner)


def _backends(ws: Path, cfg: dict, runner) -> list:
    """Choose the connector backend, honoring the saved session before workspace config."""
    saved = kitstart.saved_session(ws).get("backend")
    configured = cfg.get("herdr", {}).get("backend", "auto")
    selected = saved if saved in ("hc", "legacy") else configured
    if selected in ("hc", "legacy"):
        return [_backend(selected, runner)]
    return [S.Hc(runner=runner), S.Herdr(runner=runner)]


def _backends_for_run(ws: Path, cfg: dict, runner, recorded: str | None) -> list:
    if recorded in ("hc", "legacy"):
        return [_backend(recorded, runner)]
    return [S.Hc(runner=runner), S.Herdr(runner=runner)]


def _herdr_record(name: str | None, runner=subprocess.run, backends=None) -> tuple[dict | None, str, object | None]:
    """Return the first known record, its hub state, and the backend that found it."""
    if not name:
        return None, "absent", None
    if backends is None:
        backends = [S.Hc(runner=runner), S.Herdr(runner=runner)]
    answered_absent = False
    for backend in backends:
        try:
            record, state = backend.agent_record(name)
        except (S.SchedulerError, OSError, subprocess.TimeoutExpired):
            record, state = None, "unknown"
        state = state if state in S.HUB_STATES else "unknown"
        if state not in ("absent", "unknown"):
            if not isinstance(record, dict):
                state = "unknown"
            else:
                record = dict(record)
                record["agent_status"] = state
                if not record.get("name"):
                    record["name"] = name
                return record, state, backend
        if state == "absent":
            answered_absent = True
    return None, "absent" if answered_absent else "unknown", None


def _record_target(record: dict | None, fallback: str | None = None) -> str | None:
    if not isinstance(record, dict):
        return fallback
    return record.get("name") or record.get("pane_id") or fallback


def _run_ticket(ws: Path, run_id: str | None) -> dict | None:
    if not isinstance(run_id, str):
        return None
    try:
        ticket_name = S.Store(ws).load(run_id).get("ticket")
    except Exception:
        return None
    if not isinstance(ticket_name, str):
        return None
    return next((ticket for ticket in S.ticket_records(ws) if ticket["name"] == ticket_name), None)


def _ticket_record(ws: Path, ticket: dict, cfg: dict,
                   runner=subprocess.run) -> tuple[dict | None, str, str | None, object | None]:
    name = ticket.get("name") if isinstance(ticket, dict) else None
    if not isinstance(name, str):
        return None, "absent", None, None
    backend = S.Hc(runner=runner)
    try:
        record, state = backend.agent_record(name)
    except (S.SchedulerError, OSError, subprocess.TimeoutExpired):
        record, state = None, "unknown"
        backend = None
    state = state if state in S.HUB_STATES else "unknown"
    if record is not None and not isinstance(record, dict):
        record = None
        if state not in ("absent", "unknown"):
            state = "unknown"
    if isinstance(record, dict):
        record = dict(record)
        record["agent_status"] = state
        if not record.get("name"):
            record["name"] = name
        cwd = record.get("cwd")
        try:
            same_workspace = not isinstance(cwd, str) or Path(cwd).resolve() == Path(ws).resolve()
        except (OSError, ValueError, RuntimeError):
            same_workspace = False
        if not same_workspace:
            return None, "absent", name, backend
    return record, state, _record_target(record, name), backend


def _herdr_record_for_workspace(name: str, workspace: Path, kind: str,
                                runner=subprocess.run, backends=None) -> tuple[dict | None, str, str, object | None]:
    """Find a named orchestrator, then an unnamed matching agent in this workspace."""
    if backends is None:
        backends = _backends(workspace, {}, runner)
    record, state, backend = _herdr_record(name, runner, backends)
    if state != "absent":
        return record, state, _record_target(record, name), backend
    workspace_tickets = S.ticket_records(workspace)
    ticket_names = {ticket["name"] for ticket in workspace_tickets}
    terminal = _recorded_terminal(workspace)
    if terminal:  # the hc terminal the orchestrator's own SessionStart hook recorded
        record, terminal_state, backend = _herdr_record(terminal, runner, backends)
        is_ticket_terminal = any(ticket.get("terminal") == terminal for ticket in workspace_tickets)
        # A ticket's saved terminal can be missing or stale, so a readable name decides on its own.
        is_ticket_record = (record.get("name") in ticket_names if isinstance(record, dict)
                            else is_ticket_terminal)
        if terminal_state != "absent" and not is_ticket_record:
            return record, terminal_state, _record_target(record, terminal), backend
    expected_cwd = str(workspace.resolve())
    matches = []
    for backend in backends:
        try:
            agents = backend.agent_list()
        except (S.SchedulerError, OSError, subprocess.TimeoutExpired):
            agents = None
        if not isinstance(agents, list):
            continue
        for agent in agents:
            if not isinstance(agent, dict) or agent.get("kind") != kind:
                continue
            if agent.get("name") in ticket_names:
                continue
            cwd = agent.get("cwd")
            if not isinstance(cwd, str):
                continue
            try:
                if str(Path(cwd).resolve()) != expected_cwd:
                    continue
            except (OSError, ValueError):
                continue
            target = _record_target(agent)
            if not target:
                continue
            agent = dict(agent)
            agent_state = agent.get("agent_status")
            agent_state = agent_state if agent_state in S.HUB_STATES else "unknown"
            agent["agent_status"] = agent_state
            matches.append((agent, agent_state, target, backend))
    if len(matches) == 1:
        return matches[0]
    if matches:  # several chats in this folder and none recorded: never type into the wrong one
        return None, "unknown", name, None
    return None, state, name, None


def _recorded_terminal(workspace: Path) -> str | None:
    """The hc terminal saved by scripts/record-session.py from inside the orchestrator chat."""
    try:
        terminal = json.loads((workspace / ".orchestrator" / "orchestrator.json").read_text()).get("terminal")
    except (OSError, ValueError, AttributeError):
        return None
    return terminal if isinstance(terminal, str) and terminal else None


def _legacy_run(state: dict) -> dict:
    """Copy and normalize the fields whose pre-v2 shapes are known to be common."""
    normalized = dict(state)
    run_id = normalized.get("run_id")
    if not isinstance(normalized.get("title"), str) or not normalized.get("title"):
        normalized["title"] = run_id
    if not isinstance(normalized.get("goal"), str) or not normalized.get("goal"):
        normalized["goal"] = f"Legacy run {run_id}"

    raw_tasks = normalized.get("tasks") or {}
    if not isinstance(raw_tasks, dict):
        return normalized
    mapping = {}
    for index, (key, raw_task) in enumerate(raw_tasks.items(), 1):
        if not isinstance(raw_task, dict):
            continue
        old_id = raw_task.get("id", key)
        new_id = old_id if isinstance(old_id, str) and re.fullmatch(r"T[1-9][0-9]{0,2}", old_id) else f"T{index}"
        mapping[old_id] = new_id
        mapping[key] = new_id
    task_items = []
    for index, (key, raw_task) in enumerate(raw_tasks.items(), 1):
        if not isinstance(raw_task, dict):
            task_items.append((key, raw_task))
            continue
        old_id = raw_task.get("id", key)
        new_id = mapping[old_id]
        task = dict(raw_task)
        task["id"] = new_id
        task["depends_on"] = [mapping.get(item, item) for item in task.get("depends_on", [])]
        title = task.get("title")
        title = title if isinstance(title, str) else ""
        if len(title) > 60:
            title = title[:59] + "…"
        task["title"] = title
        summary = task.get("summary")
        if not isinstance(summary, str) or len(summary.strip()) < 20:
            summary = f"(legacy task) {title}".ljust(20)
        task["summary"] = summary[:300]
        task_items.append((new_id, task))
    normalized["tasks"] = dict(task_items)

    decisions = normalized.get("decisions") or {}
    if isinstance(decisions, dict):
        normalized_decisions = {}
        for decision_id, raw_decision in decisions.items():
            if isinstance(raw_decision, dict):
                decision = dict(raw_decision)
                if decision.get("task") is not None:
                    decision["task"] = mapping.get(decision["task"], decision["task"])
                normalized_decisions[decision_id] = decision
            else:
                normalized_decisions[decision_id] = raw_decision
        normalized["decisions"] = normalized_decisions
    return normalized


def _snapshot_runs(states: list[dict], ws: Path, cfg: dict) -> tuple[list[dict], list[dict]]:
    """Normalize legacy run fields and omit invalid runs without failing their neighbors."""
    valid_states, snapshots = [], []
    for state in states:
        run_id = state.get("run_id") if isinstance(state, dict) else None
        try:
            normalized = _legacy_run(state)
            snapshot = _run_snapshot(normalized, ws, cfg)
            validate("Run", snapshot)
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            if run_id not in LEGACY_RUN_LOGGED:
                LEGACY_RUN_LOGGED.add(run_id)
                log_action(ws, f"skipping invalid run {run_id}: {error}")
            continue
        valid_states.append(normalized)
        snapshots.append(snapshot)
    return valid_states, snapshots


def _screen(name: str | None, lines: int, runner=subprocess.run, backend=None):
    if not name or backend is None:
        return None
    limit = min(max(lines, 1), 200)
    try:
        output = backend.agent_read(name, limit)
    except (S.SchedulerError, FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return None
    if output is None:
        return None
    # Scrub the joined text so multi-line secrets (PEM blocks) are still matched.
    return scrub("\n".join(output)).splitlines()[-limit:]


def _newest_worker_since(state: dict, slot: str, worker: dict) -> str | None:
    for event in reversed(state.get("events", [])):
        if event.get("kind") == "worker" and event.get("worker") == slot:
            return event.get("at")
    return worker.get("session_started_at")


def _run_snapshot(state: dict, ws: Path, cfg: dict) -> dict:
    run_id = state["run_id"]
    tasks = []
    for task in sorted((state.get("tasks") or {}).values(), key=lambda item: item.get("id", "")):
        tasks.append({
            "id": task.get("id", ""), "title": task.get("title", ""),
            "summary": task.get("summary"), "status": task.get("status", "PENDING"),
            "worker": task.get("worker"), "depends_on": task.get("depends_on", []),
            "major_repairs": task.get("major_repairs", 0),
            "max_repairs": cfg.get("limits", {}).get("max_major_repairs", 2),
            "known_issues": task.get("known_issues")
        })
    verification = state.get("verify") or {}
    code = verification.get("exit_code")
    gate_status = "PASS" if code == 0 else "FAIL" if code is not None else None
    problems = []
    decisions = state.get("decisions") or {}
    events = state.get("events", [])
    for task in (state.get("tasks") or {}).values():
        if task.get("status") not in ("BLOCKED", "FIX_REQUIRED"):
            continue
        last = next((event for event in reversed(events)
                     if event.get("kind") == "task" and event.get("task") == task.get("id")), {})
        did = next((decision_id for decision_id, decision in decisions.items()
                    if decision.get("task") == task.get("id") and decision.get("status") == "PENDING"), None)
        problems.append({"task_id": task.get("id"), "type": task.get("status"),
                         "since": last.get("at"), "decision_id": did,
                         "note": str(task.get("status_reason") or last.get("reason") or "")[:1000]})
    if state.get("status") in ("BLOCKED", "FAILED") and state.get("close_reason"):
        closed = next((event for event in reversed(events) if event.get("kind") == "run_closed"), {})
        problems.append({"task_id": None, "type": state["status"], "since": closed.get("at"),
                         "decision_id": None, "note": str(state["close_reason"])[:1000]})
    finish = state.get("finish")
    if isinstance(finish, dict) and finish.get("decision") and finish.get("choice") and finish.get("at"):
        finish = {"decision_id": finish.get("decision"), "choice": finish["choice"],
                  "result": str(finish.get("result", ""))[:1000], "branch": finish.get("branch"),
                  "pushed": finish.get("pushed"), "at": finish["at"]}
    else:
        finish = None
    report = ws / ".orchestrator" / "runs" / run_id / "final-report.md"
    return {
        "run_id": run_id, "title": state.get("title"), "goal": state.get("goal"),
        "status": state.get("status", "RUNNING"), "created_at": state.get("created_at"),
        "base_branch": state.get("base_branch"), "integration_branch": state.get("integration_branch", ""),
        "gate": {"status": gate_status, "at": verification.get("at")}, "tasks": tasks,
        "problems": problems[:50], "report_path": relative_path(ws, report) if report.is_file() else None,
        "finish": finish
    }


def _scout_snapshot(state: dict | None) -> dict | None:
    if not state:
        return None
    research = state.get("research") or {}
    readiness = (research.get("readiness") or [])
    latest_readiness = readiness[-1].get("status") if readiness else None
    rounds = []
    for item in research.get("rounds", []):
        rounds.append({"n": item.get("round", item.get("n", 0)), "questions": item.get("questions", []),
                       "evidence_path": item.get("evidence_path"),
                       "at": item.get("recorded_at", item.get("at"))})
    return {"run_id": state["run_id"], "rounds_used": research.get("scout_rounds_used", len(rounds)),
            "max_rounds": research.get("max_scout_rounds", 3), "readiness": latest_readiness, "rounds": rounds}


def make_snapshot(ws: Path, cfg: dict, session_id: str, runner=subprocess.run, prepared_runs=None) -> dict:
    """Build the protocol snapshot from run state, config and best-effort Herdr observations."""
    ws = ws.resolve()
    repo = S.project_root_for(ws, cfg)
    repo_name = repo.name
    orch = cfg.get("orchestrator", {})
    orch_name = kitstart.agent_name(repo_name)
    backends = _backends(ws, cfg, runner)
    orch_record, orch_state, orch_target, orch_backend = _herdr_record_for_workspace(
        orch_name, ws, orch.get("kind", "claude"), runner, backends)
    upload = config_hub(cfg).get("upload", {})
    screen_on = bool(upload.get("orchestrator_screen", True))
    screen_lines = config_hub(cfg).get("screen_lines", 40)
    orch_screen = _screen(orch_target, screen_lines, runner, orch_backend) if screen_on else None
    orch_session = ((orch_record or {}).get("agent_session") or {}).get("value")
    if not orch_session:
        orch_session = kitstart.saved_session(ws).get("session_id")
    runs, run_snapshots = prepared_runs or _snapshot_runs(load_runs(ws), ws, cfg)
    visible_runs = [state for state in runs if state.get("run_id") != "inbox"]
    visible_snapshots = [snapshot for snapshot in run_snapshots if snapshot.get("run_id") != "inbox"]
    newest = visible_runs[0] if visible_runs else None
    worker_states = (newest or {}).get("workers") or {}
    worker_backends = _backends_for_run(ws, cfg, runner, (newest or {}).get("herdr_backend"))
    worker_items = []
    for slot in cfg.get("pool", {}).get("slots", []):
        worker = worker_states.get(slot, {})
        agent_name = worker.get("agent_name")
        record, herdr_state, _ = _herdr_record(agent_name, runner, worker_backends)
        worker_items.append({
            "slot": slot, "status": worker.get("status", "IDLE"),
            "status_reason": str(worker.get("status_reason") or "")[:500] or None,
            "run_id": newest.get("run_id") if newest and (worker.get("status") == "BUSY" or worker.get("task")) else None,
            "task_id": worker.get("task"), "agent_name": agent_name,
            "kind": cfg.get("worker", {}).get("kind", "codex"),
            "model": cfg.get("worker", {}).get("model", ""),
            "effort": cfg.get("worker", {}).get("reasoning_effort"),
            "herdr_state": herdr_state, "since": _newest_worker_since(newest, slot, worker) if newest else None
        })
    newest_activity = max((event.get("at") for state in visible_runs for event in state.get("events", [])
                           if isinstance(event.get("at"), str)), default=None)
    snapshot = {
        "protocol": PROTOCOL_VERSION, "workspace_id": config_hub(cfg).get("workspace_id"),
        "session_id": session_id, "taken_at": now(),
        "kit_version": kit_version(ws),
        "orchestrator": {"name": orch_name, "kind": orch.get("kind", "claude"), "model": orch.get("model", ""),
                         "effort": orch.get("effort"), "herdr_state": orch_state,
                         "session_id": orch_session, "screen": orch_screen},
        "workers": worker_items, "scout": _scout_snapshot(newest),
        "runs": visible_snapshots,
        "orchestrator_last_activity_at": newest_activity
    }
    snapshot = scrub(snapshot)
    return trim_snapshot(snapshot)


def kit_version(ws: Path) -> str | None:
    try:
        value = (ws / ".agent-system" / "VERSION").read_text().splitlines()[0].strip()
        return value[:64] or None
    except (OSError, IndexError):
        return os.environ.get("AGENT_HUB_KIT_VERSION")


def trim_snapshot(snapshot: dict) -> dict:
    """Enforce the protocol's cap by removing screens, then the oldest runs."""
    def size():
        return len(canonical_bytes(snapshot))
    if size() > MAX_SNAPSHOT_BYTES:
        snapshot["orchestrator"]["screen"] = None
    while size() > MAX_SNAPSHOT_BYTES and snapshot["runs"]:
        snapshot["runs"].pop()
    if size() > MAX_SNAPSHOT_BYTES:
        raise ValueError("snapshot exceeds 256 KB after dropping screens and oldest runs")
    return validate("Snapshot", snapshot)


def _decision_followup(value):
    if not value:
        return None
    return {"when": value.get("when", []), "question": value.get("question", ""),
            "options": [{"key": option.get("key", ""), "label": option.get("label", ""),
                         "value": option.get("value"), "input": bool(option.get("input", False))}
                        for option in value.get("options", [])],
            "validate": value.get("validate")}


def make_decisions(runs: list[dict]) -> list[dict]:
    """Map every run's scheduler decisions to the backend Decision definition."""
    result = []
    for state in runs:
        run_id = state.get("run_id")
        tasks = state.get("tasks") or {}
        for decision_id, item in sorted((state.get("decisions") or {}).items()):
            expiry = S.expires_at(item)
            task_id = item.get("task")
            worker = (tasks.get(task_id) or {}).get("worker") if task_id else None
            agent = worker if isinstance(worker, str) and re.fullmatch(r"worker-[0-9]{1,2}", worker) else "orchestrator"
            answer = item.get("answer")
            if answer is not None:
                answer = {"choice": answer.get("choice", ""), "label": answer.get("label", ""),
                          "note": answer.get("note", ""), "channel": answer.get("channel", "chat"),
                          "by": answer.get("by", "user"), "at": answer.get("at", item.get("created_at")),
                          "quote": answer.get("quote"), "followup": answer.get("followup")}
            decision = {
                "run_id": run_id, "decision_id": decision_id, "kind": item.get("kind", "question"),
                "task_id": task_id, "agent": agent, "title": item.get("title", ""),
                "question": item.get("question", ""),
                "options": [{"key": option.get("key", ""), "label": option.get("label", ""),
                             "consequence": option.get("consequence")}
                            for option in item.get("options", [])],
                "recommend": item.get("recommend"), "followup": _decision_followup(item.get("followup")),
                "local_status": item.get("status", "PENDING"), "answer": answer,
                "consumed_by": item.get("consumed_by"), "opened_at": item.get("created_at"),
                "expires_at": expiry.isoformat(timespec="seconds") if expiry else None,
                "cancel_reason": item.get("cancel_reason"),
                "evidence": [{"code": evidence.get("code", ""), "note": evidence.get("note", ""),
                              "bad": bool(evidence.get("bad", False))}
                             for evidence in item.get("evidence", [])],
                "note": item.get("note"),
                "approval": (None if item.get("approval") is None else {
                    "command": item["approval"].get("command", ""),
                    "cwd": item["approval"].get("cwd"), "why": item["approval"].get("why", [])})
            }
            result.append(scrub(decision))
    return result


def make_events(runs: list[dict], cursors: dict) -> list[dict]:
    """Convert numbered scheduler events to protocol batches after each backend cursor."""
    result = []
    for state in runs:
        run_id = state.get("run_id")
        cursor = cursors.get(run_id, 0)
        events = []
        for event in state.get("events", []):
            n = event.get("n")
            if not isinstance(n, int) or n <= cursor:
                continue
            events.append({"n": n, "at": event.get("at"), "kind": event.get("kind", ""),
                           "data": {key: value for key, value in event.items() if key not in ("n", "at", "kind")}})
        for start in range(0, len(events), 200):
            result.append(validate("EventsBatch", scrub({"run_id": run_id, "events": events[start:start + 200]})))
    return result


def relative_path(ws: Path, path: Path) -> str:
    return path.resolve().relative_to(ws.resolve()).as_posix()


def secret_path(path: str) -> bool:
    return any(fnmatch.fnmatch(part, pattern) for part in Path(path).parts for pattern in S.SECRET_PATTERNS)


def published_manifest_path(ws: Path) -> Path:
    return ws / ".orchestrator" / "published.json"


def publication_kind(path: str) -> str:
    if re.fullmatch(r"plans/[^/]+/plan\.md", path):
        return "plan"
    if re.fullmatch(r"plans/reports/review-[^/]+\.md", path):
        return "review"
    return "other"


def _publication_path(ws: Path, raw: str) -> tuple[str, Path] | None:
    if not isinstance(raw, str) or not raw:
        return None
    candidate = Path(raw)
    if candidate.is_absolute():
        try:
            candidate = candidate.resolve().relative_to(ws.resolve())
        except (OSError, ValueError):
            return None
    raw_path = candidate.as_posix()
    path = safe_document_path(ws, raw_path)
    if path is None or secret_path(relative_path(ws, path)) or path.suffix not in (".md", ".txt", ".diff"):
        return None
    return relative_path(ws, path), path


def load_published(ws: Path) -> list[dict]:
    try:
        entries = json.loads(published_manifest_path(ws).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        return []
    if not isinstance(entries, list):
        return []
    kinds = {"final_report", "final_diff", "decision", "research", "plan", "review", "other"}
    return [entry for entry in entries if isinstance(entry, dict) and isinstance(entry.get("path"), str)
            and entry.get("kind") in kinds and (entry.get("run_id") is None or isinstance(entry.get("run_id"), str))
            and (entry.get("title") is None or isinstance(entry.get("title"), str))]


def publish_document(ws: Path, raw: str, run_id: str | None = None,
                     title: str | None = None) -> dict:
    target = _publication_path(ws, raw)
    if target is None:
        raise ValueError("publish path must be a non-secret .md, .txt or .diff file inside the workspace")
    path_text, path = target
    if not path.is_file():
        raise ValueError("publish path must name an existing file")
    if path.stat().st_size > MAX_PUBLISHED_BYTES:
        raise ValueError("published files must be 512 KB or smaller")
    entry = {"path": path_text, "run_id": run_id,
             "title": scrub(title.strip())[:300] if isinstance(title, str) and title.strip() else Path(path_text).name,
             "kind": publication_kind(path_text)}
    entries = [item for item in load_published(ws) if item.get("path") != path_text]
    entries.append(entry)
    atomic_write(published_manifest_path(ws), json.dumps(entries, ensure_ascii=False, indent=2) + "\n")
    return entry


def unpublish_document(ws: Path, raw: str) -> bool:
    target = _publication_path(ws, raw)
    if target is None:
        raise ValueError("unpublish path must be a non-secret .md, .txt or .diff file inside the workspace")
    path_text, _ = target
    manifest = published_manifest_path(ws)
    entries = load_published(ws)
    kept = [item for item in entries if item.get("path") != path_text]
    if len(kept) == len(entries):
        return False
    atomic_write(manifest, json.dumps(kept, ensure_ascii=False, indent=2) + "\n")
    return True


def safe_document_path(ws: Path, raw: str) -> Path | None:
    """Resolve a workspace-relative document and reject secrets or paths outside the workspace."""
    if not isinstance(raw, str) or not raw or Path(raw).is_absolute() or secret_path(raw):
        return None
    try:
        path = (ws / raw).resolve()
        path.relative_to(ws.resolve())
        return path
    except (OSError, ValueError):
        return None


def document_refs(ws: Path, runs: list[dict]) -> dict[str, tuple[str | None, str]]:
    """Collect allowed document paths with their run and protocol kind."""
    refs = {}
    for state in runs:
        run_id = state.get("run_id")
        run_dir = f".orchestrator/runs/{run_id}"
        refs[f"{run_dir}/final-report.md"] = (run_id, "final_report")
        refs[f"{run_dir}/final.diff"] = (run_id, "final_diff")
        for decision_id in (state.get("decisions") or {}):
            refs.setdefault(f"{run_dir}/decisions/{decision_id}.md", (run_id, "decision"))
        for item in (state.get("research") or {}).get("rounds", []):
            evidence = item.get("evidence_path")
            if evidence:
                refs.setdefault(evidence, (run_id, "research"))
        plan_path = state.get("plan_path")
        if plan_path:
            refs.setdefault(plan_path, (run_id, "plan"))
        for task in (state.get("tasks") or {}).values():
            for review in task.get("reviews", []):
                report_path = review.get("report_path")
                if report_path:
                    refs.setdefault(report_path, (run_id, "review"))
    for entry in load_published(ws):
        raw_path, run_id, kind = entry.get("path"), entry.get("run_id"), entry.get("kind")
        if isinstance(raw_path, str) and isinstance(kind, str):
            refs.setdefault(raw_path, (run_id if isinstance(run_id, str) else None, kind))
    return refs


def managed_document_kind(path: str) -> str | None:
    """Infer a managed document kind from its stable workspace-relative path."""
    if re.fullmatch(r"\.orchestrator/runs/[^/]+/final-report\.md", path):
        return "final_report"
    if re.fullmatch(r"\.orchestrator/runs/[^/]+/final\.diff", path):
        return "final_diff"
    if re.fullmatch(r"\.orchestrator/runs/[^/]+/decisions/D[0-9]{1,4}\.md", path):
        return "decision"
    if "/research/" in path:
        return "research"
    kind = publication_kind(path)
    return kind if kind != "other" else None


def _truncate(content: str, original_bytes: int) -> tuple[str, bool]:
    encoded = content.encode("utf-8")
    if len(encoded) <= MAX_DOCUMENT_BYTES:
        return content, False
    marker = f"\n… truncated: full file on your computer ({original_bytes} bytes)\n"
    room = MAX_DOCUMENT_BYTES - len(marker.encode("utf-8"))
    return encoded[:room].decode("utf-8", errors="ignore") + marker, True


def make_document(ws: Path, raw_path: str, run_id: str | None, kind: str,
                  title_override: str | None = None) -> dict | None:
    path = safe_document_path(ws, raw_path)
    if path is None or scrub(Path(raw_path).as_posix()) != Path(raw_path).as_posix():
        return None
    try:
        original = path.read_bytes()
    except OSError:
        return None
    text = scrub(original.decode("utf-8", errors="replace"))
    content, truncated = _truncate(text, len(original))
    encoded = content.encode("utf-8")
    heading = next((match.group(1).strip() for line in content.splitlines()
                    if (match := re.match(r"^\s{0,3}#\s+(.+?)\s*#*\s*$", line))), None)
    title = scrub(title_override or heading or Path(raw_path).name)
    fmt = "diff" if path.suffix == ".diff" else "markdown" if path.suffix == ".md" else "text"
    doc = {"path": Path(raw_path).as_posix(), "run_id": run_id, "kind": kind, "title": title[:300],
           "format": fmt, "sha256": digest(encoded), "bytes": len(encoded), "truncated": truncated,
           "content": content}
    return validate("Document", doc)


def document_batches(documents: list[dict]) -> list[dict]:
    batches, current = [], []
    for doc in documents:
        trial = {"documents": current + [doc]}
        if current and (len(current) >= 50 or len(canonical_bytes(trial)) > MAX_BATCH_BYTES):
            batches.append(validate("DocumentsBatch", {"documents": current}))
            current = []
        current.append(doc)
    if current:
        batches.append(validate("DocumentsBatch", {"documents": current}))
    return batches


def make_documents(ws: Path, runs: list[dict], cfg: dict, document_hashes: dict | None = None):
    """Build changed, safe documents, batches and disappeared paths."""
    upload = config_hub(cfg).get("upload", {})
    refs = document_refs(ws, runs)
    published_entries = {item["path"]: item for item in load_published(ws)}
    remote = document_hashes or {}
    docs, deleted = [], []
    for raw_path, (run_id, kind) in sorted(refs.items()):
        enabled = kind == "final_report" or (kind == "final_diff" and upload.get("diffs", True)) or \
            (kind not in ("final_report", "final_diff") and upload.get("documents", True))
        if not enabled or secret_path(raw_path):
            continue
        path = safe_document_path(ws, raw_path)
        if path is None:
            continue
        if path.exists():
            if raw_path in published_entries and path.stat().st_size > MAX_PUBLISHED_BYTES:
                if raw_path in remote:
                    deleted.append(raw_path)
                continue
            entry = published_entries.get(raw_path, {})
            title = entry.get("title") if isinstance(entry.get("title"), str) else None
            doc = make_document(ws, raw_path, run_id, kind, title)
            if doc and remote.get(raw_path) != doc["sha256"]:
                docs.append(doc)
        elif raw_path in remote:
            deleted.append(raw_path)
    for raw_path in remote:
        if raw_path in refs or raw_path in deleted or secret_path(raw_path):
            continue
        if raw_path.startswith("gen-tasks/") and raw_path.endswith(".md"):
            deleted.append(raw_path)
            continue
        kind = managed_document_kind(raw_path)
        eligible = (kind is not None or Path(raw_path).suffix in (".md", ".txt", ".diff"))
        path = safe_document_path(ws, raw_path)
        if eligible and path is not None:
            deleted.append(raw_path)
    return docs, document_batches(docs), deleted, refs


def make_hello(ws: Path, cfg: dict, session_id: str) -> dict:
    hub = config_hub(cfg)
    workspace_id = hub.get("workspace_id")
    if not isinstance(workspace_id, str):
        raise ValueError("hub.workspace_id is missing; run `agentctl enable` first")
    repo = S.project_root_for(ws, cfg)
    upload = hub.get("upload") or {}
    hello = {"protocol": PROTOCOL_VERSION, "workspace_id": workspace_id, "session_id": session_id,
             "name": repo.name[:128], "path": str(ws.resolve())[:1024], "kit_version": kit_version(ws),
             "connector_version": CONNECTOR_VERSION,
             "upload": {"documents": bool(upload.get("documents", True)),
                        "diffs": bool(upload.get("diffs", True)),
                        "orchestrator_screen": bool(upload.get("orchestrator_screen", True))}}
    return validate("HelloRequest", scrub(hello))


def build_sync(ws: Path, cfg: dict, session_id: str | None = None, runner=subprocess.run,
               remote: dict | None = None) -> dict:
    """Build and validate the hello, snapshot, decisions, events and document batches."""
    ws, remote = ws.resolve(), remote or {}
    session_id = session_id or new_id("ses_")
    runs, run_snapshots = _snapshot_runs(load_runs(ws), ws, cfg)
    hello = make_hello(ws, cfg, session_id)
    snapshot = make_snapshot(ws, cfg, session_id, runner, (runs, run_snapshots))
    snapshot_hash = snapshot_digest(snapshot)
    decisions = [decision for decision in make_decisions(runs)
                 if remote.get("decision_hashes", {}).get(f"{decision['run_id']}/{decision['decision_id']}")
                 != digest(canonical_bytes(decision))]
    decision_batches = [validate("DecisionsBatch", {"decisions": decisions[i:i + 200]})
                        for i in range(0, len(decisions), 200)]
    events = make_events(runs, remote.get("event_cursors", {}))
    docs, documents, deleted, refs = make_documents(ws, runs, cfg, remote.get("document_hashes", {}))
    if remote.get("snapshot_hash") == snapshot_hash:
        snapshot = None
    return {"hello": hello, "snapshot": snapshot, "snapshot_hash": snapshot_hash,
            "decisions": decision_batches, "events": events, "documents": documents,
            "document_items": docs, "deleted_documents": deleted, "document_refs": refs}


def apply_sync(client: HubClient, data: dict, remote: dict) -> tuple[dict, bool]:
    """Send changed protocol data and update the local view of backend cursors/hashes."""
    sent = False
    if data["snapshot"] is not None:
        client.snapshot(data["snapshot"])
        remote["snapshot_hash"] = data["snapshot_hash"]
        sent = True
    for batch in data["decisions"]:
        client.decisions(batch)
        for decision in batch["decisions"]:
            remote.setdefault("decision_hashes", {})[f"{decision['run_id']}/{decision['decision_id']}"] = \
                digest(canonical_bytes(decision))
        sent = True
    for batch in data["events"]:
        response = client.events(batch)
        remote.setdefault("event_cursors", {})[batch["run_id"]] = response["cursor"]
        sent = True
    for batch in data["documents"]:
        client.documents(batch)
        for doc in batch["documents"]:
            remote.setdefault("document_hashes", {})[doc["path"]] = doc["sha256"]
        sent = True
    for path in data["deleted_documents"]:
        client.delete_document(path)
        remote.setdefault("document_hashes", {}).pop(path, None)
        sent = True
    return remote, sent


def print_dry_run(ws: Path, cfg: dict, as_json=False, runner=subprocess.run) -> int:
    data = build_sync(ws, cfg, runner=runner)
    output = {key: data[key] for key in ("hello", "snapshot", "decisions", "events", "documents")}
    if as_json:
        print(json.dumps(output, ensure_ascii=False))
    else:
        print("Agent Hub dry run")
        print(f"workspace: {output['hello']['workspace_id']}")
        print(f"snapshot: {'unchanged' if output['snapshot'] is None else 'ready'}")
        print(f"decisions: {sum(len(batch['decisions']) for batch in output['decisions'])}")
        print(f"events: {sum(len(batch['events']) for batch in output['events'])}")
        print(f"documents: {sum(len(batch['documents']) for batch in output['documents'])}")
    return 0


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def process_command(pid: int, runner=subprocess.run) -> str | None:
    if sys.platform.startswith("linux"):
        try:
            command = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(
                "utf-8", errors="replace").strip()
        except OSError:
            return None
        return command or None
    try:
        result = runner(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True,
                        check=False)
    except OSError:
        return None
    if result.returncode != 0:
        return None
    command = result.stdout.strip()
    return command or None


def process_cwd(pid: int) -> Path | None:
    if not sys.platform.startswith("linux"):
        return None
    try:
        return Path(os.readlink(f"/proc/{pid}/cwd")).resolve()
    except OSError:
        return None


def connector_alive(pid: int, ws: Path) -> bool:
    if not pid_alive(pid):
        return False
    command = process_command(pid)
    if command is None:
        return True
    if "agentctl" not in command or "watch" not in command:
        return False
    ws = ws.resolve()
    # The workspace's own script path, or (kit copy started with cwd=ws) the exact working folder;
    # a bare `str(ws) in command` would also match a sibling folder such as `<ws>-2`.
    return str(ws / ".agent-system" / "agentctl.py") in command or process_cwd(pid) == ws


def backend_alive(pid: int) -> bool:
    if not pid_alive(pid):
        return False
    command = process_command(pid)
    if command is None:
        return True
    executable = Path(command.split(maxsplit=1)[0]).name
    return executable in {"node", "nodejs"} and "cli.ts" in command and "serve" in command


def write_hint(ws: Path, online: bool) -> None:
    atomic_write(ws / ".orchestrator" / "hub.json", json.dumps(
        {"connector_pid": os.getpid(), "backend": "online" if online else "offline", "heartbeat_at": now()},
        separators=(",", ":")) + "\n")


def log_action(ws: Path, message: str) -> None:
    """Append one redacted log line and rotate the current file at about 1 MB."""
    path = ws / ".orchestrator" / "hub-connector.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > 1024 * 1024:
        old = path.with_name(path.name + ".1")
        try:
            old.unlink()
        except FileNotFoundError:
            pass
        os.replace(path, old)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(f"{now()} {scrub(message).replace(chr(10), ' ')[:1000]}\n")


def _state_mtimes(ws: Path) -> tuple:
    result = []
    for path in sorted((ws / ".orchestrator" / "runs").glob("*/state.json")):
        try:
            result.append((str(path), path.stat().st_mtime_ns))
        except OSError:
            continue
    return tuple(result)


def _orchestrator_alive(name: str, runner=subprocess.run, workspace: Path | None = None,
                        kind: str = "claude", cfg: dict | None = None) -> bool:
    if workspace is not None:
        cfg = cfg or {}
        _, state, _, _ = _herdr_record_for_workspace(
            name, workspace, kind, runner, _backends(workspace, cfg, runner))
    else:
        _, state, _ = _herdr_record(name, runner)
    return state not in ("absent", "unknown")


def _load_hub_log(ws: Path) -> dict[str, dict]:
    records = {}
    try:
        lines = (ws / ".orchestrator" / "hub-log.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return records
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        command_id = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(command_id, str):
            continue
        if "type" in entry:
            records[command_id] = entry
        elif command_id in records:
            records[command_id].update({key: entry[key] for key in ("status", "reason") if key in entry})
    return records


def _append_hub_log(ws: Path, command: dict, records: dict[str, dict]) -> None:
    entry = {"id": command["id"], "type": command["type"], "by": scrub(command["by"]),
             "body": scrub(command["body"]), "at": now()}
    path = ws / ".orchestrator" / "hub-log.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    records[entry["id"]] = {**entry, "status": "DELIVERED"}


def _update_hub_log(ws: Path, command_id: str, status: str, reason: str | None,
                    records: dict[str, dict]) -> None:
    event = {"id": command_id, "status": status}
    if reason:
        event["reason"] = scrub(reason)
    path = ws / ".orchestrator" / "hub-log.jsonl"
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    records[command_id].update(event)


def _short_reason(error) -> str:
    message = scrub(str(error)).replace("\n", " ").strip()
    return (message or "command delivery failed")[:300]


def _deliverable(state: str, backend) -> bool:
    return state in READY_STATES or (getattr(backend, "backend", None) == "hc" and state == "working")


def _send_notice(backend, target: str, state: str, text: str, cfg: dict) -> None:
    if state in READY_STATES:
        backend.agent_prompt(target, text, cfg["herdr"]["prompt_ack_timeout_ms"])
        return
    try:
        process = backend.runner([backend.binary, "send", target, text], capture_output=True,
                                 text=True, shell=False, timeout=5)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise S.SchedulerError(f"hc send failed: {_short_reason(error)}") from error
    if not process or process.returncode != 0:
        detail = (process.stderr or process.stdout).strip() if process else "hc unavailable"
        raise S.SchedulerError(f"hc send failed: {detail}")


def _notice_target(ws: Path, name: str, text: str, cfg: dict, runner=subprocess.run,
                   run_id: str | None = None, route_to_ticket: bool = False,
                   answer: bool = True) -> tuple[str, dict | None, str, str, object | None]:
    if route_to_ticket and isinstance(run_id, str):
        ticket = _run_ticket(ws, run_id)
        if ticket is not None:
            record, state, target, backend = _ticket_record(ws, ticket, cfg, runner)
            if state != "absent":
                return text, record, state, target or ticket["name"], backend
            reference = ticket.get("key") if isinstance(ticket.get("key"), str) and ticket.get("key") else ticket["name"]
            saved = "the answer is saved" if answer else "the message was not delivered there"
            text = (f"{text} The chat of ticket {reference} is closed; {saved}. Open it with: "
                    f"agent-kit ticket open {reference}. Don't carry it out here.")
    record, state, target, backend = _herdr_record_for_workspace(
        name, ws, cfg.get("orchestrator", {}).get("kind", "claude"), runner, _backends(ws, cfg, runner))
    return text, record, state, target, backend


def _type_hub_notice(ws: Path, name: str, text: str, cfg: dict,
                     runner=subprocess.run, run_id: str | None = None,
                     route_to_ticket: bool = False, answer: bool = True) -> tuple[bool, str | None]:
    text, _, state, target, backend = _notice_target(
        ws, name, text, cfg, runner, run_id, route_to_ticket, answer)
    if not _deliverable(state, backend):
        return False, HUB_HELD_REASON
    _send_notice(backend, target, state, scrub(text), cfg)
    return True, None


def _new_delivery_schedule(item_id: str, notice: str, started_at: float, **fields) -> dict:
    return {"id": item_id, "notice": notice, "started_at": started_at,
            "next_at": started_at + HUB_RETRY_DELAYS[0], "retries": 0, **fields}


def _advance_delivery_schedule(item: dict) -> None:
    item["retries"] += 1
    delay = (HUB_RETRY_DELAYS[item["retries"]] if item["retries"] < len(HUB_RETRY_DELAYS)
             else HUB_RETRY_INTERVAL)
    item["next_at"] += delay


def _answer_notice(scheduler: S.Scheduler, command: dict) -> tuple[dict, str]:
    body = scrub(command["body"])
    run_id, decision_id = command.get("run_id"), command.get("decision_id")
    choice = body.get("choice")
    if not isinstance(run_id, str) or not isinstance(decision_id, str) or not isinstance(choice, str):
        raise ValueError("answer command is missing its run, decision or choice")
    note = body.get("note") if isinstance(body.get("note"), str) else ""
    label = ""
    try:
        decision = scheduler.store.load(run_id).get("decisions", {}).get(decision_id, {})
        option = next((item for item in decision.get("options", [])
                       if item.get("key", "").lower() == choice.lower()), None)
        label = option.get("label", "") if option else ""
    except (S.SchedulerError, AttributeError, TypeError):
        pass
    quote = note if note.strip() else (label or choice)
    result = scheduler.decision_answer(run_id, decision_id, choice, note, channel="hub", by=command["by"],
                                       followup=body.get("followup"), value=body.get("value"), quote=quote)
    text = (f"[hub] {decision_id} answered by {command['by']}: {result['choice']} ({result['label']}). "
            f"It is recorded; carry it out with --decision {decision_id}.")
    return result, scrub(text)


def _is_question_reply(ws: Path, cfg: dict, command: dict) -> bool:
    """A typed reply to an open question counts as its answer, like choosing an option."""
    run_id, decision_id = command.get("run_id"), command.get("decision_id")
    if command.get("type") != "reply" or not isinstance(run_id, str) or not isinstance(decision_id, str):
        return False
    try:
        decision = S.Scheduler(ws, cfg=cfg).store.load(run_id).get("decisions", {}).get(decision_id, {})
    except Exception:
        return False
    return decision.get("kind") == "question" and decision.get("status") == "PENDING"


def _reply_answer_notice(scheduler: S.Scheduler, command: dict) -> tuple[dict, str]:
    text = scrub(command["body"]).get("text")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("reply command is missing text")
    run_id, decision_id = command["run_id"], command["decision_id"]
    result = scheduler.decision_answer(run_id, decision_id, S.REPLY_CHOICE, text, channel="hub",
                                       by=command["by"], quote=text)
    notice = (f'[hub] {decision_id} answered by {command["by"]} with a reply: "{text}". '
              f"It is recorded; carry it out with --decision {decision_id}.")
    return result, scrub(notice)


def _command_notice(command: dict) -> str:
    body = scrub(command["body"])
    if command["type"] == "reply":
        decision_id = command.get("decision_id")
        if not isinstance(decision_id, str) or not decision_id:
            raise ValueError("reply command is missing its decision id")
        text = body.get("text")
        if not isinstance(text, str) or not text:
            raise ValueError("reply command is missing text")
        return scrub(f'[hub] reply to {decision_id} from {command["by"]}: "{text}"')
    if command["type"] == "prompt":
        text = body.get("text")
        if not isinstance(text, str) or not text:
            raise ValueError("prompt command is missing text")
        return scrub(f"[hub] {text}")
    raise ValueError(f"unsupported command type: {command.get('type')}")


def _ack_command(client: HubClient, command_id: str, status: str, reason: str | None = None) -> None:
    client.ack_command(command_id, status, reason)


def _deliver_command(ws: Path, cfg: dict, name: str, runner, client: HubClient,
                     command: dict, records: dict[str, dict], notice_retries: list[dict],
                     command_retries: dict[str, dict], clock=time.monotonic) -> None:
    command_id = command["id"]
    if command_id in records:
        record = records[command_id]
        _ack_command(client, command_id, record.get("status", "DELIVERED"), record.get("reason"))
        return
    if command_id in command_retries:
        _ack_command(client, command_id, "HELD", HUB_HELD_REASON)
        return

    if command["type"] == "answer" or _is_question_reply(ws, cfg, command):
        try:
            scheduler = S.Scheduler(ws, cfg=cfg, herdr=S.Herdr(runner=runner))
        except Exception as error:
            _ack_command(client, command_id, "FAILED", _short_reason(error))
            return
        try:
            _, notice = (_answer_notice(scheduler, command) if command["type"] == "answer"
                         else _reply_answer_notice(scheduler, command))
        except S.SchedulerError as error:
            _ack_command(client, command_id, "REJECTED", scrub(str(error))[:2000])
            return
        except Exception as error:
            _ack_command(client, command_id, "FAILED", _short_reason(error))
            return
        try:
            _append_hub_log(ws, command, records)
        except OSError as error:
            log_action(ws, f"hub command log unavailable: {error}")
        try:
            delivered, _ = _type_hub_notice(ws, name, notice, cfg, runner,
                                            run_id=command.get("run_id"), route_to_ticket=True)
            if not delivered:
                notice_retries.append(_new_delivery_schedule(
                    command_id, notice, clock(), run_id=command.get("run_id"), route_to_ticket=True, answer=True))
        except Exception as error:
            log_action(ws, f"answer notice will retry locally: {_short_reason(error)}")
            notice_retries.append(_new_delivery_schedule(
                command_id, notice, clock(), run_id=command.get("run_id"), route_to_ticket=True, answer=True))
        _ack_command(client, command_id, "DELIVERED")
        return

    try:
        notice = _command_notice(command)
    except Exception as error:
        _ack_command(client, command_id, "FAILED", _short_reason(error))
        return
    try:
        target_notice, _, state, target, backend = _notice_target(
            ws, name, notice, cfg, runner, command.get("run_id"), command["type"] == "reply", answer=False)
    except Exception as error:
        _ack_command(client, command_id, "FAILED", _short_reason(error))
        return
    if not _deliverable(state, backend):
        log_action(ws, f"hub command {command_id} held: orchestrator {name} is {state}")
        command_retries[command_id] = _new_delivery_schedule(
            command_id, notice, clock(), command=command, run_id=command.get("run_id"))
        _ack_command(client, command_id, "HELD", HUB_HELD_REASON)
        return
    try:
        _append_hub_log(ws, command, records)
    except OSError as error:
        _ack_command(client, command_id, "FAILED", _short_reason(error))
        return
    try:
        _send_notice(backend, target, state, scrub(target_notice), cfg)
    except Exception as error:
        reason = _short_reason(error)
        try:
            _update_hub_log(ws, command_id, "FAILED", reason, records)
        except OSError as log_error:
            log_action(ws, f"could not update hub command log: {log_error}")
        _ack_command(client, command_id, "FAILED", reason)
        return
    _ack_command(client, command_id, "DELIVERED")


def _retry_hub_notices(ws: Path, name: str, cfg: dict, runner,
                       notice_retries: list[dict], clock=time.monotonic) -> None:
    remaining = []
    now_mono = clock()
    for item in notice_retries:
        command_id, notice = item["id"], item["notice"]
        if now_mono - item["started_at"] >= HUB_DELIVERY_TIMEOUT:
            log_action(ws, f"answer notice dropped after 10 minutes for {command_id}")
            continue
        if now_mono < item["next_at"]:
            remaining.append(item)
            continue
        try:
            delivered, _ = _type_hub_notice(
                ws, name, notice, cfg, runner, run_id=item.get("run_id"),
                route_to_ticket=item.get("route_to_ticket", False), answer=item.get("answer", True))
        except Exception as error:
            log_action(ws, f"answer notice retry failed for {command_id}: {_short_reason(error)}")
            delivered = False
        if not delivered:
            _advance_delivery_schedule(item)
            remaining.append(item)
    notice_retries[:] = remaining


def _retry_hub_commands(ws: Path, name: str, cfg: dict, runner, client: HubClient,
                        records: dict[str, dict], command_retries: dict[str, dict],
                        clock=time.monotonic) -> None:
    now_mono = clock()
    for command_id, item in list(command_retries.items()):
        if now_mono - item["started_at"] >= HUB_DELIVERY_TIMEOUT:
            command = item["command"]
            try:
                _append_hub_log(ws, command, records)
                _update_hub_log(ws, command_id, "FAILED", HUB_FAILED_REASON, records)
            except OSError as error:
                log_action(ws, f"could not log expired hub command {command_id}: {_short_reason(error)}")
            _ack_command(client, command_id, "FAILED", HUB_FAILED_REASON)
            del command_retries[command_id]
            continue
        if now_mono < item["next_at"]:
            continue
        command = item["command"]
        try:
            notice, _, state, target, backend = _notice_target(
                ws, name, item["notice"], cfg, runner, item.get("run_id"),
                "run_id" in item and command.get("type") == "reply", answer=False)
            if not _deliverable(state, backend):
                log_action(ws, f"hub command {command_id} still held: orchestrator {name} is {state}")
                _advance_delivery_schedule(item)
                continue
            _append_hub_log(ws, command, records)
            _send_notice(backend, target, state, scrub(notice), cfg)
        except Exception as error:
            reason = _short_reason(error)
            try:
                if command_id in records:
                    _update_hub_log(ws, command_id, "FAILED", reason, records)
                else:
                    _append_hub_log(ws, item["command"], records)
                    _update_hub_log(ws, command_id, "FAILED", reason, records)
            except OSError as log_error:
                log_action(ws, f"could not update hub command log: {_short_reason(log_error)}")
            _ack_command(client, command_id, "FAILED", reason)
            del command_retries[command_id]
            continue
        _ack_command(client, command_id, "DELIVERED")
        del command_retries[command_id]


def _poll_hub_commands(ws: Path, cfg: dict, name: str, runner, client: HubClient,
                       records: dict[str, dict], notice_retries: list[dict],
                       command_retries: dict[str, dict], wait: int = 25,
                       clock=time.monotonic) -> None:
    commands = sorted(client.commands(wait=wait), key=lambda command: (command["created_at"], command["id"]))
    for command in commands:
        _deliver_command(ws, cfg, name, runner, client, command, records, notice_retries, command_retries, clock)


def watch(ws: Path, interval=5, no_orchestrator=False, runner=subprocess.run, sleep=time.sleep,
          max_loops=None, clock=time.monotonic) -> int:
    """Run the connector until stopped, the backend is duplicated, or the orchestrator exits."""
    ws = ws.resolve()
    if interval <= 0:
        raise ValueError("watch interval must be greater than zero")
    cfg = load_config(ws)
    hub = config_hub(cfg)
    if not hub.get("enabled"):
        print("hub is disabled; run `agentctl enable` first", file=sys.stderr)
        return 1
    hello = make_hello(ws, cfg, new_id("ses_"))
    session_id = hello["session_id"]
    client = None
    try:
        key = read_key()
    except RuntimeError as e:
        key = None
        log_action(ws, str(e))
    pidfile = ws / ".orchestrator" / "hub-connector.pid"
    try:
        existing = int(pidfile.read_text().strip())
    except (OSError, ValueError):
        existing = None
    if existing and existing != os.getpid() and connector_alive(existing, ws):
        print(f"hub connector already running as pid {existing}", file=sys.stderr)
        return 1
    atomic_write(pidfile, f"{os.getpid()}\n")
    write_hint(ws, False)
    original_handlers = {}
    stop = {"value": False}

    def request_stop(signum, frame):
        stop["value"] = True

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            original_handlers[sig] = signal.signal(sig, request_stop)
        except (ValueError, OSError):
            pass
    remote = {"event_cursors": {}, "decision_hashes": {}, "document_hashes": {}, "snapshot_hash": None}
    connected = False
    backoff, loops, gone_count = 1, 0, 0
    last_send, last_check, last_mtimes = clock(), 0.0, None
    reason = "signal"
    workspace_gone = False
    orch_name = kitstart.agent_name(S.project_root_for(ws, cfg).name)
    orch_kind = cfg.get("orchestrator", {}).get("kind", "claude")
    orch_target = orch_name
    command_records = _load_hub_log(ws)
    notice_retries = []
    command_retries = {}

    def has_scheduled_delivery():
        return bool(notice_retries or command_retries)

    def prune_inbox():
        scheduler = S.Scheduler(ws, cfg=cfg)
        scheduler.expire_due_decisions()
        scheduler.prune_inbox_decisions()

    log_action(ws, "connector started")

    def connect_and_sync():
        nonlocal client, connected, remote, backoff, last_send, last_check, key
        if key is None:
            try:
                key = read_key()
            except RuntimeError as error:
                raise RuntimeError("connector key unavailable") from error
        client = HubClient(hub.get("url", "http://127.0.0.1:7420"), key, hello["workspace_id"])
        response = client.hello(hello)
        remote = {"event_cursors": response["event_cursors"], "decision_hashes": response["decision_hashes"],
                  "document_hashes": response["document_hashes"], "snapshot_hash": response["snapshot_hash"]}
        connected = True
        prune_inbox()
        data = build_sync(ws, cfg, session_id, runner, remote)
        remote, sent = apply_sync(client, data, remote)
        last_send = clock()
        last_check = clock()
        backoff = 1
        log_action(ws, "hello and sync complete")

    duplicate_since = None

    def duplicate_clash(e: DuplicateWorkspace) -> bool:
        """Wait out a stale session; True once the clash has lasted too long to be one."""
        nonlocal duplicate_since
        if duplicate_since is None:
            duplicate_since = clock()
            log_action(ws, "workspace id held by an earlier session; retrying until it expires")
        if clock() - duplicate_since < DUPLICATE_GRACE_S:
            write_hint(ws, False)
            sleep(1 if has_scheduled_delivery() else 10)
            return False
        print(f"workspace id is already online ({e.message}); run `agentctl reset-id`", file=sys.stderr)
        log_action(ws, "duplicate workspace id; reset-id required")
        return True

    try:
        try:
            connect_and_sync()
        except DuplicateWorkspace as e:
            if duplicate_clash(e):
                reason = "manual"
                return 2
        except Exception as e:
            connected = False
            log_action(ws, f"backend offline: {e}")
            write_hint(ws, False)
            sleep(min(backoff, 1) if has_scheduled_delivery() else backoff)
            backoff = min(backoff * 2, 60)
        write_hint(ws, connected)
        while not stop["value"] and (max_loops is None or loops < max_loops):
            loops += 1
            if not (ws / ".agent-system" / "config.json").is_file():
                # The workspace was deleted or moved: stop, and never recreate its folder.
                workspace_gone = True
                break
            mtimes = _state_mtimes(ws)
            now_mono = clock()
            changed = last_mtimes is None or mtimes != last_mtimes
            due = now_mono - last_check >= max(interval, 0)
            last_mtimes = mtimes
            orch_record, orch_state, orch_target, _ = _herdr_record_for_workspace(
                orch_name, ws, orch_kind, runner, _backends(ws, cfg, runner))
            if not no_orchestrator:
                if orch_state not in ("absent", "unknown"):
                    gone_count = 0
                else:
                    ticket_live = False
                    for ticket in S.ticket_records(ws):
                        _, ticket_state, _, _ = _ticket_record(ws, ticket, cfg, runner)
                        if ticket_state not in ("absent", "unknown"):
                            ticket_live = True
                            break
                    if ticket_live:
                        gone_count = 0
                    else:
                        gone_count += 1
                        if gone_count >= 2:
                            reason = "orchestrator_gone"
                            break
            if not connected:
                try:
                    connect_and_sync()
                except DuplicateWorkspace as e:
                    if duplicate_clash(e):
                        reason = "manual"
                        return 2
                    continue
                except Exception as e:
                    log_action(ws, f"backend offline: {e}")
                    write_hint(ws, False)
                    sleep(min(backoff, 1) if has_scheduled_delivery() else backoff)
                    backoff = min(backoff * 2, 60)
                    continue
            elif changed or due:
                try:
                    prune_inbox()
                    data = build_sync(ws, cfg, session_id, runner, remote)
                    remote, sent = apply_sync(client, data, remote)
                    if sent:
                        last_send = clock()
                        log_action(ws, "sync sent")
                    last_check = clock()
                except Exception as e:
                    connected = False
                    log_action(ws, f"backend offline: {e}")
                    write_hint(ws, False)
                    sleep(min(backoff, 1) if has_scheduled_delivery() else backoff)
                    backoff = min(backoff * 2, 60)
            if connected and clock() - last_send >= 30:
                try:
                    client.heartbeat()
                    last_send = clock()
                    log_action(ws, "heartbeat")
                except Exception as e:
                    connected = False
                    log_action(ws, f"backend offline: {e}")
                    write_hint(ws, False)
                    sleep(min(backoff, 1) if has_scheduled_delivery() else backoff)
                    backoff = min(backoff * 2, 60)
            if connected:
                _retry_hub_notices(ws, orch_target, cfg, runner, notice_retries, clock)
                _retry_hub_commands(ws, orch_target, cfg, runner, client, command_records, command_retries, clock)
                try:
                    # Hold the long-poll only for one sync interval so snapshots keep their cadence.
                    _poll_hub_commands(ws, cfg, orch_target, runner, client, command_records, notice_retries,
                                       command_retries,
                                       wait=1 if has_scheduled_delivery() else max(1, min(25, int(interval))),
                                       clock=clock)
                except Exception as e:
                    connected = False
                    log_action(ws, f"command poll failed: {e}")
                    write_hint(ws, False)
                    sleep(min(backoff, 1) if has_scheduled_delivery() else backoff)
                    backoff = min(backoff * 2, 60)
            write_hint(ws, connected)
            if max_loops is None or loops < max_loops:
                sleep(min(max(interval, 0.1), 0.5) if not changed and not due else 0)
        if not stop["value"] and reason != "orchestrator_gone":
            reason = "manual"
        return 0
    finally:
        gone = workspace_gone
        if connected and client:
            try:
                client.goodbye(session_id, reason)
                if not gone:
                    log_action(ws, f"goodbye: {reason}")
            except Exception as e:
                if not gone:
                    log_action(ws, f"goodbye failed: {e}")
        try:
            if pidfile.read_text().strip() == str(os.getpid()):
                pidfile.unlink()
        except OSError:
            pass
        if not gone:
            write_hint(ws, False)
        for sig, handler in original_handlers.items():
            try:
                signal.signal(sig, handler)
            except (ValueError, OSError):
                pass


def enable_config(ws: Path, url: str | None = None) -> dict:
    """Turn the hub on in the workspace config and list the workspace for `hub start` (no network)."""
    cfg = load_config(ws)
    hub = config_hub(cfg)
    hub["enabled"] = True
    hub["url"] = url or hub.get("url") or "http://127.0.0.1:7420"
    if not hub.get("workspace_id"):
        hub["workspace_id"] = new_id("ws_")
    hub.setdefault("upload", {"documents": True, "diffs": True, "orchestrator_screen": True})
    hub.setdefault("screen_lines", 40)
    cfg["hub"] = hub
    save_config(ws, cfg)
    update_workspace_registry(ws, True)
    return hub


def command_enable(ws: Path, url: str | None) -> int:
    hub = enable_config(ws, url)
    try:
        key = read_key()
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 1
    try:
        ping(hub["url"], key)
    except Exception as e:
        print(f"Agent Hub backend check failed at {hub['url']}: {e}", file=sys.stderr)
        return 1
    print(f"hub enabled for {hub['workspace_id']} ({display_url(hub['url'])})")
    return 0


def command_disable(ws: Path) -> int:
    cfg = load_config(ws)
    hub = config_hub(cfg)
    hub["enabled"] = False
    cfg["hub"] = hub
    save_config(ws, cfg)
    update_workspace_registry(ws, False)
    print("hub disabled")
    return 0


def command_status(ws: Path) -> int:
    cfg = load_config(ws)
    hub = config_hub(cfg)
    pidfile = ws / ".orchestrator" / "hub-connector.pid"
    try:
        pid = int(pidfile.read_text().strip())
    except (OSError, ValueError):
        pid = None
    hint_path = ws / ".orchestrator" / "hub.json"
    try:
        hint = json.loads(hint_path.read_text())
    except (OSError, ValueError):
        hint = None
    try:
        response = ping(hub.get("url", "http://127.0.0.1:7420"), read_key(), timeout=3)
        backend = f"online ({response.get('version', 'unknown')})"
    except Exception as e:
        backend = f"offline ({e})"
    logpath = ws / ".orchestrator" / "hub-connector.log"
    try:
        tail = logpath.read_text(errors="replace").splitlines()[-10:]
    except OSError:
        tail = []
    print(json.dumps({"enabled": bool(hub.get("enabled")), "url": display_url(hub.get("url", "")),
                      "workspace_id": hub.get("workspace_id"), "backend": backend,
                      "pid": pid, "pid_alive": bool(pid and connector_alive(pid, ws)),
                      "last_hint": hint, "log_tail": tail},
                     ensure_ascii=False, indent=2))
    return 0


def command_stop(ws: Path) -> int:
    pidfile = ws / ".orchestrator" / "hub-connector.pid"
    try:
        pid = int(pidfile.read_text().strip())
    except (OSError, ValueError):
        print("hub connector is not running")
        return 0
    if not connector_alive(pid, ws):
        print("hub connector pid is stale")
        return 0
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError as e:
        print(f"could not stop hub connector pid {pid}: {e}", file=sys.stderr)
        return 1
    print(f"sent SIGTERM to hub connector pid {pid}")
    return 0


def command_reset_id(ws: Path) -> int:
    cfg = load_config(ws)
    hub = config_hub(cfg)
    hub["workspace_id"] = new_id("ws_")
    cfg["hub"] = hub
    save_config(ws, cfg)
    print(f"new workspace id: {hub['workspace_id']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agentctl.py", description=__doc__)
    parser.add_argument("--workspace-root", type=Path, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)
    enable = sub.add_parser("enable", help="enable the Agent Hub connector")
    enable.add_argument("--url")
    sub.add_parser("disable", help="disable the Agent Hub connector")
    sync = sub.add_parser("sync", help="preview a sync without network access")
    sync.add_argument("--dry-run", action="store_true", required=True)
    sync.add_argument("--json", action="store_true")
    watch_parser = sub.add_parser("watch", help="run the background connector")
    watch_parser.add_argument("--interval", type=float, default=5)
    watch_parser.add_argument("--no-orchestrator", action="store_true")
    ask = sub.add_parser("ask", help="open a user question in the Agent Hub inbox")
    ask.add_argument("--title", required=True)
    ask.add_argument("--question", required=True)
    ask.add_argument("--option", action="append", required=True)
    ask.add_argument("--recommend", required=True)
    ask.add_argument("--note")
    ask.add_argument("--deadline", type=float,
                     help="deadline in hours (default: 24; maximum: 24)")
    publish = sub.add_parser("publish", help="publish a workspace document to Agent Hub")
    publish.add_argument("path")
    publish.add_argument("--run")
    publish.add_argument("--title")
    unpublish = sub.add_parser("unpublish", help="remove a workspace document from Agent Hub")
    unpublish.add_argument("path")
    sub.add_parser("status", help="show connector status")
    sub.add_parser("stop", help="stop the connector")
    sub.add_parser("reset-id", help="assign a new workspace id")
    return parser


def main(argv=None, workspace_root: Path | None = None, runner=subprocess.run, sleep=time.sleep) -> int:
    args = build_parser().parse_args(argv)
    ws = (workspace_root or args.workspace_root or default_workspace()).resolve()
    try:
        if args.command == "enable":
            return command_enable(ws, args.url)
        if args.command == "disable":
            return command_disable(ws)
        if args.command == "sync":
            return print_dry_run(ws, load_config(ws), args.json, runner)
        if args.command == "watch":
            return watch(ws, args.interval, args.no_orchestrator, runner, sleep)
        if args.command == "ask":
            forwarded = ["--workspace-root", str(ws), "ask", "--title", args.title,
                         "--question", args.question]
            for option in args.option:
                forwarded.extend(("--option", option))
            forwarded.extend(("--recommend", args.recommend))
            if args.note:
                forwarded.extend(("--note", args.note))
            if args.deadline is not None:
                forwarded.extend(("--deadline", str(args.deadline)))
            return S.main(forwarded)
        if args.command == "publish":
            entry = publish_document(ws, args.path, args.run, args.title)
            print(json.dumps(entry, ensure_ascii=False))
            return 0
        if args.command == "unpublish":
            removed = unpublish_document(ws, args.path)
            print("unpublished" if removed else "not published")
            return 0
        if args.command == "status":
            return command_status(ws)
        if args.command == "stop":
            return command_stop(ws)
        if args.command == "reset-id":
            return command_reset_id(ws)
    except (S.SchedulerError, OSError, ValueError, HubError, RuntimeError) as e:
        print(f"agentctl: {e}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
