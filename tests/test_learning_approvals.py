from concurrent.futures import ThreadPoolExecutor
from time import sleep
from unittest import TestCase

from learning.approvals import Approvals


class ApprovalTest(TestCase):
    def setUp(self):
        self.broker = Approvals()
        self.pool = ThreadPoolExecutor(2)
        self.addCleanup(self.pool.shutdown)
        self.addCleanup(self.broker.close)

    def start(self, method, params, node="n"):
        task = self.pool.submit(self.broker.ask, "s", node, "m", method, params, 5)
        for _ in range(200):
            for req in self.broker.pending("s"):
                if req["node"] == node:
                    return task, req
            sleep(.005)
        self.fail("missing approval")

    def test_choices_belong_to_one_specific_request(self):
        amendment = {"acceptWithExecpolicyAmendment": {"execpolicy_amendment": ["pwd"]}}
        task, req = self.start("item/commandExecution/requestApproval",
                               dict(command="pwd", availableDecisions=["decline", amendment]))
        other, second = self.start("item/fileChange/requestApproval", {}, "b")
        self.assertEqual(self.broker.pending("different"), [])
        self.assertEqual(req["choices"], ["decline", amendment])
        for node, choice in (("b", 1), ("n", -1), ("n", True), ("n", 2)):
            with self.assertRaises(ValueError):
                self.broker.respond("s", node, "m", req["id"], choice, {})
        req["choices"][1].clear()
        self.broker.respond("s", "n", "m", req["id"], 1, {})
        self.assertEqual(task.result(), dict(decision=amendment))
        with self.assertRaises(ValueError):
            self.broker.respond("s", "n", "m", req["id"], 0, {})
        self.assertFalse(other.done())
        self.broker.respond("s", "b", "m", second["id"], 2, {})
        self.assertEqual(other.result(), dict(decision="decline"))

    def test_cannot_expand_permissions(self):
        task, req = self.start("item/permissions/requestApproval",
                               dict(permissions=dict(network={"enabled": True}, fileSystem=None)))
        self.broker.respond("s", "n", "m", req["id"], 0, {"fileSystem": {"write": ["/"]}})
        self.assertEqual(task.result(), dict(permissions=dict(network={"enabled": True}), scope="turn"))

    def test_input_and_elicitation(self):
        task, req = self.start("item/tool/requestUserInput", dict(questions=[dict(id="title")]))
        with self.assertRaises(ValueError):
            self.broker.respond("s", "n", "m", req["id"], 0, {})
        self.broker.respond("s", "n", "m", req["id"], 0, {"title": "test"})
        self.assertEqual(task.result(), dict(answers={"title": {"answers": ["test"]}}))
        task, req = self.start("mcpServer/elicitation/request", dict(mode="form"))
        self.broker.respond("s", "n", "m", req["id"], 0, {"ok": True})
        self.assertEqual(task.result(), dict(action="accept", content={"ok": True}, _meta=None))

    def test_timeout_shutdown_unknown_never_authorize(self):
        with self.assertRaises(ValueError):
            self.broker.ask("s", "n", "m", "unknown", {})
        with self.assertRaises(ValueError):
            self.broker.ask("s", "n", "m", "item/fileChange/requestApproval", {}, timeout=0)
        task, _ = self.start("item/fileChange/requestApproval", {})
        self.broker.close()
        with self.assertRaises(ValueError):
            task.result()
        self.assertFalse(self.broker.pending("s"))
