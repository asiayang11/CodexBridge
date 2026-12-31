"""Offline planning + execution boundary, using only synthetic, disposable repositories."""
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
import uuid

from desktop_api import Dashboard


class AutoPlanTests(unittest.TestCase):
    roles = {"@api": "提供搜索", "@web": "展示搜索", "@audit": "校验搜索响应"}

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        catalog = []
        for key, role in self.roles.items():
            name = key[1:]
            root = self.base / name
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / "search.txt").write_text(role)
            git = ["git", "-C", str(root), "-c", "user.name=test", "-c", "user.email=test@local",
                   "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"]
            subprocess.run(git + ["add", "search.txt"], check=True)
            subprocess.run(git + ["commit", "-qm", "fixture"], check=True)
            catalog.append(dict(id=name, name=name, roots=[str(root)]))

        self.conflict = False
        self.research = threading.Barrier(2, timeout=5)
        self.review = threading.Barrier(3, timeout=5)
        self.writes, self.checks = [], []
        self.board = Dashboard(self.base, executor=self.execute, catalog=lambda: catalog, planner=self.ask,
                               models=lambda: dict(options=[dict(id="deep", efforts=["high"]),
                                                            dict(id="fast", efforts=["low"])]))
        self.addCleanup(self.board.close)
        links = [dict(id=p["id"], roots=p["roots"]) for p in catalog]
        self.sid = self.board.handle(dict(op="spaceNew", name="合同演练", links=links))["space"]
        settings = self.call("list")["models"]
        self.call("setModels", previous=settings, models=dict(settings, plan="deep", run="fast",
                  efforts=dict(settings["efforts"], plan="high", run="low")))

    def ask(self, stage, payload, *, cwd, model, effort):
        self.assertEqual((model, effort), ("deep", "high"))
        k = payload.get("target")
        if k:
            self.assertEqual(Path(cwd), self.base / k[1:])
        evidence = ["search.txt:1"]
        if stage == "profile":
            return dict(role=self.roles[k], interfaces=["GET /search"], evidence=evidence)
        if stage == "select":
            return dict(candidates=[dict(target=t, reason=self.roles[t]) for t in ("@web", "@api")], questions=[])
        if stage == "investigate":
            if k != "@audit":
                # Both writers must investigate concurrently despite their implementation dependency.
                self.research.wait()
            return dict(role="verify" if k == "@audit" else "modify", scope=self.roles[k], plan="检查空集合",
                        tests=["空列表"], interfaces=["GET /search"], evidence=evidence, questions=[],
                        related=["@audit"] if k == "@api" else [])
        if stage == "merge":
            nullable = self.conflict and "空数组" not in payload["requirement"]["note"]
            contract = dict(name="GET /search", provider="@api", consumers=["@web", "@audit"],
                            fields=[dict(name="items", type="list|null" if nullable else "list", meaning="搜索结果")],
                            behavior="无结果", compatibility="沿用字段名", example="null" if nullable else "[]",
                            acceptance="空结果时不报错")
            return dict(tasks=[dict(target="@web", scope="处理空数组", after=["@api"]),
                               dict(target="@api", scope="返回空数组", after=[])], contracts=[contract], questions=[])
        self.assertEqual(stage, "check")
        self.review.wait()
        self.checks.append(payload)
        reject = k == "@audit" and payload["contracts"][0]["example"] == "null"
        return dict(agreed=not reject, reason="不能接收 null" if reject else "兼容", evidence=evidence, questions=[])

    def execute(self, **job):
        self.writes.append(job)
        job["on_bound"](uuid.uuid4().hex)
        (Path(job["cwd"]) / "result").write_text("fixture")
        return json.dumps(dict(status="passed", summary="implemented", tests="fixture passed", risk=""))

    def call(self, op, **values):
        return self.board.handle(dict(op=op, space=self.sid, **values))

    def current(self):
        return self.board.saved_feature(self.sid, "F1")

    def update(self, op, **values):
        return self.call(op, fid="F1", rev=self.current()["rev"], **values)["features"]["F1"]

    def idle(self):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            f = self.current()
            if f["planning"]["status"] != "running" and not any(t["job"] for t in f["tasks"].values()):
                return f
            time.sleep(.02)
        self.fail(f"Timeout waiting for planning or dispatch: {self.current()}")

    def start(self, status="ready"):
        created = self.call("autoplan", description="搜索无结果时展示空状态", confirm=True)
        self.assertEqual(created["fid"], "F1")
        self.assertEqual(created["features"]["F1"]["planning"]["status"], "running")
        f = self.idle()
        self.assertEqual(f["planning"]["status"], status, f["planning"]["questions"])
        return f

    def dispatch(self, target):
        self.update("run", targets=[target], confirm=True)
        f = self.idle()
        t = f["tasks"][target]
        self.assertEqual(t["state"], "review", t["risk"])
        return f

    def test_parallel_research_observer_and_separate_write_confirmations(self):
        f = self.start()
        p = f["planning"]
        self.assertEqual({v["target"] for v in p["candidates"]}, set(self.roles))
        self.assertEqual({v["target"] for v in self.checks}, set(self.roles))
        self.assertTrue(all(v["contracts"] == p["contracts"] for v in self.checks))
        self.assertEqual(set(p["observers"]), {"@audit"})
        self.assertEqual(set(f["tasks"]), {"@api", "@web"})
        self.assertTrue(all(t["state"] == "planned" for t in f["tasks"].values()))
        self.assertEqual(f["tasks"]["@web"]["after"], ["@api"])
        with self.assertRaisesRegex(ValueError, "确认"):
            self.update("run", targets=["@api"])
        with self.assertRaisesRegex(ValueError, "更新"):
            self.call("run", fid="F1", targets=["@api"], rev="old", confirm=True)
        for target in ("@web", "@audit"):
            with self.assertRaises(ValueError):
                self.update("run", targets=[target], confirm=True)
        self.assertFalse(self.writes)
        first = self.dispatch("@api")
        self.assertEqual(first["tasks"]["@web"]["state"], "planned")
        self.assertEqual(len(self.writes), 1)
        with self.assertRaisesRegex(ValueError, "更新"):
            self.call("run", fid="F1", targets=["@web"], rev=f["rev"], confirm=True)
        self.dispatch("@web")
        self.assertEqual(len(self.writes), 2)
        for name, job in zip(("api", "web"), self.writes):
            self.assertEqual((job["model"], job["effort"], job["write"]), ("fast", "low", True))
            self.assertEqual(job["roots"], [str(self.base / name)])
            self.assertIn(json.dumps(p["contracts"], ensure_ascii=False), job["prompt"])
        self.update("verify", verdict="pass", evidence="offline fixture")
        (self.base / "audit/search.txt").write_text("schema changed")
        with self.assertRaisesRegex(ValueError, "@audit"):
            self.update("accept", confirm=True)

    def test_conflict_clarification_and_observer_invalidation(self):
        self.conflict = True
        f = self.start("blocked")
        self.assertFalse(f["tasks"])
        self.assertIn("@audit", " ".join(f["planning"]["questions"]))
        for mode in ("plan", "run"):
            with self.assertRaises(ValueError):
                self.update(mode, targets=["@api"], confirm=True)
        self.update("autoplan", note="无结果必须返回空数组", confirm=True)
        f = self.idle()
        self.assertEqual(f["planning"]["status"], "ready", f["planning"]["questions"])
        self.assertEqual(f["archives"][-1]["planning"]["status"], "blocked")
        self.assertEqual(len(self.checks), 6)
        self.assertEqual(f["planning"]["contracts"][0]["example"], "[]")
        (self.base / "audit/search.txt").write_text("schema changed")
        with self.assertRaisesRegex(ValueError, "@audit"):
            self.update("run", targets=["@api"], confirm=True)
        self.assertEqual(self.call("refresh")["features"]["F1"]["planning"]["status"], "blocked")
        self.assertFalse(self.writes)

    def test_replanning_after_dispatch_archives_then_close_and_reopen_unbound(self):
        self.start()
        sent = self.dispatch("@api")
        self.assertTrue(sent["planning"]["locked"])
        with self.assertRaises(ValueError):
            self.update("autoplan", confirm=True)
        self.update("autoplan", confirm=True, reset=True, note="重新核查")
        fresh = self.idle()
        self.assertEqual(fresh["planning"]["status"], "ready", fresh["planning"]["questions"])
        self.assertEqual(fresh["archives"][-1]["tasks"], sent["tasks"])
        self.assertFalse(fresh["tasks"]["@api"]["thread"])
        self.assertEqual(fresh["tasks"]["@api"]["state"], "planned")
        closed = self.update("closeFeature", confirm=True)
        self.assertEqual(closed["archives"][-1]["planning"], fresh["planning"])
        self.assertNotIn("planning", closed)
        self.assertFalse(closed["tasks"])
        opened = self.update("reopenFeature", confirm=True)
        self.assertNotIn("planning", opened)
        self.assertFalse(opened["tasks"])
        with self.assertRaises(ValueError):
            self.update("run", targets=["@api"], confirm=True)
        self.update("autoplan", confirm=True)
        self.assertEqual(self.idle()["planning"]["status"], "ready")
        self.assertEqual(len(self.writes), 1)

    def test_versioned_background_only_reuses_current_space_hints(self):
        scans = []

        def record(stage, payload, **kwargs):
            if stage == "profile":
                scans.append(payload)
            return self.ask(stage, payload, **kwargs)

        self.board.collaboration.planner.ask = record
        self.start()
        self.assertEqual(len(scans), 3)
        self.assertTrue(all(not p["background"] for p in scans))
        self.assertTrue(all([f["target"] for f in p["findings"]] == [p["target"]] for p in self.checks))
        scans.clear()
        (self.base / "web/search.txt").write_text("renamed")
        with self.assertRaisesRegex(ValueError, "@web"):
            self.update("run", targets=["@api"], confirm=True)
        self.update("autoplan", confirm=True)
        self.assertEqual(self.idle()["planning"]["status"], "ready")
        self.assertEqual([p["target"] for p in scans], ["@web"])
        hints = scans[0]["background"]
        self.assertEqual({p["target"] for p in hints}, {"@api", "@audit"})
        self.assertTrue(all(set(p) == {"target", "role", "interfaces"} for p in hints))
        self.assertNotIn(str(self.base), str(hints))
        scans.clear()
        links = self.board.handle(dict(op="spaces"))["spaces"][0]["links"]
        settings = self.call("list")["models"]
        self.sid = self.board.handle(dict(op="spaceNew", name="另一个空间", links=links))["space"]
        self.assertFalse(self.call("list")["capabilities"])
        self.call("setModels", previous=self.call("list")["models"], models=settings)
        self.start()
        self.assertEqual(len(scans), 3)
        self.assertTrue(all(not p["background"] for p in scans))

    def test_group_selects_only_single_roots_and_does_not_follow_foreign_targets(self):
        rows = self.board._catalog()
        rows[0]["roots"].extend(r["roots"][0] for r in rows[1:])
        self.sid = self.board.handle(dict(op="spaceNew", name="多仓",
                                     links=[dict(id="api", roots=rows[0]["roots"])]))["space"]
        seen = []
        choice = ["@api/all"]

        def decide(stage, payload, **params):
            if stage == "profile":
                return dict(role="提供接口", interfaces=["list"], evidence=["search.txt:1"])
            if stage == "select":
                seen.append({p["target"] for p in payload["profiles"]})
                return dict(candidates=[dict(target=choice[0], reason="查验接口")], questions=[])
            raise AssertionError("unexpected " + stage)

        self.board.collaboration.planner.ask = decide
        f = self.start("blocked")
        self.assertIn("@api/all", str(f["planning"]["questions"]))
        self.assertEqual(seen[0], {"@api/web", "@api/api", "@api/audit"})
        choice[0] = "@other"
        self.update("autoplan", confirm=True)
        self.assertIn("@other", str(self.idle()["planning"]["questions"]))
        self.assertFalse(self.writes)

    def test_inflight_reservation_and_partial_profile_recovery(self):
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def hold(stage, payload, **kw):
            if stage == "profile" and payload["target"] == "@web":
                started.set()
                release.wait(10)
                return dict(role="展示", interfaces=[], evidence=["../api/search.txt:1"])
            return self.ask(stage, payload, **kw)

        self.board.collaboration.planner.ask = hold
        self.call("autoplan", description="核对兼容性", confirm=True)
        self.assertTrue(started.wait(10))
        with self.assertRaises(ValueError):
            self.update("closeFeature", confirm=True)
        with self.assertRaises(ValueError):
            self.update("add", target="@api", scope="人工放行")
        with self.assertRaisesRegex(ValueError, "占用"):
            self.call("autoplan", description="仓库互斥", confirm=True)
        self.call("new", title="另一个需求", criteria="验证", tasks=[dict(target="@web", scope="前端")])
        with self.assertRaisesRegex(ValueError, "占用"):
            self.call("plan", fid="F2", rev=self.board.saved_feature(self.sid,"F2")["rev"],
                      targets=["@web"], confirm=True)
        release.set()
        f = self.idle()
        self.assertEqual(f["planning"]["status"], "blocked")
        self.assertFalse(f["tasks"])
        self.assertEqual({p["target"] for p in self.call("list")["capabilities"]}, {"@api", "@audit"})
        self.board.collaboration.planner.ask = self.ask
        self.update("autoplan", confirm=True)
        self.assertEqual(self.idle()["planning"]["status"], "ready")

    def test_invalid_contract_scope_cycles_and_unsupported_fields_never_create_tasks(self):
        from copy import deepcopy
        from collaboration.planning import _validate_merge
        from collaboration.planning_models import validate
        from collaboration.spaces import build_draft
        findings = [dict(target=t, role="verify" if t == "@audit" else "modify") for t in self.roles]
        ok = self.ask("merge", {}, cwd="", model="deep", effort="high")
        _validate_merge(ok, findings)
        for change in (dict(provider="@other"), dict(consumers=["@web"]), dict(fields=[]),
                       dict(consumers=["@web", "@audit", "@api"]), dict(compatibility="")):
            bad = deepcopy(ok)
            bad["contracts"][0].update(change)
            with self.assertRaises(ValueError):
                _validate_merge(bad, findings)
        bad = deepcopy(ok)
        bad["tasks"][0]["target"] = "@audit"
        with self.assertRaises(ValueError):
            _validate_merge(bad, findings)
        with self.assertRaises(ValueError):
            validate("merge", dict(ok, confirm=True))
        ok["tasks"][1]["after"] = ["@web"]
        with self.assertRaisesRegex(ValueError, "成环"):
            build_draft(dict(ok, title="循环", criteria="check"), None)

    def test_unknown_evidence_and_workspace_drift_stop_before_synthesis(self):
        changed = threading.Event()
        def drift(stage, payload, **kw):
            if stage in ("merge", "check"):
                self.fail("unexpected synthesis")
            output = self.ask(stage, payload, **kw)
            if stage == "investigate" and payload["target"] == "@web":
                if not changed.is_set():
                    (Path(kw["cwd"]) / "search.txt").write_text("external change")
                    changed.set()
                else:
                    output["role"] = "unknown"
            return output

        self.board.collaboration.planner.ask = drift
        f = self.start("blocked")
        self.assertIn("工作区变化", str(f["planning"]["questions"]))
        self.update("autoplan", confirm=True)
        f = self.idle()
        self.assertIn("参与范围未确认", str(f["planning"]["questions"]))
        self.assertFalse(f["tasks"])
        self.assertFalse(self.writes)

    def test_manual_read_only_batch_can_include_dependent_projects(self):
        def manual(**params):
            self.assertFalse(params["write"])
            self.research.wait()
            return json.dumps(dict(status="planned", summary="checked", tests="planned", risk=""))
        self.board.collaboration._executor = manual
        self.call("new", title="接口联动", criteria="验证", tasks=[
            dict(target="@api", scope="接口"), dict(target="@web", scope="展示", after=["@api"])])
        self.update("plan", targets=["@web", "@api"], confirm=True)
        deadline = time.monotonic() + 10
        while any(t["job"] for t in self.current()["tasks"].values()) and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertTrue(all(t["state"] == "planned" for t in self.current()["tasks"].values()))
        with self.assertRaisesRegex(ValueError, "上游"):
            self.update("run", targets=["@web"], confirm=True)

    def test_interrupted_plan_releases_reservations_without_replay(self):
        from unittest.mock import patch
        from collaboration.planning import _recover_interrupted
        p = dict(status="running", pid=12345, token="pending", roots=["/work"])
        boards = {"space": dict(features={"F1": dict(planning=p, tasks={})})}
        with patch("collaboration.planning.os.kill", side_effect=ProcessLookupError):
            _recover_interrupted(boards)
        self.assertEqual(p["status"], "blocked")
        self.assertNotIn("roots", p)
        self.assertNotIn("token", p)
        self.assertFalse(self.writes)

    def test_single_repository_plan_without_cross_repo_api_is_valid(self):
        def single(stage, payload, **params):
            if stage == "profile":
                return self.ask(stage, payload, **params)
            if stage == "select":
                return dict(candidates=[dict(target="@web", reason="布局")], questions=[])
            if stage == "investigate":
                return dict(role="modify", scope="标题", plan="更新标题", evidence=["search.txt:1"],
                            interfaces=[], related=[], tests=["检查标题"], questions=[])
            if stage == "merge":
                return dict(tasks=[dict(target="@web", scope="标题", after=[])], contracts=[], questions=[])
            self.assertEqual(stage, "check")
            return dict(agreed=True, reason="无接口依赖", questions=[], evidence=["search.txt:1"])

        self.board.collaboration.planner.ask = single
        with self.assertRaises(ValueError):
            self.call("autoplan", description="网页标题")
        with self.assertRaises(ValueError):
            self.call("autoplan", description="网页标题", confirm=True, tasks=[dict(target="@web")])
        f = self.start()
        self.assertEqual(list(f["tasks"]), ["@web"])
        self.assertFalse(f["planning"]["contracts"])
        self.assertFalse(self.writes)

    def test_saved_guidance_refreshes_one_profile_and_only_reaches_coordinator_and_owner(self):
        self.start()
        recorded = []
        note = "内部别名为查找中心，请复核旧版兼容性"

        def record(stage, payload, **kwargs):
            recorded.append((stage, payload))
            return self.ask(stage, payload, **kwargs)

        self.board.collaboration.planner.ask = record
        previous = self.current()
        rev = self.call("list")["capabilityState"]["@api"]["rev"]
        self.call("saveCapability", target="@api", note=note, rev=rev)
        self.assertEqual(self.current(), previous)
        self.assertFalse(recorded)
        self.update("autoplan", confirm=True)
        self.assertEqual(self.idle()["planning"]["status"], "ready")
        self.assertFalse(self.call("list")["capabilityState"]["@api"]["needsRefresh"])
        scans = [p for stage, p in recorded if stage == "profile"]
        self.assertEqual([c["target"] for c in scans], ["@api"])
        self.assertEqual(scans[0]["previous"]["role"], self.roles["@api"])
        for stage, payload in recorded:
            if stage in ("select", "merge"):
                self.assertEqual(payload["manualNotes"], {"@api": note})
            elif payload["target"] == "@api":
                self.assertEqual(payload["manualNote"], note)
            else:
                self.assertNotIn(note, str(payload))
        recorded.clear()
        self.update("autoplan", confirm=True)
        self.assertEqual(self.idle()["planning"]["status"], "ready")
        self.assertFalse(any(s == "profile" for s, _ in recorded))
        self.assertFalse(self.writes)
