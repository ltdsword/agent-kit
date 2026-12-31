#!/usr/bin/env python3
"""Claude Code hook (SessionStart, UserPromptSubmit): remember the active workspace or ticket chat.

Ticket sessions update their ticket.json; the workspace leader updates orchestrator.json. Sessions
running elsewhere (e.g. a worker in worktrees/) are ignored. Never blocks Claude: errors exit 0 silently.
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[2]


def main() -> None:
    event = json.load(sys.stdin)
    sid, cwd = event.get("session_id"), event.get("cwd") or os.getcwd()
    if not sid or Path(cwd).resolve() != WORKSPACE:
        return
    marker = os.environ.get("AGENT_KIT_TICKET")
    if marker is not None:
        folder = WORKSPACE / ".orchestrator" / "tickets" / marker
        if not folder.is_dir():
            return
        path = folder / "ticket.json"
        try:
            ticket = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(ticket, dict):
            return
    else:
        path, ticket = None, None
        root = WORKSPACE / ".orchestrator" / "tickets"
        for candidate in root.glob("*/ticket.json"):
            try:
                saved = json.loads(candidate.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(saved, dict) and saved.get("session_id") == sid:
                path, ticket = candidate, saved
                break
        if path is None:
            f = WORKSPACE / ".orchestrator" / "orchestrator.json"
            try:
                cur = json.loads(f.read_text())
            except (OSError, ValueError):
                cur = {}
            terminal = os.environ.get("HC_TERMINAL_ID") or None
            if cur.get("session_id") == sid and cur.get("kind") == "claude" and cur.get("terminal") == terminal \
                    and event.get("hook_event_name") != "SessionStart":
                return
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps({"kind": "claude", "session_id": sid, "agent": cur.get("agent"),
                                       "terminal": terminal,
                                       "transcript": event.get("transcript_path"),
                                       "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                       "saved_by": event.get("hook_event_name", "hook")}, indent=2) + "\n")
            tmp.replace(f)
            return

    updates = {"session_id": sid, "transcript": event.get("transcript_path"),
               "terminal": os.environ.get("HC_TERMINAL_ID") or None}
    if all(ticket.get(key) == value for key, value in updates.items()):
        return
    ticket.update(updates)
    ticket["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                         prefix=".ticket-", delete=False) as stream:
            temp_path = Path(stream.name)
            stream.write(json.dumps(ticket, ensure_ascii=False, indent=2) + "\n")
        os.replace(temp_path, path)
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except FileNotFoundError:
                pass


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
