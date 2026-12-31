import tempfile
import unittest
from pathlib import Path

from learning_space import Notebooks, branch, new_space, turn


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
