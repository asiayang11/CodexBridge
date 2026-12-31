"""Read local project identities and ordered roots only, never conversation data."""
import os
from pathlib import Path

import transport
from workspace import require, text_field


def _valid(value):
    return (isinstance(value, str) and value.strip() and value.isprintable()
            and value == value.strip())


def _project(row):
    if not isinstance(row, dict) or not _valid(row.get("id")) or not isinstance(row.get("roots"), list):
        return None
    roots = []
    for entry in row["roots"]:
        path = entry.get("path") if isinstance(entry, dict) else None
        if not _valid(path) or not os.path.isabs(path):
            continue
        path = os.path.realpath(path)
        if path != os.sep and path not in roots:
            roots.append(path)
    if not roots:
        return None
    name = row.get("name")
    return {"id": row["id"], "name": name if _valid(name) else os.path.basename(roots[0]),
            "roots": roots}


def list_projects() -> list:
    """Keep the sidebar's server order. Fail a bad page rather than returning a partial list."""
    projects, seen, cursors = [], set(), set()
    params = {"limit": 100}  # Default order is position ascending.
    try:
        with transport._connect(15, experimental=True) as (client, _):
            while True:
                page = client.call("project/list", params)
                if not isinstance(page, dict) or not isinstance(page.get("data"), list):
                    raise RuntimeError("project/list 响应缺少项目列表")
                for row in page["data"]:
                    project = _project(row)
                    if project and project["id"] not in seen:
                        projects.append(project)
                        seen.add(project["id"])
                cursor = page.get("nextCursor")
                if cursor is None:
                    return projects
                if not _valid(cursor) or cursor in cursors:
                    raise RuntimeError("project/list 分页游标异常")
                cursors.add(cursor)
                params = dict(params, cursor=cursor)
    except RuntimeError as exc:
        raise RuntimeError(f"读取本机 Codex 项目失败，需支持实验接口 project/list 的 CLI。{exc}") from exc


def index_projects(provider):
    result = {}
    for project in provider():
        key = text_field(project, "id")
        require(key not in result, "Codex 项目 ID 重复，请刷新项目列表")
        roots = []
        for raw in project["roots"]:
            if isinstance(raw, str) and Path(raw).is_absolute():
                root = str(Path(raw).resolve())
                if root != "/" and root not in roots:
                    roots.append(root)
        if roots:
            result[key] = dict(id=key, name=text_field(project, "name"), roots=roots)
    return result
