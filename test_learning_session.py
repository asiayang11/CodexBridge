from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import learning_session
import transport


class StandardSession(TestCase):
    def test_shared_skill_ids_but_distinct_policies_and_revalidation(self):
        with TemporaryDirectory() as tmp, patch("transport._connect") as connect:
            cwd = str(Path(tmp).resolve())
            client = Mock()
            connect.return_value.__enter__.return_value = (client, {})
            repo = dict(enabled=True, name="same", path="/repo/SKILL.md", scope="repo")
            plugin = dict(repo, path="plugin:demo", pluginId="demo", dependencies={"tools": ["demo"]})
            listing = dict(data=[dict(cwd=cwd, skills=[repo, plugin])])
            client.call.return_value = listing
            project, = transport.list_skills(cwd)
            shared, extra = learning_session.list_skills(cwd)
            self.assertEqual(project, shared)
            self.assertEqual(extra["scope"], "plugin")
            self.assertNotIn("path", extra)
            self.assertNotEqual(extra["id"], shared["id"])

            plugin["enabled"] = False
            client.call.side_effect = [
                dict(cwd=cwd, thread=dict(id="new", cwd=cwd, status={"type":"idle"}, ephemeral=True)),
                listing,
            ]
            with self.assertRaisesRegex(RuntimeError, "技能已停用"):
                learning_session.ask(cwd=cwd, prompt="Q", schema={}, model=None, effort="",
                                     on_model=Mock(), interactive=Mock(), skills=[extra["id"]])
            self.assertEqual(client.call.call_args.args[0], "skills/list")

    def test_policy_is_inherited_and_plugin_is_passed_by_catalog_id(self):
        with TemporaryDirectory() as tmp:
            cwd = str(Path(tmp).resolve())
            client = Mock()
            skill = dict(name="explain", enabled=True, path="/example/SKILL.md", pluginId="test",
                         dependencies={"tools": ["demo"]})
            listing = dict(data=[dict(cwd=cwd, skills=[skill, dict(skill, name="disabled", enabled=False)])])
            client.call.side_effect = [listing, dict(cwd=cwd, model="default", thread=dict(
                id="new", cwd=cwd, status={"type":"idle"}, ephemeral=True)), listing, dict(turn=dict(id="one"))]

            @contextmanager
            def connect(*args, **kwargs):
                yield client, {}

            with patch("transport._connect", connect):
                choices = learning_session.list_skills(cwd)
                self.assertEqual([x["name"] for x in choices], ["explain"])
                self.assertNotIn("path", choices[0])
                callback = Mock()
                learning_session.ask(cwd=cwd, prompt="Q", schema={}, model=None, effort="",
                                     on_model=Mock(), interactive=callback, skills=[choices[0]["id"]])
                self.assertIs(client.interactive, callback)
                self.assertEqual(client.call.call_args_list[1].args,
                                 ("thread/start",dict(cwd=cwd, ephemeral=True)))
                request = client.call.call_args.args[1]
                self.assertEqual(set(request), {"threadId","input","outputSchema"})
                self.assertEqual(request["input"][1], dict(type="skill", name="explain",path=skill["path"]))


