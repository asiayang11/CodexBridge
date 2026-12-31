"""Local learning notebooks. Each node owns only its own turns, never a copy of its parents."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import uuid

from workspace import atomic, require, timestamp
from learning.context import _subtree


def _id():
    return uuid.uuid4().hex


def node(title, parent="", anchor="", quote=""):
    return dict(id=_id(), title=title, parent=parent, anchor=anchor, quote=quote, scroll=0, messages=[])


def new_space(name, project=None):
    root = node("主线")
    return dict(id=_id(), name=name, project=project, example=False, archived=False,
                active=root["id"], root=root["id"], updated=timestamp(), nodes={root["id"]: root})


def preview_title(question):
    """Compact local preview for pending/failed requests and older question-derived names."""
    text = " ".join(question.split())
    if len(text) <= 16:
        return text
    text = re.sub(r"^(?:请问|麻烦|请|能否|帮我|你能|给我|详细|解释一下|介绍一下|讲一下|说一下|分析一下|\s)+", "", text).strip() or text
    parts = re.split(r"[。！？!?，,；;]", text)
    topic = next((part.strip() for part in parts if len(part.strip()) >= 4), text)
    return topic if len(topic) <= 20 else topic[:19].rstrip() + "…"


def branch(space, parent, anchor, quote, question):
    require(any(m["id"] == anchor and m["status"] == "done" for m in parent["messages"]),
            "只能从当前会话已完成的回答分叉")
    child = node(preview_title(question), parent["id"], anchor, quote)
    space["nodes"][child["id"]] = child
    space["active"] = child["id"]
    return child


def _check_selection(expected, actual):
    require(isinstance(expected, list) and all(isinstance(key, str) for key in expected)
            and len(expected) == len(actual) and set(expected) == set(actual),
            "分支范围已变化，请刷新后重新确认删除")


def _require_idle(nodes):
    require(not any(m["status"] == "pending" for node in nodes for m in node["messages"]),
            "有分支正在回答，请先停止或等待完成再删除")


def delete_branch(book, nid, mode, descendants):
    nodes = book["nodes"]
    require(not book["archived"], "请先恢复已归档的学习空间")
    require(isinstance(nid, str) and nid in nodes, "找不到当前学习分支")
    require(nid != book["root"], "不能删除根分支，如需删除请删除整个学习空间")
    require(mode in ("promote", "subtree"), "请选择有效的分支删除方式")
    target = nodes[nid]
    parent = target["parent"]
    require(parent in nodes, "找不到父分支")
    subtree = {item["id"]: item for item in _subtree(nodes, nid)}
    _check_selection(descendants, subtree.keys() - {nid})
    _require_idle(subtree.values())

    if mode == "promote":
        # The surviving branches inherit the original cutoff in their new parent.
        # Their own quotes referenced an answer that is about to disappear.
        for item in subtree.values():
            if item["parent"] == nid:
                item.update(parent=parent, anchor=target["anchor"], quote=target["quote"])
        del nodes[nid]
    else:
        for key in subtree:
            del nodes[key]
    if book["active"] not in nodes:
        book["active"] = parent
    book["updated"] = timestamp()


def turn(question, *, answer="", summary=False, scope=0):
    return dict(id=_id(), kind="summary" if summary else "ask", question=question, answer=answer,
                status="done" if answer else "pending", error="", created=timestamp(),
                model="", scope=scope)


def example_space():
    source = Path(__file__).resolve().parents[1] / "examples" / "onlineps.json"
    sample = json.loads(source.read_text(encoding="utf-8"))
    space = new_space(sample["name"])
    space["example"] = True
    nodes = []
    for item in sample["nodes"]:
        if not nodes:
            current = space["nodes"][space["root"]]
        else:
            parent = nodes[item["parent"]]
            anchor = parent["messages"][item["anchor"]]["id"]
            current = node(item["title"], parent["id"], anchor)
            space["nodes"][current["id"]] = current
        current["messages"] = [turn(q, answer=a) for q, a in item["turns"]]
        nodes.append(current)
    return space


def card(space):
    info = {k: space[k] for k in ("id", "name", "project", "example", "archived", "active", "updated")}
    return dict(info, count=len(space["nodes"]) - 1, activeTitle=space["nodes"][space["active"]]["title"])


class Notebooks:
    """Hold the lock only during local read/modify/write. Readers see atomic snapshots."""

    def __init__(self, base):
        self.folder = Path(base) / ".bridge" / "learning"

    def read(self, sid):
        return self.snapshot(sid)[0]

    def snapshot(self, sid, since=None):
        """Match a cursor against the exact file being read, even across atomic replacement."""
        require(isinstance(sid, str) and re.fullmatch("[0-9a-f]{32}", sid), "学习空间 ID 无效")
        path = self.folder / (sid + ".json")
        try:
            with path.open(encoding="utf-8") as stream:
                info = os.fstat(stream.fileno())
                version = f"{info.st_dev}:{info.st_ino}:{info.st_mtime_ns}:{info.st_ctime_ns}:{info.st_size}"
                if version == since:
                    return None, version
                book = json.load(stream)
            # Older versions used the first 42 characters of the question verbatim.
            # Only shorten exact matches. Leave curated and manually edited names alone.
            for item in book["nodes"].values():
                if item.get("titleSource") or not item["parent"] or not item["messages"]:
                    continue
                question = " ".join(item["messages"][0]["question"].split())
                if len(question) > 20 and item["title"] == question[:42] + ("…" if len(question) > 42 else ""):
                    item["title"] = preview_title(question)
            return book, version
        except FileNotFoundError:
            raise ValueError("找不到学习空间") from None

    @contextmanager
    def _lock(self, mode):
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.folder / "lock").open("a") as lock:
            fcntl.flock(lock, mode)
            yield

    def _list_locked(self):
        paths = sorted(self.folder.glob("*.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True)
        return sorted((card(self.read(p.stem)) for p in paths), key=lambda c: c["updated"], reverse=True)

    def list(self):
        # Keep files present from directory enumeration through the final read.
        with self._lock(fcntl.LOCK_SH):
            return self._list_locked()

    def delete(self, sid, name, nodes):
        with self._lock(fcntl.LOCK_EX):
            book = self.read(sid)
            require(name == book["name"], "学习空间名称不匹配，请重新确认删除")
            _check_selection(nodes, book["nodes"])
            _require_idle(book["nodes"].values())
            (self.folder / (sid + ".json")).unlink()

    @contextmanager
    def edit(self, sid=None, *, create=None):
        with self._lock(fcntl.LOCK_EX):
            if create is example_space:
                # Reopening the example must retain all user-added branches.
                sid = next((s["id"] for s in self._list_locked() if s["example"]), None)
            space = self.read(sid) if sid is not None else create()
            before = json.dumps(space, ensure_ascii=False) if sid is not None else None
            yield space
            after = json.dumps(space, ensure_ascii=False)
            if after != before:
                atomic(self.folder / (space["id"] + ".json"), after)
