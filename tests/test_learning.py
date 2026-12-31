"""Dashboard acceptance tests using only new empty, temporary project directories."""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from desktop_api import Dashboard
from learning.space import turn


class LearningAPI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "empty-project"
        self.root.mkdir()
        self.projects = [dict(id="empty", name="新项目", roots=[str(self.root)])]
        self.calls = []
        self.api = Dashboard(self.base, catalog=lambda: self.projects, learner=self.answer)
        self.addCleanup(self.api.close)
        self.release = threading.Event()
        self.addCleanup(self.release.set)

    def answer(self, **data):
        resolver = data.pop("resolve_project")
        data["project"] = resolver() if resolver else None
        self.calls.append(data)
        if data["question"] == "阻塞" or data["summary"]:
            if not self.release.wait(5):
                raise AssertionError("timed out")
        if data["question"] == "失败" and len(self.calls) == 1:
            raise RuntimeError("模拟失败")
        return "答 " + data["question"], "test"

    def call(self, op, **data):
        return self.api.handle(dict(data, op="learning" + op))

    def new(self, **params):
        self.book = self.call("New", name="新主题", **params)
        self.sid = self.book["id"]
        return self.book["root"]

    def wait(self, node, status="done"):
        for _ in range(200):
            self.book = self.call("Get", space=self.sid)
            msg = self.book["nodes"][node]["messages"][-1]
            if msg["status"] != "pending":
                self.assertEqual(msg["status"], status, msg)
                return msg["id"]
            time.sleep(.01)
        self.fail("worker did not finish")

    def fork(self, node, anchor, question):
        return self.call("Fork", space=self.sid, node=node, anchor=anchor, question=question, quote="引文")["active"]

    def test_example_resume_and_archive(self):
        book = self.call("Example")
        sid = book["id"]
        node = list(book["nodes"])[3]
        self.call("Position", space=sid, node=node, scroll=123.5, activate=True)
        self.call("Rename", space=sid, name="我的 OnlinePS")
        self.call("Archive", space=sid, archived=True)
        with self.assertRaises(ValueError):
            self.call("Ask", space=sid, node=node, question="不能提问")
        self.call("Archive", space=sid, archived=False)
        again = self.call("Example")
        self.assertEqual((again["active"], again["nodes"][node]["scroll"]), (node, 123.5))
        self.assertEqual(again["name"], "我的 OnlinePS")
        self.assertEqual(len(self.call("List")["spaces"]), 1)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.api.handle(dict(op="spaces"))["spaces"], [])

    def test_fork_snapshot_summary_and_parallel_navigation(self):
        root = self.new(question="A")
        a = self.wait(root)
        self.call("Ask", space=self.sid, node=root, question="B")
        self.wait(root)
        first = self.fork(root, a, "a1")
        a1 = self.wait(first)
        deep = self.fork(first, a1, "aa1")
        self.wait(deep)
        self.assertEqual([r["question"] for r in self.calls[-1]["records"]], ["A", "a1"])
        self.assertEqual(self.calls[-1]["records"][-1]["quote"], "引文")
        self.assertEqual(len(self.book["nodes"][root]["messages"]), 2)
        other = self.fork(root, a, "a2")
        self.wait(other)
        self.assertEqual([r["question"] for r in self.calls[-1]["records"]], ["A"])
        snapshot = self.call("Summary", space=self.sid, node=first)
        self.assertEqual(snapshot["nodes"][first]["messages"][-1]["scope"], 1)
        later = self.fork(first, a1, "之后才提问")
        self.wait(later)
        self.release.set()
        self.wait(first)
        self.assertEqual(self.book["active"], later)
        summary = next(c for c in self.calls if c["summary"])
        self.assertEqual([r["question"] for r in summary["records"]], ["a1", "aa1"])
        self.assertIsNone(summary["project"])
        self.call("Summary", space=self.sid, node=root)
        self.wait(root)
        self.assertEqual([r["question"] for r in self.calls[-1]["records"]],
                         ["A", "B", "a1", "aa1", "之后才提问", "a2"])

    def test_waiting_branch_is_not_reported_as_summarized(self):
        root = self.new(question="A")
        a = self.wait(root)
        child = self.fork(root, a, "阻塞")
        book = self.call("Summary", space=self.sid, node=root)
        self.assertEqual(book["nodes"][root]["messages"][-1]["scope"], 0)
        self.release.set()
        self.wait(child)
        self.wait(root)

    def test_single_flight_and_cancelled_process(self):
        node = self.new(question="阻塞")
        path = self.api.learning.books.folder / (self.sid + ".json")
        inode = path.stat().st_ino
        self.call("Get", space=self.sid)
        self.assertEqual(inode, path.stat().st_ino)
        with self.assertRaisesRegex(ValueError, "正在回答"):
            self.call("Ask", space=self.sid, node=node, question="重复")
        with self.assertRaisesRegex(ValueError, "等待"):
            self.call("Archive", space=self.sid, archived=True)
        self.release.set()
        self.wait(node)
        with self.api.learning.books.edit(self.sid) as book:
            book["nodes"][node]["messages"].append(turn("崩溃前的问题"))
        self.wait(node, "error")
        self.assertEqual(len(self.calls), 1)

    def test_stop_is_exact_and_late_answers_cannot_overwrite_a_follow_up(self):
        root = self.new(question="阻塞")
        first = self.book["nodes"][root]["messages"][-1]["id"]
        for _ in range(200):
            if self.calls:
                break
            time.sleep(.01)
        with self.assertRaises(ValueError):
            self.call("Stop", space=self.sid, node=root, message="other")
        self.call("Stop", space=self.sid, node=root, message=first)
        self.assertTrue(self.calls[0]["cancelled"].is_set())
        self.wait(root, "stopped")
        self.call("Ask", space=self.sid, node=root, question="接着问")
        self.wait(root)
        self.assertEqual(self.calls[-1]["records"], [])
        self.release.set()
        self.api.learning.pool.shutdown(wait=True)
        messages = self.call("Get", space=self.sid)["nodes"][root]["messages"]
        self.assertEqual([(m["status"], m["answer"]) for m in messages],
                         [("stopped", ""), ("done", "答 接着问")])
        with self.assertRaises(ValueError):
            self.call("Stop", space=self.sid, node=root, message=first)

    def test_stop_queued_turn_and_retry(self):
        root = self.new(question="A")
        anchor = self.wait(root)
        one, two = [self.fork(root, anchor, "阻塞") for _ in range(2)]
        child = self.fork(root, anchor, "已排队")
        msg = self.waiting_message(child)
        self.call("Stop", space=self.sid, node=child, message=msg)
        self.wait(child, "stopped")
        self.release.set()
        self.wait(one)
        self.wait(two)
        self.call("Retry", space=self.sid, node=child, message=msg)
        self.wait(child)
        self.assertEqual([c["question"] for c in self.calls].count("已排队"), 1)

    def waiting_message(self, node):
        return self.call("Get", space=self.sid)["nodes"][node]["messages"][-1]["id"]

    def test_delete_branch_requires_confirmation_and_current_scope(self):
        root = self.new(question="主线")
        child = self.fork(root, self.wait(root), "分支")
        deep = self.fork(child, self.wait(child), "下一层")
        self.wait(deep)
        req = dict(space=self.sid, node=child, parent=root, mode="promote",
                   descendants=[deep], confirm=True)
        for invalid in (dict(confirm=1), dict(parent=deep), dict(descendants=[]),
                        dict(node=root, parent=""), dict(mode="other")):
            with self.assertRaises(ValueError):
                self.call("DeleteNode", **dict(req, **invalid))
        self.assertEqual(self.call("Get", space=self.sid), self.book)
        book = self.call("DeleteNode", **req)
        self.assertEqual(book["nodes"][deep]["parent"], root)
        self.call("Ask", space=self.sid, node=deep, question="再问")
        self.wait(deep)
        self.assertEqual([r["question"] for r in self.calls[-1]["records"]], ["主线", "下一层"])
        book = self.call("DeleteNode", **dict(req, node=deep, descendants=[], mode="subtree"))
        self.assertEqual((book["active"], list(book["nodes"])), (root, [root]))

    def test_delete_space_while_stopped_worker_is_exiting(self):
        root = self.new(question="阻塞", project=dict(id="empty", root=str(self.root)))
        req = dict(space=self.sid, name="新主题", nodes=[root], confirm=True)
        with self.assertRaisesRegex(ValueError, "正在回答"):
            self.call("DeleteSpace", **req)
        self.call("Stop", space=self.sid, node=root, message=self.waiting_message(root))
        with self.assertRaisesRegex(ValueError, "确认"):
            self.call("DeleteSpace", **dict(req, confirm=False))
        self.call("DeleteSpace", **req)
        self.release.set()
        self.api.learning.pool.shutdown(wait=True)
        self.assertEqual(self.call("List")["spaces"], [])
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(list(self.api.learning.books.folder.glob("running-*")), [])

    def test_retry_does_not_change_preexisting_branch(self):
        root = self.new(question="失败")
        failed = self.wait(root, "error")
        self.call("Ask", space=self.sid, node=root, question="B")
        anchor = self.wait(root)
        self.call("Retry", space=self.sid, node=root, message=failed)
        self.wait(root)
        self.wait(self.fork(root, anchor, "追问"))
        self.assertEqual([r["question"] for r in self.calls[-1]["records"]], ["B"])
        with self.assertRaisesRegex(ValueError, "重试"):
            self.call("Retry", space=self.sid, node=root, message=failed)

    def test_only_one_registered_root_and_revalidate_on_use(self):
        selection = dict(id="empty", root=str(self.root))
        with self.assertRaises(ValueError):
            self.new(project=dict(selection, root=str(self.base)))
        with self.assertRaises(ValueError):
            self.new(project=dict(selection, path="any"))
        root = self.new(project=selection, question="看项目")
        self.wait(root)
        self.assertEqual(self.calls[0]["project"], str(self.root))
        self.projects.clear()
        self.call("Ask", space=self.sid, node=root, question="目录已经移除")
        self.wait(root, "error")
        self.assertEqual(len(self.calls), 1)
        self.release.set()
        self.call("Summary", space=self.sid, node=root)
        self.wait(root)
        self.assertIsNone(self.calls[-1]["project"])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_skills_use_only_notebook_or_registered_project_directory(self):
        seen = []
        self.api.learning.skills = lambda path: seen.append(path) or []
        self.call("Skills", project=None)
        self.assertNotEqual(Path(seen[0]), self.root)
        selection = dict(id="empty", root=str(self.root))
        self.call("Skills", project=selection)
        self.new(project=selection)
        self.call("Skills", space=self.sid)
        self.assertEqual(seen[1:], [str(self.root)] * 2)
        self.projects.clear()
        with self.assertRaises(ValueError):
            self.call("Skills", space=self.sid)
        with self.assertRaises(ValueError):
            self.call("Skills", project=None, cwd="/")
        self.assertEqual(len(seen), 3)
        self.call("Skills", space=self.sid, summary=True)
        self.assertNotEqual(Path(seen[-1]), self.root)

    def test_options_apply_to_selected_turn_and_survive_retry(self):
        skill = dict(id="a" * 64, name="examples")
        options = dict(model="first", effort="high", skills=[skill])
        root = self.new(question="失败", options=options)
        failed = self.wait(root, "error")
        self.call("Retry", space=self.sid, node=root, message=failed)
        anchor = self.wait(root)
        self.assertEqual([c["options"] for c in self.calls], [options] * 2)
        self.assertEqual(self.book["preferences"], dict(model="first", effort="high"))
        second = dict(model="second", effort="low", skills=[])
        child = self.call("Fork", space=self.sid, node=root, anchor=anchor, quote="",
                          question="再问", options=second)["active"]
        self.wait(child)
        self.assertEqual(self.calls[-1]["options"], second)
        self.assertNotIn("options", self.calls[-1]["records"][0])
        self.assertEqual(self.book["nodes"][root]["messages"][0]["options"], options)
        self.release.set()
        self.call("Summary", space=self.sid, node=child, options=options)
        self.wait(child)
        self.assertEqual(self.calls[-1]["options"], options)
        for bad in ([skill,skill], [dict(skill, path="/tmp/SKILL.md")], [dict(skill,id="local")]):
            with self.assertRaises(ValueError):
                self.call("Ask", space=self.sid, node=root, question="x", options=dict(options, skills=bad))

    def test_poll_skips_history_only_for_an_unchanged_local_turn(self):
        root = self.new(question="阻塞")
        first = self.call("Poll", space=self.sid, since="")
        mid = first["nodes"][root]["messages"][-1]["id"]
        for _ in range(200):
            if self.calls:
                break
            time.sleep(.01)
        self.calls[0]["progress"]({"label": "查询中"})
        with patch("learning.space.json.load", side_effect=AssertionError("reread history")):
            tick = self.call("Poll", space=self.sid, since=first["version"])
        self.assertEqual(tick, {"unchanged": True, "progress": {mid: {"label": "查询中"}}})
        other = Dashboard(self.base)
        self.addCleanup(other.close)
        foreign = other.handle(dict(op="learningPoll", space=self.sid, since=first["version"]))
        self.assertNotIn("version", foreign)
        self.assertEqual(foreign["nodes"], first["nodes"])
        other.handle(dict(op="learningRenameNode", space=self.sid, node=root, title="另一个窗口"))
        changed = self.call("Poll", space=self.sid, since=first["version"])
        self.assertNotEqual(changed["version"], first["version"])
        self.assertEqual(changed["nodes"][root]["title"], "另一个窗口")
        self.call("Stop", space=self.sid, node=root, message=mid)
        stopped = self.call("Poll", space=self.sid, since=changed["version"])
        self.assertEqual(stopped["nodes"][root]["messages"][-1]["status"], "stopped")
        self.assertNotIn("version", self.api.learning.books.read(self.sid))

    def test_live_approval_is_bound_to_message_and_not_persisted(self):
        def ask(**data):
            reply = data["interactive"]("item/commandExecution/requestApproval",
                                        dict(command="echo ephemeral-marker", availableDecisions=["decline"]))
            return reply["decision"], "test"
        self.api.learning.answer = ask
        root = self.new(question="审批演示")
        for _ in range(200):
            book = self.call("Get", space=self.sid)
            if book.get("approvals"):
                break
            time.sleep(.01)
        req, = book["approvals"]
        first = self.call("Poll", space=self.sid, since="")
        tick = self.call("Poll", space=self.sid, since=first["version"])
        self.assertTrue(tick["unchanged"])
        self.assertEqual(tick["approvals"], [req])
        self.assertNotIn("ephemeral-marker", str(self.api.learning.books.read(self.sid)))
        self.call("Respond", space=self.sid, node=root, message=req["message"],
                  request=req["id"], choice=0, values={})
        self.wait(root)
        self.assertNotIn("approvals", self.book)
        self.assertEqual(self.book["nodes"][root]["messages"][-1]["answer"], "decline")

    def test_generated_titles_are_per_node_and_do_not_change_questions(self):
        def named(**data):
            response = self.answer(**data)
            return (*response, "向量更新" if data["records"] else "推荐模型") if data["want_title"] else response

        self.api.learning.answer = named
        root = self.new()
        self.call("Ask", space=self.sid, node=root, question="解释一下推荐模型")
        anchor = self.wait(root)
        question = "请帮我详细解释一下同一个视频的向量为什么会随着训练变化，并用一个具体的例子来解释"
        child = self.fork(root, anchor, question)
        self.wait(child)
        self.assertEqual(self.book["nodes"][root]["title"], "推荐模型")
        self.assertEqual(self.book["nodes"][child]["title"], "向量更新")
        self.assertEqual(self.book["nodes"][child]["messages"][0]["question"], question)
        self.assertEqual(self.call("List")["spaces"][0]["activeTitle"], "向量更新")
        self.call("Ask", space=self.sid, node=child, question="再举一例")
        self.wait(child)
        self.assertEqual([c["want_title"] for c in self.calls], [True, True, False])
        self.assertEqual(self.book["nodes"][child]["title"], "向量更新")
        self.assertNotIn("向量更新", str(self.calls[-1]["records"]))

    def test_rename_during_first_turn_overrides_late_title(self):
        self.api.learning.answer = lambda **data: (*self.answer(**data), "迟来的标题")
        root = self.new(question="阻塞")
        for bad in ("", "  ", "换\n行", "x" * 81):
            with self.assertRaises(ValueError):
                self.call("RenameNode", space=self.sid, node=root, title=bad)
        self.call("RenameNode", space=self.sid, node=root, title=" 自己的标题 ")
        self.release.set()
        self.wait(root)
        self.assertEqual(self.book["name"], "新主题")
        self.assertEqual(self.book["nodes"][root]["title"], "自己的标题")
        self.assertEqual(self.book["nodes"][root]["titleSource"], "manual")
        self.call("Summary", space=self.sid, node=root)
        self.wait(root)
        self.assertFalse(self.calls[-1]["want_title"])
        self.assertEqual(self.book["nodes"][root]["title"], "自己的标题")

    def test_bad_title_never_discards_a_good_answer(self):
        self.api.learning.answer = lambda **data: ("有效回答", "model", "超长" * 500)
        root = self.new(question="请帮我详细解释一下向量更新的原因，以及向量具体是如何更新的")
        self.wait(root)
        self.assertEqual(self.book["nodes"][root]["title"], "向量更新的原因")
        self.assertEqual(self.book["nodes"][root]["messages"][0]["answer"], "有效回答")

    def test_invalid_turns_are_atomic(self):
        root = self.new()
        for op, args in [("Summary", {}), ("Ask", dict(question=" ")), ("Ask", dict(question="x"*12001)),
                         ("Position", dict(scroll=-1, activate=True)), ("Ask", dict(question="x", cwd="/"))]:
            with self.subTest(op), self.assertRaises(ValueError):
                self.call(op, space=self.sid, node=root, **args)
        self.assertEqual(self.call("Get", space=self.sid), self.book)
