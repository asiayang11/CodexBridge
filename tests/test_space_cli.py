"""CLI and desktop share a temporary board. No model calls."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from desktop_api import Dashboard
import space_cli


class SpaceCliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = self.base / "repo"
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=test", "-c", "user.email=dev@local",
                        "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
                        "commit", "--allow-empty", "-qm", "fixture"], check=True)
        self.catalog = lambda: [dict(id="web-id", name="web", roots=[str(self.repo)])]
        self.calls = []
        self.api = Dashboard(self.base, executor=self.fake, catalog=self.catalog)
        self.addCleanup(self.api.close)
        self.sid = self.api.handle(dict(op="spaceNew", name="演练",
                                         links=[dict(id="web-id", roots=[str(self.repo)])]))["space"]

    def fake(self, **kw):
        self.calls.append(kw)
        kw["on_bound"](kw["thread_id"] or "thread")
        return json.dumps(dict(status="passed" if kw["write"] else "planned",
                               summary="ok", tests="fixture check", risk=""))

    def cli(self, *args):
        buf = StringIO()
        with redirect_stdout(buf):
            code = space_cli.main(list(args), base=self.base, executor=self.fake, catalog=self.catalog)
        self.assertEqual(code, 0)
        return json.loads(buf.getvalue())

    def test_shared_state_preview_dispatch_and_accept(self):
        self.assertEqual(self.cli("catalog")["catalog"], self.catalog())
        self.assertEqual(self.cli("spaces")["spaces"][0]["id"], self.sid)
        space = ["--space", "演练"]
        fid = self.cli("new", "发布", "--criteria", "回归", *space)["fid"]
        self.cli("add", fid, "@web", "测试", *space)
        self.assertFalse(self.cli("plan", fid, "@web", *space)["sent"])
        self.assertEqual(self.cli("list", *space)["features"][fid]["tasks"]["@web"]["state"], "todo")
        self.assertFalse(self.calls)
        self.cli("plan", fid, "@web", *space, "--send")
        self.assertEqual(self.cli("show", fid, "@web", *space)["feature"]["tasks"]["@web"]["state"], "planned")
        self.cli("run", fid, "@web", *space, "--send")
        self.cli("revise", fid, "@web", "只改此项目", *space, "--send")
        self.assertEqual([c["write"] for c in self.calls], [False, True, True])
        self.assertEqual(self.calls[-1]["thread_id"], "thread")
        self.assertIn("只改此项目", self.calls[-1]["prompt"])
        self.cli("refresh", *space)
        self.cli("verify", fid, "pass", "实际验证", *space)
        self.cli("accept", fid, *space, "--confirm")
        self.assertTrue(self.api.handle(dict(op="list", space=self.sid))["features"][fid]["accepted"])

    def test_close_reopen_requires_new_assignment_and_plan(self):
        space = ["--space", self.sid]
        fid = self.cli("new", "发布", "--criteria", "回归", *space)["fid"]
        self.cli("add", fid, "@web", "旧项目范围", *space)
        self.cli("plan", fid, "@web", *space, "--send")
        for op in ("close", "reopen"):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                self.cli(op, fid, *space)
        closed = self.cli("close", fid, *space, "--confirm")["feature"]
        self.assertTrue(closed["closed"])
        self.assertFalse(closed["tasks"])
        self.assertTrue(self.api.saved_feature(self.sid, fid)["archives"])
        for op in ("plan", "run"):
            with self.assertRaisesRegex(ValueError, "已关闭"):
                self.cli(op, fid, "@web", *space)

        opened = self.cli("reopen", fid, *space, "--confirm")["feature"]
        self.assertFalse(opened.get("closed"))
        self.assertFalse(opened["tasks"])
        self.cli("add", fid, "@web", "新项目范围", *space)
        scoped = self.cli("show", fid, "@web", *space)["feature"]
        self.assertNotIn("archives", scoped)
        self.assertEqual(scoped["tasks"]["@web"]["state"], "todo")
        self.assertIn("旧项目范围", str(self.cli("show", fid, *space)["feature"]["archives"]))
        for flags in ([], ["--send"]):
            with self.assertRaises(ValueError):
                self.cli("run", fid, "@web", *space, *flags)
        preview = self.cli("plan", fid, "@web", *space)["prompts"]["@web"]
        self.assertIn("新项目范围", preview)
        self.assertNotIn("旧项目范围", preview)
        self.assertEqual(len(self.calls), 1)

    def test_close_between_completion_and_cli_readback(self):
        space = ["--space", self.sid]
        fid = self.cli("new", "发布", "--criteria", "回归", *space)["fid"]
        self.cli("add", fid, "@web", "旧项目范围", *space)
        shutdown = self.api.close

        def finish_and_close(wait):
            shutdown(wait=wait)
            self.cli("close", fid, *space, "--confirm")

        req = space_cli.parse(["plan", fid, "@web", *space, "--send"])
        with patch.object(self.api, "close", finish_and_close), self.assertRaisesRegex(ValueError, "最新回执"):
            space_cli.request(self.api, req)

    def test_confirm_access_is_local_and_never_an_implementation_plan(self):
        space = ["--space", self.sid]
        fid = self.cli("new", "只读核查", "--criteria", "文件名", *space)["fid"]
        self.cli("add", fid, "@web", "核查", *space)
        confirm = ["confirm-access", fid, "@web", *space, "--evidence", "已核对 Git 目录", "--confirm"]
        with self.assertRaises(ValueError):
            self.cli(*confirm)
        def blocked(**kw):
            kw["on_bound"]("thread")
            raise RuntimeError("fixture blocked")
        api = Dashboard(self.base, executor=blocked, catalog=self.catalog)
        before = space_cli.request(api, space_cli.parse(["plan", fid, "@web", *space, "--send"]))["tasks"]["@web"]
        self.assertEqual(before["state"], "blocked")
        catalog = self.catalog
        self.catalog = lambda: self.fail("must not contact project catalog")
        with self.assertRaises(ValueError):
            self.cli(*confirm[:-2], " ", "--confirm")
        self.cli(*confirm)
        after = self.cli("show", fid, "@web", *space)["feature"]["tasks"]["@web"]
        self.assertEqual(after["state"], "access_confirmed")
        self.assertEqual(after["thread"], before["thread"])
        self.assertEqual(after["history"][:-1], before["history"])
        self.assertFalse(after["plan"])
        self.assertIn("人工确认", after["summary"])
        self.catalog = catalog
        for args in [["run", fid, "@web", "--send"], ["verify", fid, "pass", "test"],
                     ["accept", fid, "--confirm"]]:
            with self.assertRaises(ValueError):
                self.cli(*args, *space)
        self.assertFalse(self.calls)
        self.cli("plan", fid, "@web", *space, "--send")
        self.assertEqual(self.calls[0]["thread_id"], "thread")

    def test_ambiguous_space_and_explicit_controls(self):
        self.api.handle(dict(op="spaceNew", name="演练", links=[]))
        with self.assertRaisesRegex(ValueError, "重名"):
            self.cli("list", "--space", "演练")
        self.assertEqual(self.cli("list", "--space", self.sid)["space"], self.sid)
        for args in (["list"], ["accept", "F1", "--space", self.sid], ["run", "F1", "--space", self.sid, "--send"]):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                self.cli(*args)
        self.assertFalse(self.calls)
