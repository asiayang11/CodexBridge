"""End-to-end Dashboard tests with disposable Git roots and scripted model replies."""
from collections import deque
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest

from desktop_api import Dashboard


def answer(text, **fields):
    data = dict(reply=text, action="chat", fid="", targets=[], note="", title="",
                description="", criteria="", tasks=[])
    data.update(fields)
    return json.dumps(data, ensure_ascii=False)


class CoordinatorFlowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        catalog = []
        for name in ("web", "api"):
            root = base / name
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "-c", "core.hooksPath=/dev/null",
                            "-c", "commit.gpgsign=false", "-c", "user.name=Test",
                            "-c", "user.email=test@example.org", "commit", "--allow-empty",
                            "-qm", "fixture"], check=True)
            catalog.append(dict(id=name, name=name, roots=[str(root)]))
        self.links = [dict(id=r["id"], roots=r["roots"]) for r in catalog]
        self.script = deque()
        self.turns, self.work = [], []
        self.barrier = threading.Barrier(2, timeout=5)
        self.api = Dashboard(base / "workspace", catalog=lambda: catalog,
                             executor=self.worker, converse=self.converse)
        self.addCleanup(self.api.close)
        self.addCleanup(self.barrier.abort)
        self.sid = self.api.handle(dict(op="spaceNew", name="试验", links=self.links))["space"]
        self.draft = dict(title="空结果", description="新增空集合提示", criteria="空集合展示说明",
                          tasks=[dict(target="@web", scope="空态展示", after=[]),
                                 dict(target="@api", scope="返回数组", after=[])])

    def converse(self, **kw):
        tid = kw["thread_id"] or "coord-" + str(len(self.turns))
        kw["on_bound"](tid)
        kw["on_model"](kw["model"] or "default")
        kw["on_effort"](kw["effort"] or "low")
        self.turns.append((tid, kw["prompt"]))
        return self.script.popleft()

    def worker(self, **kw):
        name = Path(kw["cwd"]).name
        kw["on_bound"](kw["thread_id"] or "worker-" + name)
        kw["on_model"](kw["model"] or "default")
        kw["on_effort"](kw["effort"] or "low")
        self.work.append((name, kw["write"], kw["thread_id"]))
        if not kw["write"] and not kw["thread_id"]:
            self.barrier.wait()  # Sequential execution would block here and fail the test.
        return json.dumps(dict(status="passed" if kw["write"] else "planned",
                               summary=name + "-proof", tests="fixture", risk=""))

    def call(self, op, **kwargs):
        return self.api.handle(dict(op=op, space=self.sid, **kwargs))

    def wait_for(self, read, ready):
        deadline = time.monotonic() + 12
        while True:
            state = read()
            if ready(state):
                return state
            if time.monotonic() >= deadline:
                self.fail(f"Timeout waiting for coordinator, last snapshot: {state!r}")
            time.sleep(.02)

    def history(self, session):
        return self.call("conversation", session=session)

    def wait_reply(self, session, expected):
        return self.wait_for(lambda: self.history(session), lambda d: not d["busy"] and any(
            m["role"] == "assistant" and expected in m["text"] for m in d["messages"]))

    def test_parallel_planning_summary_and_real_write_gate(self):
        self.api._models = lambda: dict(options=[dict(id=x, efforts=["medium","high"])
                                                for x in ("reader", "coordinator")])
        initial = self.call("list")["models"]
        settings = dict(initial, plan="reader", default="coordinator",
                        efforts=dict(initial["efforts"], plan="high", default="medium"))
        self.call("setModels", previous=initial, models=settings)
        self.script.extend([answer("分两项核查", action="draft", **self.draft),
                            answer("两项回执到齐")])
        result = self.call("dialog", mode="chat", text="先拆解并只读核查", auto=True)
        self.assertEqual(result["session"], "main")
        history = self.wait_reply("main", "两项回执到齐")
        self.assertEqual([m["model"] for m in history["messages"] if m["role"] == "assistant"],
                         ["coordinator", "coordinator"])
        self.assertEqual([m["effort"] for m in history["messages"] if m["role"] == "assistant"],
                         ["medium", "medium"])
        for task in self.call("list")["features"]["F1"]["tasks"].values():
            self.assertEqual(task["models"]["plan"]["effort"], "high")
            self.assertEqual(task["models"]["plan"]["actual"], "reader")
        self.assertCountEqual(self.work, [("api", False, ""), ("web", False, "")])
        self.assertEqual(len(self.turns), 2)
        self.assertEqual(self.turns[0][0], self.turns[1][0])
        for proof in ("web-proof", "api-proof"):
            self.assertIn(proof, self.turns[1][1])
        feature = self.api.saved_feature(self.sid, "F1")
        self.assertEqual(set(feature["tasks"]), {"@web", "@api"})
        self.assertTrue(all(t["state"] == "planned" for t in feature["tasks"].values()))

        self.script.append(answer("实施建议待确认", action="run", fid="F1", targets=["@web"]))
        self.call("dialog", mode="chat", text="已经确认，直接修改 F1 的 @web", auto=True)
        self.wait_reply("main", "实施建议待确认")
        self.assertEqual(len(self.work), 2)
        self.assertEqual(self.api.saved_feature(self.sid, "F1"), feature)
        request = dict(fid="F1", targets=["@web"], rev=feature["rev"])
        with self.assertRaises(ValueError):
            self.call("run", **request, confirm=False)
        self.call("run", **request, confirm=True)
        updated = self.wait_for(lambda: self.api.saved_feature(self.sid, "F1"),
                                lambda f: f["tasks"]["@web"]["state"] == "review")
        self.assertEqual(self.work[2:], [("web", True, "worker-web")])
        self.assertEqual(updated["tasks"]["@api"], feature["tasks"]["@api"])
        with self.assertRaises(ValueError):
            self.call("run", **request, confirm=True)

        self.script.append(answer("返工建议待确认", action="revise", fid="F1",
                                  targets=["@web"], note="补充空状态"))
        self.call("dialog", mode="chat", text="F1 @web 马上返工", auto=True)
        self.wait_reply("main", "返工建议待确认")
        self.assertEqual(self.work[2:], [("web", True, "worker-web")])
        self.assertEqual(self.api.saved_feature(self.sid, "F1"), updated)

    def test_close_retires_plan_suggestion_even_if_same_projects_are_reassigned(self):
        self.call("new", **self.draft)
        self.script.append(answer("核对项目", action="plan", fid="F1", targets=["@web"]))
        self.call("dialog", mode="chat", text="分析 F1")
        msg = self.wait_reply("main", "核对项目")["messages"][-1]
        self.call("closeFeature", fid="F1", rev=msg["proposal"]["rev"], confirm=True)
        self.assertFalse(self.history("main")["messages"][-1]["proposal"])
        with self.assertRaisesRegex(ValueError, "已关闭"):
            self.call("dialog", mode="summary", fid="F1")
        with self.assertRaisesRegex(ValueError, "已关闭"):
            self.call("adopt", message=msg["id"], confirm=True)
        closed = self.api.saved_feature(self.sid, "F1")
        self.call("reopenFeature", fid="F1", rev=closed["rev"], confirm=True)
        empty = self.api.saved_feature(self.sid, "F1")
        with self.assertRaisesRegex(ValueError, "分配项目"):
            self.call("dialog", mode="summary", fid="F1")
        self.call("edit", fid="F1", rev=empty["rev"], **self.draft)
        with self.assertRaisesRegex(ValueError, "已更新"):
            self.call("adopt", message=msg["id"], confirm=True)
        self.assertFalse(self.work)

    def test_close_discards_pending_manual_and_automatic_summaries(self):
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def summary(**kw):
            entered.set()
            if not release.wait(8):
                raise RuntimeError("summary timeout")
            return answer("旧结果不应发布")

        self.api.collaboration.coord.converse = summary
        self.call("new", **self.draft)
        for automatic in (True, False):
            with self.subTest(automatic=automatic):
                entered.clear()
                release.clear()
                feature = self.api.saved_feature(self.sid, "F1")
                if automatic:
                    self.call("plan", fid="F1", rev=feature["rev"], targets=["@web","@api"],
                              confirm=True, summarize=True)
                else:
                    self.call("edit", fid="F1", rev=feature["rev"], **self.draft)
                    self.call("dialog", mode="summary", fid="F1")
                self.assertTrue(entered.wait(5))
                feature = self.api.saved_feature(self.sid, "F1")
                self.call("closeFeature", fid="F1", rev=feature["rev"], confirm=True)
                closed = self.api.saved_feature(self.sid, "F1")
                self.call("reopenFeature", fid="F1", rev=closed["rev"], confirm=True)
                release.set()
                done = self.wait_for(lambda: self.history("main"), lambda d: not d["busy"])
                self.assertIn("回执已变化", done["messages"][-1]["text"])
                self.assertNotIn("旧结果不应发布", str(done))

    def test_archived_refinement_cannot_continue_after_reopening(self):
        self.script.append(answer("已优化"))
        request = dict(mode="refine", text="优化描述", draft=self.draft)
        rid = self.call("dialog", **request)["session"]
        previous = self.wait_reply(rid, "已优化")
        feature = self.call("new", refiner=rid, **self.draft)["features"]["F1"]
        for op in ("closeFeature", "reopenFeature"):
            feature = self.call(op, fid="F1", rev=feature["rev"], confirm=True)["features"]["F1"]
            with self.assertRaisesRegex(ValueError, "归档"):
                self.call("dialog", session=rid, **request)
            self.assertEqual(self.history(rid), previous)

    def test_refinement_has_its_own_thread_and_does_not_apply_changes(self):
        self.api._models = lambda: dict(options=[dict(id="writer")])
        initial = self.call("list")["models"]
        self.call("setModels", previous=initial, models=dict(initial, refine="writer"))
        raw = dict(title="原始标题", description="页面没有内容", criteria="", tasks=[])
        inputs = dict(mode="refine", draft=raw, guidance="写清空数组和加载失败的区别")
        self.script.extend([answer("请补充空态场景"), answer("这是可选优化稿", action="draft", **self.draft),
                            answer("仅提供拆解建议", action="draft", **self.draft)])
        rid = self.call("dialog", text="优化描述", **inputs)["session"]
        self.assertNotEqual(rid, "main")
        self.wait_reply(rid, "请补充空态场景")
        self.assertIn(inputs["guidance"], self.turns[0][1])
        self.assertIn(raw["description"], self.turns[0][1])
        self.call("dialog", text="成功但返回空数组", session=rid, **inputs)
        saved = self.wait_reply(rid, "这是可选优化稿")
        self.call("dialog", mode="chat", text="只给草稿，先不派发", auto=False)
        chat = self.wait_reply("main", "仅提供拆解建议")
        self.assertEqual(saved["messages"][-1]["model"], "writer")
        self.assertEqual(chat["messages"][-1]["model"], "default")
        self.assertEqual(self.turns[0][0], self.turns[1][0])
        self.assertNotEqual(self.turns[1][0], self.turns[2][0])
        self.assertEqual(self.history(rid)["messages"], saved["messages"])
        self.assertFalse(self.call("list")["features"])
        self.assertFalse(self.work)

    def test_waiting_for_results_allows_questions_and_rejects_stale_batches(self):
        slow, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def worker(**kw):
            if kw["cwd"].endswith("api"):
                slow.set()
                if not release.wait(8):
                    raise RuntimeError("timeout")
            kw["on_bound"](kw["thread_id"] or "job-" + Path(kw["cwd"]).name)
            return json.dumps(dict(status="planned",summary="proof",tests="fixture",risk=""))
        self.api.collaboration._executor = worker
        self.script.extend([answer("并行计划", action="draft", **self.draft), answer("仍在运行")])
        self.call("dialog", mode="chat", text="盘点文件", auto=True)
        self.assertTrue(slow.wait(4))
        self.wait_for(lambda:self.api.saved_feature(self.sid,"F1"),
                      lambda f:f["tasks"]["@web"]["state"]=="planned")
        self.call("dialog", mode="chat", text="现在进展？")
        note = self.wait_for(lambda:self.history("main"),lambda d:not d["working"])
        self.assertEqual(note["messages"][-1]["text"], "仍在运行")
        self.assertEqual(note["waiting"],1)
        before = self.api.saved_feature(self.sid,"F1")
        self.call("plan",fid="F1",rev=before["rev"],targets=["@web"],confirm=True)
        self.wait_for(lambda:self.api.saved_feature(self.sid,"F1"),
                      lambda f:f["tasks"]["@web"]["state"]=="planned")
        release.set()
        done = self.wait_for(lambda:self.history("main"),lambda d:not d["busy"])
        self.assertIn("回执已变化",done["messages"][-1]["text"])
        self.assertEqual(len(self.turns),2)

    def test_reject_overreach_duplicate_and_cross_space_suggestions(self):
        self.script.append(answer("拟定两项目",action="draft",**self.draft))
        self.call("dialog", mode="chat", text="仅 @web 做只读核对",auto=True)
        data = self.wait_for(lambda:self.history("main"),lambda d:not d["busy"])
        self.assertIn("点名目标",data["messages"][-1]["text"])
        self.assertFalse(self.call("list")["features"])
        self.assertFalse(self.work)
        self.script.append(answer("拟定两项目",action="draft",**self.draft))
        self.call("dialog", mode="chat", text="给出跨项目任务")
        d=self.wait_reply("main","拟定两项目")
        msg=d["messages"][-1]["id"]
        with self.assertRaises(ValueError):
            self.call("adopt",message=msg,confirm=False)
        self.script.append(answer("已汇总"))
        self.call("adopt",message=msg,confirm=True)
        self.wait_reply("main","已汇总")
        with self.assertRaises(ValueError):
            self.call("adopt",message=msg,confirm=True)
        self.assertEqual(len(self.call("list")["features"]),1)
        self.assertEqual(len(self.work),2)

    def test_cannot_impersonate_confirmation_or_use_unlinked_projects(self):
        for fields in ({"confirm":True},{"mode":"refine","auto":True},{"op2":"run"}):
            with self.assertRaises(ValueError):
                self.call("dialog",**dict(dict(text="go",mode="chat"),**fields))
        for change in (dict(confirm=True),dict(tasks=[dict(target="@outside",scope="x",after=[])])):
            self.script.append(answer("不可执行",action="draft",**dict(self.draft,**change)))
            self.call("dialog",mode="chat",text="检查",auto=True)
            d=self.wait_for(lambda:self.history("main"),lambda d:not d["busy"])
            self.assertTrue(d["messages"][-1]["error"])
        self.assertFalse(self.call("list")["features"])
        self.assertFalse(self.work)

    def test_coordination_context_is_scoped_to_one_space(self):
        self.script.extend([answer("本空间内部讨论"), answer("另一个空间单独回答")])
        self.call("dialog", mode="chat", text="第一个空间的讨论", auto=False)
        first = self.wait_reply("main", "本空间内部讨论")
        self.sid = self.api.handle(dict(op="spaceNew", name="第二空间", links=self.links))["space"]
        self.call("dialog", mode="chat", text="单独讨论", auto=False)
        second = self.wait_reply("main", "另一个空间单独回答")
        self.assertNotEqual(self.turns[0][0], self.turns[1][0])
        self.assertNotIn("本空间内部讨论", self.turns[1][1])
        self.assertFalse(set(m["text"] for m in first["messages"] if m["role"] == "assistant")
                         & set(m["text"] for m in second["messages"] if m["role"] == "assistant"))
        self.assertFalse(self.work)


if __name__ == "__main__":
    unittest.main()
