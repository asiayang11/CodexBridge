"""macOS launcher. App-owned debugging pipe + an isolated, top-frame-only board."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import shutil
import secrets
import sys
from urllib.parse import urlsplit, unquote

from cdp_pipe import Pipe
from desktop_api import Dashboard, SPACE_HOME
from project_catalog import list_projects

HERE = Path(__file__).resolve().parent
VERSION = "0.13.0"
LABEL = "工作空间"
HOST = "/Applications/ChatGPT.app/Contents/MacOS/ChatGPT"


def eligible(url):
    parts = urlsplit(url)
    return (parts.scheme == "app" and parts.netloc == "-" and
            not any(x in unquote(url) for x in ("global-dictation", "avatar-overlay")))


# One ordered allowlist for both the isolated world and the installed application.
STYLES = ("board.css", "learning/styles.css", "learning/graph.css",
          "learning/composer.css", "learning/splitter.css")
SCRIPTS = ("ui.js", "activity.js", "dialog.js", "planning.js",
           "learning/graph.js", "learning/composer.js", "learning/splitter.js",
           "learning/transcript.js", "learning/approvals.js", "learning/library.js",
           "learning/reader.js", "board.js", "workspace.js", "inject.js")


def assets():
    def bundle(names):
        return "\n".join((HERE / "desktop" / name).read_text(encoding="utf-8") for name in names)

    return ("(()=>{\nconst title=" + json.dumps(LABEL) + ",css=" +
            json.dumps(bundle(STYLES)) + ";\n" + bundle(SCRIPTS) + "\n})()")


class Launcher:
    def __init__(self, profile, api):
        self.api = api
        self.world = "codexbridge-" + secrets.token_hex(12)
        self.sessions = {}
        self.contexts = {}
        self.source = assets()
        self.pool = ThreadPoolExecutor(max_workers=4)
        self.pipe = Pipe(HOST, ["--user-data-dir=" + str(profile)], self.event)

    def event(self, sid, method, params):
        if method == "Runtime.bindingCalled" and params.get("name") == "bridgeRequest":
            cid = params.get("executionContextId")
            if cid is not None and self.contexts.get(sid) == cid:
                self.pool.submit(self.respond, sid, cid, params.get("payload", ""))
        elif method == "Runtime.executionContextsCleared":
            self.contexts.pop(sid, None)
        elif method == "Runtime.executionContextDestroyed":
            if params.get("executionContextId") == self.contexts.get(sid):
                self.contexts.pop(sid, None)
        elif method == "Target.detachedFromTarget":
            lost = params.get("sessionId")
            self.contexts.pop(lost, None)
            for target, link in list(self.sessions.items()):
                if link == lost:
                    self.sessions.pop(target, None)

    def evaluate(self, sid, cid, expression):
        res = self.pipe.call("Runtime.evaluate", {"contextId": cid, "expression": expression,
                                                  "returnByValue": True, "silent": True}, sid)
        if "exceptionDetails" in res:
            error = res["exceptionDetails"]
            raise RuntimeError(f"注入脚本执行失败 · 第 {error.get('lineNumber', 0)+1} 行 · " +
                               error.get("exception", {}).get("className", "错误"))
        return res["result"].get("value")

    def respond(self, sid, cid, payload):
        if not isinstance(payload, str) or len(payload) > 250000:
            return
        try:
            mid, req = json.loads(payload)
            if type(mid) is not int or self.contexts.get(sid) != cid:
                return
        except (TypeError, ValueError):
            return
        try:
            value = {"ok": True, "data": self.api.handle(req)}
            if req.get("op") == "catalog":
                print(f"Codex 目录已加载 · {len(value['data']['catalog'])} 个项目", flush=True)
        except (OSError, RuntimeError, ValueError) as exc:
            value = {"ok": False, "error": str(exc)[:600]}
        except Exception as exc:
            value = {"ok": False, "error": "操作中止 · " + type(exc).__name__}
        if self.contexts.get(sid) == cid:
            try:
                self.evaluate(sid, cid, f"globalThis.bridgeReply({mid},{json.dumps(value)})")
            except (RuntimeError, OSError):
                pass  # Closed or navigated window. Never resend a mutation.

    def attach(self, target):
        sid = self.sessions.get(target)
        if not sid:
            sid = self.pipe.call("Target.attachToTarget", dict(targetId=target, flatten=True))["sessionId"]
            self.sessions[target] = sid
            try:
                self.pipe.call("Runtime.enable", session=sid)
                self.pipe.call("Runtime.addBinding", dict(name="bridgeRequest",
                                                          executionContextName=self.world), sid)
            except Exception:
                self.sessions.pop(target, None)
                raise
        if sid not in self.contexts:
            frame = self.pipe.call("Page.getFrameTree", session=sid)["frameTree"]["frame"]
            if not eligible(frame["url"]):
                return
            cid = self.pipe.call("Page.createIsolatedWorld",
                                 dict(frameId=frame["id"], worldName=self.world), sid)["executionContextId"]
            self.contexts[sid] = cid
            try:
                self.evaluate(sid, cid, self.source)
            except Exception:
                self.contexts.pop(sid, None)
                raise
        return self.evaluate(sid, self.contexts[sid], 'globalThis.bridgeStatus?.()')

    def tick(self):
        targets = self.pipe.call("Target.getTargets")["targetInfos"]
        live = {t["targetId"] for t in targets if t["type"] == "page" and eligible(t["url"])}
        for tid in set(self.sessions) - live:
            sid = self.sessions.pop(tid, None)
            self.contexts.pop(sid, None)
            if sid:
                self.pipe.call("Target.detachFromTarget", dict(sessionId=sid))
        return [self.attach(tid) for tid in live]

    def run(self):
        reported = ""
        ready_count = 0
        show = True
        reopen = SPACE_HOME / ("reopen-" + VERSION)
        try:
            self.pipe.call("Browser.getVersion", timeout=18)
            while not self.pipe.closed.is_set():
                try:
                    results = self.tick()
                    ready_count = ready_count + 1 if "ready" in results else 0
                    message = f"「{LABEL}」已挂载" if ready_count else "等待 Codex 侧栏加载…"
                    if ready_count >= 2 and (show or reopen.is_file()):
                        for sid, cid in list(self.contexts.items()):
                            if self.evaluate(sid, cid, "globalThis.bridgeShow?.()"):
                                if not show:
                                    self.pipe.call("Page.bringToFront", session=sid)
                                show = False
                                reopen.unlink(missing_ok=True)
                                break
                except (RuntimeError, TimeoutError) as exc:
                    message = "等待窗口恢复 · " + str(exc)
                if message != reported:
                    print(message, flush=True)
                    reported = message
                self.pipe.closed.wait(2)
        finally:
            self.pool.shutdown()
            self.api.close()


@contextmanager
def workspace_profile(base):
    """Never take over an old collaboration window or share a live Electron profile."""
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (base / ("workspace-" + VERSION + ".lock")).open("a") as release, \
            (base / "workspace.lock").open("a") as previous, (base / "desktop.lock").open("a") as legacy:
        try:
            fcntl.flock(release, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            (base / ("reopen-" + VERSION)).touch(mode=0o600, exist_ok=True)
            yield None
            return
        # Versions before 0.10 cannot identify their loaded scripts. Reuse a live
        # launcher only for the same release, otherwise leave its profile alone.
        try:
            fcntl.flock(previous, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            profile = base / ("Desktop-Workspace-" + VERSION)
        else:
            try:
                fcntl.flock(legacy, fcntl.LOCK_EX | fcntl.LOCK_NB)
                profile = base / "Desktop"
            except BlockingIOError:
                profile = base / "Desktop-Workspace"
        profile.mkdir(mode=0o700, parents=True, exist_ok=True)
        yield profile


def main():
    if not Path(HOST).is_file():
        sys.exit("未在 /Applications 找到 ChatGPT.app")
    if not shutil.which("codex"):
        sys.exit("找不到 Codex CLI，请用能运行 codex 的终端执行 python3 desktop.py")
    with workspace_profile(SPACE_HOME) as profile:
        if profile is None:
            print("已请求现有桌面窗口打开工作空间。")
            return
        print("正在启动独立 Codex 窗口。使用期间请保持启动器运行。", flush=True)
        app = Launcher(profile, Dashboard(catalog=list_projects))
        try:
            app.run()
        except KeyboardInterrupt:
            pass
        except (RuntimeError, OSError) as exc:
            if not app.pipe.closed.is_set() or not app.sessions:
                sys.exit("桌面连接失败 · " + str(exc))


if __name__ == "__main__":
    main()
