"""Space-local capability notes and single-root, read-only profile generation."""
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock

from desktop_api import Dashboard


API, WEB = "@search/api", "@search/web"


class CapabilityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.roots = {API: base / "api", WEB: base / "web"}
        for root in self.roots.values():
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / "main.txt").write_text(root.name)
            git = ["git", "-C", str(root), "-c", "user.name=test", "-c", "user.email=test@local",
                   "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"]
            subprocess.run(git + ["add", "main.txt"], check=True)
            subprocess.run(git + ["commit", "-qm", "fixture"], check=True)

        self.started, self.release = threading.Event(), threading.Event()
        self.release.set()
        self.links = [dict(id="search", roots=list(map(str, self.roots.values())))]
        self.calls, self.evidence, self.role = [], ["main.txt:1"], "搜索服务"
        self.executor = Mock(side_effect=AssertionError("unexpected implementation dispatch"))
        self.board = Dashboard(base, catalog=lambda: [dict(self.links[0], name="search")],
                               planner=self.ask, executor=self.executor)
        self.addCleanup(self.executor.assert_not_called)
        self.addCleanup(self.board.close)
        self.addCleanup(self.release.set)
        self.sid = self.space("搜索")

    def space(self, name):
        return self.board.handle(dict(op="spaceNew", name=name, links=self.links))["space"]

    def ask(self, stage, payload, *, cwd, model, effort):
        self.assertEqual(stage, "profile")
        target = payload["target"]
        self.assertEqual(Path(cwd), self.roots[target])
        self.calls.append(payload)
        if target == API:
            self.started.set()
            self.assertTrue(self.release.wait(10))
        return dict(role=self.role, interfaces=["GET /search"], evidence=self.evidence)

    def call(self, op="list", **values):
        values.setdefault("space", self.sid)
        return self.board.handle(dict(op=op, **values))

    def submit(self, note, target=API, *, generate=True, space=None):
        sid = space or self.sid
        rev = self.call(space=sid)["capabilityState"][target]["rev"]
        fields = dict(space=sid, target=target, note=note, rev=rev)
        if generate:
            return self.call("analyzeCapability", confirm=True, **fields)
        return self.call("saveCapability", **fields)

    def finished(self, status="idle", target=API):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            view = self.call()
            state = view["capabilityState"][target]
            if state["status"] != "running":
                self.assertEqual(state["status"], status, state["error"])
                return view
            time.sleep(.02)
        self.fail(f"Timed out waiting for {target}")

    def test_note_without_inference_and_explicit_regeneration(self):
        saved = self.submit("兼容旧版", generate=False)
        state = saved["capabilityState"][API]
        self.assertEqual(state["note"], "兼容旧版")
        self.assertTrue(state["noteUpdated"])
        self.assertFalse(saved["capabilities"])
        self.assertFalse(self.calls)

        started = self.submit("兼容旧版")
        self.assertEqual(started["capabilityState"][API]["status"], "running")
        done = self.finished()
        self.assertFalse(done["features"])
        self.assertFalse(done["capabilityState"][API]["needsRefresh"])
        self.assertEqual(self.calls[0]["manualNote"], "兼容旧版")
        self.assertIsNone(self.calls[0].get("previous"))
        original, = done["capabilities"]
        self.assertEqual(original["evidence"], self.evidence)

        self.evidence = ["missing.txt:1"]
        self.submit("返回空数组")
        failed = self.finished("failed")
        self.assertTrue(failed["capabilityState"][API]["error"])
        self.assertEqual(failed["capabilityState"][API]["note"], "返回空数组")
        self.assertEqual(failed["capabilities"], [original])
        self.evidence, self.role = ["main.txt:1"], "支持空列表的搜索服务"
        self.submit("返回空数组")
        refreshed = self.finished()
        self.assertEqual(self.calls[-1]["previous"], {k: original[k] for k in ("role", "interfaces", "evidence")})
        self.assertEqual(self.calls[-1]["manualNote"], "返回空数组")
        self.assertEqual(refreshed["capabilities"][0]["role"], self.role)
        self.assertFalse(refreshed["capabilityState"][API]["error"])

        cleared = self.submit("", generate=False)
        self.assertEqual(cleared["capabilityState"][API]["note"], "")
        self.assertTrue(cleared["capabilityState"][API]["needsRefresh"])
        self.assertEqual(cleared["capabilities"], refreshed["capabilities"])
        self.assertEqual(len(self.calls), 3)
        (self.roots[API] / "main.txt").write_text("changed")
        self.submit("")
        self.finished()
        self.assertIsNone(self.calls[-1].get("previous"))

    def test_input_validation_and_stale_revision(self):
        rev = self.call()["capabilityState"][API]["rev"]
        req = dict(target=API, note="输入", rev=rev)
        for extra in (dict(target="@search/all"), dict(target="@unknown"), dict(note="x"*4001),
                      dict(note=42), dict(note="a\x00b"), dict(roots=["/tmp"]), dict(rev="stale")):
            with self.subTest(extra=list(extra)), self.assertRaises(ValueError):
                self.call("saveCapability", **dict(req, **extra))
        for extra in ({}, dict(confirm=1), dict(confirm=True, write=True)):
            with self.assertRaises(ValueError):
                self.call("analyzeCapability", **req, **extra)
        self.submit("新备注", generate=False)
        with self.assertRaises(ValueError):
            self.call("analyzeCapability", **req, confirm=True)
        with self.assertRaises(ValueError):
            self.call("saveCapability", **req)
        self.assertEqual(self.call()["capabilityState"][API]["note"], "新备注")
        self.assertFalse(self.calls)

    def test_space_isolation_and_detachment(self):
        other = self.space("另一个空间")
        self.submit("本空间专用")
        self.finished()
        self.assertFalse(self.call(space=other)["capabilities"])
        self.assertFalse(self.call(space=other)["capabilityState"][API]["note"])
        self.submit("独立备注", space=other, generate=False)
        for links in ([], self.links):
            space = next(s for s in self.board.handle(dict(op="spaces"))["spaces"] if s["id"] == self.sid)
            self.call("spaceEdit", name=space["name"], rev=space["rev"], links=links)
            self.assertFalse(self.call()["capabilities"])
            self.assertNotIn("本空间专用", str(self.call()["capabilityState"]))
        self.assertEqual(self.call(space=other)["capabilityState"][API]["note"], "独立备注")

    def test_running_analysis_reserves_only_its_root_across_spaces(self):
        other = self.space("共享仓库")
        card = self.call("new", space=other, title="手动分工", criteria="验证",
                         tasks=[dict(target=API, scope="接口")])["features"]["F1"]
        self.release.clear()
        self.submit("接口")
        self.assertTrue(self.started.wait(10))
        with self.assertRaises(ValueError):
            self.submit("重复", space=other)
        with self.assertRaises(ValueError):
            self.call("autoplan", space=other, confirm=True, description="核对")
        with self.assertRaises(ValueError):
            self.call("plan", space=other, confirm=True, fid="F1", targets=[API], rev=card["rev"])
        self.submit("前端", target=WEB)
        view = self.finished(target=WEB)
        self.assertEqual(view["capabilityState"][API]["status"], "running")
        self.release.set()
        self.assertEqual({c["target"] for c in self.finished()["capabilities"]}, {API, WEB})
        self.assertEqual(len(self.calls), 2)

    def test_workspace_change_during_generation_does_not_publish_result(self):
        self.release.clear()
        self.submit("注意版本")
        self.assertTrue(self.started.wait(10))
        (self.roots[API] / "main.txt").write_text("external edit")
        self.release.set()
        failed = self.finished("failed")
        self.assertFalse(failed["capabilities"])
        self.assertEqual(failed["capabilityState"][API]["note"], "注意版本")

    def test_recovery_after_interruption_preserves_last_result_and_note(self):
        from unittest.mock import patch
        from collaboration.planning import _recover_interrupted
        entry = dict(note="业务背景", job=dict(pid=1234567, roots=["/repo"], token="old", status="running"))
        space = dict(features={}, capabilityInfo={API: entry}, capabilities=[dict(target=API, role="搜索")])
        with patch("collaboration.planning.os.kill", side_effect=ProcessLookupError):
            _recover_interrupted({"only": space})
        self.assertNotIn("job", entry)
        self.assertIn("中断", entry["error"])
        self.assertEqual(entry["note"], "业务背景")
        self.assertEqual(space["capabilities"][0]["role"], "搜索")
        self.assertFalse(self.calls)
