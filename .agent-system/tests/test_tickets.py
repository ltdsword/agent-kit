"""Ticket chat tests use temporary workspaces and fake Herdr records."""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kitconfig as K  # noqa: E402
import kitstart as KS  # noqa: E402
import scheduler as S  # noqa: E402
import tickets as T  # noqa: E402


CONFIG = {
    "orchestrator": {"kind": "claude", "model": "claude-opus-5-5", "effort": "high"},
    "worker": {"kind": "codex", "model": "gpt-6-luna", "sandbox": "workspace-write", "writable_dirs": []},
    "pool": {"size": 1, "slots": ["worker-1"], "worktree_root": "worktrees"},
    "limits": {"max_parallel": 1, "max_tasks_per_request": 1, "max_scout_rounds": 3,
               "max_major_repairs": 0},
    "herdr": {"backend": "hc", "agent_start_timeout_ms": 1000, "prompt_ack_timeout_ms": 1000},
    "gate": {"verify_cmd": ["true"], "post_merge_check": ["true"]},
    "tickets": {"enabled": True},
}


class FakeHc:
    backend = "hc"

    def __init__(self):
        self.calls = []
        self.agents = {}
        self.unknown = set()
        self.workspaces = {}
        self.start_error = None

    def workspace_create(self, cwd, label):
        pane = f"space-{len(self.workspaces) + 1}"
        self.workspaces[pane] = cwd
        self.calls.append(("workspace_create", cwd, label, pane))
        return pane, pane

    def agent_start(self, name, pane, args, timeout_ms, kind="codex", labels=None, argv_prefix=None):
        self.calls.append(("agent_start", name, pane, list(args), timeout_ms, kind,
                           labels, argv_prefix))
        self.agents[name] = {"name": name, "cwd": self.workspaces[pane], "kind": kind,
                             "agent_status": "idle", "pane_id": pane, "workspace_id": pane}
        if self.start_error:
            raise self.start_error

    def agent_record(self, name):
        if name in self.unknown:
            return None, "unknown"
        rec = self.agents.get(name)
        return (dict(rec), rec["agent_status"]) if rec else (None, "absent")

    def agent_list(self):
        return [dict(rec) for rec in self.agents.values()]

    def agent_prompt(self, name, text, timeout_ms):
        self.calls.append(("agent_prompt", name, text, timeout_ms))
        if name in self.agents:
            self.agents[name]["agent_status"] = "working"

    def focus(self, name):
        self.calls.append(("focus", name))

    def set_agent(self, name, cwd, state="idle", kind="claude", pane_id=None):
        self.agents[name] = {"name": name, "cwd": str(cwd), "kind": kind,
                             "agent_status": state, "pane_id": pane_id or f"pane-{name}",
                             "workspace_id": "space-existing"}


class TicketTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Path(self.tmp.name) / "repo.workspace"
        (self.ws / ".agent-system").mkdir(parents=True)
        (self.ws / ".orchestrator").mkdir()
        self.cfg = copy.deepcopy(CONFIG)
        self.config_path = self.ws / ".agent-system" / "config.json"
        self.write_config()
        self.h = FakeHc()

    def write_config(self):
        self.config_path.write_text(json.dumps(self.cfg), encoding="utf-8")

    def call(self, args, herdr=None, env=None):
        stdout, stderr = StringIO(), StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr), \
                mock.patch.object(T.KS, "start_connector"):
            code = T.main(["--workspace", str(self.ws), *args], herdr=herdr, env=env)
        return code, stdout.getvalue(), stderr.getvalue()

    def make_ticket(self, title="ABC-12 Sample feature", session_id=None, transcript=None):
        key, name = T.parse(title)
        folder = T.ticket_dir(self.ws, name)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "brief.md").write_text(f"# {title}\n", encoding="utf-8")
        rec = {"schema_version": 1, "name": name, "key": key, "title": title,
               "kind": "claude", "backend": "hc", "session_id": session_id,
               "transcript": transcript, "terminal": None, "created_at": "now", "updated_at": "now"}
        T.save(self.ws, rec)
        return rec

    def test_unconfirmed_first_prompt_keeps_the_chat_and_tells_the_user(self):
        def refuse(*_args):
            raise S.SchedulerError("prompt not acknowledged")

        with mock.patch.object(self.h, "agent_prompt", side_effect=refuse):
            code, out, err = self.call(["new", "ABC-30 Slow start"], self.h)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("did not confirm its first message", out)
        self.assertIn("Read .orchestrator/tickets/abc-30-slow-start/brief.md and start", out)

    def test_resumed_chat_at_a_startup_prompt_still_reports_the_answered_decision(self):
        transcript = Path(self.tmp.name) / "chat.jsonl"
        transcript.write_text("{}\n")
        rec = self.make_ticket("ABC-31 Trust again", "sid-31", str(transcript))
        run = self.ws / ".orchestrator" / "runs" / "abc-31-1"
        run.mkdir(parents=True)
        (run / "state.json").write_text(json.dumps({
            "run_id": "abc-31-1", "status": "RUNNING", "ticket": rec["name"],
            "decisions": {"D1": {"status": "ANSWERED", "consumed_by": None}}}))
        self.h.start_error = S.SchedulerError("agent_not_ready: startup prompt")
        code, out, err = self.call(["open", "ABC-31"], self.h)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("abc-31-1 D1 was answered", out)

    def test_open_focuses_a_live_chat_without_a_known_status(self):
        rec = self.make_ticket("ABC-32 No status")
        self.h.set_agent(rec["name"], self.ws, state="unknown")
        code, out, _ = self.call(["open", "ABC-32"], self.h)
        self.assertEqual((code, out.strip()), (0, f"focused ticket {rec['name']}"))
        self.assertFalse(any(call[0] == "agent_start" for call in self.h.calls))

    def test_empty_text_and_unreadable_brief_are_refused(self):
        rec = self.make_ticket("ABC-33 Bad input")
        brief = T.ticket_dir(self.ws, rec["name"]) / "brief.md"
        before = brief.read_bytes()
        for command in ("note", "tell"):
            with self.assertRaises(SystemExit):
                self.call([command, "ABC-33"], self.h)
        self.assertEqual(brief.read_bytes(), before)
        brief.write_bytes(b"\xff\xfe")
        code, _, err = self.call(["note", "ABC-33", "text"], self.h)
        self.assertEqual(code, 1)
        self.assertIn("cannot update ticket brief", err)

    def test_slug_and_parse(self):
        self.assertEqual(T.slug("ABC-12 Lộc Xuân, Đường Mới"), "abc-12-loc-xuan-duong-moi")
        self.assertEqual(T.parse("ABC-12 Lộc Xuân"), ("ABC-12", "abc-12-loc-xuan"))
        self.assertEqual(T.parse("Sample feature"), (None, "sample-feature"))
        self.assertEqual(T.slug("x" * 40), "x" * 32)
        with self.assertRaises(S.SchedulerError):
            T.slug("!!!")
        with self.assertRaises(S.SchedulerError):
            T.parse("x" * 81)

    def test_new_duplicate_disabled_non_hc_and_codex(self):
        code, out, err = self.call(["new", "ABC-12 Lộc Xuân", "--no-start"], self.h)
        self.assertEqual((code, err), (0, ""))
        rec = T.find(self.ws, "abc-12")
        self.assertEqual(rec["title"], "ABC-12 Lộc Xuân")
        self.assertIn("No brief yet.", (T.ticket_dir(self.ws, rec["name"]) / "brief.md").read_text())
        self.assertIn("created ticket", out)
        code, _, err = self.call(["new", "ABC-12 Another title", "--no-start"], self.h)
        self.assertEqual(code, 1)
        self.assertIn("ticket open ABC-12", err)

        self.cfg["tickets"]["enabled"] = False
        self.write_config()
        code, _, err = self.call(["new", "ABC-13 Disabled", "--no-start"], self.h)
        self.assertEqual(code, 1)
        self.assertIn("agent-kit config --tickets=on", err)

        self.cfg["tickets"]["enabled"] = True
        self.cfg["herdr"]["backend"] = "legacy"
        self.write_config()
        code, _, err = self.call(["new", "ABC-14 Legacy", "--no-start"])
        self.assertEqual(code, 1)
        self.assertIn("Herdr app (hc) backend", err)

        self.cfg["herdr"]["backend"] = "hc"
        self.cfg["orchestrator"]["kind"] = "codex"
        self.write_config()
        code, _, err = self.call(["new", "ABC-15 Codex", "--no-start"], self.h)
        self.assertEqual(code, 1)
        self.assertIn("Claude orchestrator", err)

    def test_require_checks_injected_backends_and_main_calls_it_once(self):
        self.assertIs(T.require(self.cfg, {}, self.h), self.h)

        class Legacy:
            backend = "legacy"

        with self.assertRaisesRegex(S.SchedulerError, "Herdr app"):
            T.require(self.cfg, {}, Legacy())
        disabled = copy.deepcopy(self.cfg)
        disabled["tickets"]["enabled"] = False
        with self.assertRaisesRegex(S.SchedulerError, "disabled"):
            T.require(disabled, {}, self.h)

        original = T.require
        with mock.patch.object(T, "require", wraps=original) as check:
            code, _, err = self.call(["new", "ABC-19 Require once", "--no-start"], self.h)
        self.assertEqual((code, err), (0, ""))
        check.assert_called_once()

    def test_new_reads_brief_before_creating_and_allows_retry(self):
        source = Path(self.tmp.name) / "brief.md"
        code, _, err = self.call(["new", "ABC-20 Retry brief", "--brief", str(source), "--no-start"], self.h)
        self.assertEqual(code, 1)
        self.assertIn("cannot read ticket brief", err)
        name = T.parse("ABC-20 Retry brief")[1]
        self.assertFalse(T.ticket_dir(self.ws, name).exists())

        source.write_text("# corrected brief\n", encoding="utf-8")
        code, _, err = self.call(["new", "ABC-20 Retry brief", "--brief", str(source), "--no-start"], self.h)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((T.ticket_dir(self.ws, name) / "brief.md").read_text(encoding="utf-8"),
                         "# corrected brief\n")

    def test_new_checks_existing_names_before_creation_and_no_start_skips_connector(self):
        live_name = T.parse("ABC-20 Existing chat")[1]
        self.h.set_agent(live_name, self.ws)
        code, _, err = self.call(["new", "ABC-20 Existing chat"], self.h)
        self.assertEqual(code, 1)
        self.assertIn("already live", err)
        self.assertFalse(T.ticket_dir(self.ws, live_name).exists())

        clash_name = T.parse("ABC-21 Other workspace")[1]
        self.h.set_agent(clash_name, Path(self.tmp.name) / "other.workspace")
        code, _, err = self.call(["new", "ABC-21 Other workspace"], self.h)
        self.assertEqual(code, 1)
        self.assertIn("name clash", err)
        self.assertFalse(T.ticket_dir(self.ws, clash_name).exists())

        unknown_name = T.parse("ABC-22 Unreachable chat")[1]
        self.h.unknown.add(unknown_name)
        code, _, err = self.call(["new", "ABC-22 Unreachable chat"], self.h)
        self.assertEqual(code, 1)
        self.assertIn("cannot reach Herdr", err)
        self.assertFalse(T.ticket_dir(self.ws, unknown_name).exists())

        with redirect_stdout(StringIO()), redirect_stderr(StringIO()), \
                mock.patch.object(T.KS, "start_connector") as connector:
            code = T.main(["--workspace", str(self.ws), "new", "ABC-23 No start", "--no-start"], herdr=self.h)
        self.assertEqual(code, 0)
        connector.assert_not_called()

    def test_new_agent_not_ready_explains_how_to_start_from_brief(self):
        self.h.start_error = S.SchedulerError("agent_not_ready: startup prompt")
        code, out, err = self.call(["new", "ABC-20 Needs trust"], self.h)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("then type: Read .orchestrator/tickets/abc-20-needs-trust/brief.md and start", out)
        self.assertTrue(T.ticket_dir(self.ws, "abc-20-needs-trust").is_dir())
        self.assertFalse(any(call[0] == "agent_prompt" for call in self.h.calls))

    def test_new_launch_arguments_prefix_and_start_prompt(self):
        code, _, err = self.call(["new", "ABC-12 Ticket launch"], self.h)
        self.assertEqual((code, err), (0, ""))
        rec = T.find(self.ws, "ABC-12")
        start = next(call for call in self.h.calls if call[0] == "agent_start")
        self.assertEqual(start[1], rec["name"])
        self.assertEqual(start[3][:2], ["--session-id", rec["session_id"]])
        self.assertEqual(start[5:], ("claude", {"agentkit.ticket": rec["name"]},
                                     ["env", f"AGENT_KIT_TICKET={rec['name']}"]))
        prompt = next(call[2] for call in self.h.calls if call[0] == "agent_prompt")
        self.assertIn(f".orchestrator/tickets/{rec['name']}/brief.md", prompt)
        self.assertIn(f".orchestrator/tickets/{rec['name']}/summary.md", prompt)
        self.assertIn("agent-kit ticket tell leader", prompt)
        self.assertFalse(any(call[0] == "focus" for call in self.h.calls))

    def test_open_live_and_closed_resume_or_fresh_chat(self):
        live_rec = self.make_ticket("ABC-12 Live ticket")
        self.h.set_agent(live_rec["name"], self.ws)
        code, _, err = self.call(["open", live_rec["name"]], self.h)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(("focus", live_rec["name"]), self.h.calls)
        self.assertFalse(any(call[0] == "agent_start" for call in self.h.calls))

        old_transcript = self.ws / "old.jsonl"
        old_transcript.write_text("old session", encoding="utf-8")
        resume_rec = self.make_ticket("ABC-13 Resumed ticket", "saved-chat", str(old_transcript))
        code, _, err = self.call(["open", resume_rec["name"]], self.h)
        self.assertEqual((code, err), (0, ""))
        resumed = [call for call in self.h.calls if call[0] == "agent_start"][-1]
        self.assertEqual(resumed[3][:2], ["--resume", "saved-chat"])
        self.assertFalse(any(call[0] == "agent_prompt" and call[1] == resume_rec["name"]
                             for call in self.h.calls))

        fresh_rec = self.make_ticket("ABC-14 Fresh ticket", "old-chat", str(self.ws / "missing.jsonl"))
        code, _, err = self.call(["open", fresh_rec["name"]], self.h)
        self.assertEqual((code, err), (0, ""))
        fresh_start = [call for call in self.h.calls if call[0] == "agent_start"][-1]
        self.assertEqual(fresh_start[3][:2], ["--session-id", T.find(self.ws, fresh_rec["name"])["session_id"]])
        self.assertIsNone(T.find(self.ws, fresh_rec["name"])["transcript"])

    def test_resume_prompts_only_for_unconsumed_answered_running_decision(self):
        transcript = self.ws / "chat.jsonl"
        transcript.write_text("session", encoding="utf-8")
        rec = self.make_ticket("ABC-12 Decision ticket", "saved-chat", str(transcript))
        state_path = self.ws / ".orchestrator" / "runs" / "r7" / "state.json"
        state_path.parent.mkdir(parents=True)
        state_path.write_text(json.dumps({"run_id": "r7", "ticket": rec["name"], "status": "RUNNING",
                                          "decisions": {"D2": {"status": "ANSWERED", "consumed_by": None}}}))
        code, _, err = self.call(["open", rec["name"]], self.h)
        self.assertEqual((code, err), (0, ""))
        prompt = next(call[2] for call in self.h.calls if call[0] == "agent_prompt")
        self.assertEqual(prompt, "[agent-kit] While this chat was closed, r7 D2 was answered. "
                         "Run scheduler.py resume --run r7 and carry it out.")

    def test_name_clash_and_unknown_state_never_launch(self):
        rec = self.make_ticket()
        self.h.set_agent(rec["name"], Path(self.tmp.name) / "other.workspace")
        code, _, err = self.call(["open", rec["name"]], self.h)
        self.assertEqual(code, 1)
        self.assertIn("name clash", err)
        self.assertFalse(any(call[0] == "agent_start" for call in self.h.calls))

        self.h.agents.clear()
        self.h.unknown.add(rec["name"])
        code, _, err = self.call(["open", rec["name"]], self.h)
        self.assertEqual(code, 1)
        self.assertIn("cannot reach Herdr", err)
        self.assertFalse(any(call[0] == "agent_start" for call in self.h.calls))

    def test_note_appends_and_notifies_live_chat(self):
        rec = self.make_ticket()
        self.h.set_agent(rec["name"], self.ws)
        code, _, err = self.call(["note", rec["name"], "Keep", "the", "compatibility"], self.h)
        self.assertEqual((code, err), (0, ""))
        brief = (T.ticket_dir(self.ws, rec["name"]) / "brief.md").read_text(encoding="utf-8")
        self.assertIn("## Later changes", brief)
        self.assertIn("### 20", brief)
        self.assertIn("Keep the compatibility", brief)
        notice = next(call[2] for call in self.h.calls if call[0] == "agent_prompt")
        self.assertEqual(notice, "[leader] The brief changed: Keep the compatibility")

    def test_note_reports_undeliverable_chat_without_failing_or_losing_the_note(self):
        rec = self.make_ticket("ABC-12 Note ticket")
        self.h.set_agent(rec["name"], self.ws, state="blocked")
        code, out, err = self.call(["note", rec["name"], "Keep", "this"], self.h)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"updated brief for {rec['name']}; the open chat was not told:", out)
        brief = (T.ticket_dir(self.ws, rec["name"]) / "brief.md").read_text(encoding="utf-8")
        self.assertEqual(brief.count("Keep this"), 1)

    def test_tell_leader_ticket_and_undeliverable(self):
        rec = self.make_ticket()
        leader_name = KS.plan(self.ws, self.cfg)["name"]
        self.h.set_agent(leader_name, self.ws)
        code, _, err = self.call(["tell", "leader", "update", "needed"], self.h,
                                 env={"AGENT_KIT_TICKET": rec["name"]})
        self.assertEqual((code, err), (0, ""))
        leader_notice = [call[2] for call in self.h.calls if call[0] == "agent_prompt"][-1]
        self.assertEqual(leader_notice, "[ticket ABC-12] update needed")

        target = self.make_ticket("ABC-13 Target ticket")
        self.h.set_agent(target["name"], self.ws)
        code, _, err = self.call(["tell", target["name"], "please", "check"], self.h)
        self.assertEqual((code, err), (0, ""))
        ticket_notice = [call[2] for call in self.h.calls if call[0] == "agent_prompt"][-1]
        self.assertEqual(ticket_notice, "[leader] please check")

        self.h.set_agent(target["name"], self.ws, state="blocked")
        code, _, err = self.call(["tell", target["name"], "not ready"], self.h)
        self.assertEqual(code, 1)
        self.assertIn("message was not sent", err)

    def test_list_includes_ticket_runs_and_works_when_disabled(self):
        rec = self.make_ticket("ABC-12 Run ticket")
        finished = self.make_ticket("ABC-13 Finished turn")
        working = self.make_ticket("ABC-14 Working turn")
        self.h.set_agent(finished["name"], self.ws, state="done")
        self.h.set_agent(working["name"], self.ws, state="working")
        runs = self.ws / ".orchestrator" / "runs"
        for run_id, status, created in (("r1", "DONE", "2026-01-01"), ("r2", "RUNNING", "2026-02-01")):
            folder = runs / run_id
            folder.mkdir(parents=True)
            (folder / "state.json").write_text(json.dumps({"run_id": run_id, "ticket": rec["name"],
                                                            "status": status, "created_at": created}))
        other = runs / "r3"
        other.mkdir()
        (other / "state.json").write_text(json.dumps({"run_id": "r3", "ticket": "other", "status": "DONE"}))
        self.cfg["tickets"]["enabled"] = False
        self.write_config()
        code, out, err = self.call(["list", "--json"], self.h)
        self.assertEqual((code, err), (0, ""))
        items = {item["name"]: item for item in json.loads(out)}
        item = items[rec["name"]]
        self.assertEqual((item["name"], item["key"], item["state"], item["runs"]),
                         (rec["name"], "ABC-12", "closed", 2))
        self.assertEqual((item["last_run"], item["last_status"]), ("r2", "RUNNING"))
        self.assertEqual(items[finished["name"]]["state"], "open")
        self.assertEqual(items[working["name"]]["state"], "working")

    def test_hook_routes_by_marker_and_session_clear_and_keeps_leader_recording(self):
        hook = Path(T.__file__).parent / "scripts" / "record-session.py"
        installed = self.ws / ".agent-system" / "scripts" / "record-session.py"
        installed.parent.mkdir(parents=True)
        installed.write_text(hook.read_text(encoding="utf-8"), encoding="utf-8")
        first = self.make_ticket("ABC-12 Marker ticket", "old-id")
        event = {"session_id": "new-id", "cwd": str(self.ws), "transcript_path": "/tmp/new.jsonl",
                 "hook_event_name": "SessionStart"}

        # The suite itself may run inside a ticket chat: don't pass its marker on.
        clean = {key: value for key, value in os.environ.items() if key != "AGENT_KIT_TICKET"}

        def run(event_data, env=None):
            return subprocess.run([sys.executable, str(installed)], input=json.dumps(event_data), text=True,
                                  capture_output=True, env={**clean, **(env or {})})

        self.assertEqual(run(event, {"AGENT_KIT_TICKET": first["name"], "HC_TERMINAL_ID": "term-1"}).returncode, 0)
        saved = T.find(self.ws, first["name"])
        self.assertEqual((saved["session_id"], saved["transcript"], saved["terminal"]),
                         ("new-id", "/tmp/new.jsonl", "term-1"))
        ticket_path = T.ticket_dir(self.ws, first["name"]) / "ticket.json"
        stamp = ticket_path.stat().st_mtime_ns
        self.assertEqual(run(event, {"AGENT_KIT_TICKET": first["name"], "HC_TERMINAL_ID": "term-1"}).returncode, 0)
        self.assertEqual(ticket_path.stat().st_mtime_ns, stamp)

        by_session = self.make_ticket("ABC-13 Session ticket", "session-id")
        self.assertEqual(run({**event, "session_id": "session-id"}).returncode, 0)
        self.assertEqual(T.find(self.ws, by_session["name"])["transcript"], "/tmp/new.jsonl")

        self.assertEqual(run({**event, "session_id": "cleared-id"},
                             {"AGENT_KIT_TICKET": first["name"]}).returncode, 0)
        self.assertEqual(T.find(self.ws, first["name"])["session_id"], "cleared-id")

        stale = self.make_ticket("ABC-14 Stale marker ticket", "stale-id")
        leader_path = self.ws / ".orchestrator" / "orchestrator.json"
        leader_path.write_text('{"session_id":"leader-id"}\n', encoding="utf-8")
        before = leader_path.read_text(encoding="utf-8")
        self.assertEqual(run({**event, "session_id": "session-id"},
                             {"AGENT_KIT_TICKET": "missing-folder"}).returncode, 0)
        self.assertEqual(leader_path.read_text(encoding="utf-8"), before)
        self.assertEqual(T.find(self.ws, by_session["name"])["transcript"], "/tmp/new.jsonl")
        self.assertEqual(run({**event, "session_id": "leader-new"}).returncode, 0)
        self.assertEqual(json.loads(leader_path.read_text(encoding="utf-8"))["session_id"], "leader-new")
        self.assertEqual(T.find(self.ws, stale["name"])["session_id"], "stale-id")

    def test_kitstart_ignores_ticket_records_and_unsets_marker_for_leader(self):
        rec = self.make_ticket("ABC-12 Ignore ticket")
        rec["terminal"] = "term-9"
        T.save(self.ws, rec)
        def runner(args, **kwargs):
            if args[0] == "hc" and args[1] == "get":
                if args[2] == "term-9":
                    return subprocess.CompletedProcess(args, 0, json.dumps({
                        "address": "term-9", "cwd": str(self.ws), "status": {"state": "idle", "app": "claude-code"}
                    }), "")
                return subprocess.CompletedProcess(args, 3, "", '{"error":{"kind":"not_found"}}')
            if args[0] == "hc" and args[1] == "ls":
                return subprocess.CompletedProcess(args, 0, '{"terminals":[{"state":"live","address":"term-9"}]}', "")
            return subprocess.CompletedProcess(args, 1, "", "not found")

        self.assertIsNone(KS.find_orchestrator(self.ws, self.cfg, KS.plan(self.ws, self.cfg), {}, runner))

        with mock.patch.dict(os.environ, {"AGENT_KIT_TICKET": rec["name"]}):
            p = KS.plan(self.ws, self.cfg)
            self.assertEqual(KS.launch(p, self.h, 1000), f"started in orchestrator {p['name']}: claude claude-opus-5-5 (high)")
        start = [call for call in self.h.calls if call[0] == "agent_start"][-1]
        self.assertEqual(start[-1], ["env", "-u", "AGENT_KIT_TICKET"])

    def test_non_utf8_ticket_and_run_files_are_skipped(self):
        ticket_folder = self.ws / ".orchestrator" / "tickets" / "bad-ticket"
        ticket_folder.mkdir(parents=True)
        ticket_path = ticket_folder / "ticket.json"
        ticket_path.write_bytes(b"\xff\xfe")
        run_path = self.ws / ".orchestrator" / "runs" / "bad-run" / "state.json"
        run_path.parent.mkdir(parents=True)
        run_path.write_bytes(b"\xff\xfe")
        self.assertEqual(T.records(self.ws), [])
        self.assertEqual(T._runs(self.ws, "bad-ticket"), [])
        self.assertIsNone(T._answered_prompt(self.ws, {"name": "bad-ticket"}))
        self.assertEqual(KS.ticket_names(self.ws), (set(), set()))

        hook = Path(T.__file__).parent / "scripts" / "record-session.py"
        installed = self.ws / ".agent-system" / "scripts" / "record-session.py"
        installed.parent.mkdir(parents=True)
        installed.write_text(hook.read_text(encoding="utf-8"), encoding="utf-8")
        event = {"session_id": "leader-id", "cwd": str(self.ws), "hook_event_name": "SessionStart"}
        leader_path = self.ws / ".orchestrator" / "orchestrator.json"
        result = subprocess.run([sys.executable, str(installed)], input=json.dumps(event), text=True,
                                capture_output=True, env={**os.environ, "AGENT_KIT_TICKET": "bad-ticket"})
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertFalse(leader_path.exists())
        clean_env = dict(os.environ)
        clean_env.pop("AGENT_KIT_TICKET", None)
        result = subprocess.run([sys.executable, str(installed)], input=json.dumps(event), text=True,
                                capture_output=True, env=clean_env)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual(json.loads(leader_path.read_text(encoding="utf-8"))["session_id"], "leader-id")

    def test_config_tickets_on_off_is_noninteractive(self):
        fake = FakeHc()
        with mock.patch("builtins.input", side_effect=AssertionError("config prompted")), \
                mock.patch("builtins.print"):
            self.assertEqual(K.main(["--workspace", str(self.ws), "--tickets", "on"], herdr=fake), 0)
            self.assertIs(json.loads(self.config_path.read_text())["tickets"]["enabled"], True)
            self.assertEqual(K.main(["--workspace", str(self.ws), "--tickets", "off"], herdr=fake), 0)
        cfg = json.loads(self.config_path.read_text())
        self.assertIs(cfg["tickets"]["enabled"], False)
        self.assertEqual(cfg["worker"], CONFIG["worker"])
        self.assertIn("ticket chats: off", K.describe(cfg))

    def test_install_passes_ticket_arguments_unchanged(self):
        install = Path(__file__).resolve().parents[1] / "scripts" / "install.sh"
        folder = self.ws / ".agent-system"
        stub = folder / "tickets.py"
        stub.write_text("import json, os, sys\n"
                        "open(os.environ['TICKET_ARGS_FILE'], 'w').write(json.dumps(sys.argv[1:]))\n",
                        encoding="utf-8")
        capture = Path(self.tmp.name) / "ticket-args.json"
        args = ["new", "--ABC-12 Lộc Xuân", "--brief", "-draft with spaces.md"]
        result = subprocess.run(["bash", str(install), "ticket", "--folder", str(self.ws), *args],
                                capture_output=True, text=True,
                                env={**os.environ, "TICKET_ARGS_FILE": str(capture)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(capture.read_text()), ["--workspace", str(self.ws), *args])


class FakeClock:
    def __init__(self):
        self.now = 0
        self.slept = []
        self.on_sleep = None

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds
        if self.on_sleep:
            self.on_sleep()


class CompactRunner:
    def __init__(self, workspace, name, transcript):
        self.workspace = str(workspace.resolve())
        self.name = name
        self.transcript = Path(transcript) if transcript else None
        self.calls = []
        self.states = ["idle"]
        self.reads = ["❯"]
        self.state_index = 0
        self.read_index = 0
        self.sent = []
        self.send_status = 0
        self.write_boundary = True

    def __call__(self, argv, **kwargs):
        args = list(argv)
        self.calls.append((args, kwargs))
        if args[:2] == ["hc-test", "get"]:
            state = self.states[min(self.state_index, len(self.states) - 1)]
            self.state_index += 1
            raw = {"address": self.name, "name": self.name, "cwd": self.workspace,
                   "state": "live", "status": {"app": "claude-code", "state": state},
                   "foreground": {"name": "claude"}, "labels": {}}
            return subprocess.CompletedProcess(args, 0, json.dumps(raw), "")
        if args[:2] == ["hc-test", "read"]:
            value = self.reads[min(self.read_index, len(self.reads) - 1)]
            self.read_index += 1
            return subprocess.CompletedProcess(args, 0, value, "")
        if args[:2] == ["hc-test", "send"]:
            self.sent.append(args)
            if self.write_boundary and self.transcript:
                with self.transcript.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps({"type": "system", "subtype": "compact_boundary",
                                             "compactMetadata": {"preTokens": 85000,
                                                                 "postTokens": 24000}}) + "\n")
            return subprocess.CompletedProcess(args, self.send_status, "", "send failed")
        return subprocess.CompletedProcess(args, 1, "", "unsupported command")


class TicketCompletionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Path(self.tmp.name) / "repo.workspace"
        (self.ws / ".agent-system").mkdir(parents=True)
        (self.ws / ".orchestrator").mkdir()
        self.cfg = copy.deepcopy(CONFIG)
        self.config_path = self.ws / ".agent-system" / "config.json"
        self.config_path.write_text(json.dumps(self.cfg), encoding="utf-8")
        self.h = FakeHc()

    def call(self, args, herdr=None, env=None):
        stdout, stderr = StringIO(), StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr), \
                mock.patch.object(T.KS, "start_connector"):
            code = T.main(["--workspace", str(self.ws), *args], herdr=herdr or self.h, env=env or {})
        return code, stdout.getvalue(), stderr.getvalue()

    def make_ticket(self, title="ABC-12 Sample feature", session_id="ticket-session", transcript=None):
        key, name = T.parse(title)
        folder = T.ticket_dir(self.ws, name)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "brief.md").write_text(f"# {title}\n", encoding="utf-8")
        rec = {"schema_version": 1, "name": name, "key": key, "title": title,
               "kind": "claude", "backend": "hc", "session_id": session_id,
               "transcript": str(transcript) if transcript else None, "terminal": None,
               "created_at": "now", "updated_at": "now"}
        T.save(self.ws, rec)
        return rec

    def make_run(self, rec, run_id="run-1", status="DONE", finish=None, decisions=None, created="2026-12-31"):
        folder = self.ws / ".orchestrator" / "runs" / run_id
        folder.mkdir(parents=True, exist_ok=True)
        state = {"run_id": run_id, "ticket": rec["name"], "status": status,
                 "created_at": created, "decisions": decisions or {}}
        if finish is not None:
            state["finish"] = {"result": finish}
        (folder / "state.json").write_text(json.dumps(state), encoding="utf-8")
        return folder / "state.json"

    def summary_file(self, text="Finished summary\n"):
        path = Path(self.tmp.name) / "summary-input.md"
        path.write_text(text, encoding="utf-8")
        return path

    def test_done_refuses_each_blocker_without_writing_ticket_files(self):
        cases = [
            ("ABC-12 No run", None, "no run"),
            ("ABC-13 Running", {"status": "RUNNING"}, "RUNNING"),
            ("ABC-14 Unfinished", {"status": "DONE"}, "merge decision"),
            ("ABC-15 Pending", {"status": "BLOCKED", "decisions": {
                "D1": {"status": "PENDING", "kind": "question"}}}, "D1"),
            ("ABC-16 Answered", {"status": "BLOCKED", "decisions": {
                "D2": {"status": "ANSWERED", "kind": "finish", "consumed_by": None}}}, "D2"),
        ]
        source = self.summary_file()
        for title, state, reason in cases:
            with self.subTest(title=title):
                rec = self.make_ticket(title)
                ticket_path = T.ticket_dir(self.ws, rec["name"]) / "ticket.json"
                before = ticket_path.read_bytes()
                if state is not None:
                    self.make_run(rec, run_id=f"run-{rec['key']}", status=state["status"],
                                  finish=state.get("finish"), decisions=state.get("decisions"))
                code, _, err = self.call(["done", rec["name"], "--summary", str(source)], env={})
                self.assertEqual(code, 1)
                self.assertIn(reason, err)
                self.assertEqual(ticket_path.read_bytes(), before)
                folder = T.ticket_dir(self.ws, rec["name"])
                self.assertFalse((folder / "summary.md").exists())
                self.assertFalse((folder / "done.json").exists())

    def test_done_ignores_unreadable_run_states_and_answered_questions(self):
        rec = self.make_ticket()
        bad = self.ws / ".orchestrator" / "runs" / "bad" / "state.json"
        bad.parent.mkdir(parents=True)
        bad.write_bytes(b"\xff\xfe")
        self.make_run(rec, status="DONE", finish="merged", decisions={
            "D1": {"status": "ANSWERED", "kind": "question", "consumed_by": None},
            "D2": {"status": "ANSWERED", "kind": "finish", "consumed_by": None}})
        self.h.set_agent(rec["name"], self.ws, state="idle")
        leader = KS.plan(self.ws, self.cfg)["name"]
        self.h.set_agent(leader, self.ws, state="idle")
        source = self.summary_file()
        with mock.patch.object(T.subprocess, "Popen", return_value=object()):
            code, _, err = self.call(["done", rec["name"], "--summary", str(source)], env={})
        self.assertEqual((code, err), (0, ""))
        self.assertTrue((T.ticket_dir(self.ws, rec["name"]) / "summary.md").exists())

        question = self.make_ticket("ABC-18 Answered question")
        self.make_run(question, status="BLOCKED", decisions={
            "D3": {"status": "ANSWERED", "kind": "question", "consumed_by": None}})
        self.assertIsNone(T._blocking(self.ws, question["name"]))

    def test_done_can_replace_the_summary_file_it_reads(self):
        rec = self.make_ticket()
        self.make_run(rec, finish="merged")
        self.h.set_agent(rec["name"], self.ws)
        folder = T.ticket_dir(self.ws, rec["name"])
        summary = folder / "summary.md"
        summary.write_text("new summary\n", encoding="utf-8")
        with mock.patch.object(T, "_tell", return_value=0), \
                mock.patch.object(T.subprocess, "Popen", return_value=object()):
            code, _, err = self.call(["done", rec["name"], "--summary", str(summary)], env={})
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(summary.read_text(encoding="utf-8"), "new summary\n")

    def test_done_requires_ref_or_ticket_environment_and_summary(self):
        rec = self.make_ticket()
        self.make_run(rec, finish="merged into work")
        code, _, err = self.call(["done", "--summary", str(self.summary_file())], env={})
        self.assertEqual(code, 1)
        self.assertIn("AGENT_KIT_TICKET", err)
        with self.assertRaises(SystemExit):
            self.call(["done", rec["name"]], env={})

    def test_done_saves_summary_atomically_tells_leader_and_starts_helper(self):
        rec = self.make_ticket("ABC-12 Sample feature")
        self.make_run(rec, run_id="run-12", finish="merged into main")
        self.h.set_agent(rec["name"], self.ws, state="done")
        leader = KS.plan(self.ws, self.cfg)["name"]
        self.h.set_agent(leader, self.ws, state="idle")
        source = self.summary_file("# Summary\nline two\n")
        popen_calls = []

        def popen(argv, **kwargs):
            popen_calls.append((argv, kwargs))
            return object()

        with mock.patch.object(T.subprocess, "Popen", side_effect=popen):
            code, out, err = self.call(["done", "--summary", str(source), "--report", "Two lines."],
                                       env={"AGENT_KIT_TICKET": rec["name"]})
        folder = T.ticket_dir(self.ws, rec["name"])
        saved = json.loads((folder / "done.json").read_text(encoding="utf-8"))
        notice = next(call[2] for call in self.h.calls if call[0] == "agent_prompt" and call[1] == leader)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((folder / "summary.md").read_text(encoding="utf-8"), "# Summary\nline two\n")
        self.assertEqual(saved["run"], "run-12")
        self.assertIsNone(saved["compact"])
        self.assertEqual(notice, "[ticket ABC-12] Run run-12 is finished: merged into main. Two lines. "
                         f"Summary: .orchestrator/tickets/{rec['name']}/summary.md")
        self.assertIn("end your turn now", out)
        self.assertEqual(len(popen_calls), 1)
        argv, kwargs = popen_calls[0]
        self.assertIn("compact", argv)
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
        self.assertTrue(kwargs["start_new_session"])
        self.assertEqual(kwargs["stdout"], kwargs["stderr"])
        self.assertTrue((folder / "compact.log").exists())

    def test_done_warns_after_saving_more_than_sixty_summary_lines(self):
        rec = self.make_ticket()
        self.make_run(rec, finish="merged")
        self.h.set_agent(rec["name"], self.ws)
        source = self.summary_file("\n".join(f"line {i}" for i in range(61)))
        with mock.patch.object(T, "_tell", return_value=0), \
                mock.patch.object(T.subprocess, "Popen", return_value=object()):
            code, out, err = self.call(["done", rec["name"], "--summary", str(source)], env={})
        self.assertEqual((code, err), (0, ""))
        self.assertIn("60 lines", out)
        self.assertEqual(len((T.ticket_dir(self.ws, rec["name"]) / "summary.md").read_text().splitlines()), 61)

    def test_done_refuses_unreadable_or_empty_summary_without_changes(self):
        rec = self.make_ticket()
        self.make_run(rec, finish="merged")
        folder = T.ticket_dir(self.ws, rec["name"])
        before = (folder / "ticket.json").read_bytes()
        invalid = Path(self.tmp.name) / "invalid.md"
        invalid.write_bytes(b"\xff\xfe")
        for source in (invalid, self.summary_file("  \n\t"), Path(self.tmp.name) / "missing.md"):
            with self.subTest(source=source.name):
                code, _, err = self.call(["done", rec["name"], "--summary", str(source)], env={})
                self.assertEqual(code, 1)
                self.assertIn("summary", err.lower())
                self.assertEqual((folder / "ticket.json").read_bytes(), before)
                self.assertFalse((folder / "summary.md").exists())
                self.assertFalse((folder / "done.json").exists())

    def test_done_continues_when_leader_is_unreachable_and_skips_closed_chat(self):
        rec = self.make_ticket("ABC-12 No leader")
        self.make_run(rec, finish="merged")
        self.h.set_agent(rec["name"], self.ws)
        source = self.summary_file()
        with mock.patch.object(T.subprocess, "Popen", return_value=object()):
            code, out, err = self.call(["done", rec["name"], "--summary", str(source)], env={})
        self.assertEqual((code, err), (0, ""))
        self.assertIn("leader", out.lower())
        self.assertTrue((T.ticket_dir(self.ws, rec["name"]) / "compact.log").exists())

        closed = self.make_ticket("ABC-13 Closed chat")
        self.make_run(closed, run_id="run-13", finish="merged")
        with mock.patch.object(T.subprocess, "Popen") as popen:
            code, out, err = self.call(["done", closed["name"], "--summary", str(source)], env={})
        done = json.loads((T.ticket_dir(self.ws, closed["name"]) / "done.json").read_text())
        self.assertEqual((code, err), (0, ""))
        self.assertIn("chat is closed", out)
        self.assertEqual(done["compact"]["result"], "skipped")
        popen.assert_not_called()

    def test_list_reports_missing_summary_and_compaction_counts(self):
        rec = self.make_ticket()
        self.make_run(rec, run_id="run-1", finish="merged")
        code, out, err = self.call(["list", "--json"])
        self.assertEqual((code, err), (0, ""))
        item = json.loads(out)[0]
        self.assertEqual(item["summary"], "missing")
        text_code, text, _ = self.call(["list"])
        self.assertEqual(text_code, 0)
        self.assertIn("summary missing", text)

        folder = T.ticket_dir(self.ws, rec["name"])
        (folder / "summary.md").write_text("summary\n", encoding="utf-8")
        (folder / "done.json").write_text(json.dumps({
            "run": "run-1", "compact": {"result": "ok", "before": 84765, "after": 24226}}),
            encoding="utf-8")
        code, out, err = self.call(["list", "--json"])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)[0]["summary"], "ok")
        _, text, _ = self.call(["list"])
        self.assertIn("compacted 85k -> 24k", text)

        pending = self.make_ticket("ABC-13 Pending run")
        self.make_run(pending, run_id="run-2", status="RUNNING")
        _, text, _ = self.call(["list"])
        line = next(line for line in text.splitlines() if line.startswith(pending["name"]))
        self.assertTrue(line.endswith("1 runs; last run run-2 (RUNNING)"), line)

    def helper_fixture(self, states=None, reads=None, log_text="", with_log=True):
        transcript = Path(self.tmp.name) / "chat.jsonl" if with_log else None
        if transcript:
            transcript.write_text(log_text, encoding="utf-8")
        rec = self.make_ticket(transcript=transcript)
        self.make_run(rec, run_id="run-1", finish="merged")
        (T.ticket_dir(self.ws, rec["name"]) / "done.json").write_text(json.dumps({
            "run": "run-1", "at": "now", "compact": None}), encoding="utf-8")
        runner = CompactRunner(self.ws, rec["name"], transcript)
        runner.states = states or ["idle"]
        runner.reads = reads or ["❯"]
        return rec, runner, S.Hc(binary="hc-test", runner=runner), transcript

    def test_compact_waits_for_idle_empty_input_then_sends_once_without_terminal_id(self):
        rec, runner, herdr, _ = self.helper_fixture(states=["working", "idle", "idle"],
                                                    reads=["❯", "❯", "❯"])
        clock = FakeClock()
        env_before = dict(os.environ)
        with mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "terminal-test"}):
            T._compact(self.ws, rec["name"], "run-1", self.cfg, herdr, env={},
                       clock=clock, sleep=clock.sleep)
            self.assertEqual(os.environ.get("HC_TERMINAL_ID"), "terminal-test")
        self.assertGreaterEqual(len(clock.slept), 2)
        self.assertEqual(len(runner.sent), 1)
        self.assertEqual(runner.sent[0], ["hc-test", "send", rec["name"],
                         "/compact Keep the ticket's goal, the user's decisions in their own words, "
                         "limits and open points. Before the next run, read "
                         f".orchestrator/tickets/{rec['name']}/brief.md and summary.md again."])
        send_kwargs = next(kwargs for argv, kwargs in runner.calls if argv[:2] == ["hc-test", "send"])
        self.assertNotIn("HC_TERMINAL_ID", send_kwargs["env"])
        self.assertGreater(send_kwargs["timeout"], 60)
        self.assertEqual(dict(os.environ), env_before)
        done = json.loads((T.ticket_dir(self.ws, rec["name"]) / "done.json").read_text())
        self.assertEqual((done["compact"]["result"], done["compact"]["before"], done["compact"]["after"]),
                         ("ok", 85000, 24000))

    def test_compact_waits_for_draft_to_clear(self):
        rec, runner, herdr, _ = self.helper_fixture(reads=["❯ half-written", "❯", "❯"])
        clock = FakeClock()
        T._compact(self.ws, rec["name"], "run-1", self.cfg, herdr, env={},
                   clock=clock, sleep=clock.sleep)
        self.assertEqual(len(runner.sent), 1)
        self.assertEqual(len(clock.slept), 2)

    def test_compact_deadline_and_blocked_dialog_fail_and_tell_leader(self):
        for states, reads in ((["idle"], ["❯ draft"]), (["idle"], ["status line"]),
                              (["blocked"], ["❯"])):
            with self.subTest(states=states):
                rec, runner, herdr, _ = self.helper_fixture(states=states, reads=reads)
                clock = FakeClock()
                notes = []
                with mock.patch.object(T, "_tell", side_effect=lambda *args: notes.append(args)):
                    T._compact(self.ws, rec["name"], "run-1", self.cfg, herdr, env={},
                               clock=clock, sleep=clock.sleep)
                done = json.loads((T.ticket_dir(self.ws, rec["name"]) / "done.json").read_text())
                self.assertEqual(done["compact"]["result"], "failed")
                self.assertEqual(len(notes), 1)
                self.assertFalse(runner.sent)

    def test_new_run_or_decision_while_waiting_skips_send_without_note(self):
        for add_decision in (False, True):
            with self.subTest(add_decision=add_decision):
                rec, runner, herdr, _ = self.helper_fixture(states=["idle"], reads=["❯"])
                clock = FakeClock()
                notes = []

                def update_run():
                    if not clock.slept:
                        return
                    if add_decision:
                        self.make_run(rec, run_id="run-question", status="BLOCKED",
                                      decisions={"D9": {"kind": "question", "status": "PENDING"}},
                                      created="2027-01-01")
                    else:
                        self.make_run(rec, run_id="run-new", status="RUNNING", created="2027-01-01")

                clock.on_sleep = update_run
                with mock.patch.object(T, "_tell", side_effect=lambda *args: notes.append(args)):
                    T._compact(self.ws, rec["name"], "run-1", self.cfg, herdr, env={},
                               clock=clock, sleep=clock.sleep)
                done = json.loads((T.ticket_dir(self.ws, rec["name"]) / "done.json").read_text())
                self.assertEqual(done["compact"]["result"], "skipped")
                self.assertIn("pending decision D9" if add_decision else "run-new is RUNNING",
                              done["compact"]["reason"])
                self.assertFalse(runner.sent)
                self.assertEqual(notes, [])
                for run_id in ("run-new", "run-question"):  # the next case starts without it
                    shutil.rmtree(self.ws / ".orchestrator" / "runs" / run_id, ignore_errors=True)

    def test_compact_no_log_send_failure_and_old_boundary_fail_with_one_note(self):
        cases = ((False, "", 0), (True, "", 1),
                 (True, json.dumps({"type": "system", "subtype": "compact_boundary",
                                    "compactMetadata": {"preTokens": 90000, "postTokens": 30000}}) + "\n", 0))
        for with_log, log_text, send_status in cases:
            with self.subTest(with_log=with_log, log_text=bool(log_text), send_status=send_status):
                rec, runner, herdr, _ = self.helper_fixture(log_text=log_text, with_log=with_log)
                runner.send_status = send_status
                runner.write_boundary = False
                clock = FakeClock()
                notes = []
                with mock.patch.object(T, "_tell", side_effect=lambda *args: notes.append(args)):
                    T._compact(self.ws, rec["name"], "run-1", self.cfg, herdr, env={},
                               clock=clock, sleep=clock.sleep)
                done = json.loads((T.ticket_dir(self.ws, rec["name"]) / "done.json").read_text())
                self.assertEqual(done["compact"]["result"], "failed")
                self.assertEqual(len(notes), 1)
                self.assertFalse(done["compact"]["before"] is not None)

    def test_second_compact_helper_exits_when_lock_is_taken(self):
        rec, runner, herdr, _ = self.helper_fixture()
        import fcntl

        lock = open(T.ticket_dir(self.ws, rec["name"]) / "compact.lock", "a+")
        self.addCleanup(lock.close)
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        T._compact(self.ws, rec["name"], "run-1", self.cfg, herdr, env={},
                   clock=FakeClock(), sleep=FakeClock().sleep)
        self.assertFalse(runner.sent)

    def test_tickets_off_refuses_done(self):
        rec = self.make_ticket()
        self.make_run(rec, finish="merged")
        self.cfg["tickets"]["enabled"] = False
        self.config_path.write_text(json.dumps(self.cfg), encoding="utf-8")
        code, _, err = self.call(["done", rec["name"], "--summary", str(self.summary_file())], env={})
        self.assertEqual(code, 1)
        self.assertIn("disabled", err)
        self.assertFalse((T.ticket_dir(self.ws, rec["name"]) / "summary.md").exists())


if __name__ == "__main__":
    unittest.main()
