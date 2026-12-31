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
