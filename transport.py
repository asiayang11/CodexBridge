"""Single-turn Codex App Server client (stdio, POSIX). No retries or transcript files."""

import json
import os
import select
import signal
import subprocess
import time
from collections import deque
from contextlib import contextmanager

_COMMAND = ("codex", "app-server", "--stdio")


class _Client:
    def __init__(self, proc, deadline):
        self.proc = proc
        self.deadline = deadline
        self.sequence = 0
        self.buffer = bytearray()
        self.early = deque()
        os.set_blocking(proc.stdin.fileno(), False)

    def remaining(self):
        seconds = self.deadline - time.monotonic()
        if seconds <= 0:
            raise RuntimeError("Codex 请求超时，未自动重试")
        return seconds

    def send(self, obj):
        data = memoryview((json.dumps(obj, ensure_ascii=False) + "\n").encode())
        fd = self.proc.stdin.fileno()
        while data:
            if select.select([], [fd], [], self.remaining())[1]:
                data = data[os.write(fd, data):]

    def receive(self):
        while True:
            self.remaining()
            end = self.buffer.find(b"\n")
            if end >= 0:
                obj = json.loads(self.buffer[:end])
                del self.buffer[:end + 1]
                if "method" in obj and "id" in obj:
                    # No UI owns these requests. Even an unexpected request must fail closed.
                    method = obj["method"]
                    if method in ("item/commandExecution/requestApproval",
                                  "item/fileChange/requestApproval"):
                        self.send({"id": obj["id"], "result": {"decision": "cancel"}})
                    elif method == "item/permissions/requestApproval":
                        self.send({"id": obj["id"], "result": {"permissions": {}}})
                    else:
                        self.send({"id": obj["id"], "error": {"code": -32601,
                                   "message": "Interactive request unsupported"}})
                    raise RuntimeError("Codex 请求额外权限或交互，已拒绝")
                return obj
            if len(self.buffer) > 32 * 1024 * 1024:
                raise RuntimeError("Codex 单条消息超限")
            if select.select([self.proc.stdout], [], [], self.remaining())[0]:
                chunk = os.read(self.proc.stdout.fileno(), 65536)
                if not chunk:
                    raise RuntimeError("Codex 连接意外关闭，未自动重试")
                self.buffer.extend(chunk)

    def call(self, method, params):
        self.sequence += 1
        self.send({"id": self.sequence, "method": method, "params": params})
        while True:
            msg = self.receive()
            if msg.get("id") == self.sequence:
                if "error" in msg:
                    code = msg["error"].get("code")
                    raise RuntimeError(f"Codex {method} 失败（{code}）")
                return msg["result"]
            if method == "turn/start" and msg.get("method") in (
                    "item/completed", "turn/completed", "hook/completed", "error"):
                self.early.append(msg)

    def answer(self, thread_id, turn_id):
        last = ""
        submission_blocked = False
        while True:
            msg = self.early.popleft() if self.early else self.receive()
            p = msg.get("params", {})
            if p.get("threadId") != thread_id:
                continue
            if msg.get("method") == "hook/completed" and p.get("turnId") in (None, turn_id):
                # A blocked submission can still end with status=completed and no items.
                # This client sends a single turn. Some hook events omit the turn ID.
                run = p.get("run") or {}
                if run.get("eventName") == "userPromptSubmit" and run.get("status") == "blocked":
                    submission_blocked = True
                continue
            if msg.get("method") == "turn/completed" and p["turn"]["id"] == turn_id:
                if submission_blocked:
                    raise RuntimeError("Codex 提交被 UserPromptSubmit 钩子拦截，任务未执行，请核对项目权限")
                turn = p["turn"]
                if turn["status"] != "completed":
                    raise RuntimeError(f"Codex 轮次未完成（{turn['status']}）")
                for item in turn.get("items", []):
                    if item["type"] == "agentMessage":
                        last = item["text"]
                if not isinstance(last, str) or not last.strip():
                    raise RuntimeError("Codex 未返回有效消息")
                return last
            if p.get("turnId") != turn_id:
                continue
            if msg.get("method") == "item/completed" and p["item"]["type"] == "agentMessage":
                last = p["item"]["text"]
            if msg.get("method") == "error" and not p.get("willRetry"):
                raise RuntimeError("Codex 轮次执行错误")


