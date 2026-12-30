"""Opt-in live Codex check. Creates an empty project in a disposable project catalog.

The project service uses a fresh CODEX_HOME. Only read-only, ephemeral model turns
use the signed-in CLI. No existing project, chat or notebook is used.
"""
from pathlib import Path
import tempfile
import time
import uuid

from desktop_api import Dashboard
import transport


def run():
    with tempfile.TemporaryDirectory(prefix="learning-live-") as folder:
        base = Path(folder).resolve()
        empty, home = base / "onlineps-empty", base / "catalog"
        empty.mkdir()
        home.mkdir()
        catalog_command = ("/usr/bin/env", "CODEX_HOME=" + str(home), *transport._COMMAND)

        def catalog_call(method, params):
            # This smoke test runs serially. A model call must never run with a test identity.
            from unittest.mock import patch
            with patch.object(transport, "_COMMAND", catalog_command):
                with transport._connect(20, str(empty), experimental=True) as (client, _):
                    return client.call(method, params)

        def catalog():
            return [dict(id=r["id"], name=r["name"], roots=[p["path"] for p in r["roots"]])
                    for r in catalog_call("project/list", {"limit": 100})["data"]]

        assert not catalog()
        project = catalog_call("project/create", dict(name="OnlinePS 全新空项目", roots=[dict(path=str(empty))],
                                                       idempotencyKey=str(uuid.uuid4())))["project"]
        assert catalog()[0]["id"] == project["id"] and not list(empty.iterdir())
        print("PASS · created empty Codex project", project["id"], flush=True)
        api = Dashboard(base, catalog=catalog)

        def wait(book, node=None):
            started = time.monotonic()
            while time.monotonic() - started < 600:
                live = api.handle(dict(op="learningGet", space=book["id"]))
                last = live["nodes"][node or book["active"]]["messages"][-1]
                if last["status"] == "done":
                    print("PASS ·", last["kind"], last["model"], last["answer"][:350], flush=True)
                    return last
                if last["status"] == "error":
                    raise RuntimeError(last["error"])
                time.sleep(1)
            raise RuntimeError("学习问答等待超时")

        try:
            book = api.handle(dict(op="learningNew", name="OnlinePS 测试",
                                   project=dict(id=project["id"], root=str(empty)),
                                   question="只读确认当前目录是否为空。再用一句话解释 FID 与 Embedding 的关系，示例编号为 K71。"))
            first = wait(book)
            assert "空" in first["answer"] and "FID" in first["answer"]
            branch = api.handle(dict(op="learningFork", space=book["id"], node=book["root"],
                                     anchor=first["id"], quote="FID",
                                     question="沿用上一问的示例编号，先写出编号，再用一句话说明同一视频的向量为什么会变。"))
            second = wait(branch)
            assert "K71" in second["answer"]
            sample = api.handle(dict(op="learningExample"))
            fid = list(sample["nodes"])[1]
            summary = wait(api.handle(dict(op="learningSummary", space=sample["id"], node=fid)), fid)
            assert summary["scope"] == 2 and "FID" in summary["answer"]
            assert "serving" not in summary["answer"] and "Region" not in summary["answer"]
            assert not list(empty.iterdir())
            assert len(catalog()) == 1
            print("PASS · inherited answer / subtree-only OnlinePS summary / project remains empty")
        finally:
            api.close()


if __name__ == "__main__":
    run()
