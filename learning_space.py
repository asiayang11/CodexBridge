"""Local learning notebooks. Each node owns only its own turns, never a copy of its parents."""
from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
import re
import uuid

from bridge import atomic, require, timestamp


def _id():
    return uuid.uuid4().hex


def node(title, parent="", anchor="", quote=""):
    return dict(id=_id(), title=title, parent=parent, anchor=anchor, quote=quote, scroll=0, messages=[])


def new_space(name, project=None):
    root = node("主线")
    return dict(id=_id(), name=name, project=project, example=False, archived=False,
                active=root["id"], root=root["id"], updated=timestamp(), nodes={root["id"]: root})


def branch(space, parent, anchor, quote, question):
    require(any(m["id"] == anchor and m["status"] == "done" for m in parent["messages"]),
            "只能从当前会话已完成的回答分叉")
    title = " ".join(question.split())
    child = node(title[:42] + ("…" if len(title) > 42 else ""), parent["id"], anchor, quote)
    space["nodes"][child["id"]] = child
    space["active"] = child["id"]
    return child


def turn(question, *, answer="", summary=False, scope=0):
    return dict(id=_id(), kind="summary" if summary else "ask", question=question, answer=answer,
                status="done" if answer else "pending", error="", created=timestamp(),
                model="", scope=scope)


def example_space():
    source = Path(__file__).parent / "examples" / "onlineps.json"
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
        require(isinstance(sid, str) and re.fullmatch("[0-9a-f]{32}", sid), "学习空间 ID 无效")
        path = self.folder / (sid + ".json")
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise ValueError("找不到学习空间") from None

    def list(self):
        paths = sorted(self.folder.glob("*.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True)
        return sorted((card(self.read(p.stem)) for p in paths), key=lambda c: c["updated"], reverse=True)

    @contextmanager
    def edit(self, sid=None, *, create=None):
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.folder / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if create is example_space:
                # Reopening the example must retain all user-added branches.
                sid = next((s["id"] for s in self.list() if s["example"]), None)
            space = self.read(sid) if sid is not None else create()
            before = json.dumps(space, ensure_ascii=False) if sid is not None else None
            yield space
            after = json.dumps(space, ensure_ascii=False)
            if after != before:
                atomic(self.folder / (space["id"] + ".json"), after)
