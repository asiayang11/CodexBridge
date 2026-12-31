"""Learning status through real stdio with a disposable project and a scripted server."""
from pathlib import Path
import sys
import tempfile
import time
from unittest import TestCase
from unittest.mock import patch

from desktop_api import Dashboard
from learning.status import LearningError, TurnStatus


SERVER = r'''
import json, pathlib, sys, time
def send(**msg):
    print(json.dumps(msg), flush=True)
def read():
    return json.loads(input())
def wait_seen(stage):
    deadline = time.monotonic() + 5
    while not (pathlib.Path(sys.argv[1]) / stage).exists():
        assert time.monotonic() < deadline
        time.sleep(.01)

send(id=read()["id"], result={})
assert read()["method"] == "initialized"
thread = read()
cwd = thread["params"]["cwd"]
send(id=thread["id"], result=dict(cwd=cwd, thread=dict(
    id="thread", cwd=cwd, ephemeral=True, status=dict(type="idle"))))
start = read()
assert start["method"] == "turn/start"
case = sys.argv[2]
if case == "rpc":
    send(id=start["id"], error=dict(code=-32000, message="Service unavailable"))
    sys.exit()
send(id=start["id"], result=dict(turn=dict(id="turn")))
ids = dict(threadId="thread", turnId="turn")
send(method="error", params=dict(ids, turnId="other", willRetry=False, error=dict(message="wrong turn")))
if case == "failed":
    send(method="turn/completed", params=dict(threadId="thread", turn=dict(
        id="turn", status="failed", error=dict(message="Model not found", codexErrorInfo="modelNotFound"))))
    sys.exit()
send(method="item/started", params=dict(ids, item=dict(
    type="reasoning", id="r", content=["private-reasoning"], encryptedContent="private-ciphertext")))
send(method="item/started", params=dict(ids, item=dict(
    type="commandExecution", id="c", command="private-command", status="inProgress")))
wait_seen("command")
send(id="approval", method="item/commandExecution/requestApproval", params=dict(
    ids, command="private-approval", itemId="c", availableDecisions=["decline"]))
assert read() == dict(id="approval", result=dict(decision="decline"))
send(method="error", params=dict(ids, error=dict(message="Reconnecting... 1/5"), willRetry=True))
wait_seen("retry")
send(method="account/rateLimits/updated", params=dict(rateLimits=dict(
    limitId="codex", primary=dict(usedPercent=100, windowDurationMins=300, resetsAt=int(sys.argv[3])))))
send(method="error", params=dict(ids, willRetry=False, error=dict(
    message="You have hit your usage limit.", codexErrorInfo="usageLimitExceeded")))
'''


class LearningStatus(TestCase):
    def test_display_only_public_commentary_and_exhausted_bucket(self):
        updates = []
        status = TurnStatus(updates.append)
        for phase in ("commentary", "final_answer", None):
            status("item/completed", dict(item=dict(type="agentMessage", phase=phase,
                   text="公开说明" if phase == "commentary" else "private-json")))
        self.assertEqual(updates[-1]["commentary"], "公开说明")
        self.assertNotIn("private-", str(updates))
        future = int(time.time()) + 3600
        for key, usage in [("other", 100), ("codex", 98)]:
            status("account/rateLimits/updated", dict(rateLimits=dict(limitId=key,
                   primary=dict(usedPercent=usage, resetsAt=future))))
        with self.assertRaises(LearningError) as exc:
            status("error", dict(error=dict(codexErrorInfo="usageLimitExceeded", message="limited")))
        self.assertNotIn("resetAt", exc.exception.fields)

    def start(self, case):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        project = self.base / "empty"
        project.mkdir()
        self.reset = int(time.time()) + 3600
        command = (sys.executable, "-B", "-c", SERVER, str(self.base), case, str(self.reset))
        server = patch("transport._COMMAND", command)
        server.start()
        self.addCleanup(server.stop)
        self.api = Dashboard(self.base, catalog=lambda: [dict(id="test", name="测试", roots=[str(project)])])
        self.addCleanup(self.api.close)
        book = self.api.handle(dict(op="learningNew", name="状态", question="测试",
                                    project=dict(id="test", root=str(project))))
        self.sid, self.node = book["id"], book["root"]
        self.mid = book["nodes"][self.node]["messages"][0]["id"]

    def wait(self, predicate):
        for _ in range(400):
            book = self.api.handle(dict(op="learningGet", space=self.sid))
            msg = book["nodes"][self.node]["messages"][0]
            progress = book.get("progress", {})
            self.assertNotIn("private-", str(progress))
            if predicate(book, progress.get(self.mid, {}).get("label", "")):
                return book
            if msg["status"] != "pending":
                break
            time.sleep(.01)
        self.fail(f"Expected status missing: {msg}, {progress}")

    def failure(self):
        book = self.wait(lambda b, _: b["nodes"][self.node]["messages"][0]["status"] == "error")
        self.assertNotIn(self.mid, book.get("progress", {}))
        self.assertNotIn("private-", str(book))
        return book["nodes"][self.node]["messages"][0]

    def test_ephemeral_progress_and_terminal_usage_limit(self):
        self.start("events")
        self.wait(lambda _, label: "执行命令" in label)
        (self.base / "command").touch()
        request, = self.wait(lambda b, _: b.get("approvals"))["approvals"]
        saved = self.api.learning.books.read(self.sid)
        self.assertNotIn("progress", saved)
        self.assertNotIn("private-", str(saved))
        self.api.handle(dict(op="learningRespond", space=self.sid, node=self.node, message=self.mid,
                             request=request["id"], choice=0, values={}))
        self.wait(lambda _, label: "重试" in label or "重新连接" in label)
        (self.base / "retry").touch()
        msg = self.failure()
        self.assertIn("You have hit your usage limit.", msg["error"])
        self.assertEqual(msg["errorCode"], "usageLimitExceeded")
        self.assertEqual(msg["resetAt"], self.reset)

    def test_failed_turn_preserves_server_message(self):
        self.start("failed")
        self.assertIn("Model not found", self.failure()["error"])

    def test_start_rpc_preserves_server_message(self):
        self.start("rpc")
        self.assertIn("Service unavailable", self.failure()["error"])
