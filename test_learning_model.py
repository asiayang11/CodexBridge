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

    def test_native_policy_on_all_turns(self):
        with patch("learning_session.ask", self.fake):
            self.assertEqual(self.ask(), ("学习笔记", "actual"))
            self.ask(self.project)
            self.ask(self.project, summary=True)
        self.assertEqual([r["cwd"] for r in self.calls], [str(self.cwd), str(self.project), str(self.project)])
        for r in self.calls:
            self.assertNotIn("text_only", r)
            self.assertNotIn("不联网", r["prompt"])
            self.assertNotIn("禁止调用工具", r["prompt"])
        self.assertIn("只总结例子", self.calls[2]["prompt"])

    def test_oversized_answer_includes_first_middle_and_last(self):
        history = "开头" + "一" * 49000 + "中间" + "二" * 49000 + "末尾"
        with patch("learning_session.ask", self.fake):
            self.ask(self.project, history=history)
        self.assertEqual(len(self.calls), 4)
        for c, marker in zip(self.calls, ["开头", "中间", "末尾"]):
            self.assertIn(marker, c["prompt"])
            self.assertEqual(c["cwd"], str(self.cwd))
        self.assertIn("继续", self.calls[-1]["prompt"])
        self.assertEqual(self.calls[-1]["prompt"].count("学习笔记"), 4)

    def test_user_model_on_all_turns_and_skills_only_on_final_answer(self):
        options = dict(model="chosen", effort="high", skills=[dict(id="x", name="explain")])
        with patch("learning_session.ask", self.fake):
            for summary in (True, False):
                self.calls.clear()
                result = learning_model.answer_question(cwd=self.cwd, resolve_project=None,
                    records=[{"answer": "开头" + "x" * 49000}], question="讲清楚", summary=summary, options=options)
                self.assertEqual(result[1], "actual")
                self.assertEqual(len(self.calls), 3)
                self.assertTrue(all(c["effort"] == "high" and c["model"] == "chosen" for c in self.calls))
                self.assertTrue(all("skills" not in c for c in self.calls[:-1]))
                self.assertEqual(self.calls[-1]["skills"], ["x"])

    def test_title_is_requested_with_the_answer_only(self):
        with patch("learning_session.ask", return_value='{"title":"向量更新","answer":"正文"}') as ask:
            result = learning_model.answer_question(cwd=self.cwd, resolve_project=None, records=[],
                question="为什么向量会变？", summary=False, want_title=True)
            self.assertEqual(result, ("正文", "", "向量更新"))
            self.assertEqual(ask.call_count, 1)
            self.assertEqual(set(ask.call_args.kwargs["schema"]["required"]), {"title", "answer"})
        with patch("learning_session.ask", self.fake):
            self.ask(summary=True)
            self.assertNotIn("title", self.calls[-1]["schema"]["properties"])

    def test_invalid_answer(self):
        for invalid in ("not json", "[]", '{"answer":""}', '{"answer":42}'):
            with patch("learning_session.ask", return_value=invalid), self.assertRaisesRegex(ValueError, "格式"):
                self.ask()
