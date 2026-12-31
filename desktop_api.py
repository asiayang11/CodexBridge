"""Local collaboration spaces. Requests may select catalog roots, never supply commands."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
from threading import Lock
from types import SimpleNamespace
import uuid

import bridge
from learning.service import Learning
from workspace import require
import transport

SPACE_HOME = Path.home() / "Library/Application Support/CodexBridge"


def _revision(*values):
    return sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def _text(obj, key, *, optional=False):
    value = obj.get(key, "")
    require(isinstance(value, str) and "\x00" not in value and (optional or value.strip()),
            f"请检查 {key} 内容")
    return value.strip()


def _catalog(provider):
    result = {}
    for project in provider():
        key = _text(project, "id")
        require(key not in result, "Codex 项目 ID 重复，请刷新项目列表")
        roots = []
        for raw in project["roots"]:
            if isinstance(raw, str) and Path(raw).is_absolute():
                root = str(Path(raw).resolve())
                if root != "/" and root not in roots:
                    roots.append(root)
        if roots:
            result[key] = dict(id=key, name=_text(project, "name"), roots=roots)
    return result


def _links(rows, catalog):
    require(isinstance(rows, list), "请按列表选择关联项目")
    result, seen, used = [], set(), set()
    for row in rows:
        require(isinstance(row, dict) and row.keys() == {"id", "roots"}, "关联项目格式错误")
        key = _text(row, "id")
        require(key in catalog and key not in seen, "项目不存在或重复关联")
        roots = row["roots"]
        require(isinstance(roots, list) and roots and all(isinstance(r, str) and
                r in catalog[key]["roots"] for r in roots), "只能选择该 Codex 项目的已登记目录")
        require(len(set(roots)) == len(roots) and not used.intersection(roots),
                "同一仓库只能分配给一个项目，请取消重复目录")
        result.append(dict(id=key, roots=list(roots)))
        seen.add(key)
        used.update(roots)
    return result


def _slug(value):
    return re.sub(r"[^\w.-]+", "-", value).strip("-") or "project"


def _routes(links, catalog, previous):
    """Retain aliases across renames and reordering, never redirect existing assignments."""
    saved = {(r["id"], tuple(r["roots"])): r["target"] for r in previous}
    reserved = set(saved.values())
    routes = []

    def assign(roots, preferred):
        target = saved.get((key, tuple(roots)))
        if not target:
            target, suffix = preferred, 1
            while target in reserved:
                suffix += 1
                target = f"{preferred}-{suffix}"
        reserved.add(target)
        routes.append(dict(id=key, target=target, label=label, roots=roots))

    for link in links:
        key, roots = link["id"], link["roots"]
        label = catalog[key]["name"]
        prefix = "@" + _slug(label)
        for root in roots:
            suffix = "/" + _slug(Path(root).name) if len(roots) > 1 else ""
            assign([root], prefix + suffix)
        if len(roots) > 1:
            assign(roots, prefix + "/all")
    return routes


def _router(space, catalog):
    allowed = {r["target"]: r for r in space["routes"]}

    def resolve(target):
        require(target in allowed, "请选择本空间的已关联目标")
        selected = allowed[target]
        trusted = catalog.get(selected["id"], {}).get("roots", [])
        require(all(r in trusted for r in selected["roots"]),
                "该项目的 Codex 目录已变化，请重新核对关联")
        return target, selected["roots"]
    return resolve


def _space(data, sid):
    require(sid in data, "找不到所选协作空间")
    return data[sid]


def _archived_refiner(space, session):
    return any(a.get("refiner") == session for f in space["features"].values() for a in f.get("archives", []))


def _space_rev(sid, space):
    return _revision(sid, space["name"], space["links"], space["routes"])


def _spaces(data):
    return dict(spaces=[dict(id=sid, name=s["name"], links=s["links"], rev=_space_rev(sid, s),
                             count=sum(not f.get("closed") for f in s["features"].values()),
                             closedCount=sum(bool(f.get("closed")) for f in s["features"].values()))
                        for sid, s in data.items()])


def _save_space(data, req, op, catalog):
    old = {}
    if op == "spaceEdit":
        sid = _text(req, "space")
        req.pop("space")
        old = _space(data, sid)
        require(req.pop("rev", None) == _space_rev(sid, old), "空间已更新，请刷新后再操作")
    else:
        sid = uuid.uuid4().hex
    require(req.keys() == {"name", "links"}, "请填写空间名称及关联项目")
    name = _text(req, "name")
    links = _links(req["links"], catalog)
    routes = _routes(links, catalog, old.get("routes", []))
    reserved = {(r["target"], tuple(r["roots"])) for r in routes}
    for target, info in old.get("capabilityInfo", {}).items():
        if info.get("job"):
            require((target, tuple(info["job"]["roots"])) in reserved,
                    f"{target} 能力分析中，请完成后再解除关联")
    features = old.get("features", {})
    for fid, feature in features.items():
        require(not bridge.researching(feature), f"{fid} 自主规划中，请结束后再调整空间")
        observers = feature.get("planning", {}).get("observers", {})
        for target, task in {**observers, **feature["tasks"]}.items():
            require((target, tuple(task["roots"])) in reserved,
                    f"{fid} 仍在使用 {target}，请保留原目录或先关闭该需求")
    require(not any(key != sid and s["name"] == name and s["links"] == links for key, s in data.items()),
            "相同的协作空间已存在")
    capabilities = [c for c in old.get("capabilities", [])
                    if (c["target"], tuple(c["roots"])) in reserved]
    # Aliases alone are not identities. Drop annotations when the original binding is removed.
    info = old.get("capabilityInfo", {})
    kept = {r["target"]: info[r["target"]] for r in old.get("routes", [])
            if r["target"] in info and (r["target"], tuple(r["roots"])) in reserved}
    data[sid] = dict(old, name=name, links=links, routes=routes, features=features,
                     capabilities=capabilities, capabilityInfo=kept)
    return dict(_spaces(data), space=sid)


_STAGES = ("default", "plan", "run", "chat", "refine")


def _settings(space):
    # Legacy spaces stored four optional model IDs and no reasoning settings.
    saved = space.get("models", {})
    return dict({k: saved.get(k, "") for k in _STAGES},
                efforts={k: saved.get("efforts", {}).get(k, "") for k in _STAGES})


def _selection(settings, stage):
    # A model override starts with that model's own defaults. An inherited model
    # can independently override just the effort.
    model, efforts = settings[stage], settings["efforts"]
    return (model or settings["default"],
            efforts[stage] or ("" if model else efforts["default"]))


def _validate_selection(catalog, model, effort):
    option = next((r for r in catalog["options"] if r["id"] == (model or catalog.get("default"))), None)
    require(not model or option, "模型不可用，请刷新模型列表")
    require(not effort or (option and effort in option.get("efforts", [])),
            "当前模型不支持所选推理强度，请重新选择")


def _validate_settings(settings, provider):
    require(isinstance(settings, dict) and settings.keys() == _settings({}).keys()
            and isinstance(settings["efforts"], dict) and settings["efforts"].keys() == set(_STAGES)
            and all(isinstance(src[k], str) for src in (settings, settings["efforts"]) for k in _STAGES),
            "请按阶段选择模型和推理强度")
    pairs = {_selection(settings, stage) for stage in _STAGES} - {("", "")}
    if pairs:
        catalog = provider()
        for model, effort in pairs:
            _validate_selection(catalog, model, effort)


def _note_revision(note):
    return _revision(note) if note else ""


def _capability_state(sid, space, row, profile):
    info = space.get("capabilityInfo", {}).get(row["target"], {})
    note = info.get("note", "")
    job, error = info.get("job"), info.get("error", "")
    return dict(rev=_revision(sid, row, info, profile), note=note, noteUpdated=info.get("noteUpdated", ""),
                status="running" if job else "failed" if error else "idle", error=error,
                needsRefresh=(profile or {}).get("noteRev", "") != _note_revision(note),
                model=(job or profile or {}).get("model"))


def _view(sid, space):
    features = {fid: dict(f, rev=_revision(sid, fid, f)) for fid, f in space["features"].items()}
    # Availability is a display hint. Actual dispatch rechecks catalog membership and Git roots.
    projects = [dict(r, available=all((Path(p) / ".git").exists() for p in r["roots"]))
                for r in space["routes"]]
    records = {c["target"]: c for c in space.get("capabilities", [])}
    capabilities = [{k: row[k] for k in ("target", "role", "interfaces", "evidence", "updated")}
                    for row in records.values()]
    states = {r["target"]: _capability_state(sid, space, r, records.get(r["target"]))
              for r in space["routes"] if len(r["roots"]) == 1}
    return dict(space=sid, name=space["name"], features=features, projects=projects, models=_settings(space),
                capabilities=capabilities, capabilityState=states)


def _task(row):
    require(isinstance(row, dict) and row.keys() <= {"target", "scope", "after"}, "项目任务格式错误")
    after = row.get("after", [])
    require(isinstance(after, list) and all(isinstance(t, str) for t in after), "依赖目标必须为列表")
    return _text(row, "target"), _text(row, "scope"), after


def _check_refiner(space, fid, req):
    ref = req.get("refiner")
    if ref:
        require(isinstance(ref, str) and ref != "main" and ref in space.get("dialogs", {})
                and not any(other.get("refiner") == ref for key, other in space["features"].items() if key != fid)
                and not _archived_refiner(space, ref), "请选择本需求的独立优化会话")


def _draft(req, route):
    draft = dict(title=_text(req, "title"), criteria=_text(req, "criteria"),
                 tasks={}, accepted=False, verification=None)
    for k in ("description", "original", "refiner"):
        if k in req:
            draft[k] = _text(req, k, optional=True)
    rows = req.get("tasks", [])
    require(isinstance(rows, list), "任务需按列表提交")
    pending = [_task(row) for row in rows]
    while pending:
        for i, (target, scope, deps) in enumerate(pending):
            if all(d in draft["tasks"] for d in deps):
                bridge.add(draft, target, scope, deps, route=route)
                pending.pop(i)
                break
        else:
            raise ValueError("项目依赖缺失或成环，请检查前置任务")
    return draft


class Dashboard:
    def __init__(self, base=SPACE_HOME, executor=transport.execute, catalog=lambda: (), converse=None,
                 models=transport.list_models, planner=None, learner=None, skills=None):
        self.base = Path(base)
        self._executor = executor
        self._catalog = catalog
        self._models = models
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="bridge")
        self._writes = Lock()
        self._closed = False
        from coordinator import Coordinator
        self.coord = Coordinator(self, converse)
        from planning import Planner
        self.planner = Planner(self, planner)
        self.learning = Learning(self.base, lambda: _catalog(self._catalog), learner, skills)

    def launch(self, args, jobs, batch=None):
        futures = [self._pool.submit(bridge.run_one, self.base, args, job, self._executor) for job in jobs]
        if batch:
            self.coord.watch(args.space, batch, futures)

    def close(self, wait=True):
        with self._writes:
            self._closed = True
        self.learning.close(wait)
        self.planner.pool.shutdown(wait=wait)
        self._pool.shutdown(wait=wait)
        self.coord.pool.shutdown(wait=wait)

    def saved_feature(self, sid, fid):
        """Read a saved card without looking up any project or probing the Git roots."""
        space = _space(bridge.read_state(self.base, spaces=True), sid)
        feature = bridge.feature(space["features"], fid)
        return dict(feature, rev=_revision(sid, fid, feature))

    def handle(self, request: dict) -> dict:
        require(isinstance(request, dict), "操作请求格式错误")
        req = dict(request)
        op = _text(req, "op")
        req.pop("op")
        if op.startswith("learning"):
            return self.learning.handle(op, req)
        if op in ("saveCapability", "analyzeCapability"):
            return self.planner.capability(req, analyze=op == "analyzeCapability")
        if op == "autoplan":
            return self.planner.start(req)
        if op == "models":
            require(not req, "模型列表参数无效")
            return self._models()
        if op == "setModels":
            require(req.keys() == {"space", "models", "previous"}, "模型设置参数无效")
            sid = _text(req, "space")
            settings = req["models"]
            _validate_settings(settings, self._models)
            with self._writes, bridge.transaction(self.base, spaces=True) as boards:
                require(not self._closed, "看板已关闭")
                space = _space(boards, sid)
                require(req["previous"] == _settings(space), "模型设置已变化，请重新打开设置")
                space["models"] = dict(settings)
                return dict(models=_settings(space))
        if op in ("dialog", "conversation", "adopt", "resetDialog"):
            return self.coord.handle(op, req)
        if op in ("spaces", "catalog"):
            require(not req, "查询参数错误")
            if op == "catalog":
                return dict(catalog=list(_catalog(self._catalog).values()))
            return _spaces(bridge.read_state(self.base, spaces=True))
        if op == "list":
            require(req.keys() == {"space"}, "请选择协作空间")
            sid = _text(req, "space")
            return _view(sid, _space(bridge.read_state(self.base, spaces=True), sid))

        require(op in ("spaceNew", "spaceEdit", "refresh", "new", "edit", "add", "plan", "run",
                       "revise", "verify", "accept", "confirm-access", "closeFeature", "reopenFeature"),
                "不支持此看板操作")
        override = None
        if op in ("plan", "run", "revise") and "model" in req:
            override = (_text(req, "model", optional=True), _text(req, "effort", optional=True))
            if any(override):
                _validate_selection(self._models(), *override)
            req.pop("model")
            req.pop("effort", None)
        # Detaching must also work when the old project no longer exists in Codex.
        local = op in ("confirm-access", "closeFeature", "reopenFeature")
        catalog = {} if local else _catalog(self._catalog)
        jobs = []
        batch = None
        with self._writes:
            require(not self._closed, "看板已关闭")
            with bridge.transaction(self.base, spaces=True) as boards:
                if op in ("spaceNew", "spaceEdit"):
                    return _save_space(boards, req, op, catalog)
                sid = _text(req, "space")
                req.pop("space")
                space = _space(boards, sid)
                data = space["features"]
                route = _router(space, catalog)
                if op == "refresh":
                    require(not req, "刷新参数错误")
                    bridge.refresh(data, route=route)
                    return _view(sid, space)
                if op == "new":
                    fid = "F" + str(len(data) + 1)
                else:
                    fid = _text(req, "fid")
                    req.pop("fid")
                    feature = bridge.feature(data, fid)
                    require(req.pop("rev", None) == _revision(sid, fid, feature), "需求已更新，请刷新后再操作")
                    if op in ("closeFeature", "reopenFeature"):
                        require(req.keys() == {"confirm"} and req["confirm"] is True, "请确认关闭或重新打开需求")
                        bridge.set_closed(feature, op == "closeFeature")
                        return dict(_view(sid, space), fid=fid)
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
                    target = _text(req, "target")
                    evidence = _text(req, "evidence")
                    task = bridge.get_task(feature, target)
                    require(task["state"] == "blocked" and not task["plan"] and not task["job"],
                            "只允许人工确认受阻的只读任务")
                    task.update(state="access_confirmed", summary="访问成功（人工确认） · " + evidence,
                                tests="", risk="")
                    bridge.log(task, task["summary"])
                    return dict(space=sid, fid=fid, feature=dict(feature, rev=_revision(sid, fid, feature)))

                if op in ("new", "edit"):
                    require(req.keys() <= {"title", "description", "original", "criteria", "tasks", "refiner"}, "需求参数错误")
                    _check_refiner(space, fid, req)
                    if op == "edit":
                        require(all(t["state"] == "todo" for t in feature["tasks"].values()),
                                "只可编辑未派发的需求")
                        for key in ("original", "refiner", "description"):
                            if feature.get(key):
                                if key == "original":
                                    req[key] = feature[key]
                                else:
                                    req.setdefault(key, feature[key])
                    draft = _draft(req, route)
                    require(not any({k:v for k,v in other.items() if k not in ("archives", "closed")} == draft
                                    for key, other in data.items() if key != fid and not other.get("closed")),
                            "相同草稿已存在")
                    if op == "edit" and feature.get("archives"):
                        draft.update(archives=feature["archives"], closed=False)
                    data[fid] = draft
                elif op == "add":
                    bridge.add(feature, *_task(req), route=route)
                elif op in ("plan", "run", "revise"):
                    stage = "plan" if op == "plan" else "run"
                    model, effort = override or _selection(_settings(space), stage)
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
                    note = _text(req, "note", optional=op != "revise")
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
                    params = SimpleNamespace(cmd=op, verdict=req["verdict"], evidence=_text(req, "evidence"))
                    bridge.finish(feature, params, route=route)
                else:
                    require(req.keys() == {"confirm"} and req["confirm"] is True, "请明确确认验收")
                    bridge.finish(feature, SimpleNamespace(cmd=op, confirm=True), route=route)

            if jobs:
                self.launch(args, jobs, batch)
            return dict(_view(sid, space), fid=fid)
