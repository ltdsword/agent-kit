"""Offline contract and lifecycle tests for the Agent Hub connector."""
import hashlib
import functools
import json
import os
import shutil
import subprocess
import sys
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agentctl as AC  # noqa: E402
import hubschema  # noqa: E402
import scheduler as S  # noqa: E402
from test_scheduler import Base  # noqa: E402


class FakeBackend:
    """Loopback v2 backend that validates and records every connector message."""

    def __init__(self, offline=False, restore_after=None, duplicate=False, commands=None):
        self.requests, self.invalid = [], []
        self.offline, self.restore_after, self.duplicate = offline, restore_after, duplicate
        self.commands, self.acks = list(commands or []), []
        self.event_cursors, self.decision_hashes, self.document_hashes = {}, {}, {}
        self.snapshot_hash = None
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def do_GET(self): self.route()
            def do_POST(self): self.route()
            def do_PUT(self): self.route()
            def do_DELETE(self): self.route()

            def reply(self, status, body=None):
                self.send_response(status)
                if body is None:
                    self.end_headers()
                    return
                raw = json.dumps(body).encode()
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def route(self):
                parsed = urlsplit(self.path)
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b""
                body = json.loads(raw) if raw else None
                path, definition = parsed.path, None
                if path.endswith("/agent/hello"): definition = "HelloRequest"
                elif path.endswith("/snapshot"): definition = "Snapshot"
                elif path.endswith("/decisions"): definition = "DecisionsBatch"
                elif path.endswith("/events"): definition = "EventsBatch"
                elif path.endswith("/documents") and self.command == "PUT": definition = "DocumentsBatch"
                elif path.endswith("/goodbye"): definition = "GoodbyeRequest"
                elif path.endswith("/ack") and "/commands/" in path and self.command == "POST": definition = "AckRequest"
                if definition:
                    try: hubschema.validate(definition, body)
                    except ValueError as error: owner.invalid.append((definition, str(error)))
                owner.requests.append({"method": self.command, "path": path, "query": parsed.query,
                                       "body": body, "protocol": self.headers.get("X-Agent-Hub-Protocol"),
                                       "authorized": self.headers.get("Authorization") == "Bearer test-connector-key"})
                if owner.offline:
                    self.reply(503, {"error": {"code": "backend_down", "message": "offline"}})
                    if owner.restore_after is not None:
                        owner.restore_after -= 1
                        if owner.restore_after <= 0: owner.offline = False
                    return
                if path.endswith("/agent/ping"):
                    self.reply(200, {"protocol": 2, "min_protocol": 2,
                                     "server_time": "2026-10-28T08:00:00Z", "version": "0.1.0"})
                elif path.endswith("/agent/hello"):
                    if owner.duplicate:
                        owner.duplicate -= 1  # True = once; an int = that many times
                        self.reply(409, {"error": {"code": "duplicate_workspace", "message": "already online"}})
                        return
                    self.reply(200, {"known": bool(owner.snapshot_hash), "server_time": "2026-10-28T08:00:00Z",
                                    "event_cursors": owner.event_cursors, "decision_hashes": owner.decision_hashes,
                                    "document_hashes": owner.document_hashes, "snapshot_hash": owner.snapshot_hash})
                elif path.endswith("/snapshot"):
                    owner.snapshot_hash = AC.snapshot_digest(body)
                    self.reply(204)
                elif path.endswith("/decisions"):
                    for decision in body["decisions"]:
                        key = f"{decision['run_id']}/{decision['decision_id']}"
                        owner.decision_hashes[key] = hashlib.sha256(AC.canonical_bytes(decision)).hexdigest()
                    self.reply(204)
                elif path.endswith("/events"):
                    run_id = body["run_id"]
                    cursor = max([owner.event_cursors.get(run_id, 0)] + [item["n"] for item in body["events"]])
                    owner.event_cursors[run_id] = cursor
                    self.reply(200, {"run_id": run_id, "cursor": cursor})
                elif path.endswith("/documents") and self.command == "PUT":
                    for doc in body["documents"]: owner.document_hashes[doc["path"]] = doc["sha256"]
                    self.reply(204)
                elif path.endswith("/documents") and self.command == "DELETE":
                    for name in parse_qs(parsed.query).get("path", []): owner.document_hashes.pop(name, None)
                    self.reply(204)
                elif path.endswith("/commands") and self.command == "GET":
                    response = {"commands": owner.commands}
                    try: hubschema.validate("CommandsResponse", response)
                    except ValueError as error: owner.invalid.append(("CommandsResponse", str(error)))
                    self.reply(200, response)
                elif path.endswith("/ack") and "/commands/" in path and self.command == "POST":
                    owner.acks.append({"path": path, "body": body})
                    self.reply(204)
                elif path.endswith("/heartbeat") or path.endswith("/goodbye"):
                    self.reply(204)
                else:
                    self.reply(404, {"error": {"code": "not_found", "message": "not found"}})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        if self.invalid:
            raise AssertionError(self.invalid)

    def __enter__(self): return self
    def __exit__(self, *args): self.close()


