"""Collaboration lifecycle and command dispatch. Shared by the desktop and CLI."""
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from types import SimpleNamespace

import bridge
from workspace import require, text_field
from . import spaces
from .coordinator import Coordinator
from .planning import Planner


class Collaboration:
    def __init__(self, base, catalog, models, executor, converse, planner):
        self.base = base
        self._executor = executor
        self.catalog = catalog
        self.models = models
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="bridge")
        self._writes = Lock()
        self._closed = False
        self.coord = Coordinator(self, converse)
        self.planner = Planner(self, planner)

    def launch(self, args, jobs, batch=None):
        futures = [self._pool.submit(bridge.run_one, self.base, args, job, self._executor) for job in jobs]
        if batch:
            self.coord.watch(args.space, batch, futures)

    def stop_accepting(self):
        with self._writes:
            self._closed = True

    def shutdown(self, wait):
        self.planner.pool.shutdown(wait=wait)
        self._pool.shutdown(wait=wait)
        self.coord.pool.shutdown(wait=wait)

    def saved_feature(self, sid, fid):
        """Read a saved card without looking up any project or probing the Git roots."""
        space = spaces.get_space(bridge.read_state(self.base, spaces=True), sid)
        feature = bridge.feature(space["features"], fid)
        return dict(feature, rev=spaces.revision(sid, fid, feature))

    def handle(self, op, req):
        if op in ("saveCapability", "analyzeCapability"):
            return self.planner.capability(req, analyze=op == "analyzeCapability")
        if op == "autoplan":
            return self.planner.start(req)
        if op == "setModels":
            require(req.keys() == {"space", "models", "previous"}, "模型设置参数无效")
            sid = text_field(req, "space")
            settings = req["models"]
            spaces.validate_settings(settings, self.models)
            with self._writes, bridge.transaction(self.base, spaces=True) as boards:
                require(not self._closed, "看板已关闭")
                space = spaces.get_space(boards, sid)
                require(req["previous"] == spaces.model_settings(space), "模型设置已变化，请重新打开设置")
                space["models"] = dict(settings)
                return dict(models=spaces.model_settings(space))
        if op in ("dialog", "conversation", "adopt", "resetDialog"):
            return self.coord.handle(op, req)
        if op == "spaces":
            require(not req, "查询参数错误")
            return spaces.list_spaces(bridge.read_state(self.base, spaces=True))
        if op == "list":
            require(req.keys() == {"space"}, "请选择协作空间")
            sid = text_field(req, "space")
            return spaces.view(sid, spaces.get_space(bridge.read_state(self.base, spaces=True), sid))

        require(op in ("spaceNew", "spaceEdit", "refresh", "new", "edit", "add", "plan", "run",
                       "revise", "verify", "accept", "confirm-access", "closeFeature", "reopenFeature"),
                "不支持此看板操作")
        override = None
        if op in ("plan", "run", "revise") and "model" in req:
            override = (text_field(req, "model", optional=True), text_field(req, "effort", optional=True))
            if any(override):
                spaces.validate_selection(self.models(), *override)
            req.pop("model")
            req.pop("effort", None)
        # Detaching must also work when the old project no longer exists in Codex.
        local = op in ("confirm-access", "closeFeature", "reopenFeature")
        catalog = {} if local else self.catalog()
        jobs = []
        batch = None
        with self._writes:
            require(not self._closed, "看板已关闭")
            with bridge.transaction(self.base, spaces=True) as boards:
                if op in ("spaceNew", "spaceEdit"):
                    return spaces.save_space(boards, req, op, catalog)
                sid = text_field(req, "space")
                req.pop("space")
                space = spaces.get_space(boards, sid)
                data = space["features"]
                route = spaces.router(space, catalog)
                if op == "refresh":
                    require(not req, "刷新参数错误")
                    bridge.refresh(data, route=route)
                    return spaces.view(sid, space)
                if op == "new":
                    fid = "F" + str(len(data) + 1)
                else:
                    fid = text_field(req, "fid")
                    req.pop("fid")
                    feature = bridge.feature(data, fid)
                    require(req.pop("rev", None) == spaces.revision(sid, fid, feature), "需求已更新，请刷新后再操作")
                    if op in ("closeFeature", "reopenFeature"):
                        require(req.keys() == {"confirm"} and req["confirm"] is True, "请确认关闭或重新打开需求")
                        bridge.set_closed(feature, op == "closeFeature")
                        return dict(spaces.view(sid, space), fid=fid)
                    require(not feature.get("closed"), "需求已关闭，请先重新打开")
                    require(not feature["accepted"], "需求已验收")
                    require(not bridge.researching(feature), "自主规划中，请等待本轮结束")
                    require("planning" not in feature or op not in ("add", "edit", "plan", "confirm-access"),
                            "自主规划的分工需要整体复核，请补充说明后重新规划")
                    require("token" not in (feature["verification"] or {}), "联测进行中，请等待结果")

                if op == "confirm-access":
                    # A manual access check cannot authorize execution or satisfy a dependency.
                    require(req.keys() == {"target", "confirm", "evidence"} and req["confirm"] is True,
                            "请明确确认本次访问结果")
                    target = text_field(req, "target")
                    evidence = text_field(req, "evidence")
                    task = bridge.get_task(feature, target)
                    require(task["state"] == "blocked" and not task["plan"] and not task["job"],
                            "只允许人工确认受阻的只读任务")
                    task.update(state="access_confirmed", summary="访问成功（人工确认） · " + evidence,
                                tests="", risk="")
                    bridge.log(task, task["summary"])
                    return dict(space=sid, fid=fid, feature=dict(feature, rev=spaces.revision(sid, fid, feature)))

                if op in ("new", "edit"):
                    require(req.keys() <= {"title", "description", "original", "criteria", "tasks", "refiner"}, "需求参数错误")
                    spaces.check_refiner(space, fid, req)
                    if op == "edit":
                        require(all(t["state"] == "todo" for t in feature["tasks"].values()),
                                "只可编辑未派发的需求")
                        for key in ("original", "refiner", "description"):
                            if feature.get(key):
                                if key == "original":
                                    req[key] = feature[key]
                                else:
                                    req.setdefault(key, feature[key])
                    draft = spaces.build_draft(req, route)
                    require(not any({k:v for k,v in other.items() if k not in ("archives", "closed")} == draft
                                    for key, other in data.items() if key != fid and not other.get("closed")),
                            "相同草稿已存在")
                    if op == "edit" and feature.get("archives"):
                        draft.update(archives=feature["archives"], closed=False)
                    data[fid] = draft
                elif op == "add":
                    bridge.add(feature, *spaces.parse_task(req), route=route)
                elif op in ("plan", "run", "revise"):
                    stage = "plan" if op == "plan" else "run"
                    model, effort = override or spaces.select_model(spaces.model_settings(space), stage)
                    preserve = req.pop("preserve", {}) if op in ("run", "revise") else {}
                    summarize = req.pop("summarize", False)
                    require(type(summarize) is bool, "汇总选项无效")
                    require(req.keys() <= {"targets", "note", "confirm"} and req.get("confirm") is True,
                            "请明确确认本次派工")
                    targets = req.get("targets")
                    require(isinstance(targets, list) and targets and all(isinstance(t, str) for t in targets),
                            "请选择要派发的项目")
                    require(isinstance(preserve, dict) and all(
                        k in targets and isinstance(v, str) and v and
                        feature["tasks"].get(k, {}).get("stamp") == v and feature["tasks"][k]["files"]
                        for k, v in preserve.items()), "工作区确认与本次目标或快照不一致")
                    note = text_field(req, "note", optional=op != "revise")
                    require(op != "revise" or len(targets) == 1, "返工须指定唯一目标")
                    args = SimpleNamespace(cmd=op, fid=fid, targets=targets, note=note,
                                           allow_dirty=False, preserve=preserve, space=sid, model=model, effort=effort)
                    occupied = list(bridge.all_features(self.base, boards, spaces=True))
                    jobs = bridge.prepare(data, args, route=route, occupied=occupied, space_name=space["name"])
                    if summarize:
                        batch = self.coord.reserve(space, args)
                elif op == "verify":
                    require(req.keys() == {"verdict", "evidence"} and req["verdict"] in ("pass", "fail"),
                            "请选择联测结果并填写证据")
                    params = SimpleNamespace(cmd=op, verdict=req["verdict"], evidence=text_field(req, "evidence"))
                    bridge.finish(feature, params, route=route)
                else:
                    require(req.keys() == {"confirm"} and req["confirm"] is True, "请明确确认验收")
                    bridge.finish(feature, SimpleNamespace(cmd=op, confirm=True), route=route)

            if jobs:
                self.launch(args, jobs, batch)
            return dict(spaces.view(sid, space), fid=fid)
