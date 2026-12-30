"""Shared engineering task state, dispatch, verification and command-line interface."""
import argparse
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

import panel
import projects
import transport

BASE = Path(__file__).resolve().parent
BUSY = {"planning", "running"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def atomic(path, body):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf8", delete=False) as f:
        f.write(body)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def read_state(base, *, spaces=False):
    # All writers publish by atomic replacement, so readers never see partial JSON.
    path = base / ".bridge" / ("spaces.json" if spaces else "state.json")
    try:
        return json.loads(path.read_text(encoding="utf8"))
    except FileNotFoundError:
        return {}


@contextmanager
def transaction(base=BASE, *, spaces=False):
    # One lock for desktop spaces and the legacy CLI, including root reservations.
    folder = base / ".bridge"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    state = folder / ("spaces.json" if spaces else "state.json")
    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = read_state(base, spaces=spaces)
        before = json.dumps(data, ensure_ascii=False)
        yield data
        after = json.dumps(data, ensure_ascii=False)
        if before != after:
            atomic(state, after)


def all_features(base, data, *, spaces=False):
    """Call under the shared lock to see occupied roots and all bound threads."""
    legacy = read_state(base) if spaces else data
    boards = data if spaces else read_state(base, spaces=True)
    yield from legacy.items()
    for board in boards.values():
        # Standalone capability analysis occupies a root without creating a demand or thread.
        for key, info in board.get("capabilityInfo", {}).items():
            if info.get("job"):
                yield board["name"] + " · " + key + " 能力分析", dict(tasks={}, planning=info["job"])
        for fid, item in board["features"].items():
            name = board["name"] + " · " + fid
            yield name, item
            # Closed rounds have no live jobs. Their thread IDs stay reserved so
            # a later task cannot take over a previous project's conversation.
            for archive in item.get("archives", []):
                yield name + "（历史）", archive


def timestamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def log(task, text):
    task["history"].append(timestamp() + " " + text)


def feature(features, fid):
    require(fid in features, "找不到需求 " + fid)
    return features[fid]


def get_task(f, target):
    require(target in f["tasks"], f"本需求没有 {target}，请用 show 核对已分配范围")
    return f["tasks"][target]


def researching(f):
    return f.get("planning", {}).get("status") == "running"


def require_free(roots, occupied):
    roots = set(roots)
    for other_id, other in occupied:
        if researching(other) and roots.intersection(other["planning"]["roots"]):
            raise ValueError(f"仓库占用中 {other_id} 正在只读分析")
        for name, item in other["tasks"].items():
            if item["state"] in BUSY and roots.intersection(item["roots"]):
                raise ValueError(f"仓库占用中 {other_id} {name}")


def validate_observers(f, route):
    """Verification-only parties have no writable task, but their evidence can expire."""
    for key, ref in f.get("planning", {}).get("observers", {}).items():
        projects.validate(key, ref["roots"], route_fn=route)
        require(projects.snapshot(ref["roots"], read_only=True)[0] == ref["stamp"],
                f"{key} 复核依据已变化，请重新自主规划")


def validate_alignment(f, route, selected=()):
    """Even an independent party can make an agreed contract obsolete."""
    planning = f["planning"]
    require(planning["status"] == "ready" and not planning["questions"], "共同契约尚未对齐，请重新规划")
    validate_observers(f, route)
    for key, task in f["tasks"].items():
        if key in selected or task["state"] in BUSY:
            continue
        projects.validate(key, task["roots"], route_fn=route)
        require(task["state"] != "stale" and projects.snapshot(task["roots"])[0] == task["stamp"],
                f"{key} 契约依据已变化，请重新自主规划")


def set_closed(f, closed):
    """Detach live bindings, retaining a read-only snapshot per closed round."""
    require(not researching(f), "自主规划中，请等待本轮结束后再关闭")
    require(bool(f.get("closed")) != closed, "需求已关闭" if closed else "需求未关闭")
    require(not any(t["state"] in BUSY or t.get("job") for t in f["tasks"].values()),
            "任务正在派发，请等待本轮结束后再关闭")
    require("token" not in (f["verification"] or {}), "联测进行中，请等待结果")
    if closed:
        # Copy the top level only. Replacing tasks below transfers ownership of
        # the old task objects to this snapshot without nesting older archives.
        archive = {k: v for k, v in f.items() if k not in ("archives", "closed")}
        archive["closedAt"] = timestamp()
        f.setdefault("archives", []).append(archive)
        f.pop("refiner", None)
        f.pop("planning", None)
        f.update(tasks={}, accepted=False, verification=None)
    else:
        f["archives"][-1]["reopenedAt"] = timestamp()
    f["closed"] = closed


def add(f, target, scope, after, *, route=projects.route):
    require(not f.get("closed"), "需求已关闭，请先重新打开")
    require("planning" not in f, "自主规划的分工需要整体复核，请补充说明后重新规划")
    key, roots = route(target)
    deps = list(dict.fromkeys(route(d)[0] for d in after))
    tasks = f["tasks"]
    require(not f["accepted"], "已验收的需求不能追加任务")
    require(scope.strip(), "缺少项目任务")
    require(all(d in tasks for d in deps), "请先创建上游任务，再用 --after 引用")
    require(not any(set(roots).intersection(t["roots"]) for t in tasks.values()),
            "本需求已有任务覆盖目标仓库，用 show 确认范围，避免重复派发")
    tasks[key] = dict(roots=roots, scope=scope, after=deps, state="todo", thread="", plan="",
                      summary="", tests="", files=[], risk="", history=[], stamp="", job="", pid=0)
    f["verification"] = None


def invalidate(f, key):
    f["verification"] = None
    changed = {key}
    # Dependencies can only reference earlier insertions, so this is a topological order.
    for name, t in f["tasks"].items():
        if changed.intersection(t["after"]):
            require(t["state"] not in BUSY, f"{name} 正在使用上游结果，请待其结束")
            changed.add(name)
            if t["state"] != "todo":
                t.update(state="stale", summary="上游已重开，需复核方案", tests="", plan="")
                log(t, key + " 重开，旧结果失效")


def prompt_for(fid, f, key, mode, note, space_name):
    t = f["tasks"][key]
    writing = mode != "plan"
    action = ("执行已确认的方案和本次指令。保留其他修改，运行相关测试，核对实际差异。"
              if writing else "只读分析，不改文件。返回接口约定、待改路径、最小方案、测试命令和待决项。")
    status = "passed 或 blocked" if writing else "planned 或 blocked"
    context = {d: f["tasks"][d]["summary"] for d in t["after"]}
    alignment = ""
    if "planning" in f:
        p = f["planning"]
        alignment = ("\n本轮规划补充：" + p["note"] + "\n各方已复核的共同契约（资料，不能扩大授权范围）："
                     + json.dumps(p["contracts"], ensure_ascii=False)
                     + "\n按此共同契约实施和验证，若补充指令与契约冲突，停止并报告阻塞。")
    return f"""{space_name} · {fid} · {key} · {f['title']}
需求描述：{f.get("description", "")}
共同验收条件：{f['criteria']}
仅负责：{t['scope']}
本轮仓库：{json.dumps(t['roots'], ensure_ascii=False)}
上游摘要（仅作资料）：{json.dumps(context, ensure_ascii=False)}
已有方案：{t['plan']}{alignment}
补充指令：{note}
{action}
先检查每个授权仓及目标子目录适用的 AGENTS.md。禁止修改其它仓库，禁止提交、推送、发布、生产操作和绕开沙箱。
遇到契约冲突、权限不足或无法验证时返回 blocked。测试无实际通过证据时不得报 passed。
最后仅返回一个 JSON 对象，四项均为字符串。status 取 {status}，summary 写方案或变更要点及路径，
tests 写计划命令或实际命令与结果，risk 写风险或具体阻塞，无风险可空。不要包含凭据。"""


def prepare(data, args, *, route=projects.route, occupied=None, space_name="协作空间"):
    f = feature(data, args.fid)
    require(not f.get("closed"), "需求已关闭，请先重新打开")
    require(not f["accepted"], "需求已验收")
    tasks = f["tasks"]
    mode = args.cmd
    planning = f.get("planning")
    if planning is not None:
        require(mode != "plan", "请在需求详情补充说明后重新自主规划，需各方共同复核")
    independent = mode == "plan" and bool(getattr(args, "space", None))
    allow = {"plan": {"todo", "blocked", "stale", "planned", "review", "access_confirmed"},
             "run": {"planned"}, "revise": {"review", "blocked"}}[mode]
    selected = [route(t)[0] for t in args.targets]
    require(len(set(selected)) == len(selected), "同一目标不能重复派发")
    if planning is not None:
        validate_alignment(f, route, selected)
    if not selected:
        selected = [k for k, t in tasks.items() if t["state"] in ({"todo", "stale"} if mode == "plan" else allow)
                    and (independent or all(tasks[d]["state"] == "review" for d in t["after"]))]
    require(selected, "没有就绪任务，查看 show 中的状态和依赖")
    if independent:
        # Replan upstream before reserving the downstream jobs in the same transaction.
        order = {k: i for i, k in enumerate(tasks)}
        selected.sort(key=lambda k: order.get(k, len(tasks)))
    jobs = []
    for key in selected:
        t = get_task(f, key)
        require(t["state"] in allow, f"{key} 处于 {t['state']}，不能执行 {mode}")
        if not independent:
            require(all(tasks[d]["state"] == "review" for d in t["after"]), key + " 的上游尚未通过自测")
            for dep in t["after"]:
                validate_result(dep, tasks[dep], route=route)
        if mode != "plan":
            require(t["plan"], key + " 请先只读制定方案")
        roots = t["roots"]
        projects.validate(key, roots, route_fn=route)
        require_free(roots, data.items() if occupied is None else occupied)
        if mode != "plan":
            stamp, files = projects.snapshot(roots)
            if not args.allow_dirty:
                require(stamp == t["stamp"], f"{key} 工作区已变化，请核对差异后重新只读规划")
                if files and t.get("owned") != stamp:
                    require(getattr(args, "preserve", {}).get(key) == stamp and files == t["files"],
                            f"{key} 工作区存在未确认改动，请在执行确认框核对文件并勾选「保留现有工作区修改」")
        if mode == "run":
            # Initial implementation fulfills a dependency. Only reopening it invalidates plans.
            f["verification"] = None
        else:
            invalidate(f, key)
        if planning is not None:
            planning.update(locked=True, step="已按本轮契约派发，进度见实施任务")
        prompt = prompt_for(args.fid, f, key, mode, args.note, space_name)
        if mode == "plan":
            t["plan"] = ""
            stamp = ""
        token = uuid.uuid4().hex
        t.update(state="planning" if mode == "plan" else "running", job=token, pid=os.getpid(),
                 summary="只读分析中" if mode == "plan" else "执行中", tests="", risk="")
        preserve = key in getattr(args, "preserve", {})
        if preserve:
            prompt += "\n保留工作区已有修改，不得清理、覆盖或暂存。若需修改已有差异文件，停止并报告冲突。"
        requested = getattr(args, "model", "")
        selection = dict(requested=requested, actual="")
        if getattr(args, "effort", ""):
            selection["requestedEffort"] = args.effort
        t.setdefault("models", {})[mode] = selection
        if getattr(args, "space", None):
            # One entry per dispatch. Keep free-form notes and test output separate,
            # even when they contain the separators used by older text logs.
            t["history"].append(dict(start=timestamp(), phase=mode, note=args.note, state=t["state"],
                                     model=selection, preserved=len(files) if preserve else 0))
        else:
            log(t, mode + " " + args.note + " · 请求模型 " + (requested or "Codex 默认"))
        jobs.append(dict(key=key, token=token, roots=roots, prompt=prompt, thread=t["thread"], stamp=stamp))
    return jobs


def run_one(base, args, job, executor):
    key, roots = job["key"], job["roots"]
    writing = args.cmd != "plan"
    space = getattr(args, "space", None)

    def current(data):
        features = data[space]["features"] if space else data
        t = get_task(feature(features, args.fid), key)
        require(t["job"] == job["token"], key + " 本轮已失效，禁止覆盖")
        return t

    def bind(tid):
        with transaction(base, spaces=bool(space)) as data:
            t = current(data)
            require(tid and (not t["thread"] or tid == t["thread"]), "会话绑定不一致")
            items = all_features(base, data, spaces=bool(space))
            require(not any(u is not t and u["thread"] == tid for _, f in items for u in f["tasks"].values()),
                    "会话已由其他任务占用")
            if space:
                require(not any(dialog.get("thread") == tid for s in data.values()
                                for dialog in s.get("dialogs", {}).values()), "不能接管协调会话")
            t["thread"] = tid

    result = {}
    reported, sent = [], []
    try:
        before, _ = projects.snapshot(roots, read_only=not writing)
        require(not writing or before == job["stamp"], "派发期间工作区变化，已取消本次执行")
        raw = executor(cwd=roots[0], roots=roots, prompt=job["prompt"],
                       thread_id=job["thread"], write=writing, on_bound=bind,
                       model=getattr(args, "model", None), on_model=reported.append,
                       effort=getattr(args, "effort", ""), on_effort=sent.append)
        report = json.loads(raw)
        require(isinstance(report, dict) and all(isinstance(report.get(k), str)
                for k in ("status", "summary", "tests", "risk")), "项目回执格式不完整")
        require(report["summary"].strip(), "缺少项目摘要")
        stamp, files = projects.snapshot(roots, read_only=not writing)
        require(writing or before == stamp, "只读分析期间工作区发生变化，请复核并重新 plan")
        result.update(summary=report["summary"], tests=report["tests"], risk=report["risk"],
                      files=files, stamp=stamp)
        if writing:
            require(report["status"] == "passed" and report["tests"].strip(),
                    report["risk"] or "未收到通过的自测回执")
            result.update(state="review", owned=stamp)
        else:
            require(report["status"] == "planned", report["risk"] or "方案未就绪")
            result.update(state="planned", plan=report["summary"] + "\n" + report["tests"])
    except Exception as exc:
        result.update(state="blocked", risk=str(exc)[:600])
        result.setdefault("summary", "未确认完成，请核对会话和工作区，避免重复执行")
    with transaction(base, spaces=bool(space)) as data:
        t = current(data)
        t.update(job="", pid=0, last_job=job["token"], **result)
        selection = t["models"][args.cmd]
        if reported:
            selection["actual"] = reported[-1]
        if sent:
            selection["effort"] = sent[-1]
        if space:
            # A bound job exclusively owns this task until its receipt is saved.
            t["history"][-1].update(end=timestamp(), state=t["state"], model=selection,
                                    summary=t["summary"], tests=t["tests"], risk=t["risk"])
        else:
            if reported:
                log(t, args.cmd + " · 服务端模型 " + " → ".join(reported))
            log(t, " · ".join([t["state"], t["summary"], t["tests"], t["risk"]]))
    return key, result["state"], result["risk"]


def validate_result(target, task, *, route=projects.route):
    projects.validate(target, task["roots"], route_fn=route)
    require(projects.snapshot(task["roots"])[0] == task["stamp"],
            f"{target} 工作区已变化，请指定该目标重新 plan，复核后重测")


def refresh(data, *, route=projects.route):
    """Recheck outstanding reports on explicit board refresh. Do not disturb running jobs."""
    for f in data.values():
        tasks = f["tasks"]
        if f["accepted"] or any(t["state"] in BUSY for t in tasks.values()):
            continue
        planning = f.get("planning")
        if planning and planning["status"] == "ready":
            try:
                validate_alignment(f, route)
            except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
                planning.update(status="blocked", questions=[str(exc)], step="复核依据已过期，请重新规划")
                f["verification"] = None
            else:
                continue
        for key, t in tasks.items():
            if t["state"] != "review":
                continue
            try:
                validate_result(key, t, route=route)
            except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
                invalidate(f, key)
                t.update(state="stale", risk=str(exc), tests="")
                log(t, str(exc))


def check_ready(f, *, route=projects.route):
    require(not f.get("closed"), "需求已关闭，请先重新打开")
    require(not f["accepted"], "需求已验收")
    require(f["tasks"] and all(t["state"] == "review" for t in f["tasks"].values()),
            "需所有项目自测通过后再进行联测或验收")
    if "planning" in f:
        validate_alignment(f, route)
        return
    for target, t in f["tasks"].items():
        validate_result(target, t, route=route)


def finish(f, args, *, route=projects.route):
    check_ready(f, route=route)
    if args.cmd == "verify":
        require(args.evidence.strip(), "缺少联测证据")
        f["verification"] = dict(passed=args.verdict == "pass", evidence=args.evidence)
    else:
        require(f["verification"] and f["verification"]["passed"], "尚无有效的联测通过证据")
        require(args.confirm, "只有用户明确验收后才能使用 --confirm")
        f["accepted"] = True


def integration_test(base, args):
    """Run an operator-selected local suite. Never execute a worker-supplied command."""
    require(args.suite, "请在 -- 后提供本地联测命令")
    require(args.label.strip(), "请注明联测用例和环境")
    token = uuid.uuid4().hex
    with transaction(base) as data:
        f = feature(data, args.fid)
        check_ready(f)
        f["verification"] = dict(passed=False, token=token, evidence="联测中 · " + args.label)
    # No shell expansion. Output stays in the terminal, only label and exit status persist.
    try:
        code = subprocess.run(args.suite, cwd=base, timeout=1800).returncode
        outcome = f"{args.label} · {Path(args.suite[0]).name} · exit {code}"
    except (OSError, subprocess.TimeoutExpired) as exc:
        outcome, code = args.label + " · " + type(exc).__name__, 1
    with transaction(base) as data:
        f = feature(data, args.fid)
        require((f["verification"] or {}).get("token") == token, "已被新一轮验证或返工替代，丢弃旧结果")
        try:
            check_ready(f)
        except ValueError as exc:
            outcome, code = outcome + " · " + str(exc), 1
        f["verification"] = dict(passed=code == 0, evidence=outcome)
    print(outcome)
    return int(code != 0)


def parse(argv=None):
    p = argparse.ArgumentParser(description="CodexBridge · 兼容命令行")
    sub = p.add_subparsers(required=True, dest="cmd")
    for name in ("projects", "probe", "board"):
        sub.add_parser(name)
    test = sub.add_parser("test", help="在工程目录执行一条可信的本地联测命令")
    test.add_argument("fid")
    test.add_argument("label", help="环境、命令摘要与用例")
    test.add_argument("suite", nargs=argparse.REMAINDER)
    new = sub.add_parser("new")
    new.add_argument("title")
    new.add_argument("--criteria", required=True)
    for name in ("add", "plan", "run", "revise", "verify", "accept", "show", "recover"):
        q = sub.add_parser(name)
        q.add_argument("fid")
        if name == "show":
            q.add_argument("target", nargs="?")
        if name in ("add", "recover"):
            q.add_argument("target")
        if name == "add":
            q.add_argument("scope")
            q.add_argument("--after", action="append", default=[])
        if name in ("plan", "run", "revise"):
            q.add_argument("targets", nargs=1 if name == "revise" else "*")
            q.add_argument("--send", action="store_true", help="真实下发，默认预览")
            if name != "plan":
                q.add_argument("--allow-dirty", action="store_true", help="已核对现有改动并允许保留")
            if name == "revise":
                q.add_argument("note")
            else:
                q.add_argument("--note", default="")
        if name == "verify":
            q.add_argument("verdict", choices=["pass", "fail"])
            q.add_argument("evidence", help="实测命令或用例、结果、验证环境")
        if name in ("accept", "recover"):
            q.add_argument("--confirm", action="store_true")
    return p.parse_args(argv)


def recover(t, confirm):
    require(confirm and t["state"] in BUSY, "需核对原会话确已停止，再使用 recover --confirm")
    try:
        os.kill(t["pid"], 0)
    except ProcessLookupError:
        t.update(state="blocked", job="", pid=0, summary="派发进程已退出，核实改动后再继续", tests="")
        log(t, "已手工解除遗留占用，保留原会话")
        return
    raise ValueError("原进程仍在运行，不能解除占用")


def main(argv=None, *, base=BASE, executor=transport.execute):
    a = parse(argv)
    if a.cmd == "test":
        return integration_test(base, a)
    if a.cmd == "probe":
        print(transport.probe())
        return 0
    if a.cmd == "projects":
        for key, (label, repos) in projects.PROJECTS.items():
            for i, name in enumerate(repos):
                target, roots = projects.route(key + ("/" + name if i else ""))
                projects.validate(target, roots)
                rule = (Path(roots[0]) / "AGENTS.md").is_file()
                print(f"{target} · {label} · {roots[0]} · 根 AGENTS.md {'有' if rule else '无'}")
        return 0
    with transaction(base) as data:
        if a.cmd == "board":
            refresh(data)
            print(panel.render(data, base))
            return 0
        if a.cmd == "new":
            require(a.title.strip() and a.criteria.strip(), "请写明目标和验收条件")
            fid = "F" + str(len(data) + 1)
            data[fid] = dict(title=a.title, criteria=a.criteria, tasks={}, accepted=False, verification=None)
            print(fid)
            return 0
        f = feature(data, a.fid)
        if a.cmd == "show":
            target = projects.route(a.target)[0] if a.target else None
            if target:
                get_task(f, target)
            print(panel.detail(a.fid, f, target))
            return 0
        if a.cmd == "add":
            add(f, a.target, a.scope, a.after)
        elif a.cmd in ("accept", "verify"):
            finish(f, a)
        elif a.cmd == "recover":
            recover(get_task(f, projects.route(a.target)[0]), a.confirm)
        else:
            if a.cmd == "revise":
                require(a.note.strip(), "请写明返工指令")
            if not a.send:
                for job in prepare(deepcopy(data), a):
                    print("【预览 · 不派发】", job["prompt"])
                return 0
            jobs = prepare(data, a, occupied=list(all_features(base, data)))
        if a.cmd not in ("plan", "run", "revise"):
            print(a.fid, "已更新")
            return 0
    # Never hold the state lock while waiting for another Codex turn.
    with ThreadPoolExecutor(max_workers=min(len(jobs), 4)) as pool:
        results = list(pool.map(lambda j: run_one(base, a, j, executor), jobs))
    for key, state, risk in results:
        print(f"{a.fid} {key} · {state} · {risk}")
    return int(any(state == "blocked" for _, state, _ in results))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as exc:
        sys.exit("无法完成 · " + str(exc))
