"""Local Codex skills are selected by opaque IDs, never by a caller-supplied path."""
from contextlib import contextmanager
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import transport


class Skills(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = str(Path(tmp.name).resolve())
        self.first = dict(enabled=True, name="explain", scope="repo", description="A project skill",
                          path=self.cwd + "/.agents/skills/explain/SKILL.md")
        self.second = dict(self.first, scope="user", path=self.cwd + "/other/SKILL.md",
                           interface={"shortDescription": "A user skill"})
        self.entry = dict(cwd=self.cwd, skills=[self.first, self.second])
        self.calls = []
        conn = patch.object(transport, "_connect", self.connect)
        conn.start()
        self.addCleanup(conn.stop)

    @contextmanager
    def connect(self, timeout, cwd, *, experimental):
        self.assertEqual(str(cwd), self.cwd)
        self.assertTrue(experimental)
        yield self, {}

    def call(self, method, params):
        self.calls.append((method, params))
        if method == "skills/list":
            self.assertEqual(params, {"cwds": [self.cwd], "forceReload": True})
            return {"data": [self.entry]}
        if method == "config/read":
            return {"config": {"mcp_servers": {"connector": {}}}}
        if method == "thread/start":
            self.assertEqual(params["sandbox"], "read-only")
            self.assertEqual(params["approvalPolicy"], "never")
            self.assertEqual(params["config"]["mcp_servers"]["connector"], {"enabled": False})
            self.assertFalse(params["config"]["features"]["plugins"])
            self.assertTrue(params["ephemeral"])
            return dict(thread=dict(id="thread", cwd=self.cwd, status=dict(type="idle"), ephemeral=True),
                        runtimeWorkspaceRoots=params["runtimeWorkspaceRoots"],
                        cwd=self.cwd, sandbox=dict(type="readOnly", networkAccess=False),
                        approvalPolicy="never")
        if method == "mcpServerStatus/list":
            return {"data": []}
        if method == "turn/start":
            return {"turn": {"id": "turn"}}
        self.fail(method)

    def answer(self, *args, **kwargs):
        return "ok"

    def submit(self, keys, *, text_only=False):
        return transport.plan_once(cwd=self.cwd, prompt="question", schema={"type": "object"},
                                   text_only=text_only, model=None, effort="", skills=keys)

    def test_only_supported_enabled_skills_and_opaque_stable_ids(self):
        for bad in (dict(enabled=False), dict(pluginId="plugin"), dict(path="relative"),
                    dict(dependencies={"tools": [{"type": "mcp"}]}), dict(name="a\nb")):
            self.entry["skills"].append(dict(self.first, **bad))
        rows = transport.list_skills(Path(self.cwd))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["description"], "A user skill")
        self.assertNotEqual(rows[0]["id"], rows[1]["id"])
        self.assertEqual(set(rows[0]), {"id", "name", "description", "scope"})
        self.assertNotIn(self.cwd, str(rows))
        self.entry["skills"].reverse()
        self.assertEqual(rows, transport.list_skills(self.cwd)[::-1])

    def test_cwd_mismatch_is_an_error(self):
        self.entry["cwd"] = self.cwd + "/other"
        with self.assertRaisesRegex(RuntimeError, "目录"):
            transport.list_skills(self.cwd)
        with self.assertRaisesRegex(RuntimeError, "绝对目录"):
            transport.list_skills("relative")

    def test_typed_skill_inputs_after_revalidating_in_same_client(self):
        first, second = transport.list_skills(self.cwd)
        self.assertEqual(self.submit([second["id"], first["id"]]), "ok")
        self.assertEqual([m for m, _ in self.calls[-2:]], ["skills/list", "turn/start"])
        payload = self.calls[-1][1]
        self.assertEqual(payload["input"], [
            dict(type="text", text="question"),
            dict(type="skill", name="explain", path=self.second["path"]),
            dict(type="skill", name="explain", path=self.first["path"]),
        ])
        self.assertEqual(payload["sandboxPolicy"], dict(type="readOnly", networkAccess=False))

    def test_text_only_accepts_user_skills_but_not_project_skills(self):
        first, second = transport.list_skills(self.cwd)
        self.assertEqual(transport.list_skills(self.cwd, text_only=True), [second])
        with self.assertRaisesRegex(RuntimeError, "当前目录"):
            self.submit([first["id"]], text_only=True)
        self.assertEqual(self.submit((second["id"],), text_only=True), "ok")
        payload = self.calls[-1][1]
        self.assertEqual(payload["runtimeWorkspaceRoots"], [])
        self.assertEqual(payload["environments"], [])
        self.assertEqual(payload["input"][-1]["path"], self.second["path"])

    def test_rejects_duplicate_unknown_and_stale_ids_before_turn(self):
        selected = transport.list_skills(self.cwd)[0]["id"]
        self.first["enabled"] = False
        for invalid in (None, "id", [dict(path=self.first["path"])], [selected, selected],
                        [self.first["path"]], [selected]):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(RuntimeError, "技能"):
                self.submit(invalid)
        self.assertFalse(any(method == "turn/start" for method, _ in self.calls))
