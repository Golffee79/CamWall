import tempfile
import unittest
from pathlib import Path
from scripts.build_installer import uninstall_commands

class InstallerManifestTest(unittest.TestCase):
    def test_exact_files_and_nested_dirs(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "CamWall.exe").touch()
            (root / "licenses/sub").mkdir(parents=True)
            (root / "licenses/sub/LICENSE").touch()
            s = uninstall_commands(root)
            self.assertIn('Delete "$INSTDIR\\licenses\\sub\\LICENSE"', s)
            self.assertNotIn('RMDir /r', s)
            self.assertLess(s.index('RMDir "$INSTDIR\\licenses\\sub"'), s.index('RMDir "$INSTDIR\\licenses"'))
    def test_uninstaller_collision(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "CamWall.exe").touch()
            (root / "Uninstall.exe").touch()
            with self.assertRaises(ValueError):
                uninstall_commands(root)
