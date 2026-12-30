"""Tests for agent-kit stats, using small made-up Claude Code and Codex logs."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))
import stats  # noqa: E402


def at(minute: int) -> str:
    return f"2026-12-01T10:{minute:02d}:00+00:00"


PRICES = {"as_of": "2026-12-01", "models": {
    "claude-x": {"input": 4, "output": 20, "cache_read": 0.2, "write_5m": 5, "write_1h": 8},
    "gpt-x": {"input": 1, "output": 5, "cache_read": 0.1, "write_5m": 1.25, "write_1h": 2.5, "long_over": 272000,
              "long": {"input": 2, "output": 7.5, "cache_read": 0.2, "write_5m": 2.5, "write_1h": 5}}}}


class StatsCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.ws = self.root / "shop.workspace"
        self.tree = self.ws / "worktrees" / "worker-1"
        self.env = {"CLAUDE_CONFIG_DIR": str(self.root / "claude"), "CODEX_HOME": str(self.root / "codex")}
        patch = mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, path: Path, records: list) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r) + "\n" for r in records))
        return path

    def chat(self, folder, name: str, records: list) -> Path:
        slug = re.sub(r"[^A-Za-z0-9]", "-", str(folder))
        return self.write(self.root / "claude" / "projects" / slug / f"{name}.jsonl", records)

    def reply(self, mid: str, minute: int, model="claude-x", out=100, **usage) -> dict:
        return {"type": "assistant", "timestamp": at(minute), "message": {
            "id": mid, "model": model, "usage": {"input_tokens": 10, "output_tokens": out, **usage}}}

    def user(self, minute: int, text, **extra) -> dict:
        return {"type": "user", "timestamp": at(minute), "message": {"role": "user", "content": text}, **extra}

    def command(self, minute: int, run: str) -> dict:
        return {"type": "user", "timestamp": at(minute), "message": {
            "content": [{"type": "tool_result", "content": f"scheduler.py wait --run {run} --task T1"}]}}

    def codex(self, cwd, name: str, counts: list) -> Path:
        records = [{"type": "session_meta", "timestamp": at(12), "payload": {"cwd": str(cwd)}},
                   {"type": "turn_context", "timestamp": at(12), "payload": {"model": "gpt-x"}}]
        total = 0
        for minute, size, cached, out in counts:
            total += size + out
            last = {"input_tokens": size, "cached_input_tokens": cached, "output_tokens": out}
            event = {"type": "event_msg", "timestamp": at(minute), "payload": {"type": "token_count", "info": {
                "total_token_usage": {"total_tokens": total}, "last_token_usage": last}}}
            records += [event, event]  # Codex repeats the same count
        return self.write(self.root / "codex" / "sessions" / "2026" / "12" / "01" / f"{name}.jsonl", records)

    def state(self, **extra) -> dict:
        return {"run_id": "gift", "title": "Gift code", "status": "DONE", "created_at": at(10),
                "tasks": {"T1": {"id": "T1", "worktree": str(self.tree), "major_repairs": 1}},
                "events": [{"at": at(12), "kind": "task", "task": "T1", "old": "READY", "new": "RUNNING"},
                           {"at": at(20), "kind": "task", "task": "T1", "old": "RUNNING", "new": "REVIEW"},
                           {"at": at(40), "kind": "finish"}, {"at": at(50), "kind": "cleanup"}],
                "finish": {"result": "merged"},
                "decisions": {"D1": {"status": "DECIDED_BY_OPUS", "created_at": at(11), "answer": {"at": at(11)}},
                              "D2": {"status": "ANSWERED", "created_at": at(18), "answer": {"at": at(25)}}}, **extra}

    def save_state(self, state: dict) -> Path:
        folder = self.ws / ".orchestrator" / "runs" / state["run_id"]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "state.json").write_text(json.dumps(state))
        return folder


class TestReading(StatsCase):
    def test_roles_are_counted_once_and_only_inside_the_run(self):
        self.chat(self.ws, "main", [
            self.user(1, "earlier topic"), self.reply("old", 2),
            self.user(5, "please add gift codes"), self.reply("plan", 6),
            self.user(7, "<task-notification>x</task-notification>"), self.user(8, "note", isMeta=True),
            self.command(11, "gift"),
            self.reply("a", 15, out=1), self.reply("a", 15, out=300, cache_read_input_tokens=1000,
                                                  cache_creation_input_tokens=500,
                                                  cache_creation={"ephemeral_1h_input_tokens": 400}),
            self.reply("after", 45)])
        self.chat(self.ws, "other", [self.command(11, "gift-2"), self.reply("b", 15)])
        prompt = (KIT / "prompts" / "check-test.md").read_text()
        self.chat(self.tree, "check", [self.user(21, prompt), self.reply("c", 22)])
        self.codex(self.tree, "w1", [(13, 1000, 600, 50), (14, 2000, 1500, 70), (55, 9000, 0, 9)])
        self.codex(self.root / "elsewhere", "w2", [(13, 1000, 0, 50)])
        r = stats.collect(self.ws, self.state(), PRICES)
        orch, workers = r["roles"]["orchestrator"], r["roles"]["workers"]
        self.assertEqual((orch["requests"], orch["output"], orch["write_1h"], orch["write_5m"]), (2, 400, 400, 100))
        self.assertEqual((workers["requests"], workers["input"], workers["cache_read"], workers["output"]),
                         (2, 900, 2100, 120))
        self.assertEqual(r["roles"]["checkers"]["requests"], 1)
        self.assertEqual((r["missing"], r["fix_rounds"]), ([], 1))
        self.assertAlmostEqual(orch["cost"], (20 * 4 + 1000 * .2 + 100 * 5 + 400 * 8 + 400 * 20) / 1e6, 4)

    def test_missing_logs_are_reported(self):
        state = self.state()
        state["events"].append({"at": at(21), "kind": "checks_started", "task": "T1"})
        r = stats.collect(self.ws, state, PRICES)
        self.assertEqual(r["missing"], ["orchestrator", "workers", "checkers"])
        self.assertIn("incomplete", stats.detail(r))
        self.assertIn("incomplete", stats.table([r]))

    def test_long_requests_and_unknown_models(self):
        short = {"model": "gpt-x", "input": 1000, "cache_read": 271000, "write_5m": 0, "write_1h": 0, "output": 100}
        self.assertAlmostEqual(stats.request_cost(short, PRICES), (1000 + 27100 + 500) / 1e6)
        self.assertAlmostEqual(stats.request_cost({**short, "input": 1001}, PRICES), (2002 + 54200 + 750) / 1e6)
        self.assertIsNone(stats.request_cost({**short, "model": "new"}, PRICES))
        self.chat(self.ws, "main", [self.command(11, "gift"), self.reply("a", 15, model="new")])
        r = stats.collect(self.ws, self.state(), PRICES)
        self.assertEqual(r["unpriced"], ["new"])
        self.assertIn("no price known for new", stats.detail(r))

    def test_price_table_covers_the_default_models(self):
        cfg, models = json.loads((KIT / "config.json").read_text()), stats.load_prices()["models"]
        for role in ("orchestrator", "scout", "worker"):
            self.assertIn(cfg[role]["model"], models)


class TestTimes(StatsCase):
    def test_waiting_excludes_time_while_a_worker_is_busy(self):
        state = self.state()
        start, end = stats.window(state)
        t = stats.times(state, start, end)
        self.assertEqual({k: v // 60 for k, v in t.items()},
                         {"total_s": 30, "waiting_s": 5, "working_s": 25, "worker_s": 8})

    def test_open_run_is_measured_until_now(self):
        state = self.state(status="RUNNING")
        state["events"] = state["events"][:1]
        start, end = stats.window(state, now=stats.ts(at(30)))
        self.assertEqual(stats.times(state, start, end)["worker_s"], 18 * 60)


class TestSaving(StatsCase):
    def test_saved_numbers_survive_deleted_logs(self):
        folder = self.save_state(self.state())
        log = self.chat(self.ws, "main", [self.command(11, "gift"), self.reply("a", 15)])
        first = stats.for_run(self.ws, self.state(), PRICES)
        self.assertTrue((folder / "stats.json").is_file())
        log.unlink()
        self.assertEqual(stats.for_run(self.ws, self.state(), PRICES), first)
        self.assertEqual(stats.save(self.ws, self.state(), PRICES), first)

    def test_open_runs_are_not_saved(self):
        for state in (self.state(status="RUNNING", finish=None), self.state(finish=None)):
            folder = self.save_state(state)
            stats.for_run(self.ws, state, PRICES)
            self.assertFalse((folder / "stats.json").exists())

    def test_scheduler_saves_and_never_fails_on_statistics(self):
        import scheduler as S
        folder = self.save_state(self.state())
        s = S.Scheduler.__new__(S.Scheduler)
        s.workspace_root, s.store = self.ws, mock.Mock(load=lambda run_id: self.state())
        s.save_stats("gift")
        self.assertTrue((folder / "stats.json").is_file())
        with mock.patch.object(stats, "save", side_effect=RuntimeError("broken")):
            s.save_stats("gift")


class TestCommand(StatsCase):
    def run_kit(self, *args):
        return subprocess.run(["bash", str(KIT / "scripts" / "install.sh"), *args], capture_output=True, text=True,
                              env={**os.environ, **self.env})

    def test_agent_kit_stats(self):
        (self.ws / ".agent-system").mkdir(parents=True)
        (self.ws / ".agent-system" / "config.json").write_text("{}")
        self.assertEqual(self.run_kit("stats", f"--folder={self.ws}").stdout, "no runs yet\n")
        self.save_state(self.state())
        self.chat(self.ws, "main", [self.command(11, "gift"), self.reply("a", 15)])
        out = self.run_kit("stats", f"--folder={self.root / 'shop'}", "--run", "gift", "--json")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout)["roles"]["orchestrator"]["requests"], 1)
        self.assertIn("gift", self.run_kit("stats", f"--folder={self.ws}").stdout)
        self.assertEqual(self.run_kit("stats", f"--folder={self.ws}", "--run=nope").returncode, 1)
        self.assertIn("only apply to stats", self.run_kit("config", "--json").stderr)


if __name__ == "__main__":
    unittest.main()
