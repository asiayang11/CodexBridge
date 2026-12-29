"""Skill entry point. The CLI and the injected panel use the same Dashboard operations."""
import argparse
import json
import sys

import bridge
from desktop_api import Dashboard, SPACE_HOME
from project_catalog import list_projects
import transport

EXAMPLES = """示例（先在桌面侧栏创建空间，项目目标请使用 list 返回的实际名称）
  python3 space_cli.py spaces
  python3 space_cli.py list --space '版本交付'
  python3 space_cli.py new '搜索优化' --criteria '空结果显示提示' --space '版本交付'
  python3 space_cli.py add F1 @web '补充空态' --space '版本交付'
  python3 space_cli.py plan F1 @web --space '版本交付' --send
  python3 space_cli.py show F1 @web --space '版本交付'
  python3 space_cli.py run F1 @web --space '版本交付' --send
  python3 space_cli.py revise F1 @web '补回归测试' --space '版本交付' --send
  python3 space_cli.py verify F1 pass '环境、用例与实际结果' --space '版本交付'
  python3 space_cli.py accept F1 --space '版本交付' --confirm
  python3 space_cli.py close F1 --space '版本交付' --confirm
  python3 space_cli.py reopen F1 --space '版本交付' --confirm
"""


def parse(argv):
    root = argparse.ArgumentParser(description="协作空间 · 只操作明确选中的空间和派工目标",
                                   formatter_class=argparse.RawDescriptionHelpFormatter, epilog=EXAMPLES)
    sub = root.add_subparsers(required=True, dest="op")
    for op, help_text in {
        "spaces": "列出空间及 ID", "catalog": "列出 Codex 项目目录",
        "list": "查看空间看板与目标", "show": "查看需求或一个目标的详情",
        "refresh": "核对工作区，标记过期结果", "new": "新建需求草稿", "add": "分配项目任务",
        "plan": "只读规划", "run": "按方案执行", "revise": "单目标返工",
        "confirm-access": "人工确认单项访问成功，仅登记已有证据",
        "verify": "登记已有联测证据", "accept": "确认验收",
        "close": "关闭需求，解除项目关联并保留历史", "reopen": "重新打开需求，需重新分配项目并只读规划",
    }.items():
        p = sub.add_parser(op, help=help_text, description=help_text, allow_abbrev=False)
        if op in ("spaces", "catalog"):
            continue
        p.add_argument("--space", required=True, help="空间 ID 或唯一完整名称")
        if op in ("list", "refresh"):
            continue
        if op == "new":
            p.add_argument("title")
            p.add_argument("--criteria", required=True, help="共同验收标准")
            continue
        p.add_argument("fid", help="需求编号")
        if op == "show":
            p.add_argument("target", nargs="?")
        elif op == "confirm-access":
            p.add_argument("target")
            p.add_argument("--evidence", required=True)
            p.add_argument("--confirm", required=True, action="store_true")
        elif op == "add":
            p.add_argument("target")
            p.add_argument("scope")
            p.add_argument("--after", action="append", default=[], help="前置目标，可重复")
        elif op in ("plan", "run", "revise"):
            p.add_argument("targets", nargs=1 if op == "revise" else "+", help="明确指定的项目目标")
            if op == "revise":
                p.add_argument("note", help="返工要求")
            else:
                p.add_argument("--note", default="", help="补充要求")
            p.add_argument("--send", action="store_true", help="实际派发并等候回执，默认只预览")
        elif op == "verify":
            p.add_argument("verdict", choices=("pass", "fail"))
            p.add_argument("evidence", help="已实测的环境、用例与结果")
        elif op in ("accept", "close", "reopen"):
            p.add_argument("--confirm", required=True, action="store_true", help="用户已明确确认本次操作")
    return vars(root.parse_args(argv))


def request(api, req):
    op = req["op"]
    if op in ("spaces", "catalog"):
        return api.handle(req)
    matches = [s for s in api.handle({"op": "spaces"})["spaces"] if req["space"] in (s["id"], s["name"])]
    bridge.require(len(matches) == 1, "空间不存在或重名，请用 spaces 查询后指定唯一 ID")
    sid = req["space"] = matches[0]["id"]
    if op in ("list", "refresh"):
        return api.handle(req)
    if op == "new":
        result = api.handle(req)
        return dict(space=sid, fid=result["fid"])

    fid = req["fid"]
    if op in ("show", "confirm-access", "close", "reopen"):
        feature = api.saved_feature(sid, fid)
    else:
        data = api.handle(dict(op="list", space=sid))
        feature = bridge.feature(data["features"], fid)
    req["rev"] = feature["rev"]
    if op == "confirm-access":
        return api.handle(req)
    if op == "show":
        if req["target"]:
            feature["tasks"] = {req["target"]: bridge.get_task(feature, req["target"])}
            # An old alias may now point to a different repository.
            feature.pop("archives", None)
        return dict(space=sid, fid=fid, feature=feature)
    if op in ("close", "reopen"):
        req["op"] = op + "Feature"
    if op in ("plan", "run", "revise"):
        bridge.require(not feature.get("closed"), "需求已关闭，请先重新打开并分配项目")
        if not req.pop("send"):
            prompts = {}
            for target in req["targets"]:
                task = bridge.get_task(feature, target)
                bridge.require(op == "plan" or task["plan"], target + " 请先只读制定方案")
                bridge.require(target not in prompts, "同一目标不能重复派发")
                prompts[target] = bridge.prompt_for(fid, feature, target, op, req["note"], data["name"])
            return dict(space=sid, fid=fid, sent=False, prompts=prompts)
        req["confirm"] = True
        dispatched = api.handle(req)["features"][fid]["tasks"]
        api.close(wait=True)
        tasks = api.saved_feature(sid, fid)["tasks"]
        bridge.require(all(t in tasks and not tasks[t]["job"] and tasks[t].get("last_job") == dispatched[t]["job"]
                           for t in req["targets"]), "需求已关闭或任务已变化，请查看最新回执")
        return dict(space=sid, fid=fid, sent=True, tasks={t: tasks[t] for t in req["targets"]})
    return dict(space=sid, fid=fid, feature=api.handle(req)["features"][fid])


def main(argv=None, *, base=SPACE_HOME, executor=transport.execute, catalog=list_projects):
    req = parse(argv)
    api = Dashboard(base=base, executor=executor, catalog=catalog)
    try:
        result = request(api, req)
        print(json.dumps(result, ensure_ascii=False))
        return int(any(t["state"] == "blocked" for t in result.get("tasks", {}).values()))
    finally:
        api.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, RuntimeError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
