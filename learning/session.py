"""Codex-owned policy for learning turns. Never override sandbox, feature flags or approvals."""
from pathlib import Path
import time

import transport
from learning.status import TurnStatus


def _catalog(client, cwd):
    return transport.SkillCatalog(client, cwd, mismatch="技能目录不匹配，请重新加载")


def list_skills(cwd):
    with transport._connect(25, str(cwd), experimental=True) as (client, _):
        return _catalog(client, cwd).choices


def ask(*, cwd, prompt, schema, model, effort, on_model, interactive, skills=(), cancelled=None, progress=None):
    if cancelled is not None and cancelled.is_set():
        raise RuntimeError("已停止生成")
    cwd = str(Path(cwd).resolve())
    with transport._connect(1800, cwd, experimental=True, cancelled=cancelled) as (client, _):
        client.interactive = interactive
        status = TurnStatus(progress)
        client.on_event = status
        params = dict(cwd=cwd, ephemeral=True)
        if model or effort:
            model, effort = transport._selection(client, model, effort, False)
            if model:
                params["model"] = model
        result = client.call("thread/start", params)
        thread = result["thread"]
        if (not thread["id"] or thread["status"]["type"] != "idle" or not thread.get("ephemeral")
                or any(str(Path(p).resolve()) != cwd for p in (result["cwd"], thread["cwd"]))):
            raise RuntimeError("Codex 学习会话或工作目录不匹配")
        inputs = [dict(type="text", text=prompt)]
        if skills:
            catalog = _catalog(client, cwd)
            inputs.extend(catalog.inputs(skills, stale="有技能已停用或不属于当前工作目录，请重新选择"))
        request = dict(threadId=thread["id"], input=inputs, outputSchema=schema)
        if model:
            request["model"] = model
        if effort:
            request["effort"] = effort
        turn = client.call("turn/start", request)["turn"]
        if turn.get("status") == "failed":
            status("turn/completed", dict(turn=turn))
            raise RuntimeError("Codex 无法开始这轮回答")
        status.update("正在处理")
        if result.get("model"):
            on_model(result["model"])
        try:
            return client.answer(thread["id"], turn["id"], on_model=on_model)
        finally:
            if cancelled is not None and cancelled.is_set():
                # Only the owning worker writes to this ephemeral server. Give Codex
                # a chance to interrupt tools before _connect tears down the process.
                client.cancelled = None
                client.deadline = time.monotonic() + 1.5
                client.call("turn/interrupt", dict(threadId=thread["id"], turnId=turn["id"]))