@contextmanager
def _connect(timeout, cwd=None, *, experimental=False):
    deadline = time.monotonic() + timeout
    try:
        proc = subprocess.Popen(_COMMAND, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, start_new_session=True, bufsize=0)
        try:
            client = _Client(proc, deadline)
            params = {"clientInfo": {"name": "codex_bridge", "version": "0.1"}}
            if experimental:
                params["capabilities"] = {"experimentalApi": True}
            info = client.call("initialize", params)
            client.send({"method": "initialized"})
            yield client, info
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
            proc.stdout.close()
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(f"Codex 连接或响应异常（{type(exc).__name__}）") from None


def probe() -> str:
    """Handshake only. Set CODEX_HOME to a temporary directory for an isolated check."""
    with _connect(15) as (_, info):
        return info["userAgent"]


def execute(*, cwd: str, roots: list, prompt: str, thread_id: str, write: bool,
            on_bound, timeout: int = 1800) -> str:
    """Caller validates repository roots and serializes access to each durable thread."""
    if not roots or cwd != roots[0] or not all(os.path.isabs(p) for p in roots):
        raise RuntimeError("工作目录必须是首个仓库，所有目录须为绝对路径")
    if (not isinstance(write, bool) or not isinstance(thread_id, str)
            or not isinstance(prompt, str) or not prompt.strip()):
        raise RuntimeError("无效的任务参数")
    params = {"sandbox": "workspace-write" if write else "read-only", "approvalPolicy": "never"}
    policy = {"type": "workspaceWrite" if write else "readOnly", "networkAccess": False}
    if write:
        params["config"] = {"sandbox_workspace_write": {"writable_roots": roots,
            "network_access": False, "exclude_slash_tmp": True, "exclude_tmpdir_env_var": True}}
        policy.update(writableRoots=roots, excludeSlashTmp=True, excludeTmpdirEnvVar=True)
    with _connect(timeout, cwd) as (client, _):
        if thread_id:
            # Overriding cwd on resume would hide an incorrectly bound thread.
            result = client.call("thread/resume", dict(params, threadId=thread_id))
        else:
            result = client.call("thread/start", dict(params, cwd=cwd))
        thread = result["thread"]
        if not isinstance(thread["id"], str) or not thread["id"] or (thread_id and thread["id"] != thread_id):
            raise RuntimeError("Codex 会话 ID 不匹配")
        if any(os.path.realpath(p) != os.path.realpath(cwd) for p in (thread["cwd"], result["cwd"])):
            raise RuntimeError("Codex 会话目录不匹配")
        if thread["status"]["type"] != "idle" or any(
                turn["status"] == "inProgress" for turn in thread.get("turns", [])):
            raise RuntimeError("Codex 会话尚未空闲")
        actual = result["sandbox"]
        allowed = {os.path.realpath(p) for p in roots} if write else set()
        reported = {os.path.realpath(p) for p in actual.get("writableRoots", [])}
        if (result["approvalPolicy"] != "never" or actual["type"] != policy["type"]
                or actual.get("networkAccess") or not reported <= allowed
                or (write and not (actual.get("excludeSlashTmp") and actual.get("excludeTmpdirEnvVar")))):
            raise RuntimeError("Codex 返回的沙箱权限超出范围")
        on_bound(thread["id"])
        fields = ["status", "summary", "tests", "risk"]
        schema = {"type": "object", "properties": {k: {"type": "string"} for k in fields},
                  "additionalProperties": False, "required": fields}
        schema["properties"]["status"]["enum"] = ["passed" if write else "planned", "blocked"]
        turn = client.call("turn/start", {"threadId": thread["id"], "sandboxPolicy": policy,
                           "outputSchema": schema,
                           "approvalPolicy": "never", "input": [{"type": "text", "text": prompt}]})["turn"]
        if not turn["id"]:
            raise RuntimeError("Codex 缺少轮次 ID")
        return client.answer(thread["id"], turn["id"])