class InteractiveProtocol(TestCase):
    """Exercise Dashboard through real stdio with an isolated, scripted server."""

    def test_decisions_round_trip_even_before_turn_start_returns(self):
        import sys
        import time
        from desktop_api import Dashboard

        # Server IDs can overlap client RPC IDs. Requests before and after the
        # turn/start reply must each reach the UI once with the original choices.
        server = r'''
import json
def reply(**msg):
    print(json.dumps(msg), flush=True)
def read():
    return json.loads(input())
init = read()
reply(id=init["id"], result={"userAgent":"local-test"})
assert read()["method"] == "initialized"
thread = read()
cwd = thread["params"]["cwd"]
assert thread["params"] == dict(cwd=cwd, ephemeral=True)
reply(id=thread["id"], result=dict(model="test-model", cwd=cwd,
      thread=dict(id="test", status=dict(type="idle"), ephemeral=True, cwd=cwd)))
turn = read()
assert turn["method"] == "turn/start"
assert set(turn["params"]) == {"threadId", "input", "outputSchema"}
params = dict(threadId="test", turnId="one", itemId="command", cwd=cwd,
              command="synthetic-only", availableDecisions=["cancel","accept"])
reply(id=turn["id"], method="item/commandExecution/requestApproval", params=params)
assert read() == dict(id=turn["id"], result=dict(decision="accept"))
reply(id=turn["id"], result=dict(turn=dict(id="one")))
params = dict(threadId="test", turnId="one", itemId="permissions", cwd=cwd,
              permissions=dict(network=dict(enabled=True)))
reply(id="next", method="item/permissions/requestApproval", params=params)
assert read() == dict(id="next", result=dict(permissions={}, scope="turn"))
answer = dict(type="agentMessage", text=json.dumps(dict(answer="confirmed")))
reply(method="turn/completed", params=dict(threadId="test",
      turn=dict(id="one",status="completed",items=[answer])))
'''
        with TemporaryDirectory() as tmp, patch("transport._COMMAND", (sys.executable, "-B", "-c", server)):
            api = Dashboard(Path(tmp))
            try:
                book = api.handle(dict(op="learningNew", name="审批", question="ping"))
                seen = []
                for _ in range(500):
                    data = api.handle(dict(op="learningGet", space=book["id"]))
                    msg = data["nodes"][book["root"]]["messages"][0]
                    if msg["status"] != "pending":
                        break
                    if data.get("approvals"):
                        req, = data["approvals"]
                        self.assertNotIn(req["id"], seen)
                        self.assertEqual((req["node"], req["message"]), (book["root"], msg["id"]))
                        choice = "accept" if not seen else "decline"
                        seen.append(req["id"])
                        api.handle(dict(op="learningRespond", space=book["id"], node=book["root"],
                                        message=msg["id"], request=req["id"],
                                        choice=req["choices"].index(choice), values={}))
                    time.sleep(.01)
                self.assertEqual(len(seen), 2)
                self.assertEqual(msg["status"], "done", msg)
                self.assertEqual(msg["answer"], "confirmed")
                self.assertNotIn("synthetic-only", str(data))
            finally:
                api.close()

    def test_stop_sends_native_interrupt_during_silence_or_approval(self):
        import sys
        import time
        from desktop_api import Dashboard

        server = r'''
import json, pathlib, sys
def reply(**msg):
    print(json.dumps(msg), flush=True)
def read():
    return json.loads(input())
reply(id=read()["id"], result={})
assert read()["method"] == "initialized"
thread = read()
cwd = thread["params"]["cwd"]
reply(id=thread["id"], result=dict(cwd=cwd, thread=dict(
    id="only-thread", status=dict(type="idle"), ephemeral=True, cwd=cwd)))
turn = read()
reply(id=turn["id"], result=dict(turn=dict(id="only-turn")))
if sys.argv[2] == "approval":
    reply(id=55, method="item/commandExecution/requestApproval",
          params=dict(command="synthetic-only",availableDecisions=["accept"]))
flag = pathlib.Path(sys.argv[1])
flag.write_text("ready")
stop = read()
assert stop["method"] == "turn/interrupt"
assert stop["params"] == dict(threadId="only-thread", turnId="only-turn")
flag.write_text("interrupted")
reply(id=stop["id"], result={})
'''
        for case in ("silent", "approval"):
            with self.subTest(case), TemporaryDirectory() as tmp:
                flag = Path(tmp) / "flag"
                api = Dashboard(Path(tmp))
                with patch("transport._COMMAND", (sys.executable, "-B", "-c", server, str(flag), case)):
                    try:
                        book = api.handle(dict(op="learningNew", name="停止", question="test"))
                        sid, nid = book["id"], book["root"]
                        for _ in range(300):
                            live = api.handle(dict(op="learningGet", space=sid))
                            if flag.exists() and (case == "silent" or live.get("approvals")):
                                break
                            time.sleep(.01)
                        self.assertTrue(flag.exists())
                        mid = live["nodes"][nid]["messages"][-1]["id"]
                        api.handle(dict(op="learningStop", space=sid, node=nid, message=mid))
                        if case == "approval":
                            with self.assertRaises(ValueError):
                                api.handle(dict(op="learningRespond", space=sid, node=nid, message=mid,
                                                request=live["approvals"][0]["id"], choice=0, values={}))
                    finally:
                        api.close()
                self.assertEqual(flag.read_text(), "interrupted")
                saved = api.learning.books.read(sid)["nodes"][nid]["messages"][-1]
                self.assertEqual((saved["status"], saved["answer"]), ("stopped", ""))
