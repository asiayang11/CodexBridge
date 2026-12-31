import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from learning_context import build_context
from learning_space import Notebooks, branch, delete_branch, example_space, new_space, turn


class LearningStorage(unittest.TestCase):
    def test_persistence_and_isolation(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Notebooks(folder)
            self.assertEqual(db.list(), [])
            with db.edit(create=lambda: new_space("学习")) as book:
                root = book["nodes"][book["root"]]
                msg = turn("A", answer="a")
                root["messages"].append(msg)
                child = branch(book, root, msg["id"], "a", "a1?")
                self.assertEqual(child["messages"], [])
                root["scroll"] = 314
            self.assertEqual(Notebooks(folder).read(book["id"]), book)
            self.assertFalse((Path(folder) / ".bridge/spaces.json").exists())
            self.assertEqual(db.list()[0]["activeTitle"], "a1?")
            with self.assertRaises(ValueError), db.edit(book["id"]) as copy:
                copy["name"] = "不应保存"
                branch(copy, child, msg["id"], "", "错误分叉")
            self.assertEqual(db.read(book["id"]), book)
            with self.assertRaises(ValueError):
                db.read("../spaces")

    def test_older_question_prefixes_only(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Notebooks(folder)
            with db.edit(create=lambda: new_space("学习")) as book:
                root = book["nodes"][book["root"]]
                root["messages"].append(turn("A", answer="a"))
                question = "请帮我详细解释一下推荐系统里向量的更新机制，以及" + "后续内容" * 10
                for source in (None, "manual"):
                    child = branch(book, root, root["messages"][0]["id"], "", question)
                    child["messages"].append(turn(question, answer="x"))
                    child["title"] = question[:42] + "…"
                    if source:
                        child["titleSource"] = source
            _, legacy, manual = db.read(book["id"])["nodes"].values()
            self.assertEqual(legacy["title"], "推荐系统里向量的更新机制")
            self.assertEqual(manual["title"], question[:42] + "…")
            self.assertEqual(legacy["messages"][0]["question"], question)

    def test_incomplete_anchor(self):
        book = new_space("新建")
        root = book["nodes"][book["root"]]
        msg = turn("A")
        root["messages"].append(msg)
        with self.assertRaises(ValueError):
            branch(book, root, msg["id"], "", "a1")


class LearningDeletion(unittest.TestCase):
    def setUp(self):
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.db = Notebooks(base.name)
        self.project = Path(base.name) / "empty"
        self.project.mkdir()
        with self.db.edit(create=lambda: new_space("学习", {"root": str(self.project)})) as book:
            self.book = book
            self.root = book["nodes"][book["root"]]
            self.root["messages"] = [turn("A", answer="a"), turn("later", answer="later")]

            def fork(parent, label):
                msg = parent["messages"][0]
                child = branch(book, parent, msg["id"], msg["answer"], label)
                child["messages"].append(turn(label, answer=label.lower()))
                return child

            self.sibling = fork(self.root, "Other")
            self.target = fork(self.root, "B")
            self.first = fork(self.target, "C")
            self.second = fork(self.target, "D")
            self.last = fork(self.first, "E")
            self.first["scroll"] = 99
            self.descendants = [n["id"] for n in (self.last, self.second, self.first)]

    def test_promote_keeps_deeper_tree_and_original_cutoff(self):
        with self.db.edit(self.book["id"]) as book:
            delete_branch(book, self.target["id"], "promote", self.descendants)
        book = self.db.read(self.book["id"])
        nodes = book["nodes"]
        self.assertNotIn(self.target["id"], nodes)
        self.assertEqual(book["active"], self.last["id"])
        self.assertEqual(nodes[self.last["id"]], self.last)
        for item in (self.first, self.second):
            self.assertEqual(nodes[item["id"]], dict(item, parent=book["root"],
                             anchor=self.root["messages"][0]["id"], quote="a"))
        records = build_context(nodes, self.last["id"])
        self.assertEqual([row["question"] for row in records], ["A", "C", "E"])
        self.assertEqual(records[0]["quote"], "a")
        self.assertNotIn("B", [row["question"] for row in build_context(nodes, book["root"], True)])

    def test_subtree_removal_only_affects_target(self):
        self.sibling["messages"].append(turn("unrelated"))
        delete_branch(self.book, self.target["id"], "subtree", self.descendants)
        self.assertEqual(self.book["active"], self.root["id"])
        self.assertEqual(list(self.book["nodes"].values()), [self.root, self.sibling])
        self.sibling["messages"].pop()
        self.book["active"] = self.sibling["id"]
        delete_branch(self.book, self.sibling["id"], "promote", [])
        self.assertEqual(self.book["active"], self.root["id"])

    def test_reject_root_invalid_or_stale_requests_without_mutation(self):
        before = deepcopy(self.book)
        for key in [self.book["root"], [], "missing"]:
            with self.assertRaises(ValueError):
                delete_branch(self.book, key, "subtree", [])
        for bad in [[], self.descendants * 2, [self.sibling["id"]], [None], {}, None]:
            with self.assertRaises(ValueError):
                delete_branch(self.book, self.target["id"], "subtree", bad)
        with self.assertRaises(ValueError):
            delete_branch(self.book, self.target["id"], "move", self.descendants)
        self.assertEqual(self.book, before)
        for mode in ("promote", "subtree"):
            with self.assertRaisesRegex(ValueError, "归档"):
                delete_branch(dict(self.book, archived=True), self.target["id"], mode, self.descendants)
            with self.assertRaisesRegex(ValueError, "正在回答"), self.db.edit(self.book["id"]) as book:
                book["nodes"][self.last["id"]]["messages"].append(turn("pending"))
                delete_branch(book, self.target["id"], mode, self.descendants)

    def test_delete_only_confirmed_space_and_allow_reopening_example(self):
        sid, name, keys = self.book["id"], self.book["name"], list(self.book["nodes"])
        with self.db.edit(create=example_space) as sample:
            pass
        with self.assertRaises(ValueError):
            self.db.delete(sid, "另一空间", keys)
        with self.assertRaises(ValueError):
            self.db.delete(sid, name, keys[:-1])
        with self.assertRaises(ValueError):
            self.db.delete("../invalid", name, keys)
        with self.db.edit(sid) as book:
            book["nodes"][self.last["id"]]["messages"].append(turn("pending"))
        with self.assertRaisesRegex(ValueError, "正在回答"):
            self.db.delete(sid, name, keys)
        with self.db.edit(sid) as book:
            book["nodes"][self.last["id"]]["messages"].pop()
            book["archived"] = True
        self.db.delete(sid, name, keys)
        with self.assertRaises(ValueError):
            self.db.read(sid)
        self.assertEqual(list(self.project.iterdir()), [])
        self.assertEqual([item["id"] for item in self.db.list()], [sample["id"]])
        self.db.delete(sample["id"], sample["name"], list(sample["nodes"]))
        with self.db.edit(create=example_space) as fresh:
            self.assertNotEqual(fresh["id"], sample["id"])
