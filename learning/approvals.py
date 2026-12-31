"""Transient Codex requests. The UI selects a server-provided decision by index."""
from copy import deepcopy
from secrets import token_hex
from threading import Event, Lock

from workspace import require

_COMMAND = "item/commandExecution/requestApproval"
_FILES = "item/fileChange/requestApproval"
_PERMISSIONS = "item/permissions/requestApproval"
_INPUT = "item/tool/requestUserInput"
_MCP = "mcpServer/elicitation/request"
_DECISIONS = ("accept", "acceptForSession", "decline", "cancel")


def _choices(method, params):
    if method in (_COMMAND, _FILES):
        choices = params.get("availableDecisions")
        if choices is None:
            choices = list(_DECISIONS)
            if method == _COMMAND:
                amendment = params.get("proposedExecpolicyAmendment")
                if amendment:
                    choices.append({"acceptWithExecpolicyAmendment": {"execpolicy_amendment": amendment}})
                for rule in params.get("proposedNetworkPolicyAmendments") or []:
                    choices.append({"applyNetworkPolicyAmendment": {"network_policy_amendment": rule}})
        return [c for c in choices if c in _DECISIONS or
                (method == _COMMAND and isinstance(c, dict) and
                 set(c) in ({"acceptWithExecpolicyAmendment"}, {"applyNetworkPolicyAmendment"}))]
    if method == _PERMISSIONS:
        return ["turn", "session", "decline"]
    if method == _INPUT:
        return ["submit", "cancel"]
    if method == _MCP:
        # An external user verification challenge cannot be answered by a local click.
        return (["accept"] if params.get("mode") in ("form", "openai/form", "openaiForm", "url")
                else []) + ["decline", "cancel"]
    raise ValueError(f"当前版本无法处理 Codex 交互请求 {method}")


def _response(request, choice, values):
    method, params = request["method"], request["params"]
    if method in (_COMMAND, _FILES):
        return dict(decision=choice)
    if method == _PERMISSIONS:
        if choice == "decline":
            return dict(permissions={}, scope="turn")
        granted = {key: params["permissions"][key] for key in ("network", "fileSystem")
                   if params["permissions"].get(key) is not None}
        return dict(permissions=granted, scope=choice)
    if method == _INPUT:
        if choice == "cancel":
            return dict(answers={})
        answers = {}
        for question in params["questions"]:
            key = question["id"]
            value = values.get(key)
            require(isinstance(value, str) and value.strip(), "请回答所有问题")
            answers[key] = dict(answers=[value])
        return dict(answers=answers)
    content = values if choice == "accept" and params["mode"] != "url" else None
    return dict(action=choice, content=content, _meta=None)


class Approvals:
    def __init__(self):
        self._lock = Lock()
        self._pending = {}
        self._closed = False

    def ask(self, space, node, message, method, params, timeout=1800, *, cancelled=None):
        choices = _choices(method, params)
        require(choices, "Codex 未提供可用的审批选项")
        key = token_hex(16)
        request = dict(id=key, space=space, node=node, message=message, method=method,
                       params=params, choices=choices)
        event, result = Event(), {}
        with self._lock:
            require(not self._closed, "窗口已关闭，交互已取消")
            require(cancelled is None or not cancelled.is_set(), "已停止生成")
            self._pending[key] = request, event, result
        try:
            event.wait(timeout)
        finally:
            with self._lock:
                self._pending.pop(key, None)
        require(result, "窗口已关闭或等待确认超时，未授权")
        return result

    def pending(self, space):
        with self._lock:
            return [deepcopy(req) for req, _, _ in self._pending.values() if req["space"] == space]

    def cancel(self, space, node, message):
        with self._lock:
            for key, (req, event, _) in list(self._pending.items()):
                if (req["space"], req["node"], req["message"]) == (space, node, message):
                    del self._pending[key]
                    event.set()

    def respond(self, space, node, message, request, choice, values):
        with self._lock:
            entry = self._pending.get(request) if isinstance(request, str) else None
            require(entry, "该请求已结束，请刷新后重试")
            req, event, result = entry
            require((req["space"], req["node"], req["message"]) == (space, node, message),
                    "审批请求与学习会话不匹配")
            require(type(choice) is int and 0 <= choice < len(req["choices"])
                    and isinstance(values, dict), "无效的交互选项")
            result.update(_response(req, req["choices"][choice], values))
            del self._pending[request]
            event.set()
        return {}

    def close(self):
        with self._lock:
            self._closed = True
            for _, event, _ in self._pending.values():
                event.set()
            self._pending.clear()
