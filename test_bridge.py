"""Run in disposable Git repositories, never in the user's business repositories."""
import contextlib
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import bridge
import projects


PROJECTS = {
    "@traffic": ("sinf-traffic-v2", {"traffic": "sinf-traffic-v2"}),
    "@elevator": ("Elevator & ladder & ladder_models", {
        "elevator": "jianzhan/byteElevator",
        "ladder": "jianzhan/byteladder",
        "models": "jianzhan/byteladder_models",
    }),
    "@bytemigrate": ("bytemigrate", {"bytemigrate": "jianzhan/bytemigrate"}),
    "@bytesite": ("bytesite", {"bytesite": "bytesite"}),
}
ALIASES = {"@sinf-traffic-v2": "@traffic", "@migrate": "@bytemigrate", "@site": "@bytesite",
           "@elevator/ladder_models": "@elevator/models"}


class BoardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        workspace = patch.object(projects, "WORKSPACE", self.base)
        workspace.start()
        self.addCleanup(workspace.stop)
        for name, value in [("PROJECTS", PROJECTS), ("ALIASES", ALIASES)]:
            fixture = patch.object(projects, name, value)
            fixture.start()
            self.addCleanup(fixture.stop)
        for _, repos in projects.PROJECTS.values():
            for repo in repos.values():
                path = self.base / repo
                path.mkdir(parents=True)
                for args in (["init", "-q"], ["-c", "user.name=test", "-c", "user.email=local@example.org",
                              "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", "commit",
                              "--allow-empty", "-qm", "fixture"]):
                    subprocess.run(["git", "-C", str(path), *args], check=True)
        self.calls = []
        self.cli("new", "多项治理", "--criteria", "新旧兼容")

    def fake(self, **kw):
        self.calls.append(kw)
        kw["on_bound"](kw["thread_id"] or "tid-" + Path(kw["cwd"]).name)
        if kw["write"]:
            (Path(kw["cwd"]) / "patch.txt").write_text(kw["prompt"][-25:])
        return json.dumps(dict(status="passed" if kw["write"] else "planned",
                               tests="fixture check", summary="compatible", risk=""))

    def cli(self, *args, executor=None, expected=0):
        buf = StringIO()
        with contextlib.redirect_stdout(buf):
            rc = bridge.main(list(args), base=self.base, executor=executor or self.fake)
        self.assertEqual(rc, expected, buf.getvalue())
        return buf.getvalue()

    def get(self, fid="F1"):
        return json.loads((self.base / ".bridge/state.json").read_text())[fid]

    def test_routes_preview_and_dirty_guard(self):
        self.cli("add", "F1", "@elevator/ladder", "更新实现")
        with self.assertRaises(ValueError):
            self.cli("add", "F1", "@elevator/all", "重复")
        with self.assertRaises(ValueError):
            self.cli("plan", "F1", "@elevator/lader", "--send")
        self.cli("plan", "F1")
        self.assertFalse(self.calls)
        self.assertEqual(self.get()["tasks"]["@elevator/ladder"]["state"], "todo")
        self.cli("plan", "F1", "--send")
        self.assertEqual(self.calls[-1]["roots"], [str(self.base / "jianzhan/byteladder")])
        f = self.base / "jianzhan/byteladder/user.txt"
        f.write_text("local")
        with self.assertRaises(ValueError):
            self.cli("run", "F1", "--send")
        self.cli("run", "F1", "--send", "--allow-dirty")
        self.assertEqual(f.read_text(), "local")

    def test_read_only_plan_checks_parent_registered_worktrees(self):
        root = self.base / "sinf-traffic-v2"
        child = root / "other worktrees" / "child"
        projects.git(root, "-c", "core.hooksPath=/dev/null", "worktree", "add", "--detach", str(child))
        self.cli("add", "F1", "@traffic", "只读核查")
        self.cli("plan", "F1", "--send")
        self.assertEqual(self.get()["tasks"]["@traffic"]["state"], "planned")
        with self.assertRaisesRegex(ValueError, "嵌套仓库"):
            self.cli("run", "F1", "--send", "--allow-dirty")

        def changed(**kw):
            (child / "local.txt").write_text("concurrent change")
            return self.fake(**kw)

        self.cli("plan", "F1", "@traffic", "--send", executor=changed, expected=1)
        self.assertIn("工作区发生变化", self.get()["tasks"]["@traffic"]["risk"])
        projects.git(root, "init", "-q", "unrelated")
        with self.assertRaisesRegex(ValueError, "嵌套仓库"):
            projects.snapshot([root], read_only=True)

    def test_parallel_then_targeted_rework(self):
        self.cli("add", "F1", "@elevator", "序列化")
        self.cli("add", "F1", "@bytesite", "渲染")
        barrier = threading.Barrier(2, timeout=8)

        def concurrent(**kw):
            barrier.wait()
            return self.fake(**kw)

        self.cli("plan", "F1", "--send", executor=concurrent)
        self.assertTrue(all(not x["write"] for x in self.calls))
        self.cli("run", "F1", "--send", executor=concurrent)
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(self.get()["tasks"]["@elevator"]["state"], "review")
        with self.assertRaises(ValueError):
            self.cli("accept", "F1", "--confirm")
        self.cli("verify", "F1", "fail", "旧字段缺失")
        with self.assertRaises(ValueError):
            self.cli("accept", "F1", "--confirm")
        self.cli("verify", "F1", "pass", "联测三组")
        backend = self.get()["tasks"]["@elevator"]
        self.cli("revise", "F1", "@site", "补回退逻辑", "--send")
        self.assertIsNone(self.get()["verification"])
        self.assertEqual(len(self.calls), 5)
        self.assertIn("补回退逻辑", self.calls[-1]["prompt"])
        self.assertEqual(self.calls[-1]["thread_id"], "tid-bytesite")
        self.assertEqual(self.get()["tasks"]["@elevator"], backend)
        self.cli("verify", "F1", "pass", "复测通过")
        with self.assertRaises(ValueError):
            self.cli("accept", "F1")
        self.cli("accept", "F1", "--confirm")
        self.assertTrue(self.get()["accepted"])
        with self.assertRaises(ValueError):
            self.cli("revise", "F1", "@bytesite", "不允许", "--send")

    def test_dependency_invalidation_and_snapshot(self):
        self.cli("add", "F1", "@traffic", "预检")
        self.cli("add", "F1", "@elevator", "封装", "--after", "@traffic")
        self.cli("add", "F1", "@site", "消费", "--after", "@elevator")
        with self.assertRaises(ValueError):
            self.cli("plan", "F1", "@site", "--send")
        for _ in range(3):
            self.cli("plan", "F1", "--send")
            self.cli("run", "F1", "--send")
        self.cli("verify", "F1", "pass", "v1")
        site_file = self.base / "bytesite/patch.txt"
        site_file.write_text("外部又改了")
        with self.assertRaises(ValueError):
            self.cli("accept", "F1", "--confirm")
        self.cli("revise", "F1", "@traffic", "变更契约", "--send")
        self.assertEqual([t["state"] for t in self.get()["tasks"].values()], ["review", "stale", "stale"])
        self.assertIsNone(self.get()["verification"])

    def test_busy_and_uncertain_result(self):
        self.cli("add", "F1", "@elevator/all", "多仓")
        self.cli("new", "第二需求", "--criteria", "互斥")
        self.cli("add", "F2", "@elevator/models", "模型")

        def interrupted(**kw):
            self.assertEqual(len(kw["roots"]), 3)
            kw["on_bound"]("bound-thread")
            with self.assertRaisesRegex(ValueError, "占用"):
                self.cli("plan", "F2", "--send")
            raise RuntimeError("连接已关闭")

        self.cli("plan", "F1", "--send", executor=interrupted, expected=1)
        task = self.get()["tasks"]["@elevator/all"]
        self.assertEqual(task["thread"], "bound-thread")
        self.assertEqual(task["state"], "blocked")
        self.assertIn("连接已关闭", task["risk"])
        self.assertFalse(self.calls)
        self.cli("plan", "F1", "@elevator/all", "--send")
        self.assertEqual(self.calls[-1]["thread_id"], "bound-thread")

    def test_replan_keeps_context_and_drift_invalidates_verification(self):
        self.cli("add", "F1", "@site", "展示")
        self.cli("plan", "F1", "--send")
        self.cli("plan", "F1", "@site", "--note", "只改方案", "--send")
        self.assertIn("compatible", self.calls[-1]["prompt"])
        self.assertIn("只改方案", self.calls[-1]["prompt"])
        self.assertFalse(self.calls[-1]["write"])
        self.cli("run", "F1", "--send")
        self.cli("verify", "F1", "pass", "旧联测")
        (self.base / "bytesite/patch.txt").write_text("外部修改")
        self.cli("board")
        self.assertEqual(self.get()["tasks"]["@bytesite"]["state"], "stale")
        self.assertIsNone(self.get()["verification"])
        self.cli("plan", "F1", "@site", "--send")
        self.assertEqual(self.get()["tasks"]["@bytesite"]["state"], "planned")

    def test_local_suite_records_real_exit_code(self):
        self.cli("add", "F1", "@traffic", "预检")
        self.cli("plan", "F1", "--send")
        self.cli("run", "F1", "--send")
        self.cli("test", "F1", "negative", "--", sys.executable, "-c", "raise SystemExit(7)", expected=1)
        self.assertFalse(self.get()["verification"]["passed"])
        self.assertIn("exit 7", self.get()["verification"]["evidence"])
        self.cli("test", "F1", "local check", "--", sys.executable, "-c",
                 "from pathlib import Path; assert Path('sinf-traffic-v2/patch.txt').is_file()")
        self.cli("accept", "F1", "--confirm")

    def test_no_implicit_success_and_no_markdown_injection(self):
        self.cli("add", "F1", "@site", "[伪造](codex://new) | <x>")
        self.assertNotIn("](codex://new)", self.cli("board"))
        self.cli("plan", "F1", "--send")
        self.cli("run", "F1", "--send", executor=lambda **k: "已完成", expected=1)
        self.assertEqual(self.get()["tasks"]["@bytesite"]["state"], "blocked")
        self.assertNotIn("tid-bytesite", self.cli("board").split("会话")[0])
        with self.assertRaises(ValueError):
            self.cli("verify", "F1", "pass", "无效")


if __name__ == "__main__":
    unittest.main()
