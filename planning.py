"""Space-scoped discovery and independent read-only review before any implementation."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
import os
from pathlib import Path
import re
import tempfile
import uuid

import bridge
from bridge import require
import desktop_api as api
import planning_models
import projects


def _recover_interrupted(boards):
    for space in boards.values():
        for f in space["features"].values():
            if not bridge.researching(f):
                continue
            p = f["planning"]
            try:
                os.kill(p["pid"], 0)
            except PermissionError:
                continue
            except ProcessLookupError:
                _finish(p, ["上次只读规划意外中断，未自动重发。请重新规划。"])


def _finish(p, questions):
    for key in ("pid", "token", "roots"):
        p.pop(key, None)
    p.update(status="blocked" if questions else "ready", updated=bridge.timestamp(),
             step="待澄清" if questions else "各方已复核，等待确认实施",
             questions=list(dict.fromkeys(questions)))


def _card(req, sid, space):
    features = space["features"]
    if "fid" not in req:
        require(req.keys() <= {"title", "description", "criteria", "refiner", "original"},
                "自主规划仅根据需求选择项目，请先移除手动分工")
        desc = api._text(req, "description")
        title = api._text(req, "title", optional=True) or desc.splitlines()[0][:48]
        criteria = api._text(req, "criteria", optional=True) or "按需求描述逐项验证，并核对本轮方案中的验收场景。"
        require(not any(not f.get("closed") and f["title"] == title and f.get("description") == desc
                        for f in features.values()), "相同需求已存在，请打开原需求继续规划")
        fid = "F" + str(len(features) + 1)
        api._check_refiner(space, fid, req)
        features[fid] = api._draft(dict(req, title=title, criteria=criteria), None)
        return fid, features[fid], ""

    require(req.keys() <= {"fid", "rev", "note", "reset"}, "重新规划只接受当前需求及补充说明")
    fid = api._text(req, "fid")
    f = bridge.feature(features, fid)
    require(req.get("rev") == api._revision(sid, fid, f), "需求已更新，请刷新后再操作")
    require(not f.get("closed") and not f["accepted"], "需求已关闭或已验收")
    require(not bridge.researching(f) and not any(t.get("job") or t["state"] in bridge.BUSY
            for t in f["tasks"].values()) and "token" not in (f["verification"] or {}), "请等待本轮任务结束")
    require(not f["tasks"] or "planning" in f, "已有手动分工，不能覆盖原任务")
    if f.get("planning", {}).get("locked"):
        require(req.get("reset") is True, "请先确认归档已有执行记录")
    note = api._text(req, "note", optional=True) if "note" in req else f.get("planning", {}).get("note", "")
    if "planning" in f:
        now = bridge.timestamp()
        old = {k: v for k, v in f.items() if k not in ("archives", "closed", "refiner")}
        f.setdefault("archives", []).append(dict(old, closedAt=now, reopenedAt=now, replanned=True))
        f.update(tasks={}, verification=None)
    return fid, f, note


class Planner:
    def __init__(self, board, ask):
        self.board = board
        self.ask = ask
        # Orchestration must not occupy a slot needed by the workers it waits for.
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="alignment")
        if (board.base / ".bridge/spaces.json").is_file():
            with bridge.transaction(board.base, spaces=True) as boards:
                _recover_interrupted(boards)

    def start(self, req):
        sid = api._text(req, "space")
        req.pop("space")
        require(req.pop("confirm", None) is True, "请确认对当前空间开展只读规划")
        board = self.board
        catalog = api._catalog(board._catalog)
        with board._writes:
            require(not board._closed, "看板已关闭")
            with bridge.transaction(board.base, spaces=True) as boards:
                space = api._space(boards, sid)
                routes = {r["target"]: r for r in space["routes"] if len(r["roots"]) == 1}
                require(routes, "请先关联项目")
                route = api._router(space, catalog)
                roots = [route(k)[1][0] for k in routes]
                bridge.require_free(roots, bridge.all_features(board.base, boards, spaces=True))
                fid, card, note = _card(req, sid, space)
                model, effort = api._selection(api._settings(space), "plan")
                p = dict(status="running", token=uuid.uuid4().hex, pid=os.getpid(), roots=roots,
                         step="核对项目能力与版本", started=bridge.timestamp(), note=note,
                         model=dict(requested=model, requestedEffort=effort, actual=""),
                         candidates=[], findings=[], contracts=[], checks=[], questions=[])
                card["planning"] = p
                run = _Run(self, sid, fid, card, routes, space.get("capabilities", []))
                view = dict(api._view(sid, space), fid=fid)
            self.pool.submit(run.execute)
            return view


def _compact(c):
    # Share only the bounded responsibility and interface hints, never evidence or snapshots.
    def brief(s):
        return re.sub(r"(?:/Users/|/private/|/home/|/tmp/|~/|file://)\S+", "[路径]", s[:240])
    return dict(target=c["target"], role=brief(c["role"]), interfaces=[brief(v) for v in c["interfaces"][:12]])


def _evidence(root, items):
    # Require a real source anchor. Model text cannot authorize reads outside the selected Git root.
    for item in items:
        name = re.split(r":\d+|#L\d+|\s+·\s+", item.strip().lstrip("`"), 1)[0].rstrip("`")
        path = Path(name)
        if path.is_absolute() or ".." in path.parts or ".git" in path.parts:
            continue
        try:
            actual = (Path(root) / path).resolve()
            if Path(root) in actual.parents and actual.is_file():
                return True
        except (OSError, RuntimeError):
            continue
    return False


def _validate_merge(result, findings):
    members = {f["target"] for f in findings if f["role"] in ("verify", "modify")}
    writers = {f["target"] for f in findings if f["role"] == "modify"}
    rows = [t["target"] for t in result["tasks"]]
    require(len(rows) == len(writers) and set(rows) == writers, "分工与各仓调研不一致，不能增减实施范围")
    covered, names = set(), set()
    for c in result["contracts"]:
        consumers = set(c["consumers"])
        require(c["name"] and c["name"] not in names, "契约名称缺失或重复")
        names.add(c["name"])
        require(c["provider"] in members and consumers <= members and c["provider"] not in consumers
                and consumers and len(consumers) == len(c["consumers"]), "请核对契约提供方和消费方")
        covered.update(consumers | {c["provider"]})
        require(all(c[k] for k in ("behavior", "compatibility", "example", "acceptance")),
                "契约缺少行为、兼容策略、示例或验收条件")
        require(c["fields"] and all(all(field.values()) for field in c["fields"])
                and len({field["name"] for field in c["fields"]}) == len(c["fields"]),
                "契约字段缺失或重复，请核对字段、类型和含义")
    require(len(members) <= 1 or covered == members, "跨项目契约未覆盖所有参与方，请补充约定")


class _Run:
    def __init__(self, planner, sid, fid, card, routes, cache):
        self.planner, self.sid, self.fid = planner, sid, fid
        self.board = planner.board
        self.routes = routes
        self.p = deepcopy(card["planning"])
        self.token = self.p["token"]
        self.requirement = {k: card.get(k, "") for k in ("title", "description", "criteria")}
        self.requirement["note"] = self.p["note"]
        self.cache = {c["target"]: c for c in cache}
        self.snapshots = {}
        self.receipts = {}

    def publish(self, step="", *, tasks=None):
        if step:
            self.p.update(step=step, updated=bridge.timestamp())
        with bridge.transaction(self.board.base, spaces=True) as boards:
            space = boards[self.sid]
            card = space["features"][self.fid]
            require(card.get("planning", {}).get("token") == self.token, "本轮规划已失效")
            card["planning"] = self.p
            if tasks is not None:
                card["tasks"] = tasks
            if self.snapshots:
                space["capabilities"] = [self.cache[k] for k in self.routes if k in self.cache]

    def resolve(self, key):
        require(key in self.routes, f"目标 {key} 未关联或不是单仓目标，请核对项目范围")
        return key, self.routes[key]["roots"]

    def snapshot(self, key):
        _, roots = self.resolve(key)
        projects.validate(key, roots, route_fn=self.resolve)
        return projects.snapshot(roots, read_only=True)

    def ask(self, stage, payload, key=""):
        model = self.p["model"]
        params = dict(model=model["requested"], effort=model["requestedEffort"],
                      cwd=self.routes[key]["roots"][0] if key else self.cwd)
        if key:
            require(self.snapshot(key) == self.snapshots[key], f"{key} 工作区变化，请重新规划")
            payload = dict(payload, target=key)
        if stage != "profile":
            payload = dict(payload, requirement=self.requirement)
        if self.planner.ask:
            raw = self.planner.ask(stage, deepcopy(payload), **params)
            result = planning_models.validate(stage, raw)
        else:
            receipt = dict(requested=params["model"], requestedEffort=params["effort"], actual="")
            result = planning_models.ask(stage, payload, **params, on_model=lambda x: receipt.update(actual=x),
                                         on_effort=lambda x: receipt.update(effort=x))
            self.receipts[stage, key] = receipt
        if key:
            require(self.snapshot(key) == self.snapshots[key], f"{key} 只读调研期间工作区变化，请重新规划")
            if not _evidence(params["cwd"], result["evidence"]):
                if stage == "profile":
                    raise ValueError("缺少可核实的本仓代码依据")
                result["questions"].append("请提供可核实的本仓代码依据")
        return result

    def parallel(self, keys, work, step, *, save=None):
        if not keys:
            return {}
        self.publish(f"{step} · 0/{len(keys)}")
        jobs = {self.board._pool.submit(work, k): k for k in keys}
        results, errors = {}, []
        for i, future in enumerate(as_completed(jobs), 1):
            key = jobs[future]
            try:
                results[key] = future.result()
                if save is not None:
                    save(key, results[key])
            except Exception as exc:
                errors.append(f"{key} · {str(exc)[:400]}")
            self.publish(f"{step} · {i}/{len(keys)}")
        if errors:
            raise ValueError("；".join(errors))
        return {k: results[k] for k in keys}

    def profiles(self):
        self.snapshots = self.parallel(self.routes, self.snapshot, "核对仓库版本")
        self.cache = {k: c for k, c in self.cache.items() if k in self.routes
                      and c["stamp"] == self.snapshots[k][0] and c["roots"] == self.routes[k]["roots"]
                      and c["id"] == self.routes[k]["id"]}

        def scan(key):
            row = self.routes[key]
            info = self.ask("profile", dict(label=row["label"], background=background), key)
            require(info["role"], "未识别到仓库职责")
            return dict(info, target=key, roots=row["roots"], id=row["id"],
                        stamp=self.snapshots[key][0], updated=bridge.timestamp())

        missing = [k for k in self.routes if k not in self.cache]
        # Keep siblings in the same wave independent. Later waves see completed, verified hints.
        for start in range(0, len(missing), 4):
            background = [_compact(self.cache[k]) for k in self.routes if k in self.cache]
            self.parallel(missing[start:start+4], scan, "只读分析项目能力", save=self.cache.__setitem__)
        return [_compact(self.cache[k]) for k in self.routes]

    def investigate(self, profiles):
        self.publish("选择候选项目")
        selection = self.ask("select", dict(profiles=profiles))
        self.p["model"].update(self.receipts.get(("select", ""), {}))
        self.p.update(selection)
        if selection["questions"]:
            return
        reasons = {row["target"]: row["reason"] for row in selection["candidates"]}
        require(reasons and len(reasons) == len(selection["candidates"]) and all(reasons.values()),
                "未选出明确的参与项目，请补充需求或检查空间关联")
        pending = list(reasons)
        while pending:
            for key in pending:
                self.resolve(key)
            rows = self.parallel(pending, lambda k: self.ask("investigate", dict(
                profiles=profiles, reason=reasons[k]), k), "并行只读调研",
                save=lambda k, r: self.p["findings"].append(dict(r, target=k)))
            pending = []
            for k, row in rows.items():
                if row["role"] == "unknown":
                    self.p["questions"].append(k + " 参与范围未确认")
                if row["role"] in ("modify", "verify") and not (
                        row["scope"] and row["plan"] and row["tests"] and all(row["tests"])):
                    self.p["questions"].append(k + " 缺少范围、方案或验证步骤")
                self.p["questions"].extend(f"{k} · {q}" for q in row["questions"])
                for name in row["related"]:
                    self.resolve(name)
                    if name not in reasons:
                        reasons[name] = "由 " + k + " 的代码线索建议补查"
                        self.p["candidates"].append(dict(target=name, reason=reasons[name]))
                        pending.append(name)

    def align(self, profiles):
        findings = self.p["findings"]
        parties = [f["target"] for f in findings if f["role"] in ("modify", "verify")]
        require(parties, "候选项目均未确认参与，请补充需求或关联缺失的项目")
        self.publish("汇总分工和共同契约")
        merged = self.ask("merge", dict(profiles=profiles, findings=findings))
        self.p.update(contracts=merged["contracts"], questions=merged["questions"])
        if self.p["questions"]:
            return
        _validate_merge(merged, findings)
        tasks = api._draft(dict(self.requirement, tasks=merged["tasks"]), self.resolve)["tasks"]

        def check_party(key):
            review = dict(findings=[f for f in findings if f["target"] == key],
                          contracts=merged["contracts"], tasks=merged["tasks"])
            check = self.ask("check", review, key)
            if check["questions"] or not check["reason"]:
                check["agreed"] = False
            return check

        checks = self.parallel(parties, check_party, "各方独立复核契约与分工",
                               save=lambda k, r: self.p["checks"].append(dict(r, target=k)))
        for key, check in checks.items():
            if not check["agreed"]:
                self.p["questions"].append(f"{key} · " + (check["reason"] or "未确认本轮契约"))
            self.p["questions"].extend(f"{key} · {q}" for q in check["questions"])
        if self.p["questions"]:
            return
        self.publish("核对最终工作区和项目关联")
        current = api._catalog(self.board._catalog)
        for k, row in self.routes.items():
            require(row["roots"][0] in current.get(row["id"], {}).get("roots", []), f"{k} 项目关联已变化")
            require(self.snapshot(k) == self.snapshots[k], f"{k} 工作区变化，请重新规划")
        self.p["observers"] = {k: dict(roots=self.routes[k]["roots"], stamp=self.snapshots[k][0])
                               for k in parties if k not in tasks}
        for f in findings:
            k = f["target"]
            if k not in tasks:
                continue
            model = self.receipts.get(("investigate", k), self.p["model"])
            tests = "\n".join(f["tests"])
            stamp, files = self.snapshots[k]
            event = dict(start=self.p["started"], end=bridge.timestamp(), phase="plan", note=self.p["note"],
                         state="planned", model=model, summary=f["plan"], tests=tests, risk="")
            tasks[k].update(state="planned", history=[event], models=dict(plan=model), stamp=stamp, files=files,
                            plan=f["plan"] + "\n计划验证\n" + tests, summary=f["plan"], tests=tests)
        return tasks

    def execute(self):
        tasks = None
        try:
            with tempfile.TemporaryDirectory(prefix="cb-plan-") as folder:
                self.cwd = str(Path(folder).resolve())
                profiles = self.profiles()
                self.investigate(profiles)
                if not self.p["questions"]:
                    tasks = self.align(profiles)
        except Exception as exc:
            self.p["questions"].append(str(exc)[:900] or type(exc).__name__)
        _finish(self.p, self.p["questions"])
        if tasks == {}:
            self.p["step"] = "各方已复核，无需修改代码"
        self.publish(tasks=tasks if self.p["status"] == "ready" else None)
