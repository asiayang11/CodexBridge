"""Offline checks for the evidence collected by the optional live test."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

import transport
from smoke_learning_live import check_interrupt, respond, verified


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

    def test_local_stop_without_matching_rpc_success_is_insufficient(self):
        def handle(request):
            if request["op"] == "learningNew":
                transport._Client.call(None, "turn/start", {"threadId": "thread"})
                return dict(id="space", root="node", nodes={"node": dict(messages=[dict(id="message")])})
            self.assertEqual(request, dict(op="learningStop", space="space", node="node", message="message"))
            transport._Client.call(None, "turn/interrupt", params)
            return dict(status="stopped")

        correct = dict(threadId="thread", turnId="turn")
        for params, reply in [(dict(correct, threadId="other"), {}), (dict(correct, turnId="stale"), {}),
                              (correct, None)]:
            receipt = Event()
            with self.subTest(params=params, reply=reply), \
                 patch.object(transport._Client, "call", side_effect=[dict(turn=dict(id="turn")), reply]), \
                 patch("smoke_learning_live.Event", side_effect=[Event(), receipt]), \
                 patch.object(receipt, "wait", side_effect=lambda _: receipt.is_set()), \
                 self.assertRaisesRegex(RuntimeError, "turn/interrupt"):
                check_interrupt(Mock(handle=handle), {}, Mock())
