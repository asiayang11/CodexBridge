"""No model, real user workspace or saved session required."""
import json
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from collaboration import planning_models as models
import transport


class PlanningModelsTests(unittest.TestCase):
    def test_five_isolated_turns_and_tool_boundaries(self):
        replies = {
            "profile": dict(role="后端", interfaces=["提供搜索"], evidence=["router.py:2 注册搜索"]),
            "select": dict(candidates=[dict(target="@api", reason="实现搜索")], questions=[]),
            "investigate": dict(role="modify", scope="搜索", plan="扩展响应", evidence=["router.py:2"],
                                interfaces=["搜索"], related=["@web"], tests=["校验空结果"], questions=[]),
            "merge": dict(tasks=[dict(target="@api", scope="扩展响应", after=[])],
                          contracts=[dict(name="搜索", provider="@api", consumers=["@web"],
                               fields=[dict(name="items", type="array", meaning="结果")],
                               behavior="可为空", compatibility="保留旧字段", example="[]", acceptance="空列表")],
                          questions=[]),
            "check": dict(agreed=True, reason="前端读取列表", evidence=["search.js:3"], questions=[]),
        }
        for stage, reply in replies.items():
            with self.subTest(stage=stage):
                text_only = stage in ("select", "merge")
                cwd = "/empty" if text_only else "/project"
                roots = [] if text_only else [cwd]
                client = Mock()
                client.call.side_effect = [
                    dict(config=dict(mcp_servers={"external": {}})),
                    dict(cwd=cwd, thread=dict(id="temp", cwd=cwd, status=dict(type="idle"), ephemeral=True),
                         approvalPolicy="never", sandbox=dict(type="readOnly", networkAccess=False),
                         runtimeWorkspaceRoots=roots, model="selected"),
                    dict(data=[]), dict(turn=dict(id="turn")),
                ]
                client.answer.return_value = json.dumps(reply)
                used = []
                with patch.object(transport, "_connect", return_value=nullcontext((client, {}))), \
                        patch.object(transport, "_selection", return_value=("selected", "high")) as select:
                    result = models.ask(stage, dict(background=[{"target": "@web"}]), cwd=cwd,
                                        model="selected", effort="high", on_model=used.append, on_effort=used.append)
                self.assertEqual(result, reply)
                self.assertEqual(used, ["selected", "high"])
                select.assert_called_once_with(client, "selected", "high", False)
                calls = [c.args for c in client.call.call_args_list]
                self.assertEqual([k for k, _ in calls],
                                 ["config/read", "thread/start", "mcpServerStatus/list", "turn/start"])
                start, turn = calls[1][1], calls[3][1]
                self.assertTrue(start["ephemeral"])
                self.assertEqual(start["runtimeWorkspaceRoots"], roots)
                self.assertEqual(start["config"]["mcp_servers"]["external"]["enabled"], False)
                self.assertEqual(start["config"]["features"].get("shell_tool"), False if text_only else None)
                self.assertEqual(turn["sandboxPolicy"], dict(type="readOnly", networkAccess=False))
                self.assertEqual(turn["approvalPolicy"], "never")
                self.assertEqual(set(turn["outputSchema"]["required"]), reply.keys())
                self.assertFalse(turn["outputSchema"]["additionalProperties"])
                self.assertIn("@web", turn["input"][0]["text"])
                self.assertNotIn(cwd, turn["input"][0]["text"])
                self.assertIs(client.answer.call_args.kwargs["text_only"], text_only)

    def test_invalid_binding_stops_before_prompt(self):
        for temporary, roots in ((False, ["/project"]), (True, ["/project", "/other"])):
            client = Mock()
            client.call.side_effect = [
                dict(config={}),
                dict(cwd="/project", thread=dict(id="id", cwd="/project", ephemeral=temporary),
                     runtimeWorkspaceRoots=roots),
            ]
            with patch.object(transport, "_connect", return_value=nullcontext((client, {}))), \
                    self.assertRaisesRegex(RuntimeError, "工作区绑定"):
                models.ask("profile", {}, cwd="/project", model=None, effort="")
            self.assertEqual(client.call.call_count, 2)
            client.answer.assert_not_called()

    def test_reject_bad_replies(self):
        valid = dict(agreed=True, reason="测试", evidence=[], questions=[])
        for raw in ["{}", "{", '{"agreed":false,' + json.dumps(valid)[1:], "z"*120001,
                    json.dumps(dict(valid, agreed="true")), json.dumps(dict(valid, agreed=1)),
                    json.dumps(dict(valid, operation="run")), json.dumps(dict(valid, evidence=[{}])),
                    json.dumps(dict(valid, reason="含\x00字符"))]:
            with patch.object(transport, "plan_once", return_value=raw), self.assertRaises(ValueError):
                models.ask("check", {}, cwd="/project", model="", effort="")
        with self.assertRaises(ValueError):
            models.validate("investigate", dict(role="write", scope="", plan="", evidence=[], interfaces=[],
                                                related=[], tests=[], questions=[]))
        with patch.object(transport, "plan_once") as run, self.assertRaises(ValueError):
            models.ask("execute", {}, cwd="/project", model="", effort="")
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
