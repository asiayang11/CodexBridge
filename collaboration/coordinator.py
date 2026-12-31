"""Space chat, isolated requirement refinement and read-only proposals.

A model has no Dashboard handle. Its output is data. Only start_plan() can
translate that data into work and it always constructs a fresh plan request.
"""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import os
import re
import uuid

import bridge
from workspace import require, text_field
from . import coordination_prompts as prompts
from . import spaces
import transport


def _key():
    return uuid.uuid4().hex


def _message(dialog, role, text, **extra):
    item = dict(id=_key(), role=role, text=text, **extra)
    dialog["messages"].append(item)
    return item


def _running(dialog):
    if not dialog.get("token"):
        return False
    try:
        os.kill(dialog["pid"], 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _dialog(space, session):
    return space.setdefault("dialogs", {}).setdefault(session, dict(messages=[], thread=""))


def _begin(dialog, phase):
    require(not _running(dialog), "本会话正在处理上一条消息，请等回执")
    if dialog.get("token"):
        _message(dialog, "system", "上次会话中断。请先核对需求状态，未自动重发。")
    dialog.update(token=_key(), pid=os.getpid(), phase=phase)
    return dialog["token"]


def _finish(dialog):
    dialog.update(token="", pid=0, phase="")


def _view(sid, space, session):
    require(session == "main" or session in space.get("dialogs", {}), "找不到该会话")
    d = space.get("dialogs", {}).get(session, {})
    working = _running(d)
    waiting = sum(_running(batch) for batch in d.get("batches", {}).values())
    messages = d.get("messages", [])[-80:]
    # Only the newest non-batch suggestion has controls. Keep its text but retire
    # the controls if the user closed, reopened or otherwise changed that card.
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if m.get("batch"):
            continue
        proposal = m.get("proposal", {})
        fid = proposal.get("fid")
        if fid and not m.get("used"):
            card = space["features"].get(fid)
            if not card or card.get("closed") or proposal.get("rev") != spaces.revision(sid, fid, card):
                messages[i] = dict(m, proposal={}, text=m["text"] + "\n需求已变化，原建议已失效。")
        break
    if (d.get("token") and not working) or len(d.get("batches", {})) > waiting:
        messages = messages + [dict(role="system", text="上轮中断，请先核对卡片，未自动重发。")]
    return dict(session=session, busy=bool(working or waiting), working=working, waiting=waiting,
                phase=d.get("phase", "") if working else (f"{waiting} 批任务等待回执" if waiting else ""),
                messages=messages, guidance=d.get("guidance", space.get("guidance", "")),
                original=d.get("original", ""))


def _input(req, name, limit, optional=False):
    s = text_field(req, name, optional=optional)
    require(len(s) <= limit, f"{name} 不能超过 {limit} 字")
    return s


def _form(raw):
    require(isinstance(raw, dict) and raw.keys() <= {"title","description","criteria","tasks"},
            "优化草稿字段无效")
    rows = raw.get("tasks", [])
    require(isinstance(rows, list), "草稿项目列表无效")
    draft = {k: _input(raw, k, 12000, True) for k in ("title", "description", "criteria")}
    draft["tasks"] = []
    for row in rows:
        require(isinstance(row, dict), "草稿任务格式错误")
        require(row.keys() <= {"target","scope","after"}, "无效的草稿任务字段")
        after = row.get("after", [])
        require(isinstance(after, list) and all(isinstance(t, str) for t in after), "草稿依赖无效")
        draft["tasks"].append(dict(target=text_field(row, "target"), scope=_input(row, "scope", 8000, True), after=after))
    return draft


def _suggestion(space, sid, output):
    """Validate against the snapshot used for this turn. Never trust model paths."""
    op = output["action"]
    if op == "chat":
        return {}
    routes = {r["target"]: r["roots"] for r in space["routes"]}

    def resolve(target):
        require(target in routes, "建议包含空间外项目，请让协调 Agent 重新选择目标")
        return target, routes[target]

    proposed = dict(output)
    proposed.pop("reply")
    if op == "draft":
        spaces.build_draft(proposed, resolve)
    else:
        f = bridge.feature(space["features"], proposed["fid"])
        require(not f.get("closed"), "该需求已关闭，重新打开并分配项目后再分析")
        require(not f["accepted"], "不能向已验收需求派发任务")
        allowed = {"plan": {"todo", "planned", "stale", "blocked", "review"},
                   "run": {"planned"}, "revise": {"review", "blocked"}}
        for target in proposed["targets"]:
            resolve(target)
            t = bridge.get_task(f, target)
            require(t["state"] in allowed[op] and (op == "plan" or t["plan"]),
                    f"{target} 尚未就绪，请先查看需求或进行只读规划")
        proposed["rev"] = spaces.revision(sid, proposed["fid"], f)
    return proposed


class Coordinator:
    def __init__(self, board, converse):
        self.board = board
        self.converse = converse
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="coord")

    def transaction(self):
        return bridge.transaction(self.board.base, spaces=True)

    def handle(self, op, req):
        sid = text_field(req, "space")
        if op == "conversation":
            require(req.keys() == {"space","session"}, "会话查询参数错误")
            space = spaces.get_space(bridge.read_state(self.board.base, spaces=True), sid)
            return _view(sid, space, text_field(req, "session"))
        if op == "resetDialog":
            require(req.keys() == {"space", "session"} and req["session"] == "main", "只能重置协调会话")
            with self.transaction() as boards:
                space = spaces.get_space(boards, sid)
                d = _dialog(space, "main")
                require(not _view(sid, space, "main")["busy"], "请等待本次操作结束")
                d["thread"] = ""
                _finish(d)
                _message(d, "system", "已开始新会话。之前的消息仅保留在记录中。")
                return _view(sid, space, "main")
        if op == "adopt":
            require(req.keys() == {"space","message","confirm"} and req["confirm"] is True,
                    "请核对只读派发建议")
            return self.start_plan(sid, text_field(req, "message"))
        require(op == "dialog", "未知会话操作")
        mode = text_field(req, "mode")
        fields = {"chat": {"text", "auto"}, "summary": {"fid"},
                  "refine": {"text","session","draft","guidance"}}
        require(mode in fields and req.keys() <= fields[mode] | {"mode","space"}, "会话请求字段无效")
        auto = req.get("auto", False)
        require(type(auto) is bool, "自动只读选项无效")
        text = _input(req, "text", 12000, mode == "summary")
        fid = text_field(req, "fid") if mode == "summary" else ""
        session = "main"
        draft, guidance, summary_rev = None, "", ""
        with self.board._writes:
            require(not self.board._closed, "看板已关闭")
            with self.transaction() as boards:
                space = spaces.get_space(boards, sid)
                if mode == "refine":
                    if "session" in req:
                        session = text_field(req, "session")
                        require(session != "main" and session in space.get("dialogs", {}), "优化会话不属于该空间")
                        require(not spaces.archived_refiner(space, session), "旧优化会话已归档，请重新分析")
                    else:
                        session = "draft-" + _key()
                    draft = _form(req.get("draft"))
                    guidance = _input(req, "guidance", 4000, True)
                    space["guidance"] = guidance
                if mode == "summary":
                    card = bridge.feature(space["features"], fid)
                    require(not card.get("closed"), "该需求已关闭，不能汇总")
                    require(card["tasks"], "请先分配项目并重新分析")
                    summary_rev = spaces.revision(sid, fid, card)
                    text = f"汇总 {fid} 的现有回执、风险和下一步。"
                d = _dialog(space, session)
                token = _begin(d, {"refine":"优化需求中", "summary":"汇总回执中", "chat":"分析中"}[mode])
                if draft is not None:
                    d.setdefault("original", draft["description"] or draft["title"] or text)
                    d["guidance"] = guidance
                _message(d, "user", text, auto=auto)
                view = _view(sid, space, session)
            self.pool.submit(self._turn, sid, session, token, mode, text,
                             draft=draft, guidance=guidance, fid=fid, auto=auto, summary_rev=summary_rev)
        return view

    def _bind(self, sid, session, token, tid):
        with self.transaction() as boards:
            d = self._current(boards, sid, session, token)
            require(tid and d["thread"] in ("", tid), "协调会话标识不一致")
            require(not any(other is not d and other.get("thread") == tid
                            for s in boards.values() for other in s.get("dialogs", {}).values()),
                    "不可跨会话复用线程")
            require(not any(task["thread"] == tid for _, f in bridge.all_features(self.board.base, boards, spaces=True)
                            for task in f["tasks"].values()), "协调器不能接管项目会话")
            d["thread"] = tid

    @staticmethod
    def _current(boards, sid, session, token):
        d = boards[sid]["dialogs"][session]
        require(token and d.get("token") == token, "会话已更新")
        require(session == "main" or not spaces.archived_refiner(boards[sid], session), "旧优化会话已归档，请重新分析")
        return d

    def _error(self, sid, session, token, exc):
        with self.transaction() as boards:
            d = boards[sid].get("dialogs", {}).get(session)
            if d and d.get("token") == token:
                msg = str(exc)[:350] if isinstance(exc, (RuntimeError, ValueError)) else type(exc).__name__
                _message(d, "system", "操作未完成 · " + msg, error=True)
                _finish(d)

    def _turn(self, sid, session, token, mode, text, *, draft=None, guidance="", fid="", targets=(),
              auto=False, expected=None, summary_rev=""):
        try:
            boards = bridge.read_state(self.board.base, spaces=True)
            space = boards[sid]
            d = self._current(boards, sid, session, token)
            if mode == "summary":
                self._check_summary(space, sid, fid, expected, summary_rev)
            cwd = self.board.base / ".bridge" / "dialog-workdir" / sid / session
            cwd.mkdir(mode=0o700, parents=True, exist_ok=True)
            prompt = prompts.prompt(mode, space, text, draft=draft, guidance=guidance, fid=fid, targets=targets)
            model, effort = spaces.select_model(spaces.model_settings(space), "refine" if mode == "refine" else "chat")
            reported, sent = [], []
            raw = (self.converse or transport.converse)(
                model=model, on_model=reported.append, effort=effort, on_effort=sent.append,
                cwd=str(cwd.resolve()), prompt=prompt, thread_id=d["thread"], schema=prompts.schema(mode),
                on_bound=lambda tid: self._bind(sid, session, token, tid))
            output = prompts.parse(mode, raw)
            proposal = _suggestion(space, sid, output)
            send = auto and output["action"] in ("draft", "plan")
            with self.transaction() as live:
                d = self._current(live, sid, session, token)
                require(spaces.space_rev(sid, space) == spaces.space_rev(sid, live[sid]), "空间项目已改变，请重新分析")
                if mode == "summary":
                    self._check_summary(live[sid], sid, fid, expected, summary_rev)
                if proposal.get("fid"):
                    target = proposal["fid"]
                    require(proposal["rev"] == spaces.revision(sid, target, live[sid]["features"][target]),
                            "需求已变化，请重新分析")
                item = _message(d, "assistant", output["reply"], proposal=proposal, batch=bool(expected),
                                spaceRev=spaces.space_rev(sid, space), fid=fid,
                                model=reported[-1] if reported else "", effort=sent[-1] if sent else "", stage=mode)
                if send:
                    d["phase"] = "准备只读派发"
                else:
                    _finish(d)
            if send:
                self.start_plan(sid, item["id"], token)
        except Exception as exc:
            self._error(sid, session, token, exc)
        finally:
            if session == "main" and not expected:
                self._drain(sid)

    def start_plan(self, sid, message, token=None):
        """Consume a proposal once. Commit the draft and its reservations together."""
        catalog = self.board.catalog()
        with self.board._writes:
            require(not self.board._closed, "看板已关闭")
            with self.transaction() as boards:
                space = spaces.get_space(boards, sid)
                d = _dialog(space, "main")
                require((token and d.get("token") == token) or (not token and not _running(d)),
                        "协调会话正在处理其他请求")
                commands = [m for m in d["messages"] if not m.get("batch")]
                item = commands[-1] if commands else {}
                require(not item.get("used") and item.get("id") == message
                        and item.get("spaceRev") == spaces.space_rev(sid, space),
                        "建议已失效，请重新分析")
                p = item.get("proposal", {})
                require(p.get("action") in ("draft", "plan"), "仅支持只读派发建议")
                if token:
                    named = set(re.findall(r"@[\w.-]+(?:/[\w.-]+)?", commands[-2]["text"]))
                    proposed = set(p["targets"]) or {row["target"] for row in p["tasks"]}
                    require(not named or proposed <= named, "建议超出了点名目标，未自动派发，请检查分工")
                data = space["features"]
                route = spaces.router(space, catalog)
                if p["action"] == "draft":
                    f = spaces.build_draft(p, route)
                    require(f["tasks"], "请先分配项目")
                    require(not any(x["title"] == f["title"] and x["criteria"] == f["criteria"]
                                    for x in data.values()), "同名同验收条件的需求已存在，请使用原需求编号")
                    fid = "F" + str(len(data)+1)
                    f["original"] = commands[-2]["text"]
                    data[fid] = f
                    targets = list(f["tasks"])
                else:
                    fid, targets = p["fid"], p["targets"]
                    f = bridge.feature(data, fid)
                    require(not f.get("closed"), "该需求已关闭，不能派发")
                    require(p["rev"] == spaces.revision(sid, fid, f), "需求已更新，请重新分析")
                    require(not f["accepted"] and not (f.get("verification") or {}).get("token"), "当前不能派发")
                    if token:
                        require(all(f["tasks"][k]["state"] in {"todo","planned","stale"} for k in targets),
                                "受阻或已执行的任务需手动核对，未自动重试")
                model, effort = spaces.select_model(spaces.model_settings(space), "plan")
                args = SimpleNamespace(cmd="plan", space=sid, fid=fid, targets=targets,
                                       note=p["note"], allow_dirty=False, model=model, effort=effort)
                occupied = list(bridge.all_features(self.board.base, boards, spaces=True))
                jobs = bridge.prepare(data, args, route=route, occupied=occupied, space_name=space["name"])
                item["used"] = fid
                batch = self.reserve(space, args, token)
                view = _view(sid, space, "main")
            self.board.launch(args, jobs, batch)
        return dict(view, fid=fid)

    def reserve(self, space, args, token=None):
        d = _dialog(space, "main")
        if token:
            require(d.get("token") == token, "派发请求已失效")
            _finish(d)
        batch = _key()
        tasks = space["features"][args.fid]["tasks"]
        batches = d.setdefault("batches", {})
        for old in list(batches):
            if not _running(batches[old]):
                del batches[old]
                _message(d, "system", "先前的汇总已中断，请核对回执后手动汇总。", batch=True)
        batches[batch] = dict(token=batch, pid=os.getpid(), fid=args.fid, ready=False,
                              jobs={k:tasks[k]["job"] for k in args.targets})
        label = {"plan":"只读规划", "run":"已确认执行", "revise":"已确认返工"}[args.cmd]
        selection = (args.model or "Codex 默认") + (f" · {args.effort}" if args.effort else "")
        _message(d, "system", f"{args.fid} · {label} · " + "、".join(args.targets) + " · " + selection,
                 fid=args.fid, batch=True)
        return batch

    @staticmethod
    def _check_summary(space, sid, fid, expected, summary_rev):
        card = bridge.feature(space["features"], fid)
        tasks = card["tasks"]
        if expected:
            valid = all(k in tasks and not tasks[k]["job"] and tasks[k].get("last_job") == job
                        and tasks[k]["state"] in {"review","planned","blocked"}
                        for k, job in expected.items())
        else:
            valid = summary_rev == spaces.revision(sid, fid, card)
        require(not card.get("closed") and valid, f"{fid} 回执已变化，已停用旧汇总，请查看最新卡片")

    def watch(self, sid, token, futures):
        # Callbacks never wait for slower workers or occupy a chat worker.
        def done(_):
            if all(f.done() for f in futures):
                self.pool.submit(self._ready, sid, token, any(f.exception() for f in futures))
        for future in futures:
            future.add_done_callback(done)

    def _ready(self, sid, token, failed):
        with self.transaction() as boards:
            d = _dialog(boards[sid], "main")
            batch = d["batches"].get(token)
            if not batch or batch["ready"]:
                return
            if failed:
                del d["batches"][token]
                _message(d, "system", "未收齐项目回执，请查看卡片并核对工作区。", batch=True, error=True)
                return
            batch["ready"] = True
        self._drain(sid)

    def _drain(self, sid):
        # Serialize actual model turns. The user can still ask questions while projects run.
        while True:
            with self.transaction() as boards:
                d = _dialog(boards[sid], "main")
                if _running(d):
                    return
                batch = next((b for b in d.get("batches", {}).values() if b["ready"] and _running(b)), None)
                if not batch:
                    return
                del d["batches"][batch["token"]]
                token = _begin(d, "汇总回执中")
            self._turn(sid, "main", token, "summary", "汇总本批实际回执并说明下一步。",
                       fid=batch["fid"], targets=list(batch["jobs"]), expected=batch["jobs"])
