import tempfile
import unittest
from pathlib import Path
from openpyxl import load_workbook
from camwall.workspace_excel import write_workspace_excel, read_workspace_excel, is_workspace_excel
from camwall.workspace_io import build_workspace, plan_merge
from camwall.inventory_io import write_excel
from camwall.layout_store import LayoutLibrary, camera_key
from camwall.display_names import DisplayNames
from camwall.onboarding import NVRSetup

class ExcelWorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "workspace.xlsx"
        self.profile = NVRSetup("test.invalid", "dahua", "test", "synthetic-secret", 1, 16)
        self.layouts = LayoutLibrary()
        self.view = self.layouts.new_view("Front", 4)
        self.view.pages[0][0] = camera_key("test.invalid", 1)
        self.layouts.rotation_mode = "presets"
        self.layouts.rotation_ids = [self.view.id]
        self.workspace = build_workspace([self.profile], DisplayNames(), self.layouts)
        write_workspace_excel(self.path, self.workspace)

    def edit(self, fn):
        wb = load_workbook(self.path)
        try:
            fn(wb)
            wb.save(self.path)
        finally:
            wb.close()

    def test_roundtrip(self):
        self.assertTrue(is_workspace_excel(self.path))
        self.assertEqual(read_workspace_excel(self.path), self.workspace)

    def test_edit_preset(self):
        def edit(wb):
            wb["Presets"]["B2"] = "New name"
            wb["Preset Layout"]["C2"] = 4
            wb["Rotation"]["B2"] = 15
        self.edit(edit)
        result = read_workspace_excel(self.path)
        plan = plan_merge(result, [self.profile], {}, DisplayNames(), self.layouts)
        self.assertEqual(len(plan.layouts.views), 1)
        self.assertEqual(plan.layouts.views[0].name, "New name")
        self.assertEqual(plan.layouts.views[0].pages[0][3], camera_key("test.invalid", 1))
        self.assertIsNone(plan.layouts.views[0].pages[0][0])
        self.assertEqual(plan.layouts.rotation_minutes, 15)

    def test_invalid_slot(self):
        self.edit(lambda wb: setattr(wb["Preset Layout"]["C2"], "value", 17))
        with self.assertRaises(ValueError):
            read_workspace_excel(self.path)

    def test_duplicate_slot(self):
        self.edit(lambda wb: wb["Preset Layout"].append(["P001",1,1,"test.invalid",2]))
        with self.assertRaises(ValueError):
            read_workspace_excel(self.path)

    def test_credentials_rejected(self):
        self.edit(lambda wb: setattr(wb["Recorders"]["D2"], "value", "synthetic"))
        with self.assertRaises(ValueError):
            read_workspace_excel(self.path)

    def test_explicit_excel_login_import(self):
        def edit(wb):
            wb["Recorders"]["C2"] = "fixture-user"
            wb["Recorders"]["D2"] = "fixture-secret"
        self.edit(edit)
        loaded = read_workspace_excel(self.path, allow_credentials=True)
        plan = plan_merge(loaded, [], {}, DisplayNames(), LayoutLibrary(), allow_credentials=True)
        self.assertEqual(plan.supplied, {"test.invalid"})
        self.assertEqual(plan.layouts, self.layouts)
        self.assertEqual(plan.logins["test.invalid"].password, "fixture-secret")
        self.assertFalse(plan.profiles[0].remember_password)
        with self.assertRaises(ValueError):
            read_workspace_excel(self.path)

    def test_opt_in_export_roundtrip(self):
        from camwall.inventory_io import current_inventory
        self.workspace.inventory = current_inventory(
            [self.profile], {self.profile.host: self.profile.login()},
            DisplayNames(), credentials=True)
        with self.assertRaises(ValueError):
            write_workspace_excel(self.path, self.workspace)
        write_workspace_excel(self.path, self.workspace, include_credentials=True)
        self.assertEqual(read_workspace_excel(self.path, allow_credentials=True), self.workspace)

    def test_empty_template(self):
        workspace = build_workspace([], DisplayNames(), LayoutLibrary())
        write_workspace_excel(self.path, workspace)
        self.assertEqual(read_workspace_excel(self.path), workspace)

    def test_legacy_detection(self):
        write_excel(self.path, self.workspace.inventory)
        self.assertFalse(is_workspace_excel(self.path))
