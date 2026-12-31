"""Ticket chat routing across ticket creation, run decisions and reopening."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agentctl as AC  # noqa: E402
import scheduler as S  # noqa: E402
import tickets as T  # noqa: E402
from test_scheduler import Base  # noqa: E402


class FakeTicketHc:
    backend = "hc"

    def __init__(self):
        self.agents = {}
        self.workspaces = {}
        self.calls = []

    def workspace_create(self, cwd, label):
        pane = f"space-{len(self.workspaces) + 1}"
        self.workspaces[pane] = cwd
        return pane, pane

    def agent_start(self, name, pane, args, timeout_ms, kind="claude", labels=None, argv_prefix=None):
        self.calls.append(("agent_start", name, list(args), kind, labels, argv_prefix))
        self.agents[name] = {"name": name, "cwd": self.workspaces[pane], "kind": kind,
                             "agent_status": "idle", "pane_id": pane}

    def agent_record(self, name):
        agent = self.agents.get(name)
        return (dict(agent), agent["agent_status"]) if agent else (None, "absent")

    def agent_list(self):
        return [dict(agent) for agent in self.agents.values()]

    def agent_prompt(self, name, text, timeout_ms):
        self.calls.append(("agent_prompt", name, text))
        if name in self.agents:
            self.agents[name]["agent_status"] = "working"

    def focus(self, name):
        self.calls.append(("focus", name))


class FakeHubHcRunner:
    def __init__(self, workspace, terminals):
        self.workspace = str(workspace.resolve())
        self.terminals = terminals
        self.calls = []
        self.sends = []

    def __call__(self, argv, **kwargs):
        args = list(argv)
        self.calls.append(args)
        if args[:2] == ["hc", "get"]:
            name = args[2]
            terminal = self.terminals.get(name)
            if not terminal or not terminal.get("present", True):
                error = {"error": {"kind": "not_found", "message": f"no terminal {name}"}}
                return subprocess.CompletedProcess(args, 3, "", json.dumps(error))
            raw = {"address": name, "name": name, "cwd": terminal.get("cwd", self.workspace),
                   "state": "live", "status": {"app": "claude-code", "state": terminal["state"]},
                   "foreground": {"name": "claude"}, "labels": {}}
            return subprocess.CompletedProcess(args, 0, json.dumps(raw), "")
        if args[:2] == ["hc", "ls"]:
            live = [{"address": name, "state": "live"} for name, terminal in self.terminals.items()
                    if terminal.get("present", True)]
            return subprocess.CompletedProcess(args, 0, json.dumps({"terminals": live}), "")
        if args[:2] == ["hc", "send"]:
            self.sends.append((args[2], args[3]))
            terminal = self.terminals.get(args[2])
            if terminal:
                terminal["state"] = "working"
            return subprocess.CompletedProcess(args, 0, "", "")
        return subprocess.CompletedProcess(args, 1, "", "unsupported command")


class Client:
    def __init__(self):
        self.acks = []

    def ack_command(self, command_id, status, reason=None):
        self.acks.append((command_id, status, reason))


class TicketFlowTests(Base):
    def setUp(self):
        super().setUp()
        self.cfg["herdr"]["backend"] = "hc"
        self.cfg["tickets"] = {"enabled": True}
        system = self.repo / ".agent-system"
        system.mkdir(exist_ok=True)
        (system / "config.json").write_text(json.dumps(self.cfg), encoding="utf-8")
        self.ticket_hc = FakeTicketHc()

    def ticket(self, title):
        brief = Path(self.tmp.name) / f"{title[:6]}.md"
        brief.write_text(f"# {title}\n\nGoal: a sample change.\n", encoding="utf-8")
        output, error = StringIO(), StringIO()
        with mock.patch.object(T.KS, "start_connector"), redirect_stdout(output), redirect_stderr(error):
            code = T.main(["--workspace", str(self.repo), "new", title, "--brief", str(brief)],
                          herdr=self.ticket_hc, env={})
        self.assertEqual((code, error.getvalue()), (0, ""))
        record = T.find(self.repo, title.split()[0])
        transcript = Path(self.tmp.name) / f"{record['name']}.jsonl"
        transcript.write_text("{}\n", encoding="utf-8")
        record["transcript"] = str(transcript)
        T.save(self.repo, record)
        return record

    def run_command(self, *args):
        with mock.patch.dict(os.environ, {"AGENT_KIT_TICKET": ""}), redirect_stdout(StringIO()), \
                redirect_stderr(StringIO()) as error:
            code = S.main(["--workspace-root", str(self.repo), *args])
        self.assertEqual((code, error.getvalue()), (0, ""))

    def deliver_answer(self, runner, client, run_id, decision_id, command_id):
        command = {"id": command_id, "type": "answer", "run_id": run_id, "decision_id": decision_id,
                   "body": {"choice": "A"}, "by": "tester", "created_at": "2026-12-31T00:00:00Z",
                   "expires_at": None}
        AC._deliver_command(self.repo, self.cfg, AC.kitstart.agent_name(self.repo.name), runner, client,
                            command, {}, [], {}, lambda: 0)

    def test_ticket_run_answer_routes_to_its_chat_and_reopen_reports_answer(self):
        leader = AC.kitstart.agent_name(self.repo.name)
        orchestrator = self.repo / ".orchestrator"
        orchestrator.mkdir(exist_ok=True)
        orchestrator_record = orchestrator / "orchestrator.json"
        orchestrator_record.write_text(json.dumps({"session_id": "leader-session", "terminal": leader}),
                                       encoding="utf-8")
        before = orchestrator_record.read_bytes()

        first = self.ticket("ABC-12 Sample feature")
        launch = next(call for call in self.ticket_hc.calls
                      if call[0] == "agent_start" and call[1] == first["name"])
        self.assertEqual(launch[-1], ["env", f"AGENT_KIT_TICKET={first['name']}"])

        hook = Path(T.__file__).parent / "scripts" / "record-session.py"
        installed = self.repo / ".agent-system" / "scripts" / "record-session.py"
        installed.parent.mkdir(parents=True, exist_ok=True)
        installed.write_text(hook.read_text(encoding="utf-8"), encoding="utf-8")
        hook_session = "hook-session-new"
        self.assertNotEqual(hook_session, first["session_id"])
        event = {"session_id": hook_session, "cwd": str(self.repo),
                 "transcript_path": first["transcript"], "hook_event_name": "SessionStart"}
        result = subprocess.run([sys.executable, str(installed)], input=json.dumps(event), text=True,
                                capture_output=True, env={"AGENT_KIT_TICKET": first["name"]})
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual(T.find(self.repo, first["name"])["session_id"], hook_session)
        self.assertEqual(orchestrator_record.read_bytes(), before)

        second = self.ticket("ABC-13 Another feature")
        tasks_file = Path(self.tmp.name) / "run-input.json"
        tasks_file.write_text(json.dumps({"title": "Ticket run", "goal": "Implement the sample feature.",
                                          "tasks": [self.task("T1", trivial=True)]}), encoding="utf-8")
        self.run_command("--json", "run", "create", "--tasks", str(tasks_file), "--ticket", "ABC-12")
        run = self.s.store.list_runs()[0]
        run_id = run["run_id"]
        self.assertEqual(run["ticket"], first["name"])
        self.assertNotEqual(first["name"], second["name"])

        first_decision = self.s.decision_ask(run_id, "question", "First choice", "Choose one.",
                                             ["A=Keep", "B=Change"], task="T1", recommend="A")["decision"]
        hub = FakeHubHcRunner(self.repo, {
            leader: {"state": "working"},
            first["name"]: {"state": "working"},
            second["name"]: {"state": "working"},
        })
        client = Client()
        self.deliver_answer(hub, client, run_id, first_decision, "cmd_ticket_answer_0001")
        self.assertEqual([target for target, _ in hub.sends], [first["name"]])
        self.assertIn(f"[hub] {first_decision} answered", hub.sends[0][1])
        self.assertNotIn(second["name"], [target for target, _ in hub.sends])

        self.ticket_hc.agents.pop(first["name"])
        hub.terminals[first["name"]]["present"] = False
        second_decision = self.s.decision_ask(run_id, "question", "Second choice", "Choose one.",
                                              ["A=Keep", "B=Change"], task="T1", recommend="A")["decision"]
        self.deliver_answer(hub, client, run_id, second_decision, "cmd_ticket_answer_0002")
        self.assertEqual(hub.sends[-1][0], leader)
        self.assertIn("The chat of ticket ABC-12 is closed; the answer is saved.", hub.sends[-1][1])
        self.assertIn("agent-kit ticket open ABC-12", hub.sends[-1][1])

        output, error = StringIO(), StringIO()
        with mock.patch.object(T.KS, "start_connector"), redirect_stdout(output), redirect_stderr(error):
            code = T.main(["--workspace", str(self.repo), "open", "ABC-12"],
                          herdr=self.ticket_hc, env={})
        self.assertEqual((code, error.getvalue()), (0, ""))
        resumed_prompt = next(call[2] for call in reversed(self.ticket_hc.calls)
                              if call[0] == "agent_prompt" and call[1] == first["name"])
        self.assertEqual(
            resumed_prompt,
            f"[agent-kit] While this chat was closed, {run_id} has answers waiting: "
            f"{first_decision}, {second_decision}. Run scheduler.py resume --run {run_id} "
            "and carry them out.",
        )
        self.assertEqual(orchestrator_record.read_bytes(), before)
        self.assertEqual([status for _, status, _ in client.acks], ["DELIVERED", "DELIVERED"])

    def test_reopen_lists_every_waiting_answer_of_every_run_in_number_order(self):
        record = self.ticket("ABC-14 Many answers")
        runs = self.repo / ".orchestrator" / "runs"
        answered = {"status": "ANSWERED", "consumed_by": None}
        for run_id, decisions in (
                ("abc-14-1", {"D10": answered, "D2": answered, "D3": {"status": "PENDING"},
                              "D4": {"status": "ANSWERED", "consumed_by": "repair"}}),
                ("abc-14-2", {"D1": answered})):
            (runs / run_id).mkdir(parents=True)
            (runs / run_id / "state.json").write_text(json.dumps(
                {"run_id": run_id, "status": "RUNNING", "ticket": record["name"], "decisions": decisions}))
        prompt = T._answered_prompt(self.repo, record)
        self.assertIn("abc-14-1 has answers waiting: D2, D10.", prompt)
        self.assertIn("abc-14-2 has answers waiting: D1.", prompt)

    def test_reopen_reports_only_unconsumed_finish_answers_for_done_runs(self):
        record = self.ticket("ABC-15 Finished ticket")
        run_id = "abc-15-1"
        run = self.repo / ".orchestrator" / "runs" / run_id
        run.mkdir(parents=True)
        (run / "state.json").write_text(json.dumps({
            "run_id": run_id,
            "status": "DONE",
            "ticket": record["name"],
            "decisions": {
                "D1": {"kind": "finish", "status": "ANSWERED", "consumed_by": None},
                "D2": {"kind": "finish", "status": "ANSWERED", "consumed_by": "finish"},
                "D3": {"kind": "question", "status": "ANSWERED", "consumed_by": None},
            },
        }), encoding="utf-8")

        prompt = T._answered_prompt(self.repo, record)

        self.assertIn(f"{run_id} D1 was answered", prompt)
        self.assertNotIn("D2", prompt)
        self.assertNotIn("D3", prompt)

    def test_reopen_ignores_an_old_merge_answer_of_a_finished_run(self):
        record = self.ticket("ABC-16 Finished run")
        run = self.repo / ".orchestrator" / "runs" / "abc-16-1"
        run.mkdir(parents=True)
        state = {"run_id": "abc-16-1", "status": "DONE", "ticket": record["name"],
                 "decisions": {"D1": {"kind": "finish", "status": "ANSWERED", "consumed_by": None}}}
        (run / "state.json").write_text(json.dumps(state))
        self.assertIn("abc-16-1 D1 was answered", T._answered_prompt(self.repo, record))
        (run / "state.json").write_text(json.dumps({**state, "finish": {"choice": "A"}}))
        self.assertIsNone(T._answered_prompt(self.repo, record))

    def test_done_records_two_finished_runs_for_one_ticket(self):
        record = self.ticket("ABC-17 Repeated completion")
        summary = Path(self.tmp.name) / "ticket-summary.md"
        for index in (1, 2):
            run_id = f"abc-17-{index}"
            run = self.repo / ".orchestrator" / "runs" / run_id
            run.mkdir(parents=True)
            (run / "state.json").write_text(json.dumps({
                "run_id": run_id, "ticket": record["name"], "status": "DONE",
                "created_at": f"2026-12-31T00:0{index}:00", "finish": {"result": f"merged run {index}"},
            }), encoding="utf-8")
            summary.write_text(f"Summary for run {index}\n", encoding="utf-8")
            with mock.patch.object(T, "_tell", return_value=0), \
                    mock.patch.object(T.subprocess, "Popen", return_value=object()):
                code = T.main(["--workspace", str(self.repo), "done", record["name"],
                               "--summary", str(summary)], herdr=self.ticket_hc, env={})
            self.assertEqual(code, 0)
            done = json.loads((T.ticket_dir(self.repo, record["name"]) / "done.json").read_text())
            self.assertEqual(done["run"], run_id)
            self.assertIsNone(done["compact"])
            self.assertEqual((T.ticket_dir(self.repo, record["name"]) / "summary.md").read_text(),
                             f"Summary for run {index}\n")
