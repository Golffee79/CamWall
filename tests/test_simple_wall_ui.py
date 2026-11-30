"""Simple monitor: no custom layout management controls, retained camera order."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication
from camwall.app import CamWallWindow
from camwall.profiles import CameraEntry
from camwall.layout_store import LayoutLibrary, camera_key, load_layouts, save_layouts


def inventory():
    return [
        CameraEntry(f"Camera {ch:02d}", "office-nvr.invalid", None, None, "", ch)
        for ch in range(1, 17)
    ] + [
        CameraEntry(f"Camera {ch:02d}", "factory-nvr.invalid", None, None, "", ch)
        for ch in range(1, 17)
    ]


class SimpleWallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "layouts.json"
        for helper in (
            patch("camwall.ui_preferences.preferences_path", return_value=Path(self.temp.name)/"preferences.json"),
            patch("camwall.app.load_layouts",
                  side_effect=lambda: load_layouts(self.path)),
            patch("camwall.app.save_layouts",
                  side_effect=lambda lib: save_layouts(lib, self.path)),
            patch("camwall.app.load_profiles", return_value=[]),
            patch("camwall.app.load_grid_preference", return_value=16),
            patch("camwall.app.save_grid_preference"),
            patch("camwall.app.load_auto_connect_preference", return_value=False),
        ):
            helper.start()
            self.addCleanup(helper.stop)
        self.w = CamWallWindow()
        self.w._load_entries(inventory())
        self.w.show()
        self.app.processEvents()
        self.addCleanup(self.w.close)

    def test_monitor_exposes_preset_management_ui(self):
        w = self.w
        self.assertTrue(w.view_combo.isHidden())
        self.assertTrue(w.preset_select_button.isVisible())
        self.assertTrue(w.layout_combo.isVisible())
        self.assertTrue(w.layout_combo.isEnabled())
        self.assertEqual(w.layout_combo.currentData(), 16)
        self.assertEqual(w._total_pages(), 2)
        self.assertIsNone(w._custom_view_id)
        self.assertFalse(w._active)

    def test_drag_and_retile_preserves_camera_order_across_grid_changes(self):
        w = self.w
        w.swap_live_tiles(0, 17)
        # Cross-page swapping is prohibited; assign the camera using sidebar.
        self.assertIsNone(w._custom_view_id)
        w.assign_sidebar_camera(17, 0)
        wall_id = w._custom_view_id
        self.assertIsNotNone(wall_id)
        self.assertEqual(w._camera_for_slot(0), 17)
        self.assertTrue(w.layout_combo.isEnabled())
        w.layout_combo.setCurrentIndex(w.layout_combo.findData(9))
        self.assertEqual(w.per_page, 9)
        self.assertEqual(w.camera_count, 36)
        self.assertEqual(w._total_pages(), 4)
        self.assertEqual(w._camera_for_slot(0), 17)
        self.assertTrue(w.layout_combo.isEnabled())
        w.layout_combo.setCurrentIndex(w.layout_combo.findData(16))
        self.assertEqual(w.camera_count, 32)
        self.assertEqual(w.per_page, 16)
        self.assertEqual(w._camera_for_slot(0), 17)
        self.assertEqual(w._total_pages(), 2)
        self.assertTrue(w.layout_combo.isEnabled())
        self.assertTrue(self.path.exists())
        self.assertEqual(load_layouts(self.path).get(wall_id).size, 16)

    def test_saved_wall_restores_on_real_recorder_startup(self):
        from camwall.onboarding import NVRSetup
        self.w.assign_sidebar_camera(18, 0)
        wall_id = self.w._custom_view_id
        self.assertIsNotNone(wall_id)
        profiles = [
            NVRSetup("office-nvr.invalid", "dvrip", "", "", 1, 16, False),
            NVRSetup("factory-nvr.invalid", "dahua", "", "", 1, 16, False),
        ]
        with patch("camwall.app.load_profiles", return_value=profiles):
            restarted = CamWallWindow()
        try:
            restarted.show()
            self.app.processEvents()
            self.assertEqual(restarted._custom_view_id, wall_id)
            self.assertEqual(restarted._camera_for_slot(0), 18)
            self.assertTrue(restarted.view_combo.isHidden())
            self.assertTrue(restarted.preset_select_button.isVisible())
            self.assertTrue(restarted.layout_combo.isEnabled())
            self.assertFalse(restarted._playing_profiles)
        finally:
            restarted.close()

    def test_failed_grid_write_keeps_previous_order_and_selection(self):
        w = self.w
        w.assign_sidebar_camera(18, 0)
        wall_id = w._custom_view_id
        with patch("camwall.app.save_layouts", side_effect=OSError("disk full")):
            w.layout_combo.setCurrentIndex(w.layout_combo.findData(9))
        self.assertEqual(w.per_page, 16)
        self.assertEqual(w.layout_combo.currentData(), 16)
        self.assertEqual(w._camera_for_slot(0), 18)
        self.assertEqual(load_layouts(self.path).get(wall_id).size, 16)


if __name__ == "__main__":
    unittest.main()
