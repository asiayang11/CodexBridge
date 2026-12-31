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
        self.fail(method)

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
