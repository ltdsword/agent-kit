#!/usr/bin/env python3
"""Create and reopen one kept Claude chat for each ticket."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
import unicodedata
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import models as M  # noqa: E402
import scheduler as S  # noqa: E402
import kitstart as KS  # noqa: E402

KEY_RE = re.compile(r"^([A-Z][A-Z0-9]*-[0-9]+)")
START_PROMPT = ("You are the orchestrator for ticket {name} in this workspace. Read "
                "`.orchestrator/tickets/{name}/brief.md` and read "
                "`.orchestrator/tickets/{name}/summary.md` if it exists. Follow the workspace's orchestrator rules. "
                'Ask the leader for missing context with `agent-kit ticket tell leader "..."`.')


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def slug(title: str) -> str:
    if len(title) > 80:
        raise S.SchedulerError("ticket title must be 80 characters or fewer")
    text = unicodedata.normalize("NFKD", title.replace("đ", "d").replace("Đ", "D"))
    text = "".join(char for char in text if not unicodedata.combining(char))
    result = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:32].strip("-")
    if not result:
        raise S.SchedulerError("ticket title has no usable characters for a name")
    return result


def parse(title: str) -> tuple[str | None, str]:
    if len(title) > 80:
        raise S.SchedulerError("ticket title must be 80 characters or fewer")
    match = KEY_RE.match(title)
    return (match.group(1) if match else None, slug(title))


def ticket_dir(ws: Path, name: str) -> Path:
    return ws / ".orchestrator" / "tickets" / name


def records(ws: Path) -> list[dict]:
    return S.ticket_records(ws)


def find(ws: Path, ref: str) -> dict:
    try:
        return S.find_ticket(ws, ref)
    except S.SchedulerError as error:
        if not str(error).startswith("unknown ticket "):
            raise
        known = S.ticket_records(ws)
        labels = [f"{rec['name']} ({rec['key']})" if rec.get("key") else rec["name"] for rec in known]
        raise S.SchedulerError(
            f"ticket not found: {ref}; known tickets: {', '.join(labels) if labels else 'none'}") from error


def save(ws: Path, rec: dict) -> None:
    rec["updated_at"] = _now()
    path = ticket_dir(ws, rec["name"]) / "ticket.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                         prefix=".ticket-", delete=False) as stream:
            temp_path = Path(stream.name)
            stream.write(json.dumps(rec, ensure_ascii=False, indent=2) + "\n")
        os.replace(temp_path, path)
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except FileNotFoundError:
                pass


def enabled(cfg: dict) -> bool:
    return (cfg.get("tickets") or {}).get("enabled") is True


def require(cfg: dict, env, herdr=None) -> S.Herdr | S.Hc:
    if not enabled(cfg):
        raise S.SchedulerError("ticket chats are disabled; turn it on with: agent-kit config --tickets=on")
    if cfg.get("orchestrator", {}).get("kind", "claude") != "claude":
        raise S.SchedulerError("ticket chats require a Claude orchestrator")
    herdr = herdr if herdr is not None else S.make_herdr(cfg, env)
    if herdr.backend != "hc":
        raise S.SchedulerError("ticket chats require the Herdr app (hc) backend")
    return herdr


def live(ws: Path, rec: dict, herdr) -> tuple[dict | None, str]:
    agent, state = herdr.agent_record(rec["name"])
    if state == "unknown" and agent is None:
        raise S.SchedulerError(f"cannot reach Herdr for ticket {rec['name']}")
    if state == "absent" or agent is None:
        return None, "absent"
    cwd = agent.get("cwd")
    try:
        same_workspace = isinstance(cwd, str) and Path(cwd).resolve() == ws.resolve()
    except (OSError, RuntimeError):
        same_workspace = False
    if not same_workspace:
        raise S.SchedulerError(f"ticket name clash for {rec['name']}: Herdr has that name in another workspace")
    return agent, state


def _answered_prompt(ws: Path, rec: dict) -> str | None:
    root = ws / ".orchestrator" / "runs"
    waiting_runs = []
    try:
        paths = sorted(root.glob("*/state.json"))
    except OSError:
        return None
    for path in paths:
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        status = state.get("status") if isinstance(state, dict) else None
        if not isinstance(state, dict) or state.get("ticket") != rec["name"] \
                or status not in ("RUNNING", "DONE"):
            continue
        if status == "DONE" and state.get("finish"):
            continue  # already merged (or declined): an older merge answer must not come back
        run_id = state.get("run_id") or path.parent.name
        decisions = state.get("decisions")
        if not isinstance(decisions, dict):
            continue
        decision_ids = [decision_id for decision_id, decision in decisions.items()
                        if isinstance(decision, dict) and decision.get("status") == "ANSWERED"
                        and not decision.get("consumed_by")
                        and (status == "RUNNING" or decision.get("kind") == "finish")]
        decision_ids.sort(key=lambda decision_id: (
            (0, int(decision_id[1:]), decision_id)
            if re.fullmatch(r"D\d+", decision_id) else (1, 0, decision_id)))
        if decision_ids:
            waiting_runs.append((run_id, decision_ids))
    if not waiting_runs:
        return None
    if len(waiting_runs) == 1 and len(waiting_runs[0][1]) == 1:
        run_id, (decision_id,) = waiting_runs[0]
        return (f"[agent-kit] While this chat was closed, {run_id} {decision_id} was answered. "
                f"Run scheduler.py resume --run {run_id} and carry it out.")
    messages = [f"{run_id} has answers waiting: {', '.join(decision_ids)}. "
                f"Run scheduler.py resume --run {run_id} and carry them out."
                for run_id, decision_ids in waiting_runs]
    return "[agent-kit] While this chat was closed, " + " ".join(messages)


def launch(ws: Path, cfg: dict, rec: dict, herdr, focus: bool) -> str:
    transcript = rec.get("transcript")
    resumed = bool(transcript and Path(transcript).exists())
    role = KS.orchestrator_role(cfg)
    args = M.launch_args(role, cwd=str(ws))
    if resumed:
        session_id = rec.get("session_id")
        if not session_id:
            raise S.SchedulerError(f"ticket {rec['name']} has a transcript but no saved session id")
        args = ["--resume", session_id, *args]
    else:
        rec["session_id"] = str(uuid.uuid4())
        rec["transcript"] = None
        save(ws, rec)
        args = ["--session-id", rec["session_id"], *args]

    _, pane = herdr.workspace_create(str(ws), rec["title"])
    timeout = cfg["herdr"]["agent_start_timeout_ms"]
    prompt = _answered_prompt(ws, rec) if resumed else START_PROMPT.format(name=rec["name"])
    # What the user types themselves when the kit could not send the first prompt.
    typed = prompt if resumed else f"Read .orchestrator/tickets/{rec['name']}/brief.md and start"
    next_step = f"; then type: {typed}" if typed else ""
    try:
        herdr.agent_start(rec["name"], pane, args, timeout, kind="claude",
                          labels={"agentkit.ticket": rec["name"]},
                          argv_prefix=["env", f"AGENT_KIT_TICKET={rec['name']}"])
    except S.SchedulerError as error:
        if "agent_not_ready" not in str(error):
            raise
        if focus:
            herdr.focus(rec["name"])
        return ("started claude, but it is waiting at a startup prompt (e.g. 'trust this folder'): "
                f"answer it in the Herdr pane{next_step}")

    how = f"resumed chat {rec['session_id']}" if resumed else "started"
    message = f"{how} ticket {rec['name']} in Herdr"
    if prompt:
        try:
            herdr.agent_prompt(rec["name"], prompt, timeout)
        except S.SchedulerError as error:  # the chat runs: never fail the command, tell the user what to do
            message += f", but it did not confirm its first message ({error}): look at the chat{next_step}"
    if focus:
        herdr.focus(rec["name"])
    return message


def _runs(ws: Path, name: str) -> list[dict]:
    found = []
    for path in (ws / ".orchestrator" / "runs").glob("*/state.json"):
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(state, dict) or state.get("ticket") != name:
            continue
        found.append({"run": state.get("run_id") or path.parent.name,
                      "status": state.get("status", "unknown"),
                      "created_at": state.get("created_at", "")})
    return sorted(found, key=lambda run: (run["created_at"], run["run"]))


def _ticket_state(ws: Path, rec: dict, herdr) -> str:
    try:
        _, state = live(ws, rec, herdr)
    except S.SchedulerError:
        return "unknown"
    if state == "absent":
        return "closed"
    if state in ("working", "blocked"):
        return "working"
    if state in ("idle", "done"):
        return "open"
    return "unknown"


def _list(ws: Path, herdr, as_json: bool) -> int:
    output = []
    for rec in records(ws):
        runs = _runs(ws, rec["name"])
        output.append({"name": rec["name"], "key": rec.get("key"), "title": rec.get("title", ""),
                       "state": _ticket_state(ws, rec, herdr), "runs": len(runs),
                       "last_run": runs[-1]["run"] if runs else None,
                       "last_status": runs[-1]["status"] if runs else None})
    if as_json:
        print(json.dumps(output, ensure_ascii=False, indent=2))
    elif not output:
        print("no tickets")
    else:
        for item in output:
            key = f" [{item['key']}]" if item["key"] else ""
            last = (f"; last run {item['last_run']} ({item['last_status']})" if item["last_run"] else "")
            print(f"{item['name']}{key}: {item['title']} — {item['state']}; {item['runs']} runs{last}")
    return 0


def _new(ws: Path, cfg: dict, herdr, title: str, brief: str | None, no_start: bool) -> int:
    key, name = parse(title)
    for old in records(ws):
        same_key = key and old.get("key") and str(old["key"]).casefold() == key.casefold()
        if old["name"] == name or same_key:
            raise S.SchedulerError(f"ticket already exists: {old['name']}; use `agent-kit ticket open {old.get('key') or old['name']}`")
    if not no_start:
        agent, _ = live(ws, {"name": name}, herdr)
        if agent:
            raise S.SchedulerError(f"ticket chat {name} is already live; use `agent-kit ticket open {key or name}`")
    try:
        brief_text = Path(brief).read_text(encoding="utf-8") if brief else f"# {title}\n\nNo brief yet.\n"
    except (OSError, ValueError) as error:
        raise S.SchedulerError(f"cannot read ticket brief: {error}") from error
    folder = ticket_dir(ws, name)
    brief_path = folder / "brief.md"
    made_folder = False
    made_brief = False
    saved = False
    try:
        folder.mkdir(parents=True, exist_ok=False)
        made_folder = True
        with brief_path.open("x", encoding="utf-8") as stream:
            made_brief = True
            stream.write(brief_text)
        now = _now()
        rec = {"schema_version": 1, "name": name, "key": key, "title": title,
               "kind": "claude", "backend": "hc", "session_id": None, "transcript": None,
               "terminal": None, "created_at": now, "updated_at": now}
        save(ws, rec)
        saved = True
    except Exception as error:
        if made_folder and not saved:
            if made_brief:
                try:
                    brief_path.unlink()
                except FileNotFoundError:
                    pass
            try:
                folder.rmdir()
            except OSError:
                pass
        if isinstance(error, S.SchedulerError):
            raise
        raise S.SchedulerError(f"cannot create ticket {name}: {error}") from error
    if no_start:
        message = f"created ticket {name}"
    else:
        message = launch(ws, cfg, rec, herdr, focus=False)
    print(message)
    if not no_start:
        KS.start_connector(ws, cfg)
    return 0


def _note(ws: Path, rec: dict, text: str, herdr, cfg: dict) -> int:
    path = ticket_dir(ws, rec["name"]) / "brief.md"
    try:
        content = path.read_text(encoding="utf-8") if path.exists() else f"# {rec['title']}\n\nNo brief yet.\n"
        if "## Later changes" not in content:
            content = content.rstrip() + "\n\n## Later changes\n"
        stamp = time.strftime("%Y-%m-%d %H:%M")
        path.write_text(content.rstrip() + f"\n\n### {stamp}\n{text}\n", encoding="utf-8")
    except (OSError, ValueError) as error:
        raise S.SchedulerError(f"cannot update ticket brief: {error}") from error
    message = f"updated brief for {rec['name']}"
    try:
        agent, state = live(ws, rec, herdr)
        if agent:
            _send(herdr, rec["name"], state, f"[leader] The brief changed: {text}", cfg)
    except Exception as error:
        print(f"{message}; the open chat was not told: {error}")
        return 0
    print(message)
    return 0


def _send(backend, target: str, state: str, text: str, cfg: dict) -> None:
    import agentctl

    if not agentctl._deliverable(state, backend):
        raise S.SchedulerError(f"message was not sent: {target} is not ready for a notice ({state})")
    try:
        agentctl._send_notice(backend, target, state, text, cfg)
    except S.SchedulerError as error:
        raise S.SchedulerError(f"message was not sent: {error}") from error


def _tell(ws: Path, cfg: dict, herdr, env, target: str, text: str) -> int:
    import agentctl

    if target == "leader":
        leader = KS.plan(ws, cfg)
        record, state, destination, backend = agentctl._herdr_record_for_workspace(
            leader["name"], ws, leader["kind"], backends=[herdr])
        if record is None or backend is None:
            raise S.SchedulerError(f"message was not sent: leader {leader['name']} is not reachable")
        marker = env.get("AGENT_KIT_TICKET")
        if marker:
            label = marker
            try:
                ticket = find(ws, marker)
                label = ticket.get("key") or ticket["name"]
            except S.SchedulerError:
                pass
            text = f"[ticket {label}] {text}"
        _send(backend, destination, state, text, cfg)
        print("sent to leader")
        return 0

    rec = find(ws, target)
    agent, state = live(ws, rec, herdr)
    if agent is None:
        raise S.SchedulerError(f"message was not sent: ticket {rec['name']} is closed")
    _send(herdr, rec["name"], state, f"[leader] {text}", cfg)
    print(f"sent to ticket {rec['name']}")
    return 0


def main(argv=None, herdr=None, env=None) -> int:
    ap = argparse.ArgumentParser(prog="agent-kit ticket")
    ap.add_argument("--workspace", type=Path, required=True)
    sub = ap.add_subparsers(dest="command", required=True)
    new = sub.add_parser("new")
    new.add_argument("title")
    new.add_argument("--brief")
    new.add_argument("--no-start", action="store_true")
    listing = sub.add_parser("list")
    listing.add_argument("--json", action="store_true")
    opened = sub.add_parser("open")
    opened.add_argument("ref")
    note = sub.add_parser("note")
    note.add_argument("ref")
    note.add_argument("text", nargs=argparse.REMAINDER)
    tell = sub.add_parser("tell")
    tell.add_argument("target")
    tell.add_argument("text", nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)
    if args.command in ("note", "tell") and not " ".join(args.text).strip():
        ap.error(f"{args.command} needs a text")
    ws = args.workspace.resolve()
    env = os.environ if env is None else env
    try:
        cfg = S.load_config(ws)
        if args.command == "list":
            return _list(ws, herdr or S.make_herdr(cfg, env), args.json)
        herdr = require(cfg, env, herdr)
        if args.command == "new":
            return _new(ws, cfg, herdr, args.title, args.brief, args.no_start)
        if args.command == "open":
            rec = find(ws, args.ref)
            agent, _ = live(ws, rec, herdr)
            if agent:
                herdr.focus(rec["name"])
                print(f"focused ticket {rec['name']}")
            else:
                print(launch(ws, cfg, rec, herdr, focus=True))
            KS.start_connector(ws, cfg)
            return 0
        if args.command == "note":
            rec = find(ws, args.ref)
            return _note(ws, rec, " ".join(args.text), herdr, cfg)
        if args.command == "tell":
            return _tell(ws, cfg, herdr, env, args.target, " ".join(args.text))
    except (S.SchedulerError, M.ModelError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
