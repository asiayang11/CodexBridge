"""The bundled lesson must load from scratch without any existing project or thread."""
import json
from pathlib import Path
import unittest


class LearningExample(unittest.TestCase):
    def test_onlineps_lesson(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "onlineps.json"
        lesson = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(set(lesson), {"name", "nodes"})
        self.assertIn("OnlinePS", lesson["name"])
        nodes = lesson["nodes"]
        self.assertEqual(nodes[0]["title"], "主线")
        self.assertEqual([q[0] for q, _ in nodes[0]["turns"]], list("ABCD"))

        depths, main_anchors = [0], []
        for i, node in enumerate(nodes):
            with self.subTest(node=i):
                fields = {"title", "turns"}
                if i:
                    fields.update({"parent", "anchor"})
                    parent, anchor = node["parent"], node["anchor"]
                    self.assertIs(type(parent), int)
                    self.assertIs(type(anchor), int)
                    self.assertIn(parent, range(i))
                    self.assertIn(anchor, range(len(nodes[parent]["turns"])))
                    depths.append(depths[parent] + 1)
                    if parent == 0:
                        main_anchors.append(anchor)
                self.assertEqual(set(node), fields)
                self.assertTrue(node["title"].strip())
                self.assertTrue(node["turns"])
                for question, answer in node["turns"]:
                    self.assertTrue(question.strip())
                    self.assertTrue(answer.strip())
                    self.assertNotIn("/Users/", question + answer)

        # Exercise sibling branches at one answer and summaries below the first level.
        self.assertGreaterEqual(main_anchors.count(0), 2)
        self.assertSetEqual(set(main_anchors), set(range(4)))
        self.assertGreaterEqual(max(depths), 3)
