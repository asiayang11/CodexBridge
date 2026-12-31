"""Dashboard operations for local learning spaces and interactive Codex turns."""
from concurrent.futures import ThreadPoolExecutor
import fcntl
import math
import re
from pathlib import Path
from threading import Event, Lock

from learning import session
from learning.approvals import Approvals
from workspace import require, timestamp
from learning.context import build_context
from learning.model import answer_question
from learning.space import Notebooks, branch, delete_branch, example_space, new_space, preview_title, turn
from learning.status import LearningError


def _text(value, limit=80, *, empty=False):
    require(isinstance(value, str) and "\0" not in value and (empty or value.strip())
            and len(value) <= limit, f"请输入有效内容，最长 {limit} 字")
    return value.strip()


def _fields(req, *fields):
    require(req.keys() == set(fields), "学习请求参数错误，请刷新后重试")


def _node(book, key):
    require(isinstance(key, str) and key in book["nodes"], "找不到当前学习分支")
    return book["nodes"][key]


def _waiting(book):
    for node in book["nodes"].values():
        if node["messages"] and node["messages"][-1]["status"] == "pending":
            yield node["messages"][-1]


def _options(raw):
    require(isinstance(raw, dict), "学习设置格式错误")
    _fields(raw, "model", "effort", "skills")
    model = _text(raw["model"], 160, empty=True)
    effort = _text(raw["effort"], 32, empty=True)
    require(model.isprintable() and effort.isprintable(), "模型和强度不允许换行")
    require(isinstance(raw["skills"], list), "技能列表无效")
    skills = {}
    for item in raw["skills"]:
        require(isinstance(item, dict), "技能格式错误")
        _fields(item, "id", "name")
        key = _text(item["id"], 64)
        require(re.fullmatch("[0-9a-f]{64}", key) and key not in skills, "技能无效或重复")
        # Names are for local display. Only opaque IDs go to the transport, which
        # resolves names and paths from the active Codex catalog before each turn.
        skills[key] = dict(id=key, name=_text(item["name"], 256))
    return dict(model=model, effort=effort, skills=list(skills.values()))


