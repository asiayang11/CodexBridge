"""Opt-in live Codex check. Creates an empty project in a disposable project catalog.

The project service uses a fresh CODEX_HOME. Learning turns use the signed-in
CLI and its native policies. No existing project, chat or notebook is used.
"""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import shlex
import sys
import tempfile
from threading import Event
import time
import uuid
from unittest.mock import patch

from desktop_api import Dashboard
import transport


def respond(api, request):
    # Use the same single-use reply as the desktop. Never approve from a flag or a pipe.
    params = request["params"]
    print("Codex request", request["method"], flush=True)
    print(json.dumps({k: params[k] for k in ("command", "cwd", "reason", "networkApprovalContext",
                                             "permissions", "additionalPermissions") if params.get(k)},
                     ensure_ascii=False), flush=True)
    choices = [s for s in request["choices"] if s in ("accept", "decline", "cancel")]
    if (not sys.stdin.isatty() or request["method"] != "item/commandExecution/requestApproval"
            or not choices or not params.get("command")):
        raise RuntimeError("本次实测需在终端逐条确认命令，未授权")
    decision = input(" / ".join(choices) + " > ").strip()
    if decision not in choices:
        raise RuntimeError("未选择有效的单次决定")
    api.handle(dict(op="learningRespond", request=request["id"], space=request["space"],
                    node=request["node"], message=request["message"],
                    choice=request["choices"].index(decision), values={}))
    print("Sent decision", decision, flush=True)


def verified(item, command, marker, root):
    """Match the complete argv, including when Codex wraps it in a login shell."""
    if (item.get("type") != "commandExecution" or item.get("status") != "completed"
            or item.get("exitCode") != 0 or not marker or marker not in (item.get("aggregatedOutput") or "")
            or not item.get("cwd") or Path(item["cwd"]).resolve() != root):
        return False
    try:
        argv = shlex.split(item.get("command") or "")
        if len(argv) == 3 and Path(argv[0]).name in ("bash", "sh", "zsh") and argv[1] in ("-c", "-lc"):
            argv = shlex.split(argv[2])
        return argv == command
    except ValueError:
        return False


@contextmanager
def observe(command, marker, root):
    """Check actual command results, never infer tool success from model prose."""
    receive = transport._Client.receive
    matches = []

    def trace(client):
        msg = receive(client)
        params = msg.get("params") or {}
        if msg.get("method") == "item/completed":
            item = params.get("item") or {}
            if item.get("type") == "commandExecution":
                executed = item.get("command") or ""
                if "bytedcli" in executed:
                    output = item.get("aggregatedOutput") or ""
                    print("command result", item.get("status"), "exit", item.get("exitCode"),
                          "length", len(output), "marker", marker in output, flush=True)
                    if verified(item, command, marker, root):
                        matches.append(item["id"])
        return msg

    with patch.object(transport._Client, "receive", trace):
        yield
    if not matches:
        raise RuntimeError("未核实指定 bytedcli 命令、项目目录、成功退出状态和预期的输出特征")


def check_bytedcli(api, project, wait, args):
    url, repo, path, start, end, doc_marker, code_marker = args
    docs = ["bytedcli", "cloud-docs", "get", "--url", url]
    code = ["bytedcli", "codebase", "repo", "file", path, "-R", repo,
            "--start-line", str(int(start)), "--end-line", str(int(end))]
    catalog = api.handle(dict(op="learningSkills", project=project))["skills"]
    skill, = [row for row in catalog if row["name"] == "bytedcli"]
    options = dict(model="", effort="", skills=[dict(name=skill["name"], id=skill["id"])])
    print("PASS · skill selected", skill["name"], skill["scope"], flush=True)
    root = Path(project["root"])
    instruction = ("请实际用所选技能执行下列只读命令，原样单独运行，不加管道或重定向。"
                   "若网络受限，按 Codex 正常流程申请本次命令审批，未获批准则停止。"
                   "不要写文件、安装或查询其他业务信息，不输出敏感信息。查不到就说明原因。")
    with observe(docs, doc_marker, root):
        book = api.handle(dict(op="learningNew", name="OnlinePS 文档及实现核对", project=project,
                               options=options, question="根据内部文档，用两句话说明 OnlinePS 的用途并附标题。"
                               + instruction + "\n" + shlex.join(docs)))
        first = wait(book)
    with observe(code, code_marker, root):
        branch = api.handle(dict(op="learningFork", space=book["id"], node=book["root"],
                                 anchor=first["id"], quote="OnlinePS", options=options,
                                 question="结合主线，再查相关管理端代码。说明这段 SSD 设置接口的类名和两个参数，附文件行号。"
                                 + instruction + "\n" + shlex.join(code)))
        assert branch["active"] != book["root"]
        wait(branch)
    print("PASS · bytedcli document and source confirmed on main and child", flush=True)


