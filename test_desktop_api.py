"""Exercise the embedded board against disposable roots and an offline worker."""
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest

from desktop_api import Dashboard


class DashboardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        for repo in ("bytesite", "jianzhan/byteElevator"):
            root = self.base / repo
            root.mkdir(parents=True)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "-c", "user.name=test", "-c", "user.email=test@local",
                            "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "commit",
                            "--allow-empty", "-qm", "fixture"], check=True)
        self.calls = []
        self.gate = threading.Event()
        self.gate.set()
        self.catalog = [
            dict(id="front", name="bytesite", roots=[str(self.base / "bytesite")]),
            dict(id="back", name="elevator", roots=[str(self.base / "jianzhan/byteElevator"),
                                                      str(self.base / "jianzhan/second")]),
            dict(id="same", name="另一个项目", roots=[str(self.base / "bytesite")]),
        ]
        self.links = [dict(id=p["id"], roots=p["roots"][:1]) for p in self.catalog[:2]]
        self.api = Dashboard(self.base, executor=self.fake, catalog=lambda: self.catalog)
        self.sid = self.api.handle(dict(op="spaceNew", name="设计协作", links=self.links))["space"]
        self.addCleanup(self.api.close)
        self.addCleanup(self.gate.set)
        self.tasks = [dict(target="@bytesite", scope="展示"), dict(target="@elevator", scope="字段")]
        self.draft = dict(title="兼容", criteria="覆盖新旧字段", tasks=self.tasks)

    def fake(self, **kw):
        name = Path(kw["cwd"]).name
        kw["on_bound"](kw["thread_id"] or "tid-" + name)
        kw["on_model"](kw["model"] or "default")
        if kw["effort"]:
            kw["on_effort"](kw["effort"])
        self.calls.append(kw)
        if not self.gate.wait(10):
            raise RuntimeError("fixture timeout")
        if kw["write"]:
            (Path(kw["cwd"]) / "result").write_text("fixture")
        return json.dumps(dict(status="passed" if kw["write"] else "planned",
                               summary="ok", tests="local checks", risk=""))

    def call(self, op, **kwargs):
        if op not in ("spaces", "catalog", "spaceNew"):
            kwargs.setdefault("space", self.sid)
        return self.api.handle(dict(op=op, **kwargs))

    def current(self):
        return self.call("list")["features"]["F1"]

    def update(self, op, **kwargs):
        return self.call(op, fid="F1", rev=self.current()["rev"], **kwargs)["features"]["F1"]

    def until(self, condition):
        deadline = time.monotonic() + 10
        while not condition():
            if time.monotonic() > deadline:
                self.fail(f"timeout: {self.current()}")
            time.sleep(.02)

    def all_at(self, state):
        self.until(lambda: all(t["state"] == state for t in self.current()["tasks"].values()))

    def test_stage_models_and_one_time_override(self):
        self.api._models = lambda: dict(options=[dict(id=x) for x in ("fast", "deep", "other")])
        initial = self.call("list")["models"]
        settings = dict(initial, plan="fast", run="deep")
        with self.assertRaisesRegex(ValueError, "不可用"):
            self.call("setModels", previous=initial, models=dict(settings, plan="invalid"))
        self.call("setModels", previous=initial, models=settings)
        with self.assertRaisesRegex(ValueError, "已变化"):
            self.call("setModels", previous=initial, models=initial)
        other = self.call("spaceNew", name="独立空间", links=self.links)["space"]
        self.assertEqual(self.call("list", space=other)["models"], initial)
        self.call("new", **dict(self.draft, tasks=self.tasks[:1]))
        batch = dict(targets=["@bytesite"], confirm=True)
        with self.assertRaisesRegex(ValueError, "不可用"):
            self.update("plan", **batch, model="unknown")
        self.update("plan", **batch)
        self.all_at("planned")
        self.assertEqual(self.calls[-1]["model"], "fast")
        self.update("plan", **batch, model="")
        self.all_at("planned")
        with self.assertRaises(ValueError):
            self.update("run", targets=batch["targets"], model="other")
        self.update("run", **batch, model="other")
        self.all_at("review")
        self.update("revise", **batch, note="补用例")
        self.all_at("review")
        self.assertEqual([c["model"] for c in self.calls], ["fast", "", "other", "deep"])
        self.assertEqual(self.call("list")["models"], settings)
        receipt = self.current()["tasks"]["@bytesite"]["models"]
        self.assertEqual(receipt["plan"], dict(requested="", actual="default"))
        self.assertEqual(receipt["run"]["actual"], "other")
        self.assertEqual(receipt["revise"]["actual"], "deep")

    def test_space_effort_and_phase_history(self):
        self.api._models = lambda: dict(default="smart", options=[
            dict(id="smart", efforts=["medium", "high"]), dict(id="fast", efforts=["low"])])
        initial = self.call("list")["models"]
        settings = dict(initial, default="smart", run="fast",
                        efforts=dict(initial["efforts"], default="medium", plan="high", run="low"))
        for bad in [dict(settings, run="smart"), dict(settings, efforts={}),
                    dict(settings, efforts=dict(settings["efforts"], plan=5))]:
            with self.assertRaises(ValueError):
                self.call("setModels", previous=initial, models=bad)
        self.call("setModels", previous=initial, models=settings)
        self.call("new", **dict(self.draft, tasks=self.tasks[:1]))
        batch = dict(targets=["@bytesite"], confirm=True)
        self.update("plan", **batch, note="指令 · 分隔符")
        self.all_at("planned")
        with self.assertRaisesRegex(ValueError, "推理强度"):
            self.update("run", **batch, model="fast", effort="high")
        self.assertEqual(len(self.calls), 1)
        self.update("run", **batch)
        self.all_at("review")
        self.update("revise", **batch, model="smart", effort="medium", note="返工")
        self.all_at("review")
        self.assertEqual([(c["model"], c["effort"], c["write"]) for c in self.calls],
                         [("smart","high",False),("fast","low",True),("smart","medium",True)])
        history = self.current()["tasks"]["@bytesite"]["history"]
        self.assertEqual([r["phase"] for r in history], ["plan","run","revise"])
        self.assertEqual(history[0]["note"], "指令 · 分隔符")
        self.assertEqual(history[1]["tests"], "local checks")
        self.assertEqual([r["model"]["effort"] for r in history], ["high","low","medium"])
        self.assertEqual(self.call("list")["models"], settings)

    def test_legacy_settings_and_inheritance(self):
        from collaboration.spaces import model_settings, select_model
        saved = model_settings({"models": dict(plan="reader", run="worker")})
        self.assertEqual(select_model(saved,"plan"), ("reader",""))
        self.assertEqual(select_model(saved,"run"), ("worker",""))
        self.assertEqual(select_model(saved,"chat"), ("",""))
        saved.update(default="smart")
        saved["efforts"]["default"] = "high"
        self.assertEqual(select_model(saved,"chat"), ("smart","high"))
        self.assertEqual(select_model(saved,"run"), ("worker",""))

    def test_draft_is_atomic_editable_and_versioned(self):
        info = self.call("list")
        self.assertEqual(info["features"], {})
        routes = {p["target"]: p for p in info["projects"]}
        self.assertTrue(routes["@bytesite"]["available"])
        self.assertEqual(len(routes), 2)
        self.assertEqual(routes["@elevator"]["roots"], self.links[1]["roots"])
        self.tasks[0]["after"] = ["@elevator"]
        self.tasks[1]["after"] = ["@bytesite"]
        with self.assertRaises(ValueError):
            self.call("new", **self.draft)
        self.assertFalse(self.call("list")["features"])
        self.tasks[1]["after"] = []
        result = self.call("new", **self.draft)
        self.assertEqual(result["fid"], "F1")
        old = self.current()
        self.assertEqual(list(old["tasks"]), ["@elevator", "@bytesite"])
        with self.assertRaises(ValueError):
            self.call("new", **self.draft)
        self.update("edit", title="补充", criteria="回归", tasks=[])
        with self.assertRaisesRegex(ValueError, "刷新"):
            self.call("add", fid="F1", rev=old["rev"], **self.tasks[1])
        self.update("add", **self.tasks[1])
        self.assertFalse((self.base / "工程看板.md").exists())
        persisted = json.loads((self.base / ".bridge/spaces.json").read_text())[self.sid]["features"]
        self.assertNotIn("rev", persisted["F1"])

    def test_catalog_boundaries_and_stable_space_bindings(self):
        self.assertEqual(self.call("catalog")["catalog"], self.catalog)
        with self.assertRaises(ValueError):
            self.api.handle(dict(op="list"))
        with self.assertRaises(ValueError):
            self.call("spaceNew", name="外部", links=[dict(id="front", roots=[str(self.base)])])
        with self.assertRaises(ValueError):
            self.call("spaceNew", name="跨项目", links=[dict(id="front", roots=self.links[1]["roots"])])
        with self.assertRaises(ValueError):
            self.call("spaceNew", name="重复", links=[self.links[0], dict(id="same", roots=self.links[0]["roots"])])
        with self.assertRaises(ValueError):
            self.call("spaceNew", name="伪造", links=[dict(id="arbitrary", roots=self.links[0]["roots"])])
        self.call("new", **self.draft)
        board = self.call("spaces")["spaces"][0]
        self.assertEqual(board["count"], 1)
        rev = board["rev"]
        with self.assertRaises(ValueError):
            self.call("spaceEdit", name="不应转移", links=self.links[1:], rev=rev)
        self.catalog[1]["name"] = "项目改名"
        self.call("spaceEdit", name="跨团队", links=self.links, rev=rev)
        self.assertEqual(self.call("list")["name"], "跨团队")
        self.assertEqual(self.call("list")["projects"][1]["target"], "@elevator")
        with self.assertRaisesRegex(ValueError, "刷新"):
            self.call("spaceEdit", name="过时", links=self.links, rev=rev)
        self.catalog[1]["roots"].pop(0)
        with self.assertRaisesRegex(ValueError, "目录已变化"):
            self.update("plan", targets=["@elevator"], confirm=True)
        self.assertFalse(self.calls)

    def test_close_releases_only_its_own_projects_and_reopen_requires_new_plan(self):
        self.call("new", **self.draft)
        self.call("new", title="保留", criteria="独立", tasks=self.tasks[:1])
        self.update("plan", targets=["@bytesite","@elevator"], confirm=True)
        self.all_at("planned")
        before = self.current()
        with self.assertRaises(ValueError):
            self.update("closeFeature", confirm=False)
        with self.assertRaisesRegex(ValueError, "刷新"):
            self.call("closeFeature", fid="F1", rev="old", confirm=True)
        self.assertEqual(self.current(), before)
        # A missing Codex project must not strand the card or prevent detachment.
        self.api._catalog = lambda: self.fail("closing should not contact the project catalog")
        closed = self.update("closeFeature", confirm=True)
        self.assertTrue(closed["closed"])
        self.assertEqual(closed["tasks"], {})
        self.assertEqual(closed["archives"][0]["tasks"], before["tasks"])
        board = self.call("spaces")["spaces"][0]
        self.assertEqual(board["count"], 1)
        self.assertEqual(board["links"], self.links)
        self.api._catalog = lambda: self.catalog
        for op, fields in (("plan", dict(targets=["@bytesite"], confirm=True)),
                           ("run", dict(targets=["@bytesite"], confirm=True)),
                           ("add", self.tasks[0]), ("edit", self.draft),
                           ("verify", dict(verdict="pass", evidence="old")),
                           ("accept", dict(confirm=True)), ("closeFeature", dict(confirm=True))):
            with self.subTest(op=op), self.assertRaisesRegex(ValueError, "关闭"):
                self.update(op, **fields)
        with self.assertRaisesRegex(ValueError, "F2"):
            self.call("spaceEdit", name="保留", links=[], rev=board["rev"])
        self.call("spaceEdit", name="保留", links=self.links[:1], rev=board["rev"])
        reopened = self.update("reopenFeature", confirm=True)
        self.assertFalse(reopened["tasks"])
        with self.assertRaises(ValueError):
            self.update("add", **self.tasks[1])
        self.update("edit", **dict(self.draft, title="新范围", tasks=self.tasks[:1]))
        edited = self.current()
        self.assertEqual(edited["archives"][0]["title"], self.draft["title"])
        task = edited["tasks"]["@bytesite"]
        self.assertEqual((task["state"], task["plan"], task["thread"], task["history"]), ("todo","","",[]))
        with self.assertRaises(ValueError):
            self.call("run", fid="F1", rev=before["rev"], targets=["@bytesite"], confirm=True)
        with self.assertRaises(ValueError):
            self.update("run", targets=["@bytesite"], confirm=True)
        self.assertEqual(len(self.calls), 2)
        # The fake executor tries to bind the original thread even though it received no ID.
        self.update("plan", targets=["@bytesite"], confirm=True)
        self.all_at("blocked")
        self.assertIn("占用", self.current()["tasks"]["@bytesite"]["risk"])
        self.assertEqual(self.current()["archives"][0]["tasks"], before["tasks"])

    def test_reopen_empty_space_and_reassign_same_alias_to_new_repository(self):
        self.call("new", **dict(self.draft, tasks=self.tasks[:1]))
        target = ["@bytesite"]
        self.update("plan", targets=target, confirm=True)
        self.all_at("planned")
        self.update("closeFeature", confirm=True)
        def replace(links):
            rev = self.call("spaces")["spaces"][0]["rev"]
            self.call("spaceEdit", name="设计协作", links=links, rev=rev)
        replace([])
        self.update("reopenFeature", confirm=True)
        self.assertEqual(self.current()["tasks"], {})
        with self.assertRaises(ValueError):
            self.update("add", **self.tasks[0])
        self.catalog[0]["roots"] = self.links[1]["roots"]
        replace([dict(id="front", roots=self.catalog[0]["roots"])])
        self.update("add", **self.tasks[0])
        self.update("plan", targets=target, confirm=True)
        self.all_at("planned")
        self.assertEqual(self.calls[-1]["thread_id"], "")
        self.assertEqual(self.calls[-1]["roots"], self.links[1]["roots"])
        self.assertEqual(self.current()["archives"][0]["tasks"]["@bytesite"]["roots"], self.links[0]["roots"])

    def test_busy_close_and_repeated_reopen(self):
        self.call("new", **dict(self.draft, tasks=self.tasks[:1]))
        self.gate.clear()
        self.update("plan", targets=["@bytesite"], confirm=True)
        self.until(lambda: len(self.calls)==1)
        with self.assertRaisesRegex(ValueError, "派发"):
            self.update("closeFeature", confirm=True)
        self.gate.set()
        self.all_at("planned")
        self.update("run", targets=["@bytesite"], confirm=True)
        self.all_at("review")
        self.update("verify", verdict="pass", evidence="联测通过")
        self.update("accept", confirm=True)
        self.update("closeFeature", confirm=True)
        opened = self.update("reopenFeature", confirm=True)
        self.assertIsNone(opened["verification"])
        self.assertFalse(opened["accepted"])
        self.assertTrue(opened["archives"][0]["accepted"])
        with self.assertRaises(ValueError):
            self.update("accept", confirm=True)
        self.update("edit", **dict(self.draft, tasks=self.tasks[1:]))
        self.update("plan", targets=["@elevator"], confirm=True)
        self.all_at("planned")
        self.assertEqual(self.calls[-1]["thread_id"], "")
        self.assertNotIn("local checks", self.calls[-1]["prompt"])
        archived = self.update("closeFeature", confirm=True)["archives"]
        self.assertEqual([list(r["tasks"]) for r in archived], [["@bytesite"],["@elevator"]])
        self.assertTrue(all("archives" not in r for r in archived))
        self.assertEqual(archived[0]["verification"]["evidence"], "联测通过")
        self.assertTrue(archived[0]["reopenedAt"])
        self.assertNotIn("reopenedAt", archived[1])

    def test_multiple_roots_and_empty_space(self):
        sid = self.call("spaceNew", name="另一个空间", links=[])["space"]
        self.assertFalse(self.call("list", space=sid)["projects"])
        rev = self.call("spaces")["spaces"][1]["rev"]
        self.call("spaceEdit", space=sid, name="另一个空间", rev=rev,
                  links=[dict(id="back", roots=self.catalog[1]["roots"])])
        routes = self.call("list", space=sid)["projects"]
        self.assertEqual(len(routes), 3)
        self.assertTrue(routes[0]["available"])
        self.assertFalse(routes[1]["available"])
        self.assertFalse(routes[2]["available"])
        self.assertEqual(len(routes[2]["roots"]), 2)
        self.assertEqual(routes[2]["target"], "@elevator/all")
        self.assertEqual(routes[1]["target"], "@elevator/second")
        with self.assertRaises(ValueError):
            self.call("new", space=sid, title="多仓", criteria="禁止重复目标",
                      tasks=[dict(target=t, scope="任务") for t in ("@elevator/all", "@elevator/second")])

    def test_cross_space_root_reservation_and_thread_ownership(self):
        self.call("new", **self.draft)
        other = self.call("spaceNew", name="同一仓库", links=[dict(id="same", roots=self.links[0]["roots"])])["space"]
        self.call("new", space=other, title="独立", criteria="单独验收",
                  tasks=[dict(target="@另一个项目", scope="另一个任务")])
        first_rev = self.current()["rev"]
        other_rev = self.call("list", space=other)["features"]["F1"]["rev"]
        with self.assertRaisesRegex(ValueError, "刷新"):
            self.call("plan", fid="F1", space=other, rev=first_rev, targets=["@另一个项目"], confirm=True)
        self.gate.clear()
        self.update("plan", targets=["@bytesite"], confirm=True)
        self.until(lambda: len(self.calls) == 1)
        self.assertIn("设计协作", self.calls[0]["prompt"])
        self.assertNotIn("搬站", self.calls[0]["prompt"])
        with self.assertRaisesRegex(ValueError, "占用"):
            self.call("plan", fid="F1", space=other, rev=other_rev, targets=["@另一个项目"], confirm=True)
        self.gate.set()
        self.until(lambda: self.current()["tasks"]["@bytesite"]["state"] == "planned")
        def other_task():
            return self.call("list", space=other)["features"]["F1"]["tasks"]["@另一个项目"]
        self.assertEqual(other_task()["state"], "todo")
        self.call("plan", fid="F1", space=other, rev=other_rev, targets=["@另一个项目"], confirm=True)
        # The mock returns the other space's thread ID. It must not be rebound.
        self.until(lambda: other_task()["state"] == "blocked")
        self.assertIn("占用", other_task()["risk"])
        self.assertFalse(other_task()["thread"])
        self.assertEqual(self.current()["tasks"]["@bytesite"]["state"], "planned")

    def test_no_command_or_authority_injection(self):
        self.call("new", **self.draft)
        target = ["@bytesite"]
        for op, fields in (
            ("test", {"suite": ["echo", "never"]}),
            ("recover", {"confirm": True}),
            ("run", {"targets": target, "confirm": True}),
            ("plan", {"targets": [], "confirm": True}),
            ("plan", {"targets": target, "confirm": 1}),
            ("plan", {"targets": target, "confirm": True, "allow_dirty": True}),
            ("plan", {"targets": target + ["@site"], "confirm": True}),
            ("plan", {"targets": target + ["@traffic"], "confirm": True}),
            ("revise", {"targets": target + ["@elevator"], "confirm": True, "note": "feedback"}),
            ("accept", {"confirm": True}),
            ("verify", {"verdict": "pass", "evidence": "unsupported"}),
        ):
            with self.subTest(op=op, fields=fields), self.assertRaises(ValueError):
                self.update(op, **fields)
        self.all_at("todo")
        self.assertFalse(self.calls)

    def test_parallel_read_and_targeted_rework(self):
        self.call("new", **self.draft)
        self.gate.clear()
        targets = ["@bytesite", "@elevator"]
        original = self.current()["rev"]
        self.update("plan", targets=targets, confirm=True)
        self.until(lambda: len(self.calls) == 2)
        self.all_at("planning")
        with self.assertRaisesRegex(ValueError, "刷新"):
            self.call("plan", fid="F1", rev=original, targets=targets, confirm=True)
        with self.assertRaises(ValueError):
            self.update("edit", **self.draft)
        self.gate.set()
        self.all_at("planned")
        self.update("run", targets=targets, confirm=True)
        self.all_at("review")
        self.update("verify", verdict="pass", evidence="fixture")
        backend = self.current()["tasks"]["@elevator"]
        self.update("revise", targets=["@bytesite"], note="补空值", confirm=True)
        self.all_at("review")
        self.assertEqual(backend, self.current()["tasks"]["@elevator"])
        self.assertIsNone(self.current()["verification"])
        self.assertEqual(len(self.calls), 5)
        self.assertEqual(self.calls[-1]["thread_id"], "tid-bytesite")
        self.assertIn("补空值", self.calls[-1]["prompt"])
        with self.assertRaises(ValueError):
            self.update("accept", confirm=True)
        self.update("verify", verdict="pass", evidence="real fixture")
        self.assertTrue(self.update("accept", confirm=True)["accepted"])

    def test_preserve_matches_target_and_unchanged_snapshot(self):
        p = self.base / "bytesite/local.txt"
        p.write_text("mine")
        self.call("new", **self.draft)
        args = dict(targets=["@bytesite"], confirm=True)
        self.update("plan", **args)
        self.until(lambda: self.current()["tasks"]["@bytesite"]["state"] == "planned")
        stamp = self.current()["tasks"]["@bytesite"]["stamp"]
        for approval in ({}, {"@elevator":stamp}, {"@bytesite":True}, {"@bytesite":"wrong"}):
            with self.assertRaises(ValueError):
                self.update("run", **args, preserve=approval)
        p.write_text("newer")
        with self.assertRaisesRegex(ValueError, "工作区已变化"):
            self.update("run", **args, preserve={"@bytesite":stamp})
        self.assertEqual(len(self.calls),1)
        p.write_text("mine")
        self.update("run", **args, preserve={"@bytesite":stamp})
        self.until(lambda: self.current()["tasks"]["@bytesite"]["state"] == "review")
        self.assertEqual(p.read_text(),"mine")
        self.assertIn("保留工作区已有修改",self.calls[-1]["prompt"])

    def test_dirty_worktree_blocks_dispatch(self):
        self.call("new", **self.draft)
        self.update("plan", targets=["@bytesite"], confirm=True)
        self.until(lambda: self.current()["tasks"]["@bytesite"]["state"] == "planned")
        (self.base / "bytesite/user-file").write_text("local")
        with self.assertRaisesRegex(ValueError, "工作区"):
            self.update("run", targets=["@bytesite"], confirm=True)
        self.assertEqual(len(self.calls), 1)


if __name__ == "__main__":
    unittest.main()
