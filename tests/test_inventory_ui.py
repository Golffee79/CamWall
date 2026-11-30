import os
import unittest
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtWidgets import QApplication
from camwall.app import CamWallWindow
from camwall.inventory_io import Inventory, Recorder
from camwall.display_names import DisplayNames


class InventoryUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_bulk_import_updates_ui_without_connecting(self):
        with patch("camwall.app.load_profiles", return_value=[]), patch(
            "camwall.app.load_names", return_value=DisplayNames()
        ), patch("camwall.app.load_auto_connect_preference", return_value=False):
            w = CamWallWindow()
        try:
            inv = Inventory([Recorder(f"test-{i}.invalid","dvrip",1,16,"test","fake")
                             for i in range(30)],
                            {("test-0.invalid",1):"ประตู"})
            with patch("camwall.app.save_names"), patch("camwall.app.save_profiles"), patch(
                "camwall.app.save_verified_hosts"
            ), patch("camwall.app.save_verified_channels"), patch(
                "camwall.app.QMessageBox.information"
            ), patch("camwall.app.credential_store.remember") as remember, patch.object(
                w,"_launch"
            ) as launch:
                self.assertTrue(w._apply_inventory_import(inv, True))
                self.assertEqual(len(w._saved_nvrs),30)
                self.assertEqual(len(w._entries),480)
                self.assertEqual(remember.call_count,30)
                self.assertEqual(w._display_names.camera_name("test-0.invalid",1,"Channel 01"),"ประตู")
                self.assertTrue(all(p.remember_password for p in w._saved_nvrs))
                launch.assert_not_called()
        finally:
            w.close()

    def test_failed_save_does_not_change_inventory_or_vault(self):
        with patch("camwall.app.load_profiles", return_value=[]), patch(
            "camwall.app.load_names", return_value=DisplayNames()
        ), patch("camwall.app.load_auto_connect_preference", return_value=False):
            w = CamWallWindow()
        try:
            inv = Inventory([Recorder("test.invalid","dvrip",1,16,"test","fake")],{})
            with patch("camwall.app.save_names") as names, patch(
                "camwall.app.save_profiles",side_effect=OSError()
            ), patch("camwall.app.QMessageBox.warning"), patch(
                "camwall.app.credential_store.remember"
            ) as remember:
                self.assertFalse(w._apply_inventory_import(inv, True))
                self.assertEqual(len(w._saved_nvrs),0)
                self.assertEqual(names.call_count,2)
                remember.assert_not_called()
        finally:
            w.close()
