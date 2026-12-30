"""Dashboard operations for local learning spaces and asynchronous read-only turns."""
from concurrent.futures import ThreadPoolExecutor
import fcntl
import math
from pathlib import Path
from threading import Lock

from bridge import require, timestamp
from learning_context import build_context
from learning_model import answer_question
from learning_space import Notebooks, branch, example_space, new_space, turn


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


class Learning:
    def __init__(self, base, catalog, answer=None):
        self.books = Notebooks(base)
        self.catalog = catalog
        self.answer = answer or answer_question
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="learning")
        self.lock = Lock()
        self.closed = False

    def close(self, wait):
        with self.lock:
            self.closed = True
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

    def handle(self, op, req):
        if op == "learningList":
            _fields(req)
            return dict(spaces=self.books.list())
        if op == "learningGet":
            _fields(req, "space")
            book = self.books.read(req["space"])
            if any(_waiting(book)):
                with self.books.edit(req["space"]) as book:
                    self._recover(book)
            return book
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
            return self._submit(None, op, {"question": question}, create=lambda: new_space(name, project))

        require("space" in req, "请选择学习空间")
        sid = _text(req.pop("space"))
        if op in ("learningRename", "learningArchive", "learningPosition"):
            with self.books.edit(sid) as book:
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
        return self._submit(sid, op, req)

    def _submit(self, sid, op, req, create=None):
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
                    if create and not req["question"]:
                        return book
                    current = _node(book, req.get("node", book["root"]))
                    summary = op == "learningSummary"
                    if op == "learningRetry":
                        messages = current["messages"]
                        old = next((m for m in messages if m["id"] == req["message"]), None)
                        require(old and old["status"] == "error", "只能重试未完成的问题")
                        # Retry at the end so an earlier fork cannot inherit a later answer.
                        messages.remove(old)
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
                    msg = turn(question, summary=summary, scope=scope)
                    current["messages"].append(msg)
                    book["updated"] = msg["created"]
                    lease = self._lease(msg["id"])
                    require(lease is not None, "学习任务重复")
                # Only schedule after the snapshot has been published. Worker re-reads
                # for completion, preserving navigation and concurrent sibling turns.
                self.pool.submit(self._run, book["id"], nid, msg["id"], lease, book["project"],
                                 records, question, summary)
            except BaseException:
                if lease:
                    lease.close()
                raise
        return book

    def _run(self, sid, nid, mid, lease, project, records, question, summary):
        with lease:
            try:
                resolve = None if summary or not project else lambda: self._project(project)["root"]
                cwd = self.books.folder / "workdir" / sid
                cwd.mkdir(mode=0o700, parents=True, exist_ok=True)
                text, model = self.answer(cwd=cwd, resolve_project=resolve, records=records,
                                          question=question, summary=summary)
                result = dict(status="done", answer=_text(text, 120000), model=model)
            except (OSError, RuntimeError, ValueError) as exc:
                result = dict(status="error", error=str(exc)[:500] or "回答失败，请重试")
            except Exception as exc:
                result = dict(status="error", error=f"回答中断（{type(exc).__name__}），请重试")
            with self.books.edit(sid) as book:
                latest = _node(book, nid)["messages"][-1]
                if latest["id"] == mid and latest["status"] == "pending":
                    latest.update(result)
                    book["updated"] = timestamp()
                Path(lease.name).unlink(missing_ok=True)
