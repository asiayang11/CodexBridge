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
                for name in install.FILES:
                    self.assertTrue((app/"Contents/Resources/bridge"/name).is_file())
                main.write_text("old version")
                install.install(app)
                self.assertIn("desktop.py", main.read_text())
                (app/"Contents/Info.plist").write_bytes(plistlib.dumps(dict(CFBundleIdentifier="foreign")))
                with self.assertRaises(SystemExit):
                    install.install(app)
                self.assertTrue(main.exists())
