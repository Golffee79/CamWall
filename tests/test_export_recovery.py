"""File-save recovery and atomic replacement with synthetic workbooks."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PyQt6.QtWidgets import QApplication
from camwall.app import CamWallWindow
from camwall.workspace_excel import write_workspace_excel, read_workspace_excel
from camwall.workspace_io import Workspace
from camwall.layout_store import LayoutLibrary

class ExportRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_existing_file_and_atomic_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "fixture.xlsx"
            original = Workspace(None, LayoutLibrary())
            write_workspace_excel(p, original)
            old = p.read_bytes()
            other = LayoutLibrary()
            other.new_view("Replacement", 4)
            replacement = Workspace(None, other)
            with patch("camwall.inventory_io.os.replace", side_effect=PermissionError(13,"denied")):
                with self.assertRaises(PermissionError):
                    write_workspace_excel(p, replacement)
            self.assertEqual(p.read_bytes(), old)
            self.assertEqual(list(Path(folder).iterdir()), [p])
            write_workspace_excel(p, replacement)
            self.assertEqual(read_workspace_excel(p), replacement)

    @unittest.skipUnless(os.name == "nt", "Windows sharing semantics")
    def test_windows_locked_file_and_readonly(self):
        import ctypes
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "fixture.xlsx"
            ws = Workspace(None, LayoutLibrary())
            write_workspace_excel(p, ws)
            before = p.read_bytes()
            os.chmod(p, 0o400)
            try:
                with self.assertRaises(PermissionError):
                    write_workspace_excel(p, ws)
                self.assertEqual(p.read_bytes(), before)
            finally:
                os.chmod(p, 0o600)
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.CreateFileW.restype = ctypes.c_void_p
            kernel.CreateFileW.argtypes = [ctypes.c_wchar_p,ctypes.c_uint32,ctypes.c_uint32,ctypes.c_void_p,ctypes.c_uint32,ctypes.c_uint32,ctypes.c_void_p]
            kernel.CloseHandle.argtypes = [ctypes.c_void_p]
            handle = kernel.CreateFileW(str(p),0x80000000,1,None,3,128,None)
            self.assertNotEqual(handle, ctypes.c_void_p(-1).value)
            try:
                with self.assertRaises(PermissionError):
                    write_workspace_excel(p, ws)
                self.assertEqual(p.read_bytes(), before)
                self.assertEqual(list(Path(folder).iterdir()), [p])
            finally:
                kernel.CloseHandle(handle)
            write_workspace_excel(p, ws)
            self.assertEqual(read_workspace_excel(p), ws)

    def test_export_retry_save_as_and_cancel(self):
        with patch("camwall.app.load_profiles",return_value=[]), patch("camwall.app.load_auto_connect_preference",return_value=False):
            w = CamWallWindow()
        try:
            for action in ("retry","save_as","cancel"):
                with self.subTest(action=action), tempfile.TemporaryDirectory() as folder:
                    first = str(Path(folder)/"original.xlsx")
                    second = str(Path(folder)/"alternate.xlsx")
                    with patch("camwall.app.QFileDialog.getSaveFileName",side_effect=[(first,""),(second,"")]), patch("camwall.app.write_workspace_excel",side_effect=[PermissionError(13,"denied"),None]) as writer, patch("camwall.app.export_file_recovery",return_value=action), patch("camwall.app.QMessageBox.information") as success:
                        w.export_workspace_excel(template=True)
                        self.assertEqual(writer.call_count, 1 if action=="cancel" else 2)
                        self.assertEqual(success.called, action!="cancel")
                        if action != "cancel":
                            self.assertEqual(writer.call_args.args[0],second if action=="save_as" else first)
        finally:
            w.close()
