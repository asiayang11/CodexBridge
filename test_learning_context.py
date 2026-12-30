"""Synthetic learning histories. No Codex sessions or projects are opened."""
import json
import unittest
from copy import deepcopy

from learning_context import build_context, subtree_size


def turn(key, *, kind="ask", status="done"):
    return dict(id=key, kind=kind, question="Q-" + key, answer="A-" + key,
                status=status, private=["ignored"])


def branch(key, *messages, parent="", anchor="", quote=""):
    return dict(id=key, title="title-" + key, parent=parent, anchor=anchor,
                quote=quote, messages=list(messages))


class LearningContext(unittest.TestCase):
    def setUp(self):
        self.nodes = {
            "root": branch("root", turn("a"), turn("b"), turn("c"), turn("d")),
            "first": branch("first", turn("a1"), turn("later"), turn("old", kind="summary"),
                            parent="root", anchor="a", quote="picked in root"),
            "second": branch("second", turn("a2"), parent="root", anchor="a"),
            "third": branch("third", turn("a3"), parent="root", anchor="a"),
            "deep": branch("deep", turn("aa1"), turn("waiting", status="pending"),
                           turn("failed", status="error"), parent="first", anchor="a1",
                           quote="picked in first"),
        }

    def test_each_ancestor_stops_at_its_own_anchor(self):
        rows = build_context(self.nodes, "deep")
        self.assertEqual([(r["relation"], r["message"], r.get("quote")) for r in rows], [
            ("ancestor", "a", "picked in root"), ("ancestor", "a1", "picked in first"),
            ("current", "aa1", None)])
        self.assertEqual(rows[1]["answer"], "A-a1")
        self.assertEqual(rows[2]["anchor"], "a1")
        self.nodes["deep"]["messages"].clear()
        self.assertEqual(build_context(self.nodes, "deep"), rows[:-1])

    def test_child_index_lists_questions_without_answers_or_nested_branches(self):
        rows = build_context(self.nodes, "root")
        self.assertEqual([r["message"] for r in rows[:4]], list("abcd"))
        self.assertEqual([r["question"] for r in rows[4:]], ["Q-a1", "Q-later", "Q-a2", "Q-a3"])
        for row in rows[4:]:
            self.assertEqual((row["relation"], row["parent"], row["anchor"]), ("child", "root", "a"))
            self.assertNotIn("answer", row)
            self.assertNotIn("quote", row)
        self.assertIn("old", [r["message"] for r in build_context(self.nodes, "first")])

    def test_summary_is_re_rooted_and_excludes_earlier_summaries(self):
        rows = build_context(self.nodes, "first", summary=True)
        self.assertEqual([r["message"] for r in rows], ["a1", "later", "aa1"])
        self.assertEqual((rows[0]["parent"], rows[0]["anchor"]), ("", ""))
        self.assertEqual((rows[-1]["parent"], rows[-1]["anchor"]), ("first", "a1"))
        self.assertEqual([r["relation"] for r in rows], ["current", "current", "descendant"])
        for excluded in ["root", "picked", "second", "third", "private"]:
            self.assertNotIn(excluded, json.dumps(rows))
        self.assertEqual(subtree_size(self.nodes, "first"), 2)
        self.assertEqual(subtree_size(self.nodes, "root"), 5)
        all_rows = build_context(self.nodes, "root", summary=True)
        self.assertEqual([r["answer"] for r in all_rows],
                         ["A-" + k for k in ("a", "b", "c", "d", "a1", "later", "aa1", "a2", "a3")])

    def test_context_is_an_independent_snapshot(self):
        before = deepcopy(self.nodes)
        rows = build_context(self.nodes, "first", summary=True)
        self.assertEqual(before, self.nodes)
        self.nodes["deep"]["messages"][1]["status"] = "done"
        self.nodes["first"]["messages"][0]["answer"] = "changed"
        self.assertEqual([r["answer"] for r in rows], ["A-a1", "A-later", "A-aa1"])
        rows[1]["question"] = "changed"
        self.assertEqual(self.nodes["first"]["messages"][1]["question"], "Q-later")

    def test_empty_incomplete_and_summary_only_nodes_do_not_create_material(self):
        self.nodes["empty"] = branch("empty", turn("pending", status="pending"),
                                     turn("history", kind="summary"), parent="root", anchor="b")
        self.assertEqual(build_context(self.nodes, "empty", summary=True), [])
        self.assertEqual(subtree_size(self.nodes, "empty"), 1)
        self.assertNotIn("empty", json.dumps(build_context(self.nodes, "root")))

    def test_broken_link_never_inherits_later_history(self):
        self.nodes["deep"]["anchor"] = "absent"
        with self.assertRaisesRegex(ValueError, "来源"):
            build_context(self.nodes, "deep")
        self.nodes["root"]["parent"] = "deep"
        for summary in (False, True):
            with self.assertRaisesRegex(ValueError, "循环"):
                build_context(self.nodes, "deep", summary=summary)

    def test_unbounded_by_python_recursion_depth(self):
        nodes = {"start": branch("start", turn("a"))}
        previous = "start"
        for i in range(1500):
            nodes[str(i)] = branch(str(i), turn("a"), parent=previous, anchor="a")
            previous = str(i)
        self.assertEqual(subtree_size(nodes, "start"), 1501)
        self.assertEqual(len(build_context(nodes, "start", summary=True)), 1501)
        self.assertEqual(len(build_context(nodes, previous)), 1501)


if __name__ == "__main__":
    unittest.main()