def check_interrupt(api, project, wait):
    """Observe the actual server response, independent of the local stopped state."""
    call = transport._Client.call
    started, interrupted = Event(), Event()
    target = {}

    def trace(client, method, params):
        result = call(client, method, params)
        if method == "turn/start":
            target.update(threadId=params["threadId"], turnId=result["turn"]["id"])
            started.set()
        elif (method == "turn/interrupt" and started.is_set() and params == target
              and isinstance(result, dict)):
            interrupted.set()
        return result

    with patch.object(transport._Client, "call", trace):
        book = api.handle(dict(op="learningNew", name="中断实测", project=project,
                               question="请用三句话介绍特征向量。仅回答文字，不调用工具。"))
        sid, nid = book["id"], book["root"]
        mid = book["nodes"][nid]["messages"][0]["id"]
        deadline = time.monotonic() + 60
        while not started.wait(.1):
            live = api.handle(dict(op="learningGet", space=sid))
            msg = live["nodes"][nid]["messages"][0]
            if msg["status"] != "pending":
                raise RuntimeError(msg.get("error") or "未观测到 Codex 启动轮次")
            if live.get("approvals") or time.monotonic() >= deadline:
                break
        api.handle(dict(op="learningStop", space=sid, node=nid, message=mid))
        if not interrupted.wait(5):
            raise RuntimeError("未收到匹配本轮的 Codex turn/interrupt 成功回执")
    print("PASS · matching turn/interrupt acknowledged by Codex", flush=True)
    next_turn = api.handle(dict(op="learningAsk", space=sid, node=nid,
                                question="不要使用工具。请只回复 K71。"))
    answer = wait(next_turn, nid)
    stopped, done = api.handle(dict(op="learningGet", space=sid))["nodes"][nid]["messages"]
    assert stopped["id"] == mid and stopped["status"] == "stopped" and not stopped["answer"]
    assert done["id"] == answer["id"] != mid and done["status"] == "done" and "K71" in done["answer"]
    print("PASS · stopped turn preserved / same-branch follow-up", flush=True)


def run(bytedcli=None, interrupt=False):
    with tempfile.TemporaryDirectory(prefix="learning-live-") as folder:
        base = Path(folder).resolve()
        empty, home = base / "onlineps-empty", base / "catalog"
        empty.mkdir()
        home.mkdir()
        catalog_command = ("/usr/bin/env", "CODEX_HOME=" + str(home), *transport._COMMAND)

        def catalog_call(method, params):
            # This smoke test runs serially. A model call must never run with a test identity.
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
                for request in live.get("approvals", []):
                    if interrupt:
                        api.handle(dict(op="learningStop", space=book["id"], node=request["node"],
                                        message=request["message"]))
                        raise RuntimeError("中断测试不允许额外授权")
                    pending_at = time.monotonic()
                    respond(api, request)
                    started += time.monotonic() - pending_at
                last = live["nodes"][node or book["active"]]["messages"][-1]
                if last["status"] == "done":
                    print("Answer ·", last["kind"], last["model"], last["answer"][:350], flush=True)
                    return last
                if last["status"] == "error":
                    raise RuntimeError(last["error"])
                time.sleep(1)
            raise RuntimeError("学习问答等待超时")

        try:
            if bytedcli or interrupt:
                selection = dict(id=project["id"], root=str(empty))
                if interrupt:
                    check_interrupt(api, selection, wait)
                else:
                    check_bytedcli(api, selection, wait, bytedcli)
                assert len(catalog()) == 1 and not list(empty.iterdir())
                print("PASS · one disposable project, still empty")
                return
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
            fresh = api.handle(dict(op="learningGet", space=book["id"]))
            for nid in (book["root"], branch["active"]):
                node = fresh["nodes"][nid]
                assert node["titleSource"] == "auto" and 0 < len(node["title"]) <= 24
                assert node["title"] != node["messages"][0]["question"]
                print("PASS · automatic title", node["title"], flush=True)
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
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--bytedcli", nargs=7, metavar=("DOC_URL", "REPO", "PATH", "START", "END",
                                                     "DOC_MARKER", "CODE_MARKER"),
                      help="Check OnlinePS document and code using the selected skill. Approve interactively.")
    mode.add_argument("--interrupt", action="store_true",
                      help="Check native turn interruption and a follow-up without approving any requests.")
    run(**vars(parser.parse_args()))
