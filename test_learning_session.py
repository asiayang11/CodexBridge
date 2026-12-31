from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import learning_session


class StandardSession(TestCase):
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
