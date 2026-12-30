import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import learning_model


class LearningModel(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cwd = Path(folder.name).resolve()
        self.project = self.cwd / "empty"
        self.project.mkdir()
        self.calls = []

    def fake(self, **kwargs):
        self.calls.append(kwargs)
        kwargs["on_model"]("chosen")
        kwargs["on_model"]("actual")
        return json.dumps({"answer": "学习笔记"})

    def ask(self, project=None, summary=False, history="来源"):
        return learning_model.answer_question(cwd=self.cwd, resolve_project=(lambda: project) if project else None,
                                              records=[{"answer": history}],
                                              question="只总结例子" if summary else "继续", summary=summary)

    def test_project_is_used_only_for_explicitly_linked_questions(self):
        with patch("transport.plan_once", self.fake):
            self.assertEqual(self.ask(), ("学习笔记", "actual"))
            self.ask(self.project)
            self.ask(self.project, summary=True)
        self.assertEqual([(r["text_only"], r["cwd"]) for r in self.calls],
                         [(True, str(self.cwd)), (False, str(self.project)), (True, str(self.cwd))])
        self.assertIn("只总结例子", self.calls[2]["prompt"])

    def test_oversized_answer_includes_first_middle_and_last(self):
        history = "开头" + "一" * 49000 + "中间" + "二" * 49000 + "末尾"
        with patch("transport.plan_once", self.fake):
            self.ask(self.project, history=history)
        self.assertEqual(len(self.calls), 4)
        for c, marker in zip(self.calls, ["开头", "中间", "末尾"]):
            self.assertIn(marker, c["prompt"])
            self.assertTrue(c["text_only"])
        self.assertIn("继续", self.calls[-1]["prompt"])
        self.assertEqual(self.calls[-1]["prompt"].count("学习笔记"), 4)

    def test_invalid_answer(self):
        for invalid in ("not json", "[]", '{"answer":""}', '{"answer":42}'):
            with patch("transport.plan_once", return_value=invalid), self.assertRaisesRegex(ValueError, "格式"):
                self.ask()