class Learning:
    def __init__(self, base, catalog, answer=None, skills=None):
        self.books = Notebooks(base)
        self.catalog = catalog
        self.answer = answer or answer_question
        self.skills = skills or session.list_skills
        self.approvals = Approvals()
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="learning")
        self.lock = Lock()
        self.jobs = {}
        self.progress = {}
        self.closed = False

    def close(self, wait):
        with self.lock:
            self.closed = True
        self.approvals.close()
        self.pool.shutdown(wait=wait)

    def _project(self, selection):
        if selection is None:
            return None
        require(isinstance(selection, dict), "关联项目格式错误")
        key, root = _text(selection.get("id"), 512), _text(selection.get("root"), 4096)
        entry = self.catalog().get(key)
        require(entry and root in entry["roots"] and Path(root).is_dir()
                and str(Path(root).resolve()) == root, "关联项目目录已移除或发生变化，已停止读取")
        return dict(id=key, name=entry["name"], root=root)

    def _lease(self, mid):
        # Locks are released by the OS even on a crash. A second window must never
        # mistake a live job for an interrupted job or silently resubmit it.
        lease = (self.books.folder / ("running-" + mid)).open("a")
        try:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lease.close()
            return None
        return lease

    def _recover(self, book):
        for msg in _waiting(book):
            lease = self._lease(msg["id"])
            if lease:
                with lease:
                    msg.update(status="error", error="上次学习任务已中断，未自动重发。可手动重试。")
                    Path(lease.name).unlink(missing_ok=True)

    def _workdir(self, sid):
        cwd = self.books.folder / "workdir" / sid
        cwd.mkdir(mode=0o700, parents=True, exist_ok=True)
        return cwd

    def _root(self, selection, summary):
        if selection is None:
            return None
        try:
            return self._project(selection)["root"]
        except ValueError:
            # Summarizing saved records still works after a project is removed.
            if not summary:
                raise
            return None

    def _skills(self, req):
        summary = False
        if "space" in req:
            summary = req.pop("summary", False)
            require(type(summary) is bool, "请指定技能使用范围")
            _fields(req, "space")
            book = self.books.read(req["space"])
            selection, sid = book["project"], book["id"]
        else:
            _fields(req, "project")
            selection, sid = req["project"], "new"
            if selection is not None:
                require(isinstance(selection, dict), "关联项目格式错误")
                _fields(selection, "id", "root")
        cwd = self._root(selection, summary) or str(self._workdir(sid))
        return dict(skills=self.skills(cwd))

    def _read(self, sid, since=None):
        # Only local jobs can report a completion or lost lease without rereading
        # the book. A foreign owner may have exited without changing the file.
        with self.lock:
            local = {mid for (space, _, mid), stop in self.jobs.items()
                     if sid == space and not stop.is_set()}
        book, version = self.books.snapshot(sid, since if local else None)
        if book is None:
            result = {"unchanged": True}
            pending = local
        else:
            result = book
            pending = {msg["id"] for msg in _waiting(book)}
            if not pending:
                return book
            if not pending.issubset(local):
                with self.books.edit(sid) as book:
                    self._recover(book)
                result = book
                pending = {msg["id"] for msg in _waiting(book)}
            elif since is not None:
                # Sent only to the poller, never saved in the notebook.
                result["version"] = version
        approvals = self.approvals.pending(sid)
        if approvals:
            result["approvals"] = approvals
        with self.lock:
            progress = {mid: self.progress[mid] for mid in pending if mid in self.progress}
        if progress:
            result["progress"] = progress
        return result

    def handle(self, op, req):
        if op == "learningRespond":
            _fields(req, "space", "node", "message", "request", "choice", "values")
            return self.approvals.respond(**req)
        if op == "learningSkills":
            return self._skills(req)
        options = None
        if op in ("learningNew", "learningAsk", "learningFork", "learningSummary") and "options" in req:
            options = _options(req.pop("options"))
        if op == "learningList":
            _fields(req)
            return dict(spaces=self.books.list())
        if op == "learningGet":
            _fields(req, "space")
            return self._read(req["space"])
        if op == "learningPoll":
            _fields(req, "space", "since")
            require(isinstance(req["since"], str), "学习快照版本无效")
            return self._read(req["space"], req["since"])
        if op == "learningExample":
            _fields(req)
            with self.books.edit(create=example_space) as book:
                self._recover(book)
                book["archived"] = False
            return book
        if op == "learningNew":
            req = dict({"question": "", "project": None}, **req)
            _fields(req, "name", "project", "question")
            name = _text(req["name"])
            selection = req["project"]
            if selection is not None:
                require(isinstance(selection, dict), "关联项目格式错误")
                _fields(selection, "id", "root")
            project = self._project(selection)
            question = _text(req["question"], 12000, empty=True)
            return self._submit(None, op, {"question": question}, options, create=lambda: new_space(name, project))

        require("space" in req, "请选择学习空间")
        sid = _text(req.pop("space"))
        if op == "learningDeleteNode":
            _fields(req, "node", "parent", "mode", "descendants", "confirm")
            require(req["confirm"] is True, "请先确认删除分支")
            with self.books.edit(sid) as book:
                self._recover(book)
                require(_node(book, req["node"])["parent"] == req["parent"],
                        "父分支已变化，请重新确认")
                delete_branch(book, req["node"], req["mode"], req["descendants"])
            return book
        if op == "learningDeleteSpace":
            _fields(req, "name", "nodes", "confirm")
            require(req["confirm"] is True, "请先确认删除空间")
            self.books.delete(sid, req["name"], req["nodes"])
            return {}
        if op == "learningStop":
            _fields(req, "node", "message")
            nid, mid = _text(req["node"]), _text(req["message"])
            with self.lock, self.books.edit(sid) as book:
                messages = _node(book, nid)["messages"]
                require(messages and messages[-1]["id"] == mid and messages[-1]["status"] == "pending",
                        "这轮回答已结束，请查看最新消息")
                cancelled = self.jobs.get((sid, nid, mid))
                require(cancelled is not None, "请在发起这轮回答的增强窗口中停止")
                cancelled.set()
                self.approvals.cancel(sid, nid, mid)
                messages[-1]["status"] = "stopped"
                book["updated"] = timestamp()
            return book
        if op in ("learningRename", "learningRenameNode", "learningArchive", "learningPosition"):
            with self.books.edit(sid) as book:
                if op == "learningRenameNode":
                    _fields(req, "node", "title")
                    require(not book["archived"], "请先恢复已归档的学习空间")
                    title = _text(req["title"], 80)
                    require(title.isprintable(), "会话标题请使用单行文字")
                    _node(book, req["node"]).update(title=title, titleSource="manual")
                    book["updated"] = timestamp()
                    return dict(title=title)
                if op == "learningPosition":
                    _fields(req, "node", "scroll", "activate")
                    position = req["scroll"]
                    require(type(position) in (int, float) and 0 <= position <= 1e9
                            and math.isfinite(position) and type(req["activate"]) is bool, "阅读位置错误")
                    node = _node(book, req["node"])
                    node["scroll"] = position
                    if req["activate"]:
                        book["active"] = node["id"]
                    return {}
                if op == "learningArchive":
                    _fields(req, "archived")
                    require(type(req["archived"]) is bool, "归档状态无效")
                    self._recover(book)
                    require(not any(_waiting(book)), "请等待回答完成再归档")
                    book["archived"] = req["archived"]
                else:
                    _fields(req, "name")
                    book["name"] = _text(req["name"])
                book["updated"] = timestamp()
            return {}
        return self._submit(sid, op, req, options)

    def _submit(self, sid, op, req, options, create=None):
        fields = {"learningNew": ("question",), "learningAsk": ("node", "question"),
                  "learningFork": ("node", "anchor", "quote", "question"),
                  "learningRetry": ("node", "message"), "learningSummary": ("node",)}
        require(op in fields, "未知学习操作")
        if op == "learningSummary" and "question" in req:
            _fields(req, "node", "question")
        else:
            _fields(req, *fields[op])
        with self.lock:
            require(not self.closed, "工作空间已关闭")
            lease = None
            try:
                with self.books.edit(sid, create=create) as book:
                    self._recover(book)
                    require(not book["archived"], "请先恢复已归档的学习空间")
                    if options is not None:
                        # Remember the model within a notebook. Skills apply to one turn only.
                        book["preferences"] = {k: options[k] for k in ("model", "effort")}
                    if create and not req["question"]:
                        return book
                    current = _node(book, req.get("node", book["root"]))
                    summary = op == "learningSummary"
                    if op == "learningRetry":
                        messages = current["messages"]
                        old = next((m for m in messages if m["id"] == req["message"]), None)
                        require(old and old["status"] in ("error", "stopped"), "只能重试未完成的问题")
                        # Retry at the end so an earlier fork cannot inherit a later answer.
                        messages.remove(old)
                        options = old.get("options")
                        summary = old["kind"] == "summary"
                        question = old["question"]
                    elif summary:
                        question = _text(req.get("question", "总结当前会话和全部子分支"), 12000)
                    else:
                        question = _text(req["question"], 12000)
                    if op == "learningFork":
                        current = branch(book, current, _text(req["anchor"]),
                                         _text(req["quote"], 4000, empty=True), question)
                    require(not any(m["status"] == "pending" for m in current["messages"]),
                            "本分支正在回答，请等待完成")
                    nodes, nid = book["nodes"], current["id"]
                    records = build_context(nodes, nid, summary)
                    require(not summary or records, "当前分支还没有可总结的已完成问答")
                    scope = len({row["node"] for row in records if row["relation"] == "descendant"})
                    want_title = (not summary and current.get("titleSource") != "manual"
                                  and not any(m["kind"] == "ask" and m["status"] == "done"
                                              for m in current["messages"]))
                    if want_title:
                        current.update(title=preview_title(question), titleSource="preview")
                    msg = turn(question, summary=summary, scope=scope)
                    if options is not None:
                        msg["options"] = options
                    current["messages"].append(msg)
                    book["updated"] = msg["created"]
                    lease = self._lease(msg["id"])
                    require(lease is not None, "学习任务重复")
                # Only schedule after the snapshot has been published. Worker re-reads
                # for completion, preserving navigation and concurrent sibling turns.
                key = (book["id"], nid, msg["id"])
                self.jobs[key] = Event()
                self.pool.submit(self._run, key, self.jobs[key], lease, book["project"],
                                 records, question, summary, options, want_title)
            except BaseException:
                if lease:
                    self.jobs.pop((book["id"], nid, msg["id"]), None)
                    lease.close()
                raise
        return book

    def _run(self, key, cancelled, lease, project, records, question, summary, options, want_title):
        sid, nid, mid = key
        try:
            if cancelled.is_set():  # Stopped while queued behind other branches.
                return
            try:
                def resolve():
                    return self._root(project, summary)

                def interactive(method, params):
                    return self.approvals.ask(sid, nid, mid, method, params, cancelled=cancelled)

                def progress(update):
                    with self.lock:
                        if not cancelled.is_set():
                            self.progress[mid] = update

                progress(dict(label="正在整理总结" if summary else "正在处理"))
                cwd = self._workdir(sid)
                response = self.answer(cwd=cwd, resolve_project=resolve, records=records,
                                       question=question, summary=summary, options=options,
                                       interactive=interactive, want_title=want_title, cancelled=cancelled,
                                       progress=progress)
                text, model = response[:2]
                result = dict(status="done", answer=_text(text, 120000), model=model)
            except LearningError as exc:
                result = exc.fields
            except (OSError, RuntimeError, ValueError) as exc:
                result = dict(status="error", error=str(exc)[:500] or "回答失败，请重试")
            except Exception as exc:
                result = dict(status="error", error=f"回答中断（{type(exc).__name__}），请重试")
            # Serialize with Stop. A stopped turn can already have been retried,
            # or its entire notebook deleted, before the server closes.
            with self.lock:
                if cancelled.is_set():
                    return
                with self.books.edit(sid) as book:
                    current = _node(book, nid)
                    latest = current["messages"][-1]
                    if latest["id"] == mid and latest["status"] == "pending":
                        latest.update(result)
                        if want_title and result["status"] == "done" and current.get("titleSource") == "preview":
                            title = response[2] if len(response) == 3 else ""
                            if isinstance(title, str) and title.strip() and title.isprintable() and len(title) <= 24:
                                current.update(title=title.strip(), titleSource="auto")
                        book["updated"] = timestamp()
        finally:
            with self.lock:
                self.jobs.pop(key, None)
                self.progress.pop(mid, None)
            with lease:
                Path(lease.name).unlink(missing_ok=True)
