"""Packaging checks with an isolated user app directory. Never launches an application."""
import fcntl
import plistlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import install
from desktop import VERSION, workspace_profile


class Packaging(unittest.TestCase):
    def test_shipped_packages_are_complete_and_do_not_import_each_other(self):
        import ast
        for package, other in (("learning", "collaboration"), ("collaboration", "learning")):
            for path in (install.ROOT / package).glob("*.py"):
                self.assertIn(str(path.relative_to(install.ROOT)), install.FILES)
                for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                    if isinstance(node, ast.Import):
                        names = [alias.name for alias in node.names]
                    elif isinstance(node, ast.ImportFrom) and not node.level:
                        names = [node.module]
                    else:
                        continue
                    for name in names:
                        self.assertNotIn(name.split(".")[0], (other, "desktop_api", "desktop"), path)

    def test_every_desktop_asset_ships_exactly_once(self):
        assets = {str(path.relative_to(install.ROOT)) for path in (install.ROOT / "desktop").rglob("*")
                  if path.suffix in (".js", ".css")}
        self.assertCountEqual(assets, [name for name in install.FILES if name.startswith("desktop/")])
        self.assertEqual(install.SCRIPTS[-1], "inject.js")

    def test_open_during_upgrade_does_not_take_over_a_live_profile(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            with (base / "desktop.lock").open("a") as old:
                fcntl.flock(old, fcntl.LOCK_EX)
                with workspace_profile(base) as fresh:
                    self.assertEqual(fresh, base / "Desktop-Workspace")
                    with workspace_profile(base) as again:
                        self.assertIsNone(again)
                        self.assertTrue((base / ("reopen-" + VERSION)).is_file())
                        self.assertFalse((base / "reopen").exists())
            with (base / "workspace.lock").open("a") as previous:
                fcntl.flock(previous, fcntl.LOCK_EX)
                with workspace_profile(base) as current:
                    self.assertEqual(current, base / ("Desktop-Workspace-" + VERSION))
                    self.assertFalse((base / "reopen-workspace").exists())
            with workspace_profile(base) as normal:
                self.assertEqual(normal, base / "Desktop")

    def test_install_update_and_collision(self):
        with tempfile.TemporaryDirectory() as folder:
            app = Path(folder)/"我的应用"/"协作空间.app"
            host = Path(folder)/"host"
            host.touch()
            with patch.object(install,"HOST",host), patch.object(install.sys,"platform","darwin"), \
                 patch.object(install.shutil,"which",return_value="/tmp/test path/bin/codex"):
                install.install(app)
                self.assertTrue(install.owns(app))
                main = app/"Contents/MacOS/CodexBridge"
                subprocess.run(["/bin/bash","-n",str(main)], check=True)
                info = plistlib.loads((app/"Contents/Info.plist").read_bytes())
                self.assertEqual(info["CFBundleShortVersionString"], VERSION)
                runtime = app/"Contents/Resources/bridge"
                for name in install.FILES:
                    self.assertEqual((runtime/name).read_bytes(), (install.ROOT/name).read_bytes(), name)
                # Ensure imports resolve exclusively against the shipped bridge and stdlib.
                subprocess.run([install.sys.executable, "-B", "-E", "-S", "-c",
                                "import desktop, space_cli; desktop.assets()"],
                               cwd=runtime, check=True)
                main.write_text("old version")
                install.install(app)
                self.assertIn("desktop.py", main.read_text())
                (app/"Contents/Info.plist").write_bytes(plistlib.dumps(dict(CFBundleIdentifier="foreign")))
                with self.assertRaises(SystemExit):
                    install.install(app)
                self.assertTrue(main.exists())
