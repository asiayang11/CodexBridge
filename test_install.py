"""Packaging checks with an isolated user app directory. Never launches an application."""
import plistlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import install


class Packaging(unittest.TestCase):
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
