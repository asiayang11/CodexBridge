"""Space bindings, draft validation and immutable view revisions."""
from hashlib import sha256
import json
from pathlib import Path
import re
import uuid

import bridge
from workspace import require, text_field


def revision(*values):
    return sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def _links(rows, catalog):
    require(isinstance(rows, list), "请按列表选择关联项目")
    result, seen, used = [], set(), set()
    for row in rows:
        require(isinstance(row, dict) and row.keys() == {"id", "roots"}, "关联项目格式错误")
        key = text_field(row, "id")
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


def router(space, catalog):
    allowed = {r["target"]: r for r in space["routes"]}

    def resolve(target):
        require(target in allowed, "请选择本空间的已关联目标")
        selected = allowed[target]
        trusted = catalog.get(selected["id"], {}).get("roots", [])
        require(all(r in trusted for r in selected["roots"]),
                "该项目的 Codex 目录已变化，请重新核对关联")
        return target, selected["roots"]
    return resolve


def get_space(data, sid):
    require(sid in data, "找不到所选协作空间")
    return data[sid]


def archived_refiner(space, session):
    return any(a.get("refiner") == session for f in space["features"].values() for a in f.get("archives", []))


def space_rev(sid, space):
    return revision(sid, space["name"], space["links"], space["routes"])


def list_spaces(data):
    return dict(spaces=[dict(id=sid, name=s["name"], links=s["links"], rev=space_rev(sid, s),
                             count=sum(not f.get("closed") for f in s["features"].values()),
                             closedCount=sum(bool(f.get("closed")) for f in s["features"].values()))
                        for sid, s in data.items()])


def save_space(data, req, op, catalog):
    old = {}
    if op == "spaceEdit":
        sid = text_field(req, "space")
        req.pop("space")
        old = get_space(data, sid)
        require(req.pop("rev", None) == space_rev(sid, old), "空间已更新，请刷新后再操作")
    else:
        sid = uuid.uuid4().hex
    require(req.keys() == {"name", "links"}, "请填写空间名称及关联项目")
    name = text_field(req, "name")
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
    return dict(list_spaces(data), space=sid)


_STAGES = ("default", "plan", "run", "chat", "refine")


def model_settings(space):
    # Legacy spaces stored four optional model IDs and no reasoning settings.
    saved = space.get("models", {})
    return dict({k: saved.get(k, "") for k in _STAGES},
                efforts={k: saved.get("efforts", {}).get(k, "") for k in _STAGES})


def select_model(settings, stage):
    # A model override starts with that model's own defaults. An inherited model
    # can independently override just the effort.
    model, efforts = settings[stage], settings["efforts"]
    return (model or settings["default"],
            efforts[stage] or ("" if model else efforts["default"]))


def validate_selection(catalog, model, effort):
    option = next((r for r in catalog["options"] if r["id"] == (model or catalog.get("default"))), None)
    require(not model or option, "模型不可用，请刷新模型列表")
    require(not effort or (option and effort in option.get("efforts", [])),
            "当前模型不支持所选推理强度，请重新选择")


def validate_settings(settings, provider):
    require(isinstance(settings, dict) and settings.keys() == model_settings({}).keys()
            and isinstance(settings["efforts"], dict) and settings["efforts"].keys() == set(_STAGES)
            and all(isinstance(src[k], str) for src in (settings, settings["efforts"]) for k in _STAGES),
            "请按阶段选择模型和推理强度")
    pairs = {select_model(settings, stage) for stage in _STAGES} - {("", "")}
    if pairs:
        catalog = provider()
        for model, effort in pairs:
            validate_selection(catalog, model, effort)


def note_revision(note):
    return revision(note) if note else ""


def capability_state(sid, space, row, profile):
    info = space.get("capabilityInfo", {}).get(row["target"], {})
    note = info.get("note", "")
    job, error = info.get("job"), info.get("error", "")
    return dict(rev=revision(sid, row, info, profile), note=note, noteUpdated=info.get("noteUpdated", ""),
                status="running" if job else "failed" if error else "idle", error=error,
                needsRefresh=(profile or {}).get("noteRev", "") != note_revision(note),
                model=(job or profile or {}).get("model"))


def view(sid, space):
    features = {fid: dict(f, rev=revision(sid, fid, f)) for fid, f in space["features"].items()}
    # Availability is a display hint. Actual dispatch rechecks catalog membership and Git roots.
    projects = [dict(r, available=all((Path(p) / ".git").exists() for p in r["roots"]))
                for r in space["routes"]]
    records = {c["target"]: c for c in space.get("capabilities", [])}
    capabilities = [{k: row[k] for k in ("target", "role", "interfaces", "evidence", "updated")}
                    for row in records.values()]
    states = {r["target"]: capability_state(sid, space, r, records.get(r["target"]))
              for r in space["routes"] if len(r["roots"]) == 1}
    return dict(space=sid, name=space["name"], features=features, projects=projects, models=model_settings(space),
                capabilities=capabilities, capabilityState=states)


def parse_task(row):
    require(isinstance(row, dict) and row.keys() <= {"target", "scope", "after"}, "项目任务格式错误")
    after = row.get("after", [])
    require(isinstance(after, list) and all(isinstance(t, str) for t in after), "依赖目标必须为列表")
    return text_field(row, "target"), text_field(row, "scope"), after


def check_refiner(space, fid, req):
    ref = req.get("refiner")
    if ref:
        require(isinstance(ref, str) and ref != "main" and ref in space.get("dialogs", {})
                and not any(other.get("refiner") == ref for key, other in space["features"].items() if key != fid)
                and not archived_refiner(space, ref), "请选择本需求的独立优化会话")


def build_draft(req, route):
    draft = dict(title=text_field(req, "title"), criteria=text_field(req, "criteria"),
                 tasks={}, accepted=False, verification=None)
    for k in ("description", "original", "refiner"):
        if k in req:
            draft[k] = text_field(req, k, optional=True)
    rows = req.get("tasks", [])
    require(isinstance(rows, list), "任务需按列表提交")
    pending = [parse_task(row) for row in rows]
    while pending:
        for i, (target, scope, deps) in enumerate(pending):
            if all(d in draft["tasks"] for d in deps):
                bridge.add(draft, target, scope, deps, route=route)
                pending.pop(i)
                break
        else:
            raise ValueError("项目依赖缺失或成环，请检查前置任务")
    return draft
