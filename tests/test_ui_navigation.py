"""UI navigation tests on fabricated inventory. No network or credentials."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from camwall.app import CamWallWindow
from camwall.profiles import CameraEntry


class ViewerNavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication([])

    def setUp(self):
        from unittest.mock import patch
        import tempfile
        from pathlib import Path
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        pref = patch("camwall.ui_preferences.preferences_path", return_value=Path(temp.name)/"preferences.json")
        pref.start()
        self.addCleanup(pref.stop)
        from camwall.layout_store import LayoutLibrary
        for helper in (patch("camwall.app.load_layouts", return_value=LayoutLibrary()),
                       patch("camwall.app.save_layouts"),
                       patch("camwall.app.load_profiles", return_value=[]),
                       patch("camwall.app.load_auto_connect_preference", return_value=False)):
            helper.start()
            self.addCleanup(helper.stop)
        self.grid_patch = patch("camwall.app.load_grid_preference", return_value=None)
        self.grid_save_patch = patch("camwall.app.save_grid_preference")
        self.grid_patch.start()
        self.grid_save_patch.start()
        self.addCleanup(self.grid_save_patch.stop)
        self.addCleanup(self.grid_patch.stop)
        self.window = CamWallWindow()
        self.window._load_entries([
            CameraEntry("North entrance", "NVR A", None, None, "Building A", 1),
            CameraEntry("South entrance", "NVR A", None, None, "Building B", 2),
            CameraEntry("Loading dock", "NVR B", None, None, "Warehouse", 1),
        ])
        self.window.show()

    def tearDown(self):
        self.window.stop_streams()
        self.window.close()
        self.qt_app.processEvents()

    def test_fullscreen_button_tracks_window_state_and_restores_maximized(self):
        from unittest.mock import patch
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QKeyEvent
        w = self.window
        button = w.fullscreen_button
        with patch.object(w, "stop_streams") as stop:
            w.showNormal()
            self.qt_app.processEvents()
            self.assertEqual(button.text(), "Fullscreen")
            normal_icon = button.icon().pixmap(18,18).toImage()
            button.click()
            self.qt_app.processEvents()
            self.assertTrue(w.isFullScreen())
            self.assertEqual(button.text(), "Exit fullscreen")
            self.assertNotEqual(button.icon().pixmap(18,18).toImage(), normal_icon)
            w.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress,
                Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
            self.qt_app.processEvents()
            self.assertFalse(w.isFullScreen())
            self.assertEqual(button.text(), "Fullscreen")
            w.showMaximized()
            self.qt_app.processEvents()
            button.click()
            self.qt_app.processEvents()
            self.assertEqual(button.text(), "Exit fullscreen")
            button.click()
            self.qt_app.processEvents()
            self.assertTrue(w.isMaximized())
            self.assertFalse(w.isFullScreen())
            self.assertEqual(button.text(), "Fullscreen")
            w.showFullScreen()
            self.qt_app.processEvents()
            self.assertEqual(button.text(), "Exit fullscreen")
            w.showNormal()
            self.qt_app.processEvents()
            self.assertEqual(button.text(), "Fullscreen")
            stop.assert_not_called()

    def test_group_navigation_and_focus(self):
        self.assertEqual(self.window.camera_count, 3)
        group = self.window.tree.topLevelItem(0)
        self.window.select_tree_item(group, 0)
        self.assertEqual(self.window.camera_count, 3)
        self.window.toggle_single(0)
        self.assertEqual(self.window._single_slot, 0)
        self.assertFalse(self.window.isFullScreen())
        self.assertEqual(len(self.window._visible_tiles), 1)
        self.assertTrue(self.window.back_button.isVisible())
        self.window.back_to_grid()
        self.assertIsNone(self.window._single_slot)
        self.assertEqual(len(self.window._visible_tiles), 3)
        self.assertFalse(self.window.back_button.isVisible())

    def test_search_and_all_cameras(self):
        w = self.window
        w.search_box.setText("warehouse")
        self.qt_app.processEvents()
        from PyQt6.QtTest import QTest
        QTest.qWait(150)
        self.assertEqual(w.camera_count, 3)
        self.assertEqual(w._slot_camera, {0: 0, 1: 1, 2: 2})
        self.assertTrue(w.tree.topLevelItem(0).isHidden())
        self.assertFalse(w.tree.topLevelItem(1).isHidden())
        self.assertFalse(w.tree.topLevelItem(1).child(0).isHidden())
        w.show_all_cameras()
        self.assertEqual(w.camera_count, 3)
        self.assertEqual(w.search_box.text(), "")
        self.assertEqual(w._search_text, "")
        self.assertFalse(w.tree.topLevelItem(0).isHidden())

    def test_auto_layout_fits_camera_count_and_respects_manual_choice(self):
        from camwall.controls import ChevronComboBox
        self.assertIsInstance(self.window.layout_combo, ChevronComboBox)
        self.assertEqual(
            [self.window.layout_combo.itemData(i)
             for i in range(self.window.layout_combo.count())],
            [1, 4, 9, 16, None],
        )
        self.assertFalse(any(
            "5 × 5" in self.window.layout_combo.itemText(i)
            for i in range(self.window.layout_combo.count())
        ))
        self.assertIsNone(self.window.layout_combo.currentData())
        self.assertEqual(self.window.per_page, 4)
        self.assertTrue(self.window.all_button.isVisible())

        for count, expected in ((1, 1), (4, 4), (5, 9), (10, 16), (32, 16)):
            entries = [
                CameraEntry(f"Cam {i}", "One NVR", None, None, "Test", i)
                for i in range(1, count+1)
            ]
            self.window._load_entries(entries)
            self.assertEqual(self.window.per_page, expected)
            self.assertTrue(self.window.all_button.isVisible())
            if count == 1:
                self.assertEqual(len(self.window.tiles), 1)
                self.assertEqual(len(self.window._visible_tiles), 1)

        # A deliberate fixed layout must not silently be changed by Auto.
        self.window.layout_combo.setCurrentIndex(3)  # manual 4x4
        self.window._load_entries([
            CameraEntry("Only camera", "One NVR", None, None, "Test", 1)
        ])
        self.assertEqual(self.window.per_page, 16)
        self.assertEqual(len(self.window.tiles), 16)
        self.window.layout_combo.setCurrentIndex(
            self.window.layout_combo.count() - 1
        )
        self.assertEqual(self.window.per_page, 1)
        self.assertEqual(len(self.window.tiles), 1)

    def test_channel_footer_uses_recorder_channel_not_inventory_position(self):
        self.window._load_entries([
            CameraEntry("Channel 14", "NVR A", None, None, "Test", 14)
        ])
        self.assertIn("CH 14", self.window.tiles[0].foot_label.text())

    def test_camera_click_selects_focus(self):
        group = self.window.tree.topLevelItem(0)
        item = group.child(1)
        self.window.select_tree_item(item, 0)
        self.assertEqual(self.window._single_slot, 1)
        self.assertEqual(self.window._camera_for_slot(1), 1)
        self.assertEqual(len(self.window._visible_tiles), 1)
        self.assertFalse(self.window.isFullScreen())

    def test_arrow_buttons_advance_focused_camera_across_pages_and_wrap(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QKeyEvent
        entries = [
            CameraEntry(f"CH {i}", "nvr.invalid", None, None, "Test", i)
            for i in range(1, 21)
        ]
        self.window._load_entries(entries)
        self.window.layout_combo.setCurrentIndex(3)
        self.window._switch_view("monitor")
        self.window.change_page(1)
        self.window.toggle_single(16)
        self.assertEqual(self.window.page_label.text(), "17 / 20")
        self.assertEqual(self.window.prev_button.toolTip(), "Previous camera")
        self.assertTrue(self.window.prev_button.isEnabled())
        self.assertTrue(self.window.next_button.isEnabled())
        self.window.next_button.click()
        self.assertEqual(self.window._single_slot, 17)
        self.assertEqual(self.window.page_label.text(), "18 / 20")
        self.window.prev_button.click()
        self.assertEqual(self.window._single_slot, 16)
        self.window.prev_button.click()
        self.assertEqual(self.window._single_slot, 15)
        self.assertEqual(self.window.page_label.text(), "16 / 20")
        self.window.navigate(-1)
        self.assertEqual(self.window._single_slot, 14)
        self.window.navigate(1)
        self.assertEqual(self.window._single_slot, 15)
        self.window.navigate(-1)
        self.window.keyPressEvent(QKeyEvent(
            QKeyEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier
        ))
        self.assertEqual(self.window._single_slot, 15)
        self.window.navigate(-1)
        self.window.back_to_grid()
        self.assertEqual(self.window.page, 0)
        self.assertEqual(self.window.page_label.text(), "01 / 02")
        self.assertEqual(self.window.prev_button.toolTip(), "Previous page")
        self.assertFalse(self.window.prev_button.isEnabled())
        self.assertTrue(self.window.next_button.isEnabled())
        self.window.next_button.click()
        self.assertEqual(self.window.page, 1)
        self.assertEqual(self.window.page_label.text(), "02 / 02")
        self.assertFalse(self.window._active)

    def test_focus_first_last_wrap_and_single_camera_disables_arrows(self):
        self.window._load_entries([
            CameraEntry(f"CH {i}", "nvr.invalid", None, None, "Test", i)
            for i in range(1, 4)
        ])
        self.window.toggle_single(0)
        self.assertEqual(self.window.page_label.text(), "01 / 03")
        self.window.prev_button.click()
        self.assertEqual(self.window._single_slot, 2)
        self.assertEqual(self.window.page_label.text(), "03 / 03")
        self.window.next_button.click()
        self.assertEqual(self.window._single_slot, 0)
        self.window._load_entries([CameraEntry("Only", "nvr.invalid", None, None, "", 1)])
        self.window.toggle_single(0)
        self.assertFalse(self.window.prev_button.isEnabled())
        self.assertFalse(self.window.next_button.isEnabled())
        self.assertEqual(self.window.page_label.text(), "01 / 01")

    def test_focused_navigation_crosses_nvr_group_boundaries(self):
        entries = [
            CameraEntry(f"A {i}", "Recorder A", None, None, "", i)
            for i in range(1, 17)
        ] + [
            CameraEntry(f"B {i}", "Recorder B", None, None, "", i)
            for i in range(1, 17)
        ]
        self.window._load_entries(entries)
        group = self.window.tree.topLevelItem(0)
        self.window.select_tree_item(group, 0)
        self.assertEqual(self.window.camera_count, 32)
        self.window.toggle_single(15)
        self.assertEqual(self.window.page_label.text(), "16 / 32")
        self.window.next_button.click()
        self.assertEqual(self.window._single_slot, 16)
        self.assertEqual(self.window._entries[self.window._camera_for_slot(16)].nvr_group, "Recorder B")
        self.assertEqual(self.window.page_label.text(), "17 / 32")
        self.window.prev_button.click()
        self.assertEqual(self.window._single_slot, 15)
        self.window._single_slot = 31
        self.window.render_page()
        self.window.next_button.click()
        self.assertEqual(self.window._single_slot, 0)
        self.window._single_slot = 16
        self.window.render_page()
        self.window.back_to_grid()
        self.assertEqual(self.window.camera_count, 32)
        self.assertIsNone(self.window._group_filter)
        self.assertEqual(self.window.page_label.text(), "02 / 02")

    def test_recorder_jump_retains_all_pages_and_focus_count(self):
        w = self.window
        w._load_entries([CameraEntry(f"CH {ch}", f"NVR {n:02d}", None, None, "", ch)
                         for n in range(30) for ch in range(1, 17)])
        w.layout_combo.setCurrentIndex(3)
        w.select_tree_item(w.tree.topLevelItem(1), 0)
        self.assertEqual(w.camera_count, 480)
        self.assertEqual(w.page_label.text(), "02 / 30")
        w.navigate(1)
        self.assertEqual(w.page_label.text(), "03 / 30")
        w.select_tree_item(w.tree.topLevelItem(1).child(0), 0)
        self.assertEqual(w.page_label.text(), "17 / 480")
        w.navigate(-1)
        self.assertEqual(w.page_label.text(), "16 / 480")
        w.back_to_grid()
        self.assertEqual(w.page_label.text(), "01 / 30")
        w.rotate_button.setChecked(True)
        w.next_rotated_page()
        self.assertEqual(w.page_label.text(), "02 / 30")

    def test_five_minute_default_survives_cross_recorder_rotation(self):
        self.window._load_entries([
            CameraEntry("First", "Recorder A", None, None, "", 1),
            CameraEntry("Second", "Recorder B", None, None, "", 1),
        ])
        self.assertEqual(self.window.rotate_interval_combo.currentData(), 5)
        self.assertEqual(self.window.timer.interval(), 300000)
        self.window.toggle_single(0)
        self.window.rotate_button.setChecked(True)
        self.assertEqual(self.window.rotate_countdown.text(), "05:00")
        self.window.next_rotated_page()
        self.assertEqual(self.window._single_slot, 1)
        self.assertTrue(self.window.timer.isActive())
        self.assertEqual(self.window.rotate_countdown.text(), "05:00")

    def test_focus_navigation_keeps_auto_rotate_running(self):
        self.window._load_entries([
            CameraEntry(f"CH {i}", "nvr.invalid", None, None, "Test", i)
            for i in range(1, 5)
        ])
        self.window._switch_view("monitor")
        self.window.toggle_single(0)
        self.window.rotate_button.setChecked(True)
        self.assertTrue(self.window.timer.isActive())
        self.window.next_button.click()
        self.assertTrue(self.window.timer.isActive())
        self.assertTrue(self.window.rotate_countdown_group.isVisible())
        self.assertEqual(self.window._single_slot, 1)
        self.window.next_rotated_page()
        self.assertEqual(self.window._single_slot, 2)
        self.assertTrue(self.window.timer.isActive())

    def test_rotation_countdown_follows_real_timer_and_manual_page_changes(self):
        from PyQt6.QtTest import QTest
        entries = [
            CameraEntry(f"Cam {i}", "NVR A", None, None, "Test", i)
            for i in range(1, 34)
        ]
        self.window._load_entries(entries)
        self.window.layout_combo.setCurrentIndex(3)  # 4x4, 3 pages
        self.window._switch_view("monitor")
        self.assertFalse(self.window.rotate_countdown_group.isVisible())
        self.window.rotate_interval_combo.setCurrentIndex(0)  # 5 min
        self.window.rotate_button.setChecked(True)
        self.assertTrue(self.window.timer.isActive())
        self.assertTrue(self.window.countdown_timer.isActive())
        self.assertTrue(self.window.rotate_countdown_group.isVisible())
        self.assertEqual(self.window.rotate_countdown.text(), "05:00")
        self.window.timer.setInterval(2500)
        self.window.timer.start()
        self.window._update_rotation_countdown()
        self.assertEqual(self.window.rotate_countdown.text(), "00:03")
        QTest.qWait(1150)
        self.window._update_rotation_countdown()
        self.assertIn(
            self.window.rotate_countdown.text(), ("00:02", "00:01")
        )
        self.window.change_page(1)
        self.assertEqual(self.window.rotate_countdown.text(), "00:03")
        self.window.toggle_single(16)
        self.assertTrue(self.window.timer.isActive())
        self.assertTrue(self.window.rotate_countdown_group.isVisible())
        self.assertEqual(self.window.rotate_countdown.text(), "00:03")
        self.window.next_rotated_page()
        self.assertEqual(self.window._single_slot, 17)
        self.assertEqual(self.window.rotate_countdown_group.isVisible(), True)
        self.window.back_to_grid()
        self.assertTrue(self.window.timer.isActive())
        self.assertEqual(self.window.rotate_countdown.text(), "00:03")
        self.window.rotate_button.setChecked(False)
        self.assertFalse(self.window.rotate_countdown_group.isVisible())
        self.assertFalse(self.window.countdown_timer.isActive())

    def test_rotation_runs_while_tiles_are_loading_or_retrying(self):
        from PyQt6.QtTest import QTest
        w = self.window
        w._load_entries([
            CameraEntry(f"Cam {i}", "test.invalid", None, None, "Test", i)
            for i in range(1, 34)
        ])
        w.layout_combo.setCurrentIndex(3)
        w.rotate_interval_combo.setCurrentIndex(0)
        for tile in w.tiles:
            tile.show_status("QUEUED · WAITING FOR CONNECTION")
        w.tiles[0].show_status("CONNECTING")
        w.tiles[1].show_status("RETRY IN 5s")
        w.rotate_button.setChecked(True)
        self.assertTrue(w.timer.isActive())
        self.assertEqual(w.rotate_countdown.text(), "05:00")
        w.timer.setInterval(2500)
        w.timer.start()
        QTest.qWait(1100)
        w._update_rotation_countdown()
        self.assertIn(w.rotate_countdown.text(), ("00:02", "00:01"))
        w.next_rotated_page()
        self.assertEqual(w.page, 1)
        self.assertTrue(w.timer.isActive())
        self.assertEqual(w.rotate_countdown.text(), "00:03")
        w.rotate_button.setChecked(False)
        self.assertFalse(w.timer.isActive())

    def test_single_page_rotation_explains_no_countdown(self):
        self.window._load_entries([
            CameraEntry("Only camera", "NVR A", None, None, "Test", 1)
        ])
        self.window._switch_view("monitor")
        self.window.rotate_button.setChecked(True)
        self.assertFalse(self.window.timer.isActive())
        self.assertFalse(self.window.rotate_countdown_group.isVisible())
        self.window.rotate_button.setChecked(False)
        self.assertFalse(self.window.rotate_countdown_group.isVisible())

    def test_single_focus_rotation_advances_and_wraps_without_closing_focus(self):
        entries = [
            CameraEntry(f"Cam {i}", "NVR A", None, None, "Test", i)
            for i in range(1, 5)
        ]
        self.window._load_entries(entries)
        self.window.layout_combo.setCurrentIndex(3)  # 4x4: one grid page
        self.window._switch_view("monitor")
        self.assertFalse(self.window.timer.isActive())
        self.window.rotate_button.setChecked(True)
        self.assertFalse(self.window.timer.isActive())  # single grid page
        self.window.toggle_single(0)
        self.assertTrue(self.window.timer.isActive())  # four cameras in focus
        self.assertTrue(self.window.rotate_countdown_group.isVisible())
        self.assertEqual(self.window.rotate_countdown.text(), "05:00")
        self.assertEqual(len(self.window._visible_tiles), 1)
        for expected_slot in (1, 2, 3, 0):
            self.window.next_rotated_page()
            self.assertEqual(self.window._single_slot, expected_slot)
            self.assertEqual(len(self.window._visible_tiles), 1)
            self.assertTrue(self.window.timer.isActive())
            self.assertTrue(self.window.rotate_countdown_group.isVisible())
        self.window.back_to_grid()
        self.assertFalse(self.window.timer.isActive())
        self.assertFalse(self.window.rotate_countdown_group.isVisible())

    def test_focus_rotation_does_not_start_unrequested_nvr_streams(self):
        self.window._load_entries([
            CameraEntry(f"Cam {i}", "NVR A", None, None, "Test", i)
            for i in range(1, 4)
        ])
        self.window.rotate_button.setChecked(True)
        self.window.toggle_single(0)
        self.window.next_rotated_page()
        self.assertEqual(self.window._single_slot, 1)
        self.assertFalse(self.window._active)
        self.assertFalse(self.window._playing_profiles)

    def test_rotation_resumes_after_leaving_focus_and_interval_is_editable(self):
        entries = [
            CameraEntry(f"Cam {i}", "NVR A", None, None, "Test", i)
            for i in range(1, 35)
        ]
        self.window._load_entries(entries)
        self.assertFalse(self.window.rotate_interval_combo.isEnabled())
        self.assertFalse(self.window.rotate_interval_label.isEnabled())
        self.assertFalse(self.window.timer.isActive())
        self.window.rotate_button.setChecked(True)
        self.assertEqual(self.window.rotate_status.text(), "On")
        self.assertTrue(self.window.rotate_interval_combo.isEnabled())
        self.assertTrue(self.window.rotate_interval_label.isEnabled())
        self.assertTrue(self.window.timer.isActive())
        self.window.toggle_single(0)
        self.assertTrue(self.window.timer.isActive())
        self.assertTrue(self.window.rotate_countdown_group.isVisible())
        self.window.show_all_cameras()
        self.assertTrue(self.window.timer.isActive())
        self.window.toggle_single(0)
        self.window.layout_combo.setCurrentIndex(2)  # 3x3
        self.assertIsNone(self.window._single_slot)
        self.assertTrue(self.window.timer.isActive())
        from camwall.controls import ChevronComboBox
        self.assertIsInstance(self.window.layout_combo, ChevronComboBox)
        self.assertIsInstance(self.window.rotate_interval_combo, ChevronComboBox)
        self.assertEqual(
            [self.window.rotate_interval_combo.itemData(i)
             for i in range(self.window.rotate_interval_combo.count())],
            [5, 10, 15, 20, 25, 30],
        )
        self.assertEqual(self.window.rotate_interval_combo.currentData(), 5)
        self.assertEqual(self.window.timer.interval(), 5 * 60 * 1000)
        self.window.rotate_interval_combo.setCurrentIndex(0)
        self.assertEqual(self.window.timer.interval(), 5 * 60 * 1000)
        self.assertTrue(self.window.timer.isActive())
        self.window.rotate_interval_combo.setCurrentIndex(5)
        self.assertEqual(self.window.timer.interval(), 30 * 60 * 1000)
        self.assertTrue(self.window.timer.isActive())
        self.window.rotate_button.setChecked(False)
        self.assertEqual(self.window.rotate_status.text(), "Off")
        self.assertFalse(self.window.rotate_interval_combo.isEnabled())
        self.assertFalse(self.window.rotate_interval_label.isEnabled())
        self.assertFalse(self.window.timer.isActive())
        self.assertEqual(self.window.rotate_interval_combo.currentData(), 30)
        self.window.rotate_button.setChecked(True)
        self.assertEqual(self.window.rotate_status.text(), "On")
        self.assertTrue(self.window.rotate_interval_combo.isEnabled())
        self.assertEqual(self.window.rotate_interval_combo.currentData(), 30)
        self.assertEqual(self.window.timer.interval(), 30 * 60 * 1000)
        self.assertTrue(self.window.timer.isActive())


if __name__ == "__main__":
    unittest.main()
