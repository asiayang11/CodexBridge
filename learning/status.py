"""Project public Codex events onto one temporary learning turn."""
import re
import time


_ACTIVITY = {
    "reasoning": "正在思考", "agentMessage": "正在回答", "plan": "正在制定计划",
    "commandExecution": "正在执行命令", "fileChange": "正在修改文件",
    "mcpToolCall": "正在使用工具", "dynamicToolCall": "正在使用工具",
    "webSearch": "正在搜索网页", "imageView": "正在查看图片",
    "imageGeneration": "正在生成图片", "contextCompaction": "正在压缩上下文",
    "collabAgentToolCall": "正在协调智能体", "subAgentActivity": "正在等待智能体",
}


def _public(value, limit):
    if not isinstance(value, str):
        return ""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]", "", value).strip()[:limit]


class LearningError(RuntimeError):
    def __init__(self, message, code="", reset=None):
        super().__init__(message)
        self.fields = dict(status="error", error=message)
        if code:
            self.fields["errorCode"] = code
        if reset:
            self.fields["resetAt"] = reset


class TurnStatus:
    """Only the active operation and public commentary leave this adapter."""
    def __init__(self, report):
        self.report = report
        self.commentary = ""
        self.windows = {}

    def update(self, label, detail=""):
        if self.report:
            self.report(dict(label=label, detail=detail, commentary=self.commentary))

    def _failure(self, error):
        data = error.get("data")
        data = data if isinstance(data, dict) else {}
        code = error.get("codexErrorInfo") or data.get("codexErrorInfo")
        if isinstance(code, dict):
            code = next(iter(code), "")
        code = _public(code, 80)
        message = _public(error.get("message"), 2000)
        if not message and not code:
            return  # Leave the transport's fallback for malformed replies.
        reset = None
        if code in ("usageLimitExceeded", "rateLimitExceeded"):
            # Only use a matching quota window actually reported as exhausted.
            key = data.get("limitId") or error.get("limitId") or "codex"
            times = [error.get("resetsAt"), data.get("resetsAt")]
            times.extend(self.windows.get(str(key), {}).values())
            reset = max((t for t in times if type(t) is int and time.time() < t < 10**11), default=None)
        raise LearningError(message or "Codex 未能完成本轮请求", code, reset)

    def __call__(self, method, params):
        if method == "account/rateLimits/updated":
            limits = params.get("rateLimits") or {}
            windows = self.windows.setdefault(str(limits.get("limitId") or "codex"), {})
            for key in ("primary", "secondary"):
                window = limits.get(key)
                if window:
                    windows[key] = window.get("resetsAt") if window.get("usedPercent", 0) >= 100 else None
        elif method == "rpc/error":
            self._failure(params)
        elif method == "turn/completed":
            self._failure(params["turn"].get("error") or {})
        elif method == "error":
            error = params.get("error") or {}
            if params.get("willRetry"):
                self.update("正在重试", _public(error.get("message"), 300))
            else:
                self._failure(error)
        elif method in ("item/started", "item/completed"):
            item = params.get("item") or {}
            kind = item.get("type")
            if kind not in _ACTIVITY:
                return
            if method == "item/started":
                self.update(_ACTIVITY[kind])
            else:
                # Never expose reasoning, tool arguments, outputs or incomplete JSON.
                if kind == "agentMessage" and item.get("phase") == "commentary":
                    self.commentary = _public(item.get("text"), 2000)
                self.update("正在处理")