class AgentCtlTests(Base):
    def setUp(self):
        super().setUp()
        self.cfg["herdr"]["backend"] = "legacy"
        self.cfg["hub"] = {"enabled": True, "url": "http://127.0.0.1:7420",
                           "workspace_id": "ws_abcdefghijklmnop",
                           "upload": {"documents": True, "diffs": True, "orchestrator_screen": True}, "screen_lines": 40}
        self.ws = self.repo
        (self.ws / ".agent-system").mkdir(exist_ok=True)
        self.config_path = self.ws / ".agent-system" / "config.json"
        self.config_path.write_text(json.dumps(self.cfg))
        self.hub_dir = Path(self.tmp.name) / "hub-config"
        self.hub_dir.mkdir()
        (self.hub_dir / "connector.key").write_text("test-connector-key")
        patcher = mock.patch.dict(os.environ, {"AGENT_HUB_CONFIG": str(self.hub_dir)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_herdr(self, status="idle"):
        def runner(args, **kwargs):
            if args[1:3] == ["agent", "get"]:
                body = {"result": {"agent": {"agent_status": status,
                                               "agent_session": {"kind": "id", "value": "herdr-session"}}}}
                return subprocess.CompletedProcess(args, 0, json.dumps(body), "")
            if args[1:3] == ["agent", "read"]:
                return subprocess.CompletedProcess(args, 0, "visible screen\n", "")
            if args[1:3] == ["agent", "prompt"]:
                return subprocess.CompletedProcess(args, 0, "{}", "")
            return subprocess.CompletedProcess(args, 1, "", "agent not found")
        return runner

    def fake_connectors(self, *, hc_status="idle", hc_terminal_state="live", hc_name=None,
                        hc_app="claude-code", hc_present=True, legacy_status="idle",
                        legacy_present=False, read_output="visible screen\n"):
        calls = []
        state = {"status": hc_status}

        def runner(args, **kwargs):
            args = list(args)
            calls.append(args)
            if args[0] == "hc":
                if args[1] == "get":
                    target = args[2]
                    if (not hc_present or (hc_name is None and target != "t2")
                            or (hc_name is not None and target not in (hc_name, "t2"))):
                        body = {"error": {"kind": "not_found", "message": f"no terminal {target}"}}
                        return subprocess.CompletedProcess(args, 3, "", json.dumps(body))
                    raw = {"address": "t2", "name": hc_name, "cwd": str(self.ws.resolve()),
                           "state": hc_terminal_state,
                           "status": {"app": hc_app, "msg": "sample status", "state": state["status"]},
                           "reported": True, "labels": {"herdr.space": "spe86sample"},
                           "foreground": {"argv": ["claude", "--resume"], "cwd": str(self.ws.resolve()),
                                          "name": "claude", "pid": 9659}}
                    return subprocess.CompletedProcess(args, 0, json.dumps(raw), "")
                if args[1:3] == ["ls", "--json"]:
                    terminals = []
                    if hc_present and hc_terminal_state == "live":
                        terminals.append({"address": "t2", "agent": "claude-code", "cwd": str(self.ws.resolve()),
                                          "state": "live", "status": state["status"], "turn": 8,
                                          "where": "agent-kit / 1"})
                    return subprocess.CompletedProcess(args, 0,
                                                       json.dumps({"hidden_finished": 1, "terminals": terminals}), "")
                if args[1] == "read":
                    return subprocess.CompletedProcess(args, 0, read_output, "")
                if args[1] == "send":
                    state["status"] = "working"
                    return subprocess.CompletedProcess(args, 0, "", "")
                return subprocess.CompletedProcess(args, 1, "", "unsupported hc command")
            if args[0] == "herdr":
                if args[1:3] == ["agent", "get"]:
                    if not legacy_present:
                        return subprocess.CompletedProcess(args, 1, "", "agent not found")
                    body = {"result": {"agent": {"agent_status": legacy_status, "kind": "claude",
                                                   "cwd": str(self.ws.resolve()), "pane_id": "w9:p1"}}}
                    return subprocess.CompletedProcess(args, 0, json.dumps(body), "")
                if args[1:3] == ["agent", "list"]:
                    agents = ([{"agent": "claude", "agent_status": legacy_status,
                                "cwd": str(self.ws.resolve()), "pane_id": "w9:p1"}]
                              if legacy_present else [])
                    return subprocess.CompletedProcess(args, 0, json.dumps({"result": {"agents": agents}}), "")
                if args[1:3] == ["agent", "read"]:
                    return subprocess.CompletedProcess(args, 0, read_output, "")
                if args[1:3] == ["agent", "prompt"]:
                    return subprocess.CompletedProcess(args, 0, "{}", "")
            return subprocess.CompletedProcess(args, 1, "", "unsupported command")

        return runner, calls

    def add_ticket(self, name, key=None, terminal=None):
        path = self.ws / ".orchestrator" / "tickets" / name / "ticket.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        ticket = {"name": name, "key": key}
        if terminal is not None:
            ticket["terminal"] = terminal
        path.write_text(json.dumps(ticket))
        return path

    def ticket_hc_runner(self, terminals, calls):
        def runner(args, **kwargs):
            args = list(args)
            calls.append(args)
            if args[:2] == ["hc", "get"]:
                name = args[2]
                terminal = terminals.get(name)
                if not terminal or not terminal.get("present", True):
                    error = {"error": {"kind": "not_found", "message": f"no terminal {name}"}}
                    return subprocess.CompletedProcess(args, 3, "", json.dumps(error))
                if terminal.get("state") == "unknown":
                    return subprocess.CompletedProcess(args, 1, "not json", "")
                status = {"app": "claude-code"}
                if terminal.get("state") is not None:
                    status["state"] = terminal["state"]
                raw = {"address": name, "name": name, "cwd": terminal.get("cwd", str(self.ws.resolve())),
                       "state": "live", "status": status,
                       "foreground": {"name": "claude"}, "labels": {}}
                return subprocess.CompletedProcess(args, 0, json.dumps(raw), "")
            if args[:2] == ["hc", "ls"]:
                live = [{"address": name, "state": "live"} for name, terminal in terminals.items()
                        if terminal.get("present", True)]
                return subprocess.CompletedProcess(args, 0, json.dumps({"terminals": live}), "")
            if args[:2] == ["hc", "send"]:
                terminal = terminals.get(args[2])
                if terminal:
                    terminal["state"] = "working"
                return subprocess.CompletedProcess(args, 0, "", "")
            return subprocess.CompletedProcess(args, 1, "", "unsupported command")
        return runner

    @staticmethod
    def command(command_id, kind, body, run_id="r1", decision_id="D3", by="alice", created_at="2026-10-29T00:00:00Z"):
        return {"id": command_id, "type": kind, "run_id": run_id, "decision_id": decision_id,
                "body": body, "by": by, "created_at": created_at, "expires_at": None}

    def set_backend(self, backend):
        self.cfg["hub"]["url"] = backend.url
        self.config_path.write_text(json.dumps(self.cfg))

    def sample_run(self):
        self.s = self.new_scheduler()
        self.s.create_run("r1", [self.task("T1", trivial=True)], title="Run title", goal="A test run goal.")
        self.s.dispatch_ready("r1", launch="none")
        did = self.s.decision_ask("r1", "question", "Pick", "Which option?",
                                  ["A=keep :: preserves current behavior", "B=change :: updates behavior"],
                                  task="T1", recommend="A", evidence=["!src/main.py:1 :: current call fails"],
                                  note="Keeping behavior avoids an unrelated change.")["decision"]
        self.s.decision_answer("r1", did, "A", quote=f"{did} A")
        followup = {"when": ["A", "B"], "question": "Which branch?", "options": [
            {"key": "A", "label": "This branch", "value": "main", "input": False},
            {"key": "B", "label": "Other branch", "value": None, "input": True}], "validate": "branch"}
        finish = self.s.decision_ask("r1", "finish", "Merge?", "Choose.", ["A=Merge", "B=Keep local"],
                                     recommend="A", followup=followup)["decision"]
        self.s.decision_answer("r1", finish, "A", followup="A", quote=f"{finish} A")
        self.s.decision_ask("r1", "worker_approval", "Run formatter?", "Worker requested formatting.",
                            ["A=Allow", "B=Decline"], task="T1", approval_command="python3 -m formatter",
                            approval_cwd="src", approval_why=["Formats the task files."])
        state = self.s.store.load("r1")
        evidence = self.ws / ".orchestrator" / "runs" / "r1" / "research" / "round-1.md"
        evidence.parent.mkdir(parents=True, exist_ok=True)
        evidence.write_text("# Research notes\nEvidence\n")
        state["research"]["rounds"] = [{"round": 1, "questions": ["Check contract"],
                                         "evidence_path": ".orchestrator/runs/r1/research/round-1.md",
                                         "recorded_at": S.now()}]
        self.s.store.save(state)
        run_dir = self.ws / ".orchestrator" / "runs" / "r1"
        (run_dir / "final-report.md").write_text("# Run r1 report\n\nDone.\n")
        (run_dir / "final.diff").write_text("diff --git a/a b/a\n")
        return did, finish

    def test_enable_creates_valid_id(self):
        self.cfg["hub"].update(enabled=False, workspace_id=None)
        self.config_path.write_text(json.dumps(self.cfg))
        with mock.patch.object(AC, "ping", return_value={}), redirect_stdout(StringIO()):
            self.assertEqual(AC.main(["enable", "--url", "http://127.0.0.1:7420"], workspace_root=self.ws), 0)
        saved = json.loads(self.config_path.read_text())
        self.assertTrue(saved["hub"]["enabled"])
        self.assertRegex(saved["hub"]["workspace_id"], r"^ws_[a-z2-7]{16}$")
        self.assertEqual(S.validate_config(saved), [])

    def test_enable_and_disable_update_private_workspace_registry(self):
        with mock.patch.object(AC, "ping", return_value={}), redirect_stdout(StringIO()):
            self.assertEqual(AC.command_enable(self.ws, None), 0)
        registry = AC.workspace_registry_path()
        self.assertEqual(registry.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(registry.read_text())["workspaces"], [str(self.ws.resolve())])
        with redirect_stdout(StringIO()):
            self.assertEqual(AC.command_disable(self.ws), 0)
        self.assertFalse(json.loads(self.config_path.read_text())["hub"]["enabled"])
        self.assertEqual(json.loads(registry.read_text())["workspaces"], [])

    def _write_legacy_run(self, run_id, task_status="PENDING"):
        run_dir = self.ws / ".orchestrator" / "runs" / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        state = {"run_id": run_id, "status": "RUNNING", "created_at": "2026-10-29T00:00:00Z",
                 "base_branch": "main", "integration_branch": f"agent/integration-{run_id}",
                 "tasks": {
                     "register-validation": {"id": "register-validation", "title": "L" * 70,
                                               "summary": None, "status": task_status, "worker": None,
                                               "depends_on": [], "major_repairs": 0, "known_issues": None},
                     "zadn-ui": {"id": "zadn-ui", "title": "Review UI", "summary": "tiny",
                                 "status": "PENDING", "worker": None,
                                 "depends_on": ["register-validation"], "major_repairs": 0,
                                 "known_issues": None}},
                 "decisions": {"D1": {"task": "register-validation", "status": "PENDING",
                                       "created_at": "2026-10-29T00:00:00Z"},
                               "D2": {"task": "zadn-ui", "status": "PENDING",
                                      "created_at": "2026-10-29T00:00:00Z"}},
                 "events": []}
        (run_dir / "state.json").write_text(json.dumps(state))
        return state

    def test_legacy_run_is_mapped_and_validated(self):
        self._write_legacy_run("legacy")
        data = AC.build_sync(self.ws, self.cfg, "ses_abcdefghijklmnop", self.fake_herdr())
        hubschema.validate("Snapshot", data["snapshot"])
        run = data["snapshot"]["runs"][0]
        hubschema.validate("Run", run)
        self.assertEqual((run["title"], run["goal"]), ("legacy", "Legacy run legacy"))
        tasks = {task["id"]: task for task in run["tasks"]}
        self.assertEqual(set(tasks), {"T1", "T2"})
        self.assertEqual(len(tasks["T1"]["title"]), 60)
        self.assertTrue(tasks["T1"]["title"].endswith("…"))
        self.assertGreaterEqual(len(tasks["T1"]["summary"]), 20)
        self.assertLessEqual(len(tasks["T1"]["summary"]), 300)
        self.assertTrue(tasks["T1"]["summary"].startswith("(legacy task)"))
        self.assertEqual(tasks["T2"]["depends_on"], ["T1"])
        decisions = {decision["decision_id"]: decision for batch in data["decisions"]
                     for decision in batch["decisions"]}
        self.assertEqual((decisions["D1"]["task_id"], decisions["D2"]["task_id"]), ("T1", "T2"))

    def test_unfixable_run_is_skipped_and_logged_once(self):
        self._write_legacy_run("legacy-invalid", task_status="NOT_A_STATUS")
        AC.LEGACY_RUN_LOGGED.discard("legacy-invalid")
        with mock.patch.object(AC, "log_action") as log_action:
            first = AC.make_snapshot(self.ws, self.cfg, "ses_abcdefghijklmnop", self.fake_herdr())
            second = AC.make_snapshot(self.ws, self.cfg, "ses_abcdefghijklmnop", self.fake_herdr())
        hubschema.validate("Snapshot", first)
        hubschema.validate("Snapshot", second)
        self.assertEqual(first["runs"], [])
        self.assertEqual(second["runs"], [])
        self.assertEqual(log_action.call_count, 1)
        self.assertIn("legacy-invalid", log_action.call_args.args[1])

    def test_orchestrator_falls_back_to_matching_workspace_agent(self):
        calls = []

        def runner(args, **kwargs):
            calls.append(args)
            if args[1:3] == ["agent", "get"]:
                return subprocess.CompletedProcess(args, 1, "", "agent not found")
            if args[1:3] == ["agent", "list"]:
                agents = {"result": {"agents": [{"agent": "claude", "agent_status": "idle",
                                                    "cwd": str(self.ws.resolve()), "pane_id": "w9:p1",
                                                    "agent_session": {"kind": "id", "value": "fallback-session"}}]}}
                return subprocess.CompletedProcess(args, 0, json.dumps(agents), "")
            if args[1:3] == ["agent", "read"]:
                return subprocess.CompletedProcess(args, 0, "fallback screen\n", "")
            return subprocess.CompletedProcess(args, 1, "", "agent not found")

        snapshot = AC.make_snapshot(self.ws, self.cfg, "ses_abcdefghijklmnop", runner)
        self.assertEqual(snapshot["orchestrator"]["herdr_state"], "idle")
        self.assertEqual(snapshot["orchestrator"]["session_id"], "fallback-session")
        self.assertEqual(snapshot["orchestrator"]["screen"], ["fallback screen"])
        self.assertIn(["herdr", "agent", "read", "w9:p1", "--source", "visible", "--lines", "40"], calls)
        self.assertTrue(AC._orchestrator_alive("orch-repo", runner, self.ws, "claude", self.cfg))

    def test_hc_named_orchestrator_snapshot_and_scrubbed_screen(self):
        self.cfg["herdr"]["backend"] = "hc"
        orch_name = AC.kitstart.agent_name(S.project_root_for(self.ws, self.cfg).name)
        runner, calls = self.fake_connectors(
            hc_status="working", hc_name=orch_name,
            read_output="visible screen\n[hc] incomplete: older output may be missing\naccess_token=sample-placeholder\n")

        snapshot = AC.make_snapshot(self.ws, self.cfg, "ses_abcdefghijklmnop", runner)

        self.assertEqual(snapshot["orchestrator"]["herdr_state"], "working")
        self.assertEqual(snapshot["orchestrator"]["screen"], ["visible screen", "access_[REDACTED]"])
        self.assertIn(["hc", "read", "--lines", "40", orch_name], calls)
        self.assertFalse(any(args[0] == "herdr" for args in calls))

    def test_hc_screen_redacts_multiline_pem_block(self):
        self.cfg["herdr"]["backend"] = "hc"
        orch_name = AC.kitstart.agent_name(S.project_root_for(self.ws, self.cfg).name)
        runner, _ = self.fake_connectors(
            hc_status="working", hc_name=orch_name,
            read_output="before\n-----BEGIN PRIVATE KEY-----\nplaceholderbody\n-----END PRIVATE KEY-----\nafter\n")

        snapshot = AC.make_snapshot(self.ws, self.cfg, "ses_abcdefghijklmnop", runner)

        self.assertEqual(snapshot["orchestrator"]["screen"], ["before", "[REDACTED]", "after"])

    def test_unnamed_hc_orchestrator_matches_workspace_and_kind(self):
        self.cfg["herdr"]["backend"] = "auto"
        runner, calls = self.fake_connectors(hc_status="working", hc_name=None, hc_app="claude-code")

        snapshot = AC.make_snapshot(self.ws, self.cfg, "ses_abcdefghijklmnop", runner)

        self.assertEqual(snapshot["orchestrator"]["herdr_state"], "working")
        self.assertIn(["hc", "ls", "--json"], calls)
        self.assertIn(["hc", "read", "--lines", "40", "t2"], calls)

    def _two_chat_backend(self):
        ws = str(self.ws.resolve())

        class Backend:
            backend = "hc"
            def agent_record(self, name):
                return ({"name": None, "pane_id": name, "kind": "claude"}, "working") if name == "t3x" \
                    else (None, "absent")
            def agent_list(self):
                return [{"kind": "claude", "cwd": ws, "pane_id": "t28", "agent_status": "idle"},
                        {"kind": "claude", "cwd": ws, "pane_id": "t3x", "agent_status": "working"}]
        return Backend()

    def test_recorded_terminal_wins_over_other_chats_in_the_folder(self):
        orch = self.ws / ".orchestrator"
        orch.mkdir(exist_ok=True)
        (orch / "orchestrator.json").write_text(json.dumps({"kind": "claude", "session_id": "s", "terminal": "t3x"}))
        _, state, target, _ = AC._herdr_record_for_workspace("orch-x", self.ws, "claude",
                                                             backends=[self._two_chat_backend()])
        self.assertEqual((state, target), ("working", "t3x"))

    def test_several_unrecorded_chats_in_the_folder_are_not_guessed(self):
        _, state, _, backend = AC._herdr_record_for_workspace("orch-x", self.ws, "claude",
                                                              backends=[self._two_chat_backend()])
        self.assertEqual((state, backend), ("unknown", None))

    def test_hc_error_status_is_unknown_in_snapshot(self):
        self.cfg["herdr"]["backend"] = "hc"
        orch_name = AC.kitstart.agent_name(S.project_root_for(self.ws, self.cfg).name)
        runner, _ = self.fake_connectors(hc_status="error", hc_name=orch_name)

        snapshot = AC.make_snapshot(self.ws, self.cfg, "ses_abcdefghijklmnop", runner)

        self.assertEqual(snapshot["orchestrator"]["herdr_state"], "unknown")
        hubschema.validate("Snapshot", snapshot)

    def test_hc_prompt_is_sent_once_to_idle_orchestrator(self):
        self.cfg["herdr"]["backend"] = "hc"
        orch_name = AC.kitstart.agent_name(S.project_root_for(self.ws, self.cfg).name)
        runner, calls = self.fake_connectors(hc_name=orch_name)

        class Client:
            def __init__(self): self.acks = []
            def ack_command(self, command_id, status, reason=None): self.acks.append((status, reason))

        client = Client()
        command = self.command("cmd_hc_idle_00000001", "prompt", {"text": "Please continue"},
                               run_id=None, decision_id=None)
        AC._deliver_command(self.ws, self.cfg, orch_name, runner, client, command, {}, [], {}, lambda: 0)

        self.assertEqual([args for args in calls if args[0] == "hc" and args[1] == "send"],
                         [["hc", "send", orch_name, "[hub] Please continue"]])
        self.assertEqual(client.acks, [("DELIVERED", None)])

    def test_hc_prompt_while_working_is_delivered_with_send(self):
        self.cfg["herdr"]["backend"] = "hc"
        orch_name = AC.kitstart.agent_name(S.project_root_for(self.ws, self.cfg).name)
        runner, calls = self.fake_connectors(hc_status="working", hc_name=orch_name)

        class Client:
            def __init__(self): self.acks = []
            def ack_command(self, command_id, status, reason=None): self.acks.append((status, reason))

        client = Client()
        command = self.command("cmd_hc_busy_00000001", "prompt", {"text": "Please continue"},
                               run_id=None, decision_id=None)
        AC._deliver_command(self.ws, self.cfg, orch_name, runner, client, command, {}, [], {}, lambda: 0)

        self.assertEqual([args for args in calls if args[0] == "hc" and args[1] == "send"],
                         [["hc", "send", orch_name, "[hub] Please continue"]])
        self.assertEqual(client.acks, [("DELIVERED", None)])

    def test_missing_hc_agent_falls_back_to_legacy(self):
        self.cfg["herdr"]["backend"] = "auto"
        runner, calls = self.fake_connectors(hc_present=False, legacy_present=True)

        snapshot = AC.make_snapshot(self.ws, self.cfg, "ses_abcdefghijklmnop", runner)

        self.assertEqual(snapshot["orchestrator"]["herdr_state"], "idle")
        self.assertIn(["hc", "get", AC.kitstart.agent_name(S.project_root_for(self.ws, self.cfg).name), "--json"], calls)
        self.assertIn(["herdr", "agent", "get", AC.kitstart.agent_name(S.project_root_for(self.ws, self.cfg).name)], calls)

    def test_saved_hc_backend_does_not_call_legacy(self):
        self.cfg["herdr"]["backend"] = "legacy"
        orch_name = AC.kitstart.agent_name(S.project_root_for(self.ws, self.cfg).name)
        session_path = AC.kitstart.session_file(self.ws)
        session_path.parent.mkdir(parents=True, exist_ok=True)
        session_path.write_text(json.dumps({"backend": "hc"}))
        runner, calls = self.fake_connectors(hc_name=orch_name)

        snapshot = AC.make_snapshot(self.ws, self.cfg, "ses_abcdefghijklmnop", runner)

        self.assertEqual(snapshot["orchestrator"]["herdr_state"], "idle")
        self.assertFalse(any(args[0] == "herdr" for args in calls))

    def test_workers_without_recorded_backend_probe_both_backends(self):
        self.cfg["herdr"]["backend"] = "hc"
        state = self._write_legacy_run("worker-backend")
        state["workers"] = {"worker-1": {"status": "BUSY", "task": "T1", "agent_name": "worker-legacy"}}
        state_path = self.ws / ".orchestrator" / "runs" / "worker-backend" / "state.json"
        state_path.write_text(json.dumps(state))
        session_path = AC.kitstart.session_file(self.ws)
        session_path.parent.mkdir(parents=True, exist_ok=True)
        session_path.write_text(json.dumps({"backend": "hc"}))
        runner, calls = self.fake_connectors(hc_present=False, legacy_present=True)

        snapshot = AC.make_snapshot(self.ws, self.cfg, "ses_abcdefghijklmnop", runner)

        worker = next(item for item in snapshot["workers"] if item["slot"] == "worker-1")
        self.assertEqual(worker["herdr_state"], "idle")
        self.assertIn(["hc", "get", "worker-legacy", "--json"], calls)
        self.assertIn(["herdr", "agent", "get", "worker-legacy"], calls)

    def test_watch_stops_after_hc_orchestrator_is_finished(self):
        self.cfg["herdr"]["backend"] = "hc"
        orch_name = AC.kitstart.agent_name(S.project_root_for(self.ws, self.cfg).name)
        runner, calls = self.fake_connectors(hc_terminal_state="finished", hc_name=orch_name)
        with FakeBackend() as backend:
            self.set_backend(backend)
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                code = AC.watch(self.ws, runner=runner, sleep=lambda _: None, max_loops=4)

        self.assertEqual(code, 0)
        goodbye = [request["body"] for request in backend.requests if request["path"].endswith("/goodbye")]
        self.assertEqual(goodbye[0]["reason"], "orchestrator_gone")
        self.assertTrue(any(args[:2] == ["hc", "get"] for args in calls))
        self.assertFalse(any(args[0] == "herdr" for args in calls))

    def test_watch_stops_without_recreating_a_deleted_workspace(self):
        runner, _calls = self.fake_connectors()
        with FakeBackend() as backend:
            self.set_backend(backend)

            def delete_workspace(_seconds):
                # Delete once the connector has said hello, so the goodbye shows the reason.
                if self.ws.exists() and any(r["path"].endswith("/hello") for r in backend.requests):
                    shutil.rmtree(self.ws)

            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                code = AC.watch(self.ws, runner=runner, sleep=delete_workspace, max_loops=4)

        self.assertEqual(code, 0)
        self.assertFalse(self.ws.exists())
        goodbye = [request["body"] for request in backend.requests if request["path"].endswith("/goodbye")]
        self.assertEqual(goodbye[0]["reason"], "manual")

    def test_enable_rewrites_only_hub_object_and_keeps_key_order(self):
        source = ('{\n  "first" : [1,  2],\n "hub" : {"enabled": false, "workspace_id": null},\n'
                  '\t"last":{"nested":true}\n}\n')
        self.config_path.write_text(source)
        cfg = {"first": [1, 2], "hub": {"enabled": False, "workspace_id": None},
               "last": {"nested": True}}
        with mock.patch.object(AC, "load_config", return_value=cfg), mock.patch.object(AC, "ping", return_value={}), \
                redirect_stdout(StringIO()):
            self.assertEqual(AC.command_enable(self.ws, None), 0)
        updated = self.config_path.read_text()
        self.assertIn('  "first" : [1,  2],', updated)
        self.assertIn(',\n\t"last":{"nested":true}', updated)
        saved = json.loads(updated)
        self.assertEqual(list(saved), ["first", "hub", "last"])
        self.assertEqual(list(saved["hub"]), ["enabled", "workspace_id", "url", "upload", "screen_lines"])

    def test_enable_inserts_hub_without_reformatting_existing_config(self):
        cfg = dict(self.cfg)
        cfg.pop("hub")
        source = json.dumps(cfg, indent=2) + "\n"
        self.config_path.write_text(source)
        with mock.patch.object(AC, "ping", return_value={}), redirect_stdout(StringIO()):
            self.assertEqual(AC.main(["enable"], workspace_root=self.ws), 0)
        updated = self.config_path.read_text()
        self.assertIn('"pool": {\n', updated)
        self.assertTrue(updated.startswith(source[:source.index('"pool"')]))
        saved = json.loads(updated)
        self.assertTrue(saved["hub"]["enabled"])
        self.assertEqual(S.validate_config(saved), [])

    def test_ping_rejects_unsupported_protocol(self):
        response = {"protocol": 1, "min_protocol": 1, "server_time": "2026-10-28T08:00:00Z", "version": "1.0.0"}
        with mock.patch.object(AC, "http_request", return_value=(200, response)):
            with self.assertRaisesRegex(RuntimeError, "protocol 2 is required; update agent-kit"):
                AC.ping("http://127.0.0.1:7420")

    def test_legacy_agent_screen_setting_migrates(self):
        self.cfg["hub"]["upload"] = {"documents": False, "diffs": True, "agent_screens": False}
        self.config_path.write_text(json.dumps(self.cfg))
        loaded = AC.load_config(self.ws)
        self.assertEqual(loaded["hub"]["upload"],
                         {"documents": False, "diffs": True, "orchestrator_screen": False})
        saved = json.loads(self.config_path.read_text())
        self.assertNotIn("agent_screens", saved["hub"]["upload"])

    def test_sync_dry_run_validates_messages_and_mappings(self):
        self.sample_run()
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(AC.main(["sync", "--dry-run", "--json"], workspace_root=self.ws,
                                     runner=self.fake_herdr()), 0)
        data = json.loads(output.getvalue())
        hubschema.validate("HelloRequest", data["hello"])
        hubschema.validate("Snapshot", data["snapshot"])
        for key, definition in (("decisions", "DecisionsBatch"), ("events", "EventsBatch"),
                                ("documents", "DocumentsBatch")):
            for message in data[key]: hubschema.validate(definition, message)
        decisions = {d["decision_id"]: d for batch in data["decisions"] for d in batch["decisions"]}
        self.assertEqual((decisions["D1"]["agent"], decisions["D2"]["agent"]), ("worker-1", "orchestrator"))
        self.assertIsNotNone(decisions["D1"]["expires_at"])
        hubschema.validate("Decision", decisions["D1"])
        self.assertEqual(decisions["D1"]["options"][0]["consequence"], "preserves current behavior")
        self.assertEqual(decisions["D1"]["evidence"][0]["bad"], True)
        self.assertIsNotNone(decisions["D1"]["note"])
        self.assertEqual(decisions["D3"]["approval"]["command"], "python3 -m formatter")
        self.assertIsNotNone(decisions["D2"]["followup"])
        state = self.s.store.load("r1")
        expected_since = next(e["at"] for e in reversed(state["events"])
                              if e.get("kind") == "worker" and e.get("worker") == "worker-1")
        worker = next(w for w in data["snapshot"]["workers"] if w["slot"] == "worker-1")
        self.assertEqual(worker["since"], expected_since)
        self.assertEqual(AC._newest_worker_since({}, "worker-1", {"session_started_at": "fallback"}), "fallback")
        docs = [doc for batch in data["documents"] for doc in batch["documents"]]
        paths = {doc["path"] for doc in docs}
        self.assertIn(".orchestrator/runs/r1/final-report.md", paths)
        self.assertIn(".orchestrator/runs/r1/final.diff", paths)
        self.assertFalse(any(path.startswith("packets/") for path in paths))
        self.assertEqual(data["snapshot"]["runs"][0]["title"], "Run title")
        self.assertEqual(data["snapshot"]["runs"][0]["goal"], "A test run goal.")
        self.assertIsNotNone(data["snapshot"]["runs"][0]["tasks"][0]["summary"])
        self.assertNotIn("owned_paths", data["snapshot"]["runs"][0]["tasks"][0])
        self.assertNotIn("packet", data["snapshot"]["runs"][0]["tasks"][0])
        self.assertTrue(all("screen" not in worker for worker in data["snapshot"]["workers"]))
        self.assertEqual(data["snapshot"]["orchestrator_last_activity_at"], state["events"][-1]["at"])
        self.assertIn(".orchestrator/runs/r1/research/round-1.md", paths)
        self.assertFalse(any(doc["kind"] == "review" for doc in docs))

    def test_inbox_decisions_and_documents_sync_without_snapshot_run(self):
        self.sample_run()
        question = self.s.inbox_ask("Question", "Pick one.", ["A=Keep", "B=Change"], "A")
        data = AC.build_sync(self.ws, self.cfg, "ses_abcdefghijklmnop", self.fake_herdr())
        self.assertEqual([run["run_id"] for run in data["snapshot"]["runs"]], ["r1"])
        decisions = [decision for batch in data["decisions"] for decision in batch["decisions"]]
        self.assertTrue(any(item["run_id"] == "inbox" and item["decision_id"] == question["decision"]
                            for item in decisions))
        documents = [document for batch in data["documents"] for document in batch["documents"]]
        self.assertTrue(any(document["path"] == f".orchestrator/runs/inbox/decisions/{question['decision']}.md"
                            and document["run_id"] == "inbox" for document in documents))
        self.assertIn("inbox", [state["run_id"] for state in AC.load_runs(self.ws)])

    def test_plan_review_and_published_documents_are_uploaded_and_unpublish_deletes(self):
        self.sample_run()
        plan_path = self.ws / "plans" / "example" / "plan.md"
        review_path = self.ws / "plans" / "reports" / "review-t1.md"
        side_path = self.ws / "docs" / "notes.md"
        for path, content in ((plan_path, "# Example plan\n"), (review_path, "# Review\n"),
                              (side_path, "# Side note\n")):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        state = self.s.store.load("r1")
        state["plan_path"] = "plans/example/plan.md"
        state["tasks"]["T1"]["reviews"] = [{"report_path": "plans/reports/review-t1.md"}]
        self.s.store.save(state)
        AC.publish_document(self.ws, "docs/notes.md", "r1", "Custom note")
        manifest = json.loads(AC.published_manifest_path(self.ws).read_text())
        self.assertEqual({entry["path"]: entry["kind"] for entry in manifest}, {
            "docs/notes.md": "other"})
        docs, _, _, refs = AC.make_documents(self.ws, AC.load_runs(self.ws), self.cfg)
        by_path = {doc["path"]: doc for doc in docs}
        self.assertEqual((by_path["plans/example/plan.md"]["kind"], by_path["plans/example/plan.md"]["run_id"]),
                         ("plan", "r1"))
        self.assertEqual((by_path["plans/reports/review-t1.md"]["kind"],
                          by_path["plans/reports/review-t1.md"]["run_id"]), ("review", "r1"))
        self.assertEqual(by_path["docs/notes.md"]["title"], "Custom note")
        remote = {doc["path"]: doc["sha256"] for doc in docs}
        self.assertTrue(AC.unpublish_document(self.ws, "docs/notes.md"))
        review_path.unlink()
        _, _, deleted, _ = AC.make_documents(self.ws, AC.load_runs(self.ws), self.cfg, remote)
        self.assertIn("docs/notes.md", deleted)
        self.assertIn("plans/reports/review-t1.md", deleted)

    def test_publish_refuses_outside_secret_wrong_type_and_large_files(self):
        outside = Path(self.tmp.name) / "outside.md"
        outside.write_text("outside\n")
        with self.assertRaisesRegex(ValueError, "inside the workspace"):
            AC.publish_document(self.ws, str(outside))
        secret = self.ws / "id_rsa.md"
        secret.write_text("private placeholder\n")
        with self.assertRaisesRegex(ValueError, "non-secret"):
            AC.publish_document(self.ws, "id_rsa.md")
        unsupported = self.ws / "script.py"
        unsupported.write_text("pass\n")
        with self.assertRaisesRegex(ValueError, "non-secret"):
            AC.publish_document(self.ws, "script.py")
        large = self.ws / "large.md"
        large.write_bytes(b"x" * (AC.MAX_PUBLISHED_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "512 KB"):
            AC.publish_document(self.ws, "large.md")

    def test_agentctl_ask_forwards_to_scheduler_inbox(self):
        output = StringIO()
        with redirect_stdout(output):
            code = AC.main(["ask", "--title", "Which?", "--question", "Choose.",
                            "--option", "A=Keep", "--option", "B=Change", "--recommend", "A",
                            "--deadline", "2.5"],
                           workspace_root=self.ws)
        self.assertEqual(code, 0)
        self.assertIn("decision: D1", output.getvalue())
        self.assertIn("scheduler.py decision wait --run inbox --id D1", output.getvalue())
        decision = self.s.store.load("inbox")["decisions"]["D1"]
        self.assertEqual(S.expires_at(decision) - S._utc_datetime(decision["created_at"]),
                         S._dt.timedelta(hours=2.5))

    def test_hub_sync_prunes_old_non_open_inbox_decisions(self):
        self.s = self.new_scheduler()
        first = self.s.inbox_ask("Question 1", "Choose.", ["A=Keep", "B=Change"], "A")["decision"]
        self.s.decision_answer("inbox", first, "A", quote="A")
        state = self.s.store.load("inbox")
        original = dict(state["decisions"][first], created_at="2026-10-28T00:00:00Z")
        state["decisions"][first] = original
        decisions_dir = self.s.store.run_dir("inbox") / "decisions"
        for number in range(2, 102):
            decision_id = f"D{number}"
            decision = dict(original, id=decision_id, created_at=f"2026-10-29T00:00:{number % 60:02d}Z")
            state["decisions"][decision_id] = decision
            (decisions_dir / f"{decision_id}.md").write_text(f"# {decision_id}\n")
        self.s.store.save(state)
        with FakeBackend() as backend:
            self.set_backend(backend)
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                self.assertEqual(AC.watch(self.ws, runner=self.fake_herdr(), sleep=lambda _: None,
                                          no_orchestrator=True, max_loops=1), 0)
        pruned = self.s.store.load("inbox")
        self.assertNotIn(first, pruned["decisions"])
        self.assertFalse((decisions_dir / f"{first}.md").exists())

    def test_hub_sync_sends_an_answer_while_another_command_holds_the_lock(self):
        self.s = self.new_scheduler()
        did = self.s.inbox_ask("Question 1", "Choose.", ["A=Keep", "B=Change"], "A")["decision"]
        self.s.decision_answer("inbox", did, "A", quote="A")
        short_lock = functools.partialmethod(S.Store.lock, timeout=0)
        with FakeBackend() as backend, self.s.store.lock(), mock.patch.object(S.Store, "lock", short_lock):
            self.set_backend(backend)
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                self.assertEqual(AC.watch(self.ws, runner=self.fake_herdr(), sleep=lambda _: None,
                                          no_orchestrator=True, max_loops=1), 0)
        log = (self.ws / ".orchestrator" / "hub-connector.log").read_text()
        self.assertIn("hello and sync complete", log)
        self.assertNotIn("backend offline", log)

    def test_document_truncation_and_secret_path_refusal(self):
        large = self.ws / "large.md"
        large.write_text("# Large file\n" + "z" * (AC.MAX_DOCUMENT_BYTES + 32))
        doc = AC.make_document(self.ws, "large.md", "r1", "research")
        self.assertTrue(doc["truncated"])
        self.assertLessEqual(doc["bytes"], AC.MAX_DOCUMENT_BYTES)
        self.assertIn("truncated: full file on your computer", doc["content"])
        self.assertEqual(doc["sha256"], hashlib.sha256(doc["content"].encode()).hexdigest())
        (self.ws / "credentials.json").write_text("private placeholder")
        self.assertIsNone(AC.make_document(self.ws, "credentials.json", "r1", "research"))
        self.assertIsNone(AC.make_document(self.ws, "../outside.md", "r1", "research"))

    def test_scrubber_covers_patterns_and_pem(self):
        raw = ("sk-abcdefghijklmnop AKIA1234567890ABCDEF Bearer abcdefghijklmnop== "
               "password=hunter2 passwd:secret secret = abc token:123 "
               "-----BEGIN PRIVATE KEY-----\nprivate material\n-----END PRIVATE KEY-----")
        cleaned = AC.scrub(raw)
        for value in ("abcdefghijklmnop", "1234567890ABCDEF", "hunter2", "private material"):
            self.assertNotIn(value, cleaned)
        self.assertGreaterEqual(cleaned.count("[REDACTED]"), 6)

    def test_watch_hello_full_push_and_validates_every_request(self):
        self.sample_run()
        with FakeBackend() as backend:
            self.set_backend(backend)
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                code = AC.watch(self.ws, runner=self.fake_herdr(), sleep=lambda _: None,
                                no_orchestrator=True, max_loops=1)
        self.assertEqual(code, 0)
        paths = [request["path"] for request in backend.requests]
        for suffix in ("/agent/hello", "/snapshot", "/decisions", "/events", "/documents", "/goodbye"):
            self.assertTrue(any(path.endswith(suffix) for path in paths), suffix)
        self.assertTrue(any(path.endswith("/commands") for path in paths))
        command_request = next(r for r in backend.requests if r["path"].endswith("/commands"))
        self.assertEqual(parse_qs(command_request["query"]), {"wait": ["5"]})
        self.assertTrue(all(r["protocol"] == "2" and r["authorized"] for r in backend.requests))
        self.assertFalse(backend.invalid)

    def test_watch_retries_connect_when_key_appears_after_start(self):
        self.sample_run()
        reads = {"count": 0}
        original_read_key = AC.read_key

        def delayed_key(*args, **kwargs):
            reads["count"] += 1
            if reads["count"] < 3:
                raise RuntimeError("connector key is not ready")
            return original_read_key(*args, **kwargs)

        with FakeBackend() as backend:
            self.set_backend(backend)
            with mock.patch.object(AC, "read_key", side_effect=delayed_key), \
                    redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                self.assertEqual(AC.watch(self.ws, runner=self.fake_herdr(), sleep=lambda _: None,
                                          no_orchestrator=True, max_loops=1), 0)
        self.assertEqual(reads["count"], 3)
        self.assertTrue(any(request["path"].endswith("/agent/hello") for request in backend.requests))

    def test_watch_answer_records_hub_attribution_and_delivers_notice(self):
        self.sample_run()
        second = self.s.decision_ask("r1", "question", "Another choice", "Pick one.",
                                     ["A=Use current", "B=Change it"])["decision"]
        commands = [
            self.command("cmd_aaaaaaaaaaaaaaaa", "answer", {"choice": "A", "note": "Keep this choice"}),
            self.command("cmd_hhhhhhhhhhhhhhhh", "answer", {"choice": "A"}, decision_id=second,
                         created_at="2026-10-29T00:01:00Z"),
        ]
        prompts = []

        def runner(args, **kwargs):
            if args[1:3] == ["agent", "prompt"]:
                prompts.append(args[4])
                return subprocess.CompletedProcess(args, 0, "{}", "")
            return self.fake_herdr()(args, **kwargs)

        with FakeBackend(commands=commands) as backend:
            self.set_backend(backend)
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                self.assertEqual(AC.watch(self.ws, runner=runner, sleep=lambda _: None,
                                          no_orchestrator=True, max_loops=1), 0)
        answer = self.s.store.load("r1")["decisions"]["D3"]["answer"]
        self.assertEqual((answer["channel"], answer["by"], answer["quote"]), ("hub", "alice", "Keep this choice"))
        self.assertEqual(self.s.store.load("r1")["decisions"][second]["answer"]["quote"], "Use current")
        self.assertEqual([ack["body"] for ack in backend.acks], [
            {"status": "DELIVERED", "reason": None}, {"status": "DELIVERED", "reason": None}])
        self.assertEqual(prompts, [
            "[hub] D3 answered by alice: A (Allow). It is recorded; carry it out with --decision D3.",
            f"[hub] {second} answered by alice: A (Use current). It is recorded; carry it out with --decision {second}."])
        self.assertTrue(all(r["authorized"] for r in backend.requests))
        self.assertFalse(backend.invalid)

    def test_watch_reply_to_open_question_is_recorded_as_its_answer(self):
        self.sample_run()
        question = self.s.decision_ask("r1", "question", "Push now?", "Push the branch?",
                                       ["A=Push", "B=Not yet"])["decision"]
        command = self.command("cmd_iiiiiiiiiiiiiiii", "reply", {"text": "Fix the wording first"},
                               decision_id=question)
        prompts = []

        def runner(args, **kwargs):
            if args[1:3] == ["agent", "prompt"]:
                prompts.append(args[4])
                return subprocess.CompletedProcess(args, 0, "{}", "")
            return self.fake_herdr()(args, **kwargs)

        with FakeBackend(commands=[command]) as backend:
            self.set_backend(backend)
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                self.assertEqual(AC.watch(self.ws, runner=runner, sleep=lambda _: None,
                                          no_orchestrator=True, max_loops=1), 0)
        decision = self.s.store.load("r1")["decisions"][question]
        self.assertEqual(decision["status"], "ANSWERED")
        self.assertEqual((decision["answer"]["choice"], decision["answer"]["label"], decision["answer"]["quote"]),
                         ("reply", "Replied in text", "Fix the wording first"))
        self.assertEqual(backend.acks[0]["body"], {"status": "DELIVERED", "reason": None})
        self.assertEqual(prompts, [f'[hub] {question} answered by alice with a reply: "Fix the wording first". '
                                   f"It is recorded; carry it out with --decision {question}."])

    def test_watch_scheduler_refusal_is_rejected_with_exact_message(self):
        self.sample_run()
        command = self.command("cmd_bbbbbbbbbbbbbbbb", "answer", {"choice": "Z"})
        with FakeBackend(commands=[command]) as backend:
            self.set_backend(backend)
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                self.assertEqual(AC.watch(self.ws, runner=self.fake_herdr(), sleep=lambda _: None,
                                          no_orchestrator=True, max_loops=1), 0)
        self.assertEqual(backend.acks[0]["body"], {
            "status": "REJECTED", "reason": "'Z' is not an option of D3: ['A', 'B']"})
        self.assertEqual(self.s.store.load("r1")["decisions"]["D3"]["status"], "PENDING")

    def test_watch_reply_and_prompt_texts_are_typed_oldest_first(self):
        self.sample_run()
        commands = [
            self.command("cmd_cccccccccccccccc", "prompt", {"text": "Check the result"}, run_id=None,
                         decision_id=None, created_at="2026-10-29T00:01:00Z"),
            self.command("cmd_dddddddddddddddd", "reply", {"text": "I prefer A"},
                         created_at="2026-10-29T00:00:00Z"),
        ]
        prompts = []

        def runner(args, **kwargs):
            if args[1:3] == ["agent", "prompt"]:
                prompts.append(args[4])
                return subprocess.CompletedProcess(args, 0, "{}", "")
            return self.fake_herdr()(args, **kwargs)

        with FakeBackend(commands=commands) as backend:
            self.set_backend(backend)
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                self.assertEqual(AC.watch(self.ws, runner=runner, sleep=lambda _: None,
                                          no_orchestrator=True, max_loops=1), 0)
        self.assertEqual(prompts, ['[hub] reply to D3 from alice: "I prefer A"', "[hub] Check the result"])
        self.assertEqual([ack["body"]["status"] for ack in backend.acks], ["DELIVERED", "DELIVERED"])
        self.assertFalse(backend.invalid)

    def test_watch_blocked_orchestrator_holds_reply(self):
        command = self.command("cmd_eeeeeeeeeeeeeeee", "reply", {"text": "Please continue"})
        with FakeBackend(commands=[command]) as backend:
            self.set_backend(backend)
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                self.assertEqual(AC.watch(self.ws, runner=self.fake_herdr("blocked"), sleep=lambda _: None,
                                          no_orchestrator=True, max_loops=1), 0)
        self.assertEqual(backend.acks[0]["body"], {"status": "HELD", "reason": AC.HUB_HELD_REASON})
        self.assertFalse((self.ws / ".orchestrator" / "hub-log.jsonl").exists())

    def test_watch_uses_one_second_poll_while_command_is_scheduled(self):
        command = self.command("cmd_eeeeeeeeeeeeeeee", "prompt", {"text": "Please continue"},
                               run_id=None, decision_id=None)
        with FakeBackend(commands=[command]) as backend:
            self.set_backend(backend)
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                self.assertEqual(AC.watch(self.ws, runner=self.fake_herdr("working"), sleep=lambda _: None,
                                          no_orchestrator=True, max_loops=2), 0)
        waits = [parse_qs(request["query"]).get("wait") for request in backend.requests
                 if request["path"].endswith("/commands")]
        self.assertEqual(waits, [["5"], ["1"]])
        self.assertEqual([ack["body"]["status"] for ack in backend.acks], ["HELD", "HELD"])

    def test_retry_schedule_timings_and_idle_only_held_delivery(self):
        item = AC._new_delivery_schedule("notice", "text", 100)
        due = [item["next_at"]]
        for _ in range(8):
            AC._advance_delivery_schedule(item)
            due.append(item["next_at"])
        self.assertEqual(due, [101, 103, 107, 115, 131, 147, 163, 179, 211])

        class Client:
            def __init__(self):
                self.acks = []

            def ack_command(self, command_id, status, reason=None):
                self.acks.append((status, reason))

        current = {"time": 0, "state": "working", "prompts": []}

        def runner(args, **kwargs):
            if args[1:3] == ["agent", "get"]:
                result = {"result": {"agent": {"agent_status": current["state"]}}}
                return subprocess.CompletedProcess(args, 0, json.dumps(result), "")
            if args[1:3] == ["agent", "prompt"]:
                current["prompts"].append(args[4])
                return subprocess.CompletedProcess(args, 0, "{}", "")
            return subprocess.CompletedProcess(args, 1, "", "agent not found")

        client, records, notices, commands = Client(), {}, [], {}
        command = self.command("cmd_iiiiiiiiiiiiiiii", "prompt", {"text": "Run it"},
                               run_id=None, decision_id=None)
        clock = lambda: current["time"]
        AC._deliver_command(self.ws, self.cfg, "orch-repo", runner, client, command,
                            records, notices, commands, clock)
        next_at = commands[command["id"]]["next_at"]
        AC._deliver_command(self.ws, self.cfg, "orch-repo", runner, client, command,
                            records, notices, commands, clock)
        self.assertEqual(commands[command["id"]]["next_at"], next_at)
        self.assertEqual(client.acks, [("HELD", AC.HUB_HELD_REASON), ("HELD", AC.HUB_HELD_REASON)])
        current["time"] = 0.9
        AC._retry_hub_commands(self.ws, "orch-repo", self.cfg, runner, client, records, commands, clock)
        self.assertEqual(current["prompts"], [])
        current.update(time=1, state="working")
        AC._retry_hub_commands(self.ws, "orch-repo", self.cfg, runner, client, records, commands, clock)
        self.assertEqual(commands[command["id"]]["next_at"], 3)
        current.update(time=3, state="idle")
        AC._retry_hub_commands(self.ws, "orch-repo", self.cfg, runner, client, records, commands, clock)
        self.assertEqual(current["prompts"], ["[hub] Run it"])
        self.assertEqual(client.acks[-1], ("DELIVERED", None))
        self.assertNotIn(command["id"], commands)

    def test_working_hc_delivers_answer_notice_without_retry(self):
        class Client:
            def __init__(self):
                self.acks = []

            def ack_command(self, command_id, status, reason=None):
                self.acks.append((status, reason))

        self.sample_run()
        self.cfg["herdr"]["backend"] = "hc"
        runner, calls = self.fake_connectors(hc_status="working")
        client, records, notices, commands = Client(), {}, [], {}
        command = self.command("cmd_hc_answer_000001", "answer", {"choice": "A"})

        AC._deliver_command(self.ws, self.cfg, "orch-repo", runner, client, command,
                            records, notices, commands, lambda: 0)

        sends = [call for call in calls if call[:2] == ["hc", "send"]]
        self.assertEqual(sends, [["hc", "send", "t2",
                                  "[hub] D3 answered by alice: A (Allow). It is recorded; "
                                  "carry it out with --decision D3."]])
        self.assertEqual(client.acks, [("DELIVERED", None)])
        self.assertEqual(notices, [])
        self.assertEqual(commands, {})

    def test_ticket_answer_and_question_reply_reach_the_owning_chat(self):
        self.sample_run()
        self.add_ticket("ticket-a", "ABC-12")
        state = self.s.store.load("r1")
        state["ticket"] = "ticket-a"
        self.s.store.save(state)
        question_id = self.s.decision_ask(
            "r1", "question", "Question", "Choose.", ["A=Yes", "B=No"], task="T1", recommend="A")["decision"]
        self.cfg["herdr"]["backend"] = "hc"
        calls = []
        runner = self.ticket_hc_runner({"ticket-a": {"state": "working"}}, calls)

        class Client:
            def __init__(self):
                self.acks = []

            def ack_command(self, command_id, status, reason=None):
                self.acks.append((status, reason))

        client, records, notices, retries = Client(), {}, [], {}
        answer = self.command("cmd_ticket_answer_0001", "answer", {"choice": "A"})
        reply = self.command("cmd_ticket_reply_0001", "reply", {"text": "Yes"}, decision_id=question_id)
        for command in (answer, reply):
            AC._deliver_command(self.ws, self.cfg, "orch-repo", runner, client, command,
                                records, notices, retries, lambda: 0)
        sends = [call for call in calls if call[:2] == ["hc", "send"]]
        self.assertEqual([call[2] for call in sends], ["ticket-a", "ticket-a"])
        self.assertEqual(client.acks, [("DELIVERED", None), ("DELIVERED", None)])

    def test_two_ticket_runs_deliver_to_their_own_chats(self):
        self.sample_run()
        self.add_ticket("ticket-a", "ABC-12")
        self.add_ticket("ticket-b", "ABC-13")
        state = self.s.store.load("r1")
        state.update(ticket="ticket-a", status="FAILED")
        self.s.store.save(state)
        self.s.create_run("r2", [self.task("T2", trivial=True)], ticket="ABC-13")
        decision_id = self.s.decision_ask("r2", "question", "Run?", "Allow?",
                                          ["A=Allow", "B=Decline"], task="T2", recommend="A")["decision"]
        self.cfg["herdr"]["backend"] = "hc"
        calls = []
        runner = self.ticket_hc_runner({"ticket-a": {"state": "working"},
                                        "ticket-b": {"state": "working"}}, calls)

        class Client:
            def __init__(self):
                self.acks = []

            def ack_command(self, command_id, status, reason=None):
                self.acks.append((status, reason))

        client, records, notices, retries = Client(), {}, [], {}
        commands = (self.command("cmd_ticket_a_answer_01", "answer", {"choice": "A"}),
                    self.command("cmd_ticket_b_answer_01", "answer", {"choice": "A"},
                                 run_id="r2", decision_id=decision_id))
        for command in commands:
            AC._deliver_command(self.ws, self.cfg, "orch-repo", runner, client, command,
                                records, notices, retries, lambda: 0)
        sends = [call for call in calls if call[:2] == ["hc", "send"]]
        self.assertEqual([call[2] for call in sends], ["ticket-a", "ticket-b"])
        self.assertEqual(client.acks, [("DELIVERED", None), ("DELIVERED", None)])

    def test_closed_ticket_answer_is_reported_to_leader(self):
        self.sample_run()
        self.add_ticket("ticket-a", "ABC-12")
        state = self.s.store.load("r1")
        state["ticket"] = "ticket-a"
        self.s.store.save(state)
        self.cfg["herdr"]["backend"] = "hc"
        calls = []
        runner = self.ticket_hc_runner({"orch-repo": {"state": "working"},
                                        "ticket-a": {"state": "working", "present": False}}, calls)

        class Client:
            def __init__(self):
                self.acks = []

            def ack_command(self, command_id, status, reason=None):
                self.acks.append((status, reason))

        client = Client()
        command = self.command("cmd_ticket_closed_answer_1", "answer", {"choice": "A"})
        AC._deliver_command(self.ws, self.cfg, "orch-repo", runner, client, command, {}, [], {}, lambda: 0)
        sends = [call for call in calls if call[:2] == ["hc", "send"]]
        self.assertEqual(len(sends), 1)
        self.assertEqual(sends[0][2], "orch-repo")
        self.assertIn("The chat of ticket ABC-12 is closed; the answer is saved.", sends[0][3])
        self.assertIn("agent-kit ticket open ABC-12. Don't carry it out here.", sends[0][3])
        self.assertEqual(client.acks, [("DELIVERED", None)])

    def test_closed_non_answer_reply_says_message_was_not_delivered(self):
        self.sample_run()
        self.add_ticket("ticket-a", "ABC-12")
        state = self.s.store.load("r1")
        state["ticket"] = "ticket-a"
        self.s.store.save(state)
        self.cfg["herdr"]["backend"] = "hc"
        calls = []
        runner = self.ticket_hc_runner({"orch-repo": {"state": "working"},
                                        "ticket-a": {"state": "working", "present": False}}, calls)

        class Client:
            def __init__(self):
                self.acks = []

            def ack_command(self, command_id, status, reason=None):
                self.acks.append((status, reason))

        client = Client()
        command = self.command("cmd_ticket_closed_reply_1", "reply", {"text": "Please inspect"})
        AC._deliver_command(self.ws, self.cfg, "orch-repo", runner, client, command, {}, [], {}, lambda: 0)
        send = next(call for call in calls if call[:2] == ["hc", "send"])
        self.assertEqual(send[2], "orch-repo")
        self.assertIn("the message was not delivered there", send[3])
        self.assertNotIn("the answer is saved", send[3])

    def test_ticket_target_is_rechecked_after_chat_closes_between_retries(self):
        self.sample_run()
        self.add_ticket("ticket-a", "ABC-12")
        state = self.s.store.load("r1")
        state["ticket"] = "ticket-a"
        self.s.store.save(state)
        self.cfg["herdr"]["backend"] = "hc"
        calls = []
        terminals = {"orch-repo": {"state": "working"}, "ticket-a": {"state": "blocked"}}
        runner = self.ticket_hc_runner(terminals, calls)

        class Client:
            def __init__(self):
                self.acks = []

            def ack_command(self, command_id, status, reason=None):
                self.acks.append((status, reason))

        client, notices = Client(), []
        command = self.command("cmd_ticket_retry_close_1", "answer", {"choice": "A"})
        AC._deliver_command(self.ws, self.cfg, "orch-repo", runner, client, command, {}, notices, {}, lambda: 0)
        self.assertEqual(len(notices), 1)
        self.assertEqual(notices[0]["run_id"], "r1")
        terminals["ticket-a"]["present"] = False
        AC._retry_hub_notices(self.ws, "orch-repo", self.cfg, runner, notices, lambda: 1)
        send = next(call for call in calls if call[:2] == ["hc", "send"])
        self.assertEqual(send[2], "orch-repo")
        self.assertIn("the answer is saved", send[3])
        self.assertEqual(notices, [])
        self.assertEqual(client.acks, [("DELIVERED", None)])

    def test_unknown_ticket_target_retries_without_sending_to_leader(self):
        self.sample_run()
        self.add_ticket("ticket-a", "ABC-12")
        state = self.s.store.load("r1")
        state["ticket"] = "ticket-a"
        self.s.store.save(state)
        self.cfg["herdr"]["backend"] = "hc"
        calls = []
        runner = self.ticket_hc_runner({"orch-repo": {"state": "working"},
                                        "ticket-a": {"state": "unknown"}}, calls)

        class Client:
            def __init__(self):
                self.acks = []

            def ack_command(self, command_id, status, reason=None):
                self.acks.append((status, reason))

        client, notices = Client(), []
        command = self.command("cmd_ticket_unknown_1", "answer", {"choice": "A"})
        AC._deliver_command(self.ws, self.cfg, "orch-repo", runner, client, command, {}, notices, {}, lambda: 0)
        AC._retry_hub_notices(self.ws, "orch-repo", self.cfg, runner, notices, lambda: 1)
        self.assertEqual(len(notices), 1)
        self.assertFalse(any(call[:2] == ["hc", "send"] for call in calls))
        self.assertEqual(client.acks, [("DELIVERED", None)])

    def test_ticket_terminal_from_another_workspace_is_treated_as_closed(self):
        self.sample_run()
        self.add_ticket("ticket-a", "ABC-12")
        state = self.s.store.load("r1")
        state["ticket"] = "ticket-a"
        self.s.store.save(state)
        self.cfg["herdr"]["backend"] = "hc"
        other = Path(self.tmp.name) / "other-workspace"
        calls = []
        runner = self.ticket_hc_runner({"orch-repo": {"state": "working"},
                                        "ticket-a": {"state": None, "cwd": str(other)}}, calls)

        class Client:
            def ack_command(self, command_id, status, reason=None):
                pass

        command = self.command("cmd_ticket_other_workspace_1", "answer", {"choice": "A"})
        AC._deliver_command(self.ws, self.cfg, "orch-repo", runner, Client(), command, {}, [], {}, lambda: 0)
        send = next(call for call in calls if call[:2] == ["hc", "send"])
        self.assertEqual(send[2], "orch-repo")
        self.assertIn("The chat of ticket ABC-12 is closed", send[3])

    def test_workspace_cwd_fallback_ignores_ticket_chat(self):
        self.add_ticket("ticket-a", "ABC-12", "ticket-a")
        (self.ws / ".orchestrator" / "orchestrator.json").write_text(json.dumps({"terminal": "ticket-a"}))
        self.cfg["herdr"]["backend"] = "hc"
        calls = []
        runner = self.ticket_hc_runner({"ticket-a": {"state": "working"}}, calls)
        record, state, target, _ = AC._herdr_record_for_workspace("orch-repo", self.ws, "claude", runner)
        self.assertIsNone(record)
        self.assertEqual((state, target), ("absent", "orch-repo"))

    def test_unknown_recorded_ticket_terminal_is_not_used_as_leader(self):
        self.add_ticket("ticket-a", "ABC-12", "ticket-a")
        (self.ws / ".orchestrator" / "orchestrator.json").write_text(json.dumps({"terminal": "ticket-a"}))
        self.cfg["herdr"]["backend"] = "hc"
        calls = []
        runner = self.ticket_hc_runner({"ticket-a": {"state": "unknown"}}, calls)
        record, state, target, _ = AC._herdr_record_for_workspace("orch-repo", self.ws, "claude", runner)
        self.assertIsNone(record)
        self.assertEqual((state, target), ("absent", "orch-repo"))

    def test_ticket_chat_is_not_the_leader_when_its_saved_terminal_is_missing_or_stale(self):
        (self.ws / ".orchestrator").mkdir(exist_ok=True)
        (self.ws / ".orchestrator" / "orchestrator.json").write_text(json.dumps({"terminal": "ticket-a"}))
        self.cfg["herdr"]["backend"] = "hc"
        for saved in (None, "t-old"):
            with self.subTest(saved=saved):
                self.add_ticket("ticket-a", "ABC-12", saved)
                runner = self.ticket_hc_runner({"ticket-a": {"state": "working"}}, [])
                record, state, target, _ = AC._herdr_record_for_workspace("orch-repo", self.ws, "claude", runner)
                self.assertIsNone(record)
                self.assertEqual((state, target), ("absent", "orch-repo"))

    def test_blocked_hc_prompt_stays_held(self):
        class Client:
            def __init__(self):
                self.acks = []

            def ack_command(self, command_id, status, reason=None):
                self.acks.append((status, reason))

        self.cfg["herdr"]["backend"] = "hc"
        runner, calls = self.fake_connectors(hc_status="blocked")
        client, commands = Client(), {}
        command = self.command("cmd_hc_blocked_0001", "prompt", {"text": "Run the check"},
                               run_id=None, decision_id=None)

        AC._deliver_command(self.ws, self.cfg, "orch-repo", runner, client, command,
                            {}, [], commands, lambda: 0)

        self.assertFalse(any(call[:2] == ["hc", "send"] for call in calls))
        self.assertEqual(client.acks, [("HELD", AC.HUB_HELD_REASON)])
        self.assertIn(command["id"], commands)

    def test_working_legacy_prompt_stays_held(self):
        class Client:
            def __init__(self):
                self.acks = []

            def ack_command(self, command_id, status, reason=None):
                self.acks.append((status, reason))

        self.cfg["herdr"]["backend"] = "legacy"
        runner, calls = self.fake_connectors(hc_present=False, legacy_present=True,
                                             legacy_status="working")
        client, commands = Client(), {}
        command = self.command("cmd_legacy_working_001", "prompt", {"text": "Run the check"},
                               run_id=None, decision_id=None)

        AC._deliver_command(self.ws, self.cfg, "orch-repo", runner, client, command,
                            {}, [], commands, lambda: 0)

        self.assertFalse(any(call[:2] == ["herdr", "agent", "prompt"] for call in calls))
        self.assertEqual(client.acks, [("HELD", AC.HUB_HELD_REASON)])
        self.assertIn(command["id"], commands)

    def test_hc_send_failure_retries_answer_and_fails_phone_prompt(self):
        class Client:
            def __init__(self):
                self.acks = []

            def ack_command(self, command_id, status, reason=None):
                self.acks.append((status, reason))

        self.sample_run()
        self.cfg["herdr"]["backend"] = "hc"
        base_runner, calls = self.fake_connectors(hc_status="working")

        def failed_send_runner(args, **kwargs):
            args = list(args)
            if args[:2] == ["hc", "send"]:
                calls.append(args)
                return subprocess.CompletedProcess(args, 1, "", "send failed")
            return base_runner(args, **kwargs)

        client, records, notices, commands = Client(), {}, [], {}
        answer = self.command("cmd_hc_failed_answer_01", "answer", {"choice": "A"})
        AC._deliver_command(self.ws, self.cfg, "orch-repo", failed_send_runner, client, answer,
                            records, notices, commands, lambda: 0)
        self.assertEqual(len(notices), 1)
        self.assertEqual(notices[0]["notice"],
                         "[hub] D3 answered by alice: A (Allow). It is recorded; "
                         "carry it out with --decision D3.")

        prompt = self.command("cmd_hc_failed_prompt_01", "prompt", {"text": "Run the check"},
                              run_id=None, decision_id=None)
        AC._deliver_command(self.ws, self.cfg, "orch-repo", failed_send_runner, client, prompt,
                            records, notices, commands, lambda: 0)

        self.assertEqual(client.acks, [("DELIVERED", None), ("FAILED", "hc send failed: send failed")])
        self.assertEqual(records[prompt["id"]]["status"], "FAILED")
        self.assertEqual(len([call for call in calls if call[:2] == ["hc", "send"]]), 2)

    def test_done_state_counts_as_ready_for_a_hub_prompt(self):
        # Herdr reports "done" for a finished turn nobody has looked at (the user is on the phone).
        class Client:
            def __init__(self):
                self.acks = []

            def ack_command(self, command_id, status, reason=None):
                self.acks.append((status, reason))

        prompts = []

        def runner(args, **kwargs):
            if args[1:3] == ["agent", "get"]:
                return subprocess.CompletedProcess(args, 0, json.dumps({"result": {"agent": {"agent_status": "done"}}}), "")
            if args[1:3] == ["agent", "prompt"]:
                prompts.append(args[4])
                return subprocess.CompletedProcess(args, 0, "{}", "")
            return subprocess.CompletedProcess(args, 1, "", "agent not found")

        client, commands = Client(), {}
        command = self.command("cmd_dddddddddddddddd", "prompt", {"text": "Gimme a question"},
                               run_id=None, decision_id=None)
        AC._deliver_command(self.ws, self.cfg, "orch-repo", runner, client, command, {}, [], commands, lambda: 0)
        self.assertEqual(prompts, ["[hub] Gimme a question"])
        self.assertEqual(client.acks, [("DELIVERED", None)])
        self.assertEqual(commands, {})

    def test_held_command_fails_after_ten_minutes_and_answer_notice_retries(self):
        class Client:
            def __init__(self):
                self.acks = []

            def ack_command(self, command_id, status, reason=None):
                self.acks.append((status, reason))

        current = {"time": 0, "state": "working", "prompts": []}

        def runner(args, **kwargs):
            if args[1:3] == ["agent", "get"]:
                return subprocess.CompletedProcess(args, 0, json.dumps({"result": {"agent": {
                    "agent_status": current["state"]}}}), "")
            if args[1:3] == ["agent", "prompt"]:
                current["prompts"].append(args[4])
                return subprocess.CompletedProcess(args, 0, "{}", "")
            return subprocess.CompletedProcess(args, 1, "", "agent not found")

        clock = lambda: current["time"]
        client, records, commands = Client(), {}, {}
        command = self.command("cmd_jjjjjjjjjjjjjjjj", "reply", {"text": "answer"},
                               run_id=None, decision_id="D1")
        AC._deliver_command(self.ws, self.cfg, "orch-repo", runner, client, command,
                            records, [], commands, clock)
        current["time"] = AC.HUB_DELIVERY_TIMEOUT
        AC._retry_hub_commands(self.ws, "orch-repo", self.cfg, runner, client, records, commands, clock)
        self.assertEqual(client.acks[-1], ("FAILED", AC.HUB_FAILED_REASON))
        self.assertEqual(records[command["id"]]["status"], "FAILED")

        current.update(time=0, state="working", prompts=[])
        notices = [AC._new_delivery_schedule("answer-1", "[hub] answered", 0)]
        AC._retry_hub_notices(self.ws, "orch-repo", self.cfg, runner, notices, clock)
        current["time"] = 0.9
        AC._retry_hub_notices(self.ws, "orch-repo", self.cfg, runner, notices, clock)
        self.assertEqual(current["prompts"], [])
        current.update(time=1, state="idle")
        AC._retry_hub_notices(self.ws, "orch-repo", self.cfg, runner, notices, clock)
        self.assertEqual(current["prompts"], ["[hub] answered"])
        self.assertEqual(notices, [])
        notices = [AC._new_delivery_schedule("answer-expired", "[hub] old answer", 0)]
        current.update(time=AC.HUB_DELIVERY_TIMEOUT, state="working")
        with mock.patch.object(AC, "log_action") as log_action:
            AC._retry_hub_notices(self.ws, "orch-repo", self.cfg, runner, notices, clock)
        self.assertEqual(notices, [])
        self.assertIn("dropped after 10 minutes", log_action.call_args.args[1])

    def test_watch_does_not_retry_answer_notice_before_first_delay(self):
        self.sample_run()
        command = self.command("cmd_ffffffffffffffff", "answer", {"choice": "A"})
        prompts, attempts = [], {"count": 0}

        def runner(args, **kwargs):
            if args[1:3] == ["agent", "prompt"]:
                prompts.append(args[4])
                attempts["count"] += 1
                if attempts["count"] == 1:
                    return subprocess.CompletedProcess(args, 1, "", "temporary failure")
                return subprocess.CompletedProcess(args, 0, "{}", "")
            return self.fake_herdr()(args, **kwargs)

        with FakeBackend(commands=[command]) as backend:
            self.set_backend(backend)
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                self.assertEqual(AC.watch(self.ws, runner=runner, sleep=lambda _: None,
                                          no_orchestrator=True, max_loops=2), 0)
        self.assertEqual(len(prompts), 1)
        self.assertEqual([ack["body"]["status"] for ack in backend.acks], ["DELIVERED", "DELIVERED"])

    def test_watch_does_not_type_logged_command_after_restart(self):
        self.sample_run()
        command = self.command("cmd_gggggggggggggggg", "prompt", {"text": "Run the check"},
                               run_id=None, decision_id=None)
        prompts = []

        def runner(args, **kwargs):
            if args[1:3] == ["agent", "prompt"]:
                prompts.append(args[4])
                return subprocess.CompletedProcess(args, 0, "{}", "")
            return self.fake_herdr()(args, **kwargs)

        with FakeBackend(commands=[command]) as backend:
            self.set_backend(backend)
            for _ in range(2):
                with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                    self.assertEqual(AC.watch(self.ws, runner=runner, sleep=lambda _: None,
                                              no_orchestrator=True, max_loops=1), 0)
        self.assertEqual(prompts, ["[hub] Run the check"])
        entries = [json.loads(line) for line in (self.ws / ".orchestrator" / "hub-log.jsonl").read_text().splitlines()]
        self.assertEqual(sum(entry.get("type") == "prompt" and entry["id"] == command["id"] for entry in entries), 1)
        self.assertEqual(set(entries[0]), {"id", "type", "by", "body", "at"})
        self.assertFalse(backend.invalid)

    def test_watch_unchanged_sends_heartbeat_only(self):
        self.sample_run()
        with FakeBackend() as backend:
            self.set_backend(backend)
            ticks = iter([0, 0, 1, 1, 1, 31, 31, 31, 31])
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                code = AC.watch(self.ws, runner=self.fake_herdr(), sleep=lambda _: None,
                                no_orchestrator=True, max_loops=2, clock=lambda: next(ticks, 31))
        self.assertEqual(code, 0)
        paths = [r["path"] for r in backend.requests]
        self.assertTrue(any(p.endswith("/heartbeat") for p in paths))
        self.assertEqual(sum(p.endswith("/snapshot") for p in paths), 1)
        self.assertEqual(sum(p.endswith("/decisions") for p in paths), 1)
        self.assertEqual(sum(p.endswith("/events") for p in paths), 1)
        self.assertEqual(sum(p.endswith("/documents") for p in paths), 1)

    def test_watch_changed_decision_sends_only_that_decision(self):
        self.sample_run()
        with FakeBackend() as backend:
            self.set_backend(backend)
            def mutate_decision(_):
                state = self.s.store.load("r1")
                state["decisions"]["D1"]["question"] = "Updated question"
                self.s.store.save(state)
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                code = AC.watch(self.ws, runner=self.fake_herdr(), sleep=mutate_decision,
                                no_orchestrator=True, max_loops=2)
        self.assertEqual(code, 0)
        batches = [r["body"] for r in backend.requests if r["path"].endswith("/decisions")]
        self.assertEqual([d["decision_id"] for d in batches[0]["decisions"]], ["D1", "D2", "D3"])
        self.assertEqual([d["decision_id"] for d in batches[1]["decisions"]], ["D1"])
        self.assertEqual(sum(r["path"].endswith("/snapshot") for r in backend.requests), 1)

    def test_watch_backend_down_backs_off_then_resyncs(self):
        self.sample_run()
        with FakeBackend(offline=True, restore_after=1) as backend:
            self.set_backend(backend)
            sleeps, hints = [], []
            real_write = AC.write_hint

            def record_hint(ws, online):
                hints.append(online)
                real_write(ws, online)

            with mock.patch.object(AC, "write_hint", side_effect=record_hint), redirect_stdout(StringIO()), \
                    redirect_stderr(StringIO()):
                code = AC.watch(self.ws, runner=self.fake_herdr(), sleep=sleeps.append,
                                no_orchestrator=True, max_loops=1)
        self.assertEqual(code, 0)
        self.assertEqual(sleeps[0], 1)
        self.assertIn(False, hints)
        self.assertIn(True, hints)
        self.assertTrue(any(r["path"].endswith("/snapshot") for r in backend.requests))

    def test_watch_waits_out_a_stale_session_then_connects(self):
        with FakeBackend(duplicate=True) as backend:
            self.set_backend(backend)
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                code = AC.watch(self.ws, runner=self.fake_herdr(), sleep=lambda _: None,
                                no_orchestrator=True, max_loops=2)
        self.assertNotEqual(code, 2)
        self.assertTrue(any(r["path"].endswith("/snapshot") for r in backend.requests))

    def test_watch_duplicate_workspace_exits_two(self):
        now = {"t": 0.0}

        def sleep(seconds):
            now["t"] += seconds

        with FakeBackend(duplicate=10**6) as backend:
            self.set_backend(backend)
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                code = AC.watch(self.ws, runner=self.fake_herdr(), sleep=sleep, clock=lambda: now["t"],
                                no_orchestrator=True, max_loops=50)
        self.assertEqual(code, 2)
        self.assertGreaterEqual(now["t"], AC.DUPLICATE_GRACE_S)
        self.assertFalse((self.ws / ".orchestrator" / "hub-connector.pid").exists())

    def test_watch_orchestrator_gone_goodbye(self):
        self.sample_run()
        with FakeBackend() as backend:
            self.set_backend(backend)
            count = {"get": 0}

            def runner(args, **kwargs):
                if args[1:3] == ["agent", "get"]:
                    count["get"] += 1
                    if count["get"] > 1:
                        return subprocess.CompletedProcess(args, 1, "", "agent not found")
                return self.fake_herdr()(args, **kwargs)

            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                code = AC.watch(self.ws, runner=runner, sleep=lambda _: None, max_loops=4)
        self.assertEqual(code, 0)
        goodbye = [r["body"] for r in backend.requests if r["path"].endswith("/goodbye")]
        self.assertEqual(goodbye[0]["reason"], "orchestrator_gone")

    def test_watch_stays_for_live_ticket_chat_then_ends_after_it_closes(self):
        self.sample_run()
        self.add_ticket("ticket-a", "ABC-12")
        self.cfg["herdr"]["backend"] = "hc"
        command = self.command("cmd_aaaaaaaaaaaaaaaa", "prompt", {"text": "Check this"},
                               run_id=None, decision_id=None)
        terminals = {"ticket-a": {"state": "working"}}
        calls = []
        runner = self.ticket_hc_runner(terminals, calls)
        sleeps = {"count": 0}

        def sleep(_):
            sleeps["count"] += 1
            if sleeps["count"] == 2:
                terminals["ticket-a"]["present"] = False

        with FakeBackend(commands=[command]) as backend:
            self.set_backend(backend)
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                code = AC.watch(self.ws, runner=runner, sleep=sleep, max_loops=6)
        self.assertEqual(code, 0)
        self.assertGreaterEqual(sleeps["count"], 3)
        self.assertTrue(backend.acks)
        self.assertTrue(all(ack["body"]["status"] == "HELD" for ack in backend.acks))
        self.assertFalse(any(call[:2] == ["hc", "send"] for call in calls))
        goodbye = [request["body"] for request in backend.requests if request["path"].endswith("/goodbye")]
        self.assertEqual(goodbye[0]["reason"], "orchestrator_gone")

    def test_watch_stays_for_ticket_when_leader_state_is_unknown_then_ends_after_close(self):
        self.sample_run()
        self.add_ticket("ticket-a", "ABC-12")
        self.cfg["herdr"]["backend"] = "hc"
        leader_name = AC.kitstart.agent_name(S.project_root_for(self.ws, self.cfg).name)
        terminals = {leader_name: {"state": None}, "ticket-a": {"state": "working"}}
        calls = []
        runner = self.ticket_hc_runner(terminals, calls)
        sleeps = {"count": 0}

        def sleep(_):
            sleeps["count"] += 1
            if sleeps["count"] == 2:
                terminals["ticket-a"]["present"] = False

        with FakeBackend() as backend:
            self.set_backend(backend)
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                code = AC.watch(self.ws, runner=runner, sleep=sleep, max_loops=6)
        self.assertEqual(code, 0)
        self.assertGreaterEqual(sleeps["count"], 3)
        goodbye = [request["body"] for request in backend.requests if request["path"].endswith("/goodbye")]
        self.assertEqual(goodbye[0]["reason"], "orchestrator_gone")

    def test_process_command_reads_linux_proc_cmdline(self):
        with mock.patch.object(AC.sys, "platform", "linux"), \
                mock.patch.object(AC.Path, "read_bytes", return_value=b"python\0/workspace/agentctl.py\0watch\0"):
            self.assertEqual(AC.process_command(41), "python /workspace/agentctl.py watch")

    def test_process_command_uses_ps_off_linux(self):
        runner = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "node cli.ts serve\n", ""))
        with mock.patch.object(AC.sys, "platform", "darwin"):
            self.assertEqual(AC.process_command(41, runner=runner), "node cli.ts serve")
        runner.assert_called_once_with(["ps", "-o", "command=", "-p", "41"],
                                       capture_output=True, text=True, check=False)

    def test_process_cwd_reads_linux_proc_link(self):
        with mock.patch.object(AC.sys, "platform", "linux"), \
                mock.patch.object(AC.os, "readlink", return_value=str(self.ws)):
            self.assertEqual(AC.process_cwd(41), self.ws.resolve())

    def test_connector_alive_rejects_another_workspace(self):
        other = Path(self.tmp.name) / "other-workspace"
        command = f"python {other}/.agent-system/agentctl.py watch --no-orchestrator"
        with mock.patch.object(AC, "pid_alive", return_value=True), \
                mock.patch.object(AC, "process_command", return_value=command), \
                mock.patch.object(AC, "process_cwd", return_value=other.resolve()):
            self.assertFalse(AC.connector_alive(41, self.ws))
        sibling = Path(f"{self.ws.resolve()}-2")
        with mock.patch.object(AC, "pid_alive", return_value=True), \
                mock.patch.object(AC, "process_command",
                                  return_value=f"python {sibling}/.agent-system/agentctl.py watch"), \
                mock.patch.object(AC, "process_cwd", return_value=sibling):
            self.assertFalse(AC.connector_alive(41, self.ws))

    def test_connector_alive_accepts_matching_command_or_cwd_and_unknown_falls_back(self):
        with mock.patch.object(AC, "pid_alive", return_value=True), \
                mock.patch.object(AC, "process_command", return_value=f"python {self.ws}/.agent-system/agentctl.py watch"), \
                mock.patch.object(AC, "process_cwd", return_value=None):
            self.assertTrue(AC.connector_alive(41, self.ws))
        with mock.patch.object(AC, "pid_alive", return_value=True), \
                mock.patch.object(AC, "process_command", return_value="python agentctl.py watch"), \
                mock.patch.object(AC, "process_cwd", return_value=self.ws.resolve()):
            self.assertTrue(AC.connector_alive(41, self.ws))
        with mock.patch.object(AC, "pid_alive", return_value=True), \
                mock.patch.object(AC, "process_command", return_value=None):
            self.assertTrue(AC.connector_alive(41, self.ws))

    def test_backend_alive_requires_cli_serve_command_and_unknown_falls_back(self):
        with mock.patch.object(AC, "pid_alive", return_value=True), \
                mock.patch.object(AC, "process_command", return_value="python unrelated"):
            self.assertFalse(AC.backend_alive(41))
        with mock.patch.object(AC, "pid_alive", return_value=True), \
                mock.patch.object(AC, "process_command", return_value="python /hub/server/src/cli.ts serve"):
            self.assertFalse(AC.backend_alive(41))
        with mock.patch.object(AC, "pid_alive", return_value=True), \
                mock.patch.object(AC, "process_command", return_value="node /hub/server/src/cli.ts serve"):
            self.assertTrue(AC.backend_alive(41))
        with mock.patch.object(AC, "pid_alive", return_value=True), \
                mock.patch.object(AC, "process_command", return_value=None):
            self.assertTrue(AC.backend_alive(41))

    def test_watch_starts_when_pid_belongs_to_another_workspace(self):
        pidfile = self.ws / ".orchestrator" / "hub-connector.pid"
        pidfile.parent.mkdir(parents=True, exist_ok=True)
        pidfile.write_text("999\n")
        other = Path(self.tmp.name) / "other-workspace"
        command = f"python {other}/.agent-system/agentctl.py watch --no-orchestrator"
        with FakeBackend() as backend:
            self.set_backend(backend)
            with mock.patch.object(AC, "pid_alive", return_value=True), \
                    mock.patch.object(AC, "process_command", return_value=command), \
                    mock.patch.object(AC, "process_cwd", return_value=other.resolve()), \
                    redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                code = AC.watch(self.ws, runner=self.fake_herdr(), no_orchestrator=True, max_loops=1)
        self.assertEqual(code, 0)
        self.assertTrue(any(r["path"].endswith("/agent/hello") for r in backend.requests))

    def test_watch_keeps_a_matching_connector_pid(self):
        pidfile = self.ws / ".orchestrator" / "hub-connector.pid"
        pidfile.parent.mkdir(parents=True, exist_ok=True)
        pidfile.write_text("999\n")
        command = f"python {self.ws}/.agent-system/agentctl.py watch --no-orchestrator"
        with mock.patch.object(AC, "pid_alive", return_value=True), \
                mock.patch.object(AC, "process_command", return_value=command), \
                redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            code = AC.watch(self.ws, runner=self.fake_herdr(), no_orchestrator=True, max_loops=1)
        self.assertEqual(code, 1)
        self.assertEqual(pidfile.read_text(), "999\n")

    def test_status_reports_foreign_connector_pid_not_alive(self):
        pidfile = self.ws / ".orchestrator" / "hub-connector.pid"
        pidfile.parent.mkdir(parents=True, exist_ok=True)
        pidfile.write_text("999\n")
        other = Path(self.tmp.name) / "other-workspace"
        command = f"python {other}/.agent-system/agentctl.py watch"
        output = StringIO()
        with mock.patch.object(AC, "pid_alive", return_value=True), \
                mock.patch.object(AC, "process_command", return_value=command), \
                mock.patch.object(AC, "process_cwd", return_value=other.resolve()), \
                mock.patch.object(AC, "ping", return_value={}), mock.patch.object(AC, "read_key", return_value="key"), \
                redirect_stdout(output):
            self.assertEqual(AC.command_status(self.ws), 0)
        self.assertFalse(json.loads(output.getvalue())["pid_alive"])

    def test_stop_does_not_signal_foreign_connector_pid(self):
        pidfile = self.ws / ".orchestrator" / "hub-connector.pid"
        pidfile.parent.mkdir(parents=True, exist_ok=True)
        pidfile.write_text("999\n")
        other = Path(self.tmp.name) / "other-workspace"
        command = f"python {other}/.agent-system/agentctl.py watch"
        output = StringIO()
        with mock.patch.object(AC, "pid_alive", return_value=True), \
                mock.patch.object(AC, "process_command", return_value=command), \
                mock.patch.object(AC, "process_cwd", return_value=other.resolve()), \
                mock.patch.object(AC.os, "kill") as kill, redirect_stdout(output):
            self.assertEqual(AC.command_stop(self.ws), 0)
        kill.assert_not_called()
        self.assertIn("hub connector pid is stale", output.getvalue())

    def test_loopback_requests_ignore_proxy_environment(self):
        with FakeBackend() as backend:
            with mock.patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:1", "http_proxy": "http://127.0.0.1:1",
                                              "HTTPS_PROXY": "http://127.0.0.1:1", "no_proxy": ""}):
                response = AC.ping(backend.url, "test-connector-key", timeout=1)
        self.assertEqual(response["protocol"], 2)
        self.assertEqual(backend.requests[0]["protocol"], "2")


if __name__ == "__main__":
    unittest.main()
