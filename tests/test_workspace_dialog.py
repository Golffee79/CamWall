import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PyQt6.QtWidgets import QApplication, QDialog, QFrame, QLabel, QPushButton
from camwall.workspace_dialog import ExportDialog, ImportDialog
from camwall.workspace_io import (build_workspace, write_workspace, read_workspace,
    plan_merge, write_encrypted_workspace, read_encrypted_workspace)
from camwall.workspace_excel import write_workspace_excel, read_workspace_excel
from camwall.inventory_io import Inventory, Recorder
from camwall.layout_store import LayoutLibrary, camera_key
from camwall.display_names import DisplayNames
from camwall.onboarding import NVRSetup
from camwall.profiles import NVRConfig
from camwall.app import CamWallWindow

class WorkspaceDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_export_selection(self):
        d = ExportDialog()
        self.assertEqual(d.selection(), (True, True, False))
        d.credentials.setChecked(True)
        self.assertEqual(d.selection(), (True, True, True))
        self.assertIn("plaintext", d.notice.text())
        d.recorders.setChecked(False)
        self.assertFalse(d.credentials.isChecked())
        d.presets.setChecked(False)
        self.assertFalse(d.export.isEnabled())
        d.close()

    def test_review_combines_login_consent_and_warning(self):
        from camwall.workspace_dialog import review_workspace
        from camwall.controls import SelectionCheckBox
        from camwall.workspace_io import Workspace
        ws = Workspace(Inventory([Recorder("fixture.invalid","dahua",1,2,"fixture","example8")],{}),LayoutLibrary())
        plan = plan_merge(ws,[],{},DisplayNames(),LayoutLibrary(),allow_credentials=True)
        for accept, checked in ((True, True),(True, False),(False, True)):
            def inspect(dialog):
                control = dialog.findChild(SelectionCheckBox,"rememberImportedLogins")
                self.assertIsNotNone(control)
                self.assertFalse(control.isChecked())
                self.assertTrue(any("plaintext" in item.text() for item in dialog.findChildren(QLabel)))
                control.setChecked(checked)
                return QDialog.DialogCode.Accepted if accept else QDialog.DialogCode.Rejected
            with patch.object(QDialog,"exec",inspect):
                self.assertEqual(review_workspace(None,"fixture.xlsx",ws,plan,[],DisplayNames(),LayoutLibrary()),(accept,accept and checked))

    def test_import_picker(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)/"demo.xlsx"
            p.touch()
            d = ImportDialog()
            self.assertFalse(d.choose(str(p.with_suffix(".txt"))))
            self.assertTrue(d.choose(str(p)))
            self.assertEqual(d.result(), QDialog.DialogCode.Accepted)

    def test_import_dialog_visual_controls(self):
        from camwall.design import APP_STYLESHEET
        dialog = ImportDialog(template_callback=lambda: None)
        dialog.setStyleSheet(APP_STYLESHEET)
        dialog.show()
        self.app.processEvents()
        try:
            panel = dialog.findChild(QFrame, "importDropZone")
            self.assertIsNotNone(panel)
            self.assertNotIn("dashed", panel.styleSheet())
            self.assertIn("QFrame#importDropZone QLabel", panel.styleSheet())
            self.assertIn("border: none", panel.styleSheet())
            self.assertEqual(len(panel.findChildren(QLabel)), 2)
            for name in ("importTemplate", "importCancel"):
                button = dialog.findChild(QPushButton, name)
                self.assertIsNotNone(button)
                self.assertFalse(button.icon().isNull())
                self.assertEqual(button.iconSize().width(), 18)
                self.assertTrue(button.isEnabled())
            self.assertTrue(dialog.acceptDrops())
            self.assertFalse(dialog.grab().isNull())
        finally:
            dialog.close()

    def test_scopes_and_encryption(self):
        library = LayoutLibrary()
        v = library.new_view("Front", 4)
        v.pages[0][0] = camera_key("test.invalid", 1)
        library.rotation_mode = "presets"
        library.rotation_ids = [v.id]
        library.rotation_minutes = 20
        profile = NVRSetup("test.invalid","dahua","test","fake-password",1,4)
        names = DisplayNames()
        ws = build_workspace([profile], names, library, include_layouts=False)
        with tempfile.TemporaryDirectory() as folder:
            for suffix, write, read in ((".camwall",write_workspace,read_workspace),
                                        (".xlsx",write_workspace_excel,read_workspace_excel)):
                p = Path(folder)/("scope"+suffix)
                write(p,ws)
                restored = read(p)
                self.assertFalse(restored.include_layouts)
                plan = plan_merge(restored,[profile],{},names,library)
                self.assertEqual(plan.layouts,library)
            p = Path(folder)/"encrypted.camwall"
            ws = build_workspace([profile],names,library)
            ws.inventory = Inventory([Recorder("test.invalid","dahua",1,4,"test","fake-password")],{})
            write_encrypted_workspace(p,ws,"eight123")
            self.assertNotIn(b"fake-password",p.read_bytes())
            loaded = read_encrypted_workspace(p,"eight123")
            self.assertEqual(loaded,ws)
            with self.assertRaises(ValueError):
                read_encrypted_workspace(p,"incorrect passphrase")
            plan = plan_merge(loaded,[],{},names,LayoutLibrary(),allow_credentials=True)
            self.assertEqual(plan.layouts,library)
            self.assertEqual(plan.logins[profile.host].password,"fake-password")
            self.assertFalse(plan.profiles[0].remember_password)
            local = NVRConfig("dahua","local","local-secret")
            plan = plan_merge(loaded,[profile],{profile.host:local},names,library,allow_credentials=True)
            self.assertEqual(plan.logins[profile.host],local)

    def test_window_import(self):
        with patch("camwall.app.load_profiles",return_value=[]), patch("camwall.app.load_names",return_value=DisplayNames()), patch("camwall.app.load_layouts",return_value=LayoutLibrary()), patch("camwall.app.load_auto_connect_preference",return_value=False):
            w = CamWallWindow()
        try:
            self.assertIsNone(w.export_button.menu())
            with tempfile.TemporaryDirectory() as folder:
                p = Path(folder)/"demo.xlsx"
                library = LayoutLibrary()
                v = library.new_view("Front",4)
                v.pages[0][0] = camera_key("test.invalid",1)
                profile = NVRSetup("test.invalid","dahua","test","",1,4)
                write_workspace_excel(p,build_workspace([profile],DisplayNames(),library))
                with patch("camwall.app.review_workspace",return_value=(False, False)), patch("camwall.app.commit_merge") as commit:
                    self.assertFalse(w.import_workspace(str(p),excel=True))
                    commit.assert_not_called()
                with patch("camwall.app.review_workspace",return_value=(True, False)), patch("camwall.app.commit_merge"), patch("camwall.app.save_verified_hosts"), patch("camwall.app.save_verified_channels"), patch("camwall.app.QMessageBox.information"), patch.object(w,"_launch") as launch:
                    self.assertTrue(w.import_workspace(str(p),excel=True))
                    self.assertEqual(w._layouts,library)
                    self.assertEqual(len(w._entries),4)
                    launch.assert_not_called()
        finally:
            w.close()
