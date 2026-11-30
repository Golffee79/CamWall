"""Global counts remain independent of visible page and search."""
import os
import unittest
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtWidgets import QApplication
from camwall.app import CamWallWindow
from camwall.onboarding import NVRSetup

class InventoryTotalsTests(unittest.TestCase):
    def test_global_totals_and_unique_loading_summary(self):
        app = QApplication.instance() or QApplication([])
        with patch("camwall.app.load_profiles", return_value=[]), patch(
            "camwall.app.load_auto_connect_preference", return_value=False
        ), patch("camwall.app.load_grid_preference", return_value=16):
            w = CamWallWindow()
        try:
            profiles = [NVRSetup(f"nvr-{i:02d}.invalid", "dvrip", "", "", 1, 16)
                        for i in range(30)]
            w._rebuild_recorder_inventory(profiles, {})
            for label in (w.monitor_inventory_total, w.recorder_inventory_total):
                self.assertEqual(label.text(), "30 NVRs · 480 cameras")
            self.assertEqual(w.monitor_nvr_count.text(), "30 NVRs")
            self.assertEqual(w.monitor_camera_count.text(), "480 cameras")
            self.assertIs(w.inventory_footer.parentWidget(), w.sidebar)
            w._switch_view("monitor")
            w.set_sources_collapsed(False)
            w.show()
            app.processEvents()
            self.assertTrue(w.inventory_footer.isVisible())
            w.set_sources_collapsed(True)
            self.assertFalse(w.inventory_footer.isVisible())
            w.set_sources_collapsed(False)
            self.assertTrue(w.inventory_footer.isVisible())
            w.device_search.setText("nonexistent")
            w.search_box.setText("nonexistent")
            w._apply_sidebar_search()
            w.change_page(1)
            w._visible_tiles[16].show_status("NVR CONNECTING")
            w._update_info()
            self.assertIn("1 connecting", w.wall_stats.text())
            self.assertNotIn("connecting", w.info_label.text())
            self.assertNotIn("480 cameras", w.wall_stats.text())
            self.assertEqual(w.monitor_inventory_total.text(), "30 NVRs · 480 cameras")
            self.assertEqual(w.recorder_inventory_total.text(), "30 NVRs · 480 cameras")
            w._rebuild_recorder_inventory(profiles[:1], {})
            self.assertEqual(w.monitor_inventory_total.text(), "1 NVR · 16 cameras")
            self.assertEqual(w.recorder_inventory_total.text(), "1 NVR · 16 cameras")
            w._rebuild_recorder_inventory([], {})
            self.assertEqual(w.monitor_inventory_total.text(), "0 NVRs · 0 cameras")
            self.assertEqual(w.recorder_inventory_total.text(), "0 NVRs · 0 cameras")
        finally:
            w.close()
            app.processEvents()
