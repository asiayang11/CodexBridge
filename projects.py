"""Resolve legacy CLI targets and validate Git snapshots for all project routes."""
import hashlib
import os
from pathlib import Path
import subprocess

WORKSPACE = Path.home() / "workspace"
# Legacy CLI hooks only. Desktop requests supply per-space routes explicitly.
PROJECTS = {}
ALIASES = {}


def route(target):
    target = ALIASES.get(target, target)
    project, sep, part = target.partition("/")
    if project not in PROJECTS:
        raise ValueError(f"未知项目 {target}，用 projects 查看可用范围")
    repos = PROJECTS[project][1]
    if not sep:
        keys = [next(iter(repos))]
    elif part == "all" and len(repos) > 1:
        keys = list(repos)
    elif part in list(repos)[1:]:
        keys = [part]
    else:
        raise ValueError(f"未知仓库 {target}，禁止自动扩大范围")
    return target, [str((WORKSPACE / repos[k]).resolve()) for k in keys]


def git(root, *args):
    p = subprocess.run(["git", "--no-optional-locks", "-C", root, *args],
                       capture_output=True, timeout=30)
    if p.returncode:
        raise ValueError(f"Git 预检失败 {root} · {args[0]}")
    return p.stdout


def validate(target, saved, *, route_fn=route):
    current = route_fn(target)[1]
    if current != saved or len(set(saved)) != len(saved):
        raise ValueError(f"{target} 路径改变或重复，需核对路由")
    for root in current:
        top = os.fsdecode(git(root, "rev-parse", "--show-toplevel")).rstrip("\n")
        if Path(top).resolve() != Path(root):
            raise ValueError(f"{root} 不是独立 Git 根目录")


def _linked_worktree(root, path):
    # Only inspect a child registered by the parent, never an arbitrary nested repo.
    entries = git(root, "worktree", "list", "--porcelain", "-z").split(b"\0")
    if b"worktree " + os.fsencode(path) not in entries or path.resolve() != path:
        return False
    common = ("rev-parse", "--path-format=absolute", "--git-common-dir")
    return (git(path, *common) == git(root, *common)
            and git(path, "rev-parse", "--show-toplevel") == os.fsencode(path) + b"\n")


def snapshot(roots, *, read_only=False):
    """A local change detector, not attribution. Never store file contents."""
    digest = hashlib.sha256()
    files = []
    for root in roots:
        digest.update(git(root, "rev-parse", "HEAD"))
        tracked = git(root, "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", "HEAD")
        others = git(root, "ls-files", "--others", "--exclude-standard", "-z")
        for raw in sorted(set((tracked + others).split(b"\0")) - {b""}):
            path = Path(root) / os.fsdecode(raw)
            files.append(f"{Path(root).name}/{os.fsdecode(raw)}")
            digest.update(raw + b"\0")
            if path.is_symlink():
                digest.update(b"link" + os.fsencode(os.readlink(path)))
            elif path.is_file():
                digest.update(str(path.stat().st_mode).encode())
                with path.open("rb") as f:
                    for chunk in iter(lambda: f.read(65536), b""):
                        digest.update(chunk)
            elif read_only and raw.endswith(b"/") and path.is_dir() and _linked_worktree(root, path):
                # Git collapses the whole untracked worktree to one directory entry.
                # Fingerprint its contents too. Keep the original write guard in place.
                child, _ = snapshot([path])
                digest.update(b"worktree" + child.encode())
                digest.update(hashlib.sha256(git(path, "ls-files", "--stage", "-z")).digest())
            elif path.exists():
                raise ValueError(f"无法核实子模块或嵌套仓库 {path}")
            else:
                digest.update(b"deleted")
    return digest.hexdigest(), files
