"""Offline inventory interchange, no real devices or credentials."""
import tempfile
import unittest
from pathlib import Path
from openpyxl import load_workbook
from camwall.inventory_io import (
    Inventory, Recorder, write_excel, read_excel, write_backup, read_backup,
    merge_inventory, current_inventory,
)
from camwall.display_names import DisplayNames
from camwall.onboarding import NVRSetup
from camwall.profiles import NVRConfig


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def sample(self):
        return Inventory([
            Recorder(f"nvr-{i:02d}.invalid", "dahua" if i%2 else "dvrip",
                     1, 16, "test", "fake-secret-0001")
            for i in range(30)
        ], {(f"nvr-{i:02d}.invalid", ch): f"กล้อง {i}-{ch}"
            for i in range(30) for ch in range(1,17)})

    def test_excel_roundtrip_30_recorders_480_cameras_no_passwords(self):
        inv = self.sample()
        path = self.root / "inventory.xlsx"
        write_excel(path, inv)
        loaded = read_excel(path)
        self.assertEqual(len(loaded.recorders), 30)
        self.assertEqual(loaded.names, inv.names)
        self.assertTrue(all(r.password is None for r in loaded.recorders))
        self.assertEqual(sum(r.channel_count for r in loaded.recorders),480)
        wb = load_workbook(path)
        self.assertTrue(all(row[3].value is None for row in wb["Recorders"].iter_rows(min_row=2)))
        wb.close()

    def test_excel_import_credentials_as_text_and_literal_name(self):
        path = self.root / "inventory.xlsx"
        inv = Inventory([Recorder("nvr.invalid", "dahua", 14, 1, "test")],
                        {("nvr.invalid",14): "=literal"})
        write_excel(path, inv)
        wb = load_workbook(path)
        wb["Recorders"]["D2"] = "0000123"
        wb.save(path)
        wb.close()
        result = read_excel(path)
        self.assertEqual(result.recorders[0].password, "0000123")
        self.assertEqual(result.names[("nvr.invalid",14)], "=literal")

    def test_excel_formula_and_duplicate_mapping_rejected(self):
        path = self.root / "bad.xlsx"
        write_excel(path, self.sample())
        wb = load_workbook(path)
        wb["Cameras"]["C2"] = "=1+1"
        wb.save(path); wb.close()
        with self.assertRaisesRegex(ValueError, "formulas"):
            read_excel(path)
        write_excel(path, self.sample())
        wb = load_workbook(path)
        wb["Cameras"].append(["nvr-00.invalid",1,"duplicate"])
        wb.save(path); wb.close()
        with self.assertRaisesRegex(ValueError, "duplicate"):
            read_excel(path)

    def test_template_works_after_filling_rows(self):
        path = self.root / "template.xlsx"
        write_excel(path)
        wb = load_workbook(path)
        wb["Recorders"].append(["192.0.2.10","dvrip","test","0000",1,16])
        wb["Cameras"].append(["192.0.2.10",3,"ประตู"])
        wb.save(path); wb.close()
        inv = read_excel(path)
        self.assertEqual(inv.recorders[0].password, "0000")
        self.assertEqual(inv.names[("192.0.2.10",3)], "ประตู")

    def test_backup_roundtrip_wrong_passphrase_and_tamper(self):
        path = self.root / "backup.camwall"
        inv = self.sample()
        with self.assertRaises(ValueError):
            write_backup(path, inv, "seven77")
        write_backup(path, inv, "eight123")
        self.assertNotIn(b"fake-secret-0001", path.read_bytes())
        loaded = read_backup(path, "eight123")
        self.assertEqual(loaded, inv)
        with self.assertRaises(ValueError):
            read_backup(path, "wrong passphrase")
        data = bytearray(path.read_bytes())
        data[-1] ^= 1
        path.write_bytes(data)
        with self.assertRaises(ValueError):
            read_backup(path, "eight123")

    def test_merge_keeps_other_recorders_names_and_existing_secret(self):
        old = NVRSetup("nvr.invalid","dvrip","test","secret",1,16,True)
        other = NVRSetup("other.invalid","dahua","test","",1,4)
        names = DisplayNames()
        names.set_camera(old.host,1,"old name","Channel 01")
        inv = Inventory([Recorder("NVR.invalid","dvrip",1,16,"test")],
                        {("NVR.invalid",2): "new name", ("NVR.invalid",1): ""})
        profiles, logins, new_names, changed, supplied = merge_inventory(
            inv,[old,other],{old.host:old.login(),other.host:other.login()},names)
        self.assertEqual(len(profiles),2)
        self.assertTrue(profiles[0].remember_password)
        self.assertEqual(logins[old.host].password,"secret")
        self.assertEqual(new_names.camera_name(old.host,1,"Channel 01"),"old name")
        self.assertEqual(new_names.camera_name(old.host,2,"Channel 02"),"new name")
        self.assertFalse(changed)
        self.assertFalse(supplied)

    def test_merge_rejects_out_of_range_duplicate_host_and_capacity(self):
        for inv in (
            Inventory([Recorder("nvr.invalid","dahua",1,16)],{("nvr.invalid",17):"bad"}),
            Inventory([Recorder("nvr.invalid","dahua",1,16),
                       Recorder("NVR.invalid","dvrip",1,16)],{}),
            Inventory([Recorder(f"nvr{i}.invalid","dahua",1,64) for i in range(16)],{}),
        ):
            with self.assertRaises(ValueError):
                inv.validate()

    def test_new_no_password_does_not_make_login_ready(self):
        inv = Inventory([Recorder("nvr.invalid","dahua",1,16,"test")],{})
        _, logins, _, _, supplied = merge_inventory(inv,[],{},DisplayNames())
        self.assertFalse(logins["nvr.invalid"].username)
        self.assertFalse(supplied)

    def test_backup_export_can_include_empty_password_with_user(self):
        p = NVRSetup("nvr.invalid","dahua","test","",1,1)
        inv = current_inventory([p],{p.host:p.login()},DisplayNames(),credentials=True)
        self.assertEqual(inv.recorders[0].password,"")
        path = self.root / "backup.camwall"
        write_backup(path,inv,"example password 123")
        self.assertEqual(read_backup(path,"example password 123"),inv)
