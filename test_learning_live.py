"""Offline checks for the evidence collected by the optional live test."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from smoke_learning_live import respond, verified


class LearningEvidence(TestCase):
    def test_requires_exact_execution_success_in_the_new_project(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            argv = ["bytedcli", "cloud-docs", "get", "abc"]
            item = dict(type="commandExecution", command="/bin/bash -lc 'bytedcli cloud-docs get abc'",
                        cwd=tmp, exitCode=0, status="completed", aggregatedOutput="source text")
            self.assertTrue(verified(item, argv, "source", root))
            for change in (dict(command="echo bytedcli cloud-docs get abc"),
                           dict(command="bytedcli cloud-docs get other"), dict(cwd="/"),
                           dict(status="declined"), dict(exitCode=1), dict(aggregatedOutput=None),
                           dict(type="agentMessage")):
                self.assertFalse(verified(dict(item, **change), argv, "source", root))
            self.assertFalse(verified(item, argv, "", root))

    def test_noninteractive_input_never_confirms(self):
        api = Mock()
        request = dict(params=dict(command="placeholder"), method="item/commandExecution/requestApproval",
                       choices=["accept", "cancel"])
        with patch("sys.stdin.isatty", return_value=False), patch("builtins.print"), \
                self.assertRaisesRegex(RuntimeError, "未授权"):
            respond(api, request)
        api.handle.assert_not_called()
