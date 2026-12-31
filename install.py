"""Build an isolated launcher in the current user's Applications directory."""
import argparse
from datetime import datetime
import os
from pathlib import Path
import plistlib
import shlex
import shutil
import subprocess
import sys
import tempfile

from desktop import VERSION

ROOT = Path(__file__).resolve().parent
APP = Path.home() / "Applications/协作空间.app"
BUNDLE = "local.codexbridge.collaboration"
FILES = ("desktop.py", "desktop_api.py", "cdp_pipe.py", "bridge.py", "projects.py", "panel.py",
         "project_catalog.py", "transport.py", "space_cli.py", "coordinator.py", "coordination_prompts.py",
         "prompts/coordinator.md", "prompts/refine.md", "desktop/dialog.js",
         "learning.py", "learning_context.py", "learning_space.py", "learning_model.py",
         "learning_approvals.py", "learning_session.py", "learning_status.py", "examples/onlineps.json",
         "planning.py", "planning_models.py", "desktop/planning.js", "desktop/activity.js",
         "desktop/learning_splitter.js", "desktop/learning_splitter.css",
         "desktop/learning_graph.js", "desktop/learning_graph.css",
         "desktop/learning_composer.js", "desktop/learning_composer.css",
         "desktop/learning.js", "desktop/learning.css", "desktop/board.css", "desktop/inject.js", "desktop/board.js")
HOST = Path("/Applications/ChatGPT.app/Contents/MacOS/ChatGPT")


def owns(path):
    if path.is_symlink() or not path.is_dir():
        return False
    try:
        info = plistlib.loads((path / "Contents/Info.plist").read_bytes())
        return info.get("CFBundleIdentifier") == BUNDLE
    except (OSError, ValueError, plistlib.InvalidFileException):
        return False


def build(app, python, codex_bin):
    contents = app / "Contents"
    runtime = contents / "Resources/bridge"
    executable = contents / "MacOS/CodexBridge"
    executable.parent.mkdir(parents=True)
    info = dict(CFBundleExecutable=executable.name, CFBundleIdentifier=BUNDLE,
                CFBundleName="工作空间", CFBundleDisplayName="工作空间",
                CFBundleDevelopmentRegion="zh-Hans", CFBundlePackageType="APPL",
                CFBundleShortVersionString=VERSION, CFBundleVersion="13",
                LSUIElement=True, NSHighResolutionCapable=True)
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    for name in FILES:
        dest = runtime / name
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT / name, dest)
    executable.write_text(f'''#!/bin/bash
set -eu
umask 077
export PATH={shlex.quote(str(codex_bin))}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
cd "$(dirname "$0")/../Resources/bridge"
logs="$HOME/Library/Logs/CodexBridge"
mkdir -p "$logs"
exec >>"$logs/desktop.log" 2>&1
echo "--- $(date '+%F %T') ---"
exec {shlex.quote(str(python))} -B -u desktop.py
''')
    executable.chmod(0o755)


def install(app=APP):
    if sys.platform != "darwin" or not HOST.is_file():
        raise SystemExit("需要 macOS 和 /Applications/ChatGPT.app")
    codex = shutil.which("codex")
    if not codex:
        raise SystemExit("需要能运行 codex 的终端环境")
    if sys.version_info < (3,9):
        raise SystemExit("请使用 Python 3.9 或更新版本")
    app.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(app) and not owns(app):
        raise SystemExit(f"{app} 已存在且不属于本工具，已停止安装")
    with tempfile.TemporaryDirectory(dir=app.parent, prefix=".codexbridge-") as folder:
        staged, previous = Path(folder)/app.name, Path(folder)/"previous.app"
        build(staged, sys.executable, Path(codex).parent)
        if app.exists():
            app.rename(previous)
        try:
            staged.rename(app)
        except BaseException:
            if previous.exists():
                previous.rename(app)
            raise
    print("已安装", app)


def main():
    parser = argparse.ArgumentParser(description="为当前 macOS 用户安装或更新工作空间")
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--launch", action="store_true", help="安装后启动")
    options.add_argument("--uninstall", action="store_true", help="将启动器移入废纸篓，保留空间和配置")
    args = parser.parse_args()
    if args.uninstall:
        if not owns(APP):
            raise SystemExit("找不到本工具安装的启动器")
        trash = Path.home()/".Trash"/("协作空间-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".app")
        if trash.exists():
            raise SystemExit("废纸篓内目标已存在，请稍后重试")
        APP.rename(trash)
        print("启动器已移到废纸篓，空间数据和配置已保留。")
        return
    install()
    if args.launch:
        subprocess.run(["/usr/bin/open", "-n", str(APP)], check=True)


if __name__ == "__main__":
    main()
