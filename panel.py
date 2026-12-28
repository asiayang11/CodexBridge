"""Text views for the legacy command-line interface."""
import re
import unicodedata
from pathlib import Path

from projects import PROJECTS

LABEL = {"todo": "待规划", "planning": "规划中", "planned": "待审方案", "running": "执行中",
         "review": "自测报通过", "blocked": "阻塞", "stale": "变更待复核"}


def _plain(raw):
    value = " ".join(str(raw or "").split())
    return "".join(c for c in value if unicodedata.category(c) not in {"Cc", "Cf", "Cs"})


def _text(raw, limit=None):
    """Keep tool output in one inert Markdown cell."""
    value = _plain(raw)
    if limit and len(value) > limit:
        value = value[:limit - 1] + "…"
    return re.sub(r"[\\`*_~\[\]<>|&]|:(?=//)|(?<=www)\.|(?<=\w)@", lambda m: f"&#{ord(m[0])};", value) or "—"


def _code(value):
    return "`" + _plain(value).replace("`", "｀").replace("|", "｜") + "`"


def _link(task):
    tid = task.get("thread") or ""
    return f" [会话](codex://threads/{tid})" if re.fullmatch(r"[A-Za-z0-9_-]{1,100}", tid) else ""


def _routes():
    rows = ["## 项目路由", "", "| 指令目标 | 可写仓库 |", "| --- | --- |"]
    for project, (_, repos) in PROJECTS.items():
        for i, (key, root) in enumerate(repos.items()):
            target = project if not i else f"{project}/{key}"
            rows.append(f"| {_code(target)} | {_code(Path(root).name)} |")
    return rows


def _waiting(task, tasks):
    return [ref for ref in task.get("after", []) if tasks.get(ref, {}).get("state") != "review"]


def _next(fid, feature):
    tasks = feature["tasks"]
    check = feature.get("verification")
    if feature.get("accepted"):
        return "已验收"
    if not tasks:
        return "先分配项目和验收条件"
    for name, task in tasks.items():
        if task["state"] == "blocked":
            return "先排查 " + _code(f"$bridge show {fid} {name}")
    if all(t["state"] == "review" for t in tasks.values()):
        if check and "token" in check:
            return "等待联测结果。若进程已退出，核对后重新联测"
        if check and check["passed"]:
            return "核对联测证据后，由你明确验收 " + _code(f"$bridge accept {fid}")
        if check:
            return "联测未通过，定位责任项目后定向修正"
        return "先联测，再用 " + _code(f"$bridge verify {fid} <pass 或 fail> <证据>") + " 登记"
    for states, action, verb in [({"todo", "stale"}, "plan", "只读规划"),
                                 ({"planned"}, "run", "审阅方案后执行")]:
        targets = [name for name, task in tasks.items() if task["state"] in states and not _waiting(task, tasks)]
        if targets:
            parallel = "可并行 · " if len(targets) > 1 else ""
            return parallel + verb + " " + _code(f"$bridge {action} {fid} " + " ".join(targets))
    return "等待执行结果" if any(t["state"] in ("running", "planning") for t in tasks.values()) else "检查任务依赖"


def render(features, base):
    rows = ["# 协作空间 · 命令行", ""]
    if not features:
        count = sum(len(repos) for _, repos in PROJECTS.values())
        rows += [f"**{len(PROJECTS)} 个项目 · {count} 个仓库**　暂无需求", ""]
        rows += _routes()
    else:
        tasks = [t for f in features.values() if not f.get("accepted") for t in f["tasks"].values()]
        issues = sum(t["state"] in ("stale", "blocked") for t in tasks)
        done = sum(bool(f.get("accepted")) for f in features.values())
        rows += [f"**{len(features) - done}** 项进行中 · **{issues}** 个任务需排查 · **{done}** 项已验收",
                 "", "用 `$bridge show 需求编号 目标` 查看方案、文件、测试和历史。"]
        for fid, f in sorted(features.items(), key=lambda x: bool(x[1].get("accepted"))):
            rows += ["", f"## {_code(fid)} · {_text(f['title'], 70)}", "", "**下一步**　" + _next(fid, f)]
            if f.get("accepted"):
                continue
            rows += ["", "验收目标　" + _text(f["criteria"], 140), "", "| 项目 | 进度 | 关键结果 / 阻塞 |", "| --- | --- | --- |"]
            for name, t in f["tasks"].items():
                state = t["state"]
                wait = _waiting(t, f["tasks"]) if state in ("planned", "todo", "stale") else []
                info = t.get("risk") or t.get("summary") or t.get("tests") or t.get("scope")
                text = "等待 " + _text("、".join(wait)) if wait else _text(info, 84)
                rows.append(f"| {_code(name)}{_link(t)} | {LABEL[state]} | {text} |")
            if f.get("verification"):
                rows += ["", "联测证据　" + _text(f["verification"]["evidence"], 180)]
    return "\n".join(rows) + "\n"


def detail(fid, feature, target=None):
    tasks = feature["tasks"]
    if target is not None and target not in tasks:
        raise ValueError(f"{fid} 没有任务 {target}")
    rows = [f"# {_code(fid)} · {_text(feature['title'])}", "", "验收目标　" + _text(feature["criteria"]), ""]
    if target is None:
        rows += ["**下一步**　" + _next(fid, feature), ""]
    if feature.get("verification"):
        check = feature["verification"]
        verdict = "联测中" if "token" in check else ("联测通过" if check["passed"] else "联测失败")
        rows += [verdict + "　" + _text(check["evidence"]), ""]
    for name, t in tasks.items():
        if target is not None and target != name:
            continue
        rows += [f"## {_code(name)} · {LABEL[t['state']]}{_link(t)}", "",
                 "- 范围　" + _text(t["scope"]), "- 仓库　" + "、".join(map(_code, t["roots"])),
                 "- 依赖　" + _text("、".join(t.get("after", []))), "- 方案或结果　" + _text(t.get("summary")),
                 "- 测试　" + _text(t.get("tests")), "- 风险　" + _text(t.get("risk")), ""]
        if t.get("plan") and t["state"] != "planned":
            rows += ["**原方案**　" + _text(t["plan"]), ""]
        if t.get("files"):
            rows += ["**当前工作区差异（含既有修改）**", ""] + ["- " + _code(file) for file in t["files"]] + [""]
        if t.get("history"):
            rows += ["**历史**", ""] + ["- " + _text(item) for item in t["history"]] + [""]
        if not feature.get("accepted") and t["state"] in ("review", "blocked") and t.get("plan"):
            rows += ["定向反馈　" + _code(f"$bridge revise {fid} {name} <修改要求>"), ""]
        elif not feature.get("accepted") and t["state"] not in ("planning", "running") and not _waiting(t, tasks):
            rows += ["调整方案　" + _code(f"$bridge plan {fid} {name} --note <调整要求>"), ""]
    return "\n".join(rows).rstrip() + "\n"
