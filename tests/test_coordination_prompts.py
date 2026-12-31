"""Offline contract and disclosure checks for model-only coordination."""
import json
import unittest

from collaboration import coordination_prompts as prompts


def reply(**fields):
    return json.dumps(dict(dict(reply="请核对", action="chat", fid="", targets=[], note="",
                                title="", description="", criteria="", tasks=[]), **fields))


def payload(mode, space, text="", **options):
    return json.loads(prompts.prompt(mode, space, text, **options).split("\n")[-1])


class PromptTests(unittest.TestCase):
    def setUp(self):
        task = dict(scope="检查兼容性", state="planned", summary="接口待确认", tests="静态分析",
                    risk="未联测", history=["old-private-message"], plan="private-plan",
                    thread="private-thread", files=["private-file"], roots=["/Users/foo/work/web"])
        card = dict(title="需求甲", description="背景甲", criteria="兼容旧版",
                    tasks={"@web": task, "@api": dict(task, state="access_confirmed",
                           summary="访问成功（人工确认）", risk="/Users/foo/work/api 受阻")},
                    accepted=False, verification=None)
        self.space = dict(name="演练", features={"F1": card, "F2": dict(card, title="需求乙")},
                          routes=[dict(label=k, target="@"+k, roots=["/Users/foo/work/"+k],
                                       id="private-id") for k in ("api", "web")],
                          conversations={"main": "private-conversation"})
        self.task = dict(target="@web", scope="展示结果", after=[])
        self.draft = dict(title="空状态", description="列表无数据", criteria="区分加载失败", tasks=[])

    def test_schema_and_mode_restrictions(self):
        for mode, expected in [("summary", ["chat"]), ("refine", ["chat", "draft"]),
                               ("chat", ["chat", "draft", "plan", "run", "revise"])]:
            s = prompts.schema(mode)
            self.assertEqual(s["properties"]["action"]["enum"], expected)
            if mode != "chat":
                self.assertTrue({"fid", "note", "targets"}.isdisjoint(s["properties"]))
            if mode == "summary":
                self.assertEqual(set(s["properties"]), {"reply", "action"})
            for obj in ([s] if mode == "summary" else [s, s["properties"]["tasks"]["items"]]):
                self.assertFalse(obj["additionalProperties"])
                self.assertEqual(set(obj["required"]), set(obj["properties"]))
            self.assertEqual(prompts.parse(mode, reply())["reply"], "请核对")
        raw = reply(action="draft", **self.draft)
        self.assertFalse(prompts.parse("refine", raw)["tasks"])
        with self.assertRaises(ValueError):
            prompts.parse("chat", raw)
        self.draft["tasks"] = [self.task]
        raw = reply(action="draft", **self.draft)
        self.assertEqual(prompts.parse("chat", raw)["tasks"], [self.task])
        with self.assertRaises(ValueError):
            prompts.parse("summary", raw)
        for action in ("plan", "run", "revise"):
            raw = reply(action=action, fid="F1", targets=["@组/repo-a"], note="调整")
            self.assertEqual(prompts.parse("chat", raw)["action"], action)
            for mode in ("refine", "summary"):
                with self.assertRaises(ValueError):
                    prompts.parse(mode, raw)

    def test_compact_schema_replies(self):
        result = prompts.parse("summary", json.dumps(dict(action="chat", reply="回执已到")))
        self.assertEqual(result["targets"], [])
        result = prompts.parse("refine", json.dumps(dict(action="draft", reply="试用草稿", **self.draft)))
        self.assertEqual(result["title"], self.draft["title"])
        self.assertFalse(result["fid"])

    def test_no_implicit_authority_or_ambiguous_responses(self):
        fields = dict(action="run", fid="F1", targets=["@web"])
        for raw in ("null", "{}", "not-json", reply(confirm=True), reply(reply=" "), reply(note="写入"),
                    reply(action="accept"), reply(**fields, approve=True), reply(**fields, title="歧义"),
                    reply().replace('"reply":', '"reply": "隐藏", "reply":'),
                    reply(action="run", fid="F1", targets=[]), reply(**dict(fields, targets=["@web"]*2)),
                    reply(**dict(fields, fid="F0")), reply(**dict(fields, targets=["/tmp/folder"])),
                    reply(**dict(fields, action="revise")),
                    reply(action="revise", fid="F1", targets=["@web", "@api"], note="调整"),
                    reply(action="draft", **dict(self.draft, tasks=[dict(self.task, confirm=True)])),
                    reply(action="draft", **dict(self.draft, tasks=[dict(self.task, after=["@web"])]))):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                prompts.parse("chat", raw)

    def test_summary_is_scoped_and_excludes_private_state(self):
        msg = prompts.prompt("summary", self.space, "", fid="F1", targets=["@api"])
        for leak in ("需求乙", "@web", "private-", "old-private-message", "/Users/foo"):
            self.assertNotIn(leak, msg)
        for fact in ("access_confirmed", "访问成功（人工确认）", "静态分析", "受阻", "兼容旧版"):
            self.assertIn(fact, msg)
        with self.assertRaises(ValueError):
            prompts.prompt("summary", self.space, "", fid="F1", targets=["@missing"])

    def test_chat_exposes_lifecycle_without_archived_work(self):
        previous = self.space["features"]["F1"]
        self.space["features"] = {
            "F1": dict(previous, closed=True, tasks={}, archives=[previous]),
            "F2": dict(previous, closed=False, tasks={}, archives=[previous]),
        }
        cards = payload("chat", self.space, "分析 F2")["features"]
        self.assertTrue(cards["F1"]["closed"])
        self.assertTrue(cards["F2"]["reopened"])
        self.assertEqual(cards["F2"]["tasks"], {})
        self.assertNotIn("接口待确认", str(cards))
        self.assertNotIn("private-thread", str(cards))

    def test_refinement_sends_only_current_draft_and_routes(self):
        self.draft.update(tasks=[dict(self.task, thread="private-thread")], rev="private-rev")
        data = payload("refine", self.space, "请优化", draft=self.draft, guidance="不改接口")
        self.assertNotIn("private-", json.dumps(data))
        self.assertNotIn("features", data)
        self.assertNotIn("/Users/foo", json.dumps(data))
        self.assertEqual(data["guidance"], "不改接口")
        self.assertEqual(data["draft"]["tasks"], [self.task])

    def test_explicit_focus_survives_history_trimming(self):
        self.space["features"]["F1"]["tasks"]["@web"]["summary"] = "证据" * 9000
        self.space["features"] = {f"F{i}": self.space["features"]["F1"] for i in range(1, 150)}
        data = payload("chat", self.space, "追问 F1 的 @web")
        self.assertGreater(data["omitted"], 0)
        self.assertIn("截断", data["features"]["F1"]["tasks"]["@web"]["summary"])
        self.assertNotIn("private-", json.dumps(data))
