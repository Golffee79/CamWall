"""Control Room UI behavior. No real camera or NVR network connections."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QPushButton

from camwall.app import CamWallWindow
from camwall.onboarding import NVRSetup


class ControlRoomUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "profiles.json"
        self.load_patch = patch("camwall.app.load_profiles", return_value=[])
        self.load_patch.start()
        self.addCleanup(self.load_patch.stop)
        self.grid_load_patch = patch(
            "camwall.app.load_grid_preference", return_value=None
        )
        self.grid_save_patch = patch("camwall.app.save_grid_preference")
        self.grid_load_patch.start()
        self.grid_save_patch.start()
        self.addCleanup(self.grid_save_patch.stop)
        self.addCleanup(self.grid_load_patch.stop)
        self.window = CamWallWindow()
        self.window.show()

    def tearDown(self):
        self.window.stop_streams()
        self.window.close()
        self.app.processEvents()

    def test_first_launch_opens_monitor_without_connections(self):
        self.assertIs(self.window.views.currentWidget(), self.window.monitor_view)
        self.assertFalse(self.window.devices_tab.isChecked())
        self.assertTrue(self.window.monitor_tab.isChecked())
        self.assertFalse(self.window._active)
        self.assertEqual(self.window.grid.itemAt(0).widget().objectName(), "emptyState")
        self.window._switch_view("devices")
        self.assertEqual(self.window.devices_list.count(), 2)  # empty + stretch

    def test_empty_state_primary_button_is_readable(self):
        self.app.processEvents()
        self.window._switch_view("devices")
        self.app.processEvents()
        button = next(
            b for b in self.window.devices_view.findChildren(QPushButton)
            if b.text() == "Add your first NVR"
        )
        self.assertTrue(button.isVisible())
        rendered = button.grab().toImage()
        color = rendered.pixelColor(8, button.height() // 2)
        self.assertEqual(color.name().lower(), "#3b91ae")
        self.assertIn("color: #07141A", button.styleSheet())

    def test_main_actions_use_matching_vector_icons(self):
        from camwall.icons import vector_icon
        self.assertFalse(vector_icon("play").isNull())
        self.assertFalse(vector_icon("trash").isNull())
        self.assertFalse(self.window.connect_button.icon().isNull())
        self.assertFalse(self.window.stop_button.icon().isNull())
        self.assertFalse(self.window.monitor_tab.icon().isNull())
        self.assertFalse(self.window.devices_tab.icon().isNull())
        self.assertFalse(self.window.add_device_button.icon().isNull())
        self.assertFalse(self.window.delete_selected_button.icon().isNull())

    def test_compact_switches_and_auto_connect_label(self):
        from PyQt6.QtCore import QSize, Qt
        from PyQt6.QtTest import QTest
        from camwall.controls import ToggleSwitch
        w = self.window
        self.app.processEvents()
        self.assertEqual(w.startup_label.text(), "Auto connect")
        self.assertTrue(w.startup_label.isVisible())
        for switch in (w.rotate_button, w.startup_toggle):
            self.assertEqual(switch.size(), QSize(40, 28))
            self.assertEqual(switch.sizeHint(), QSize(40, 28))
        switch = ToggleSwitch()
        switch.show()
        QTest.mouseClick(switch, Qt.MouseButton.LeftButton)
        self.assertTrue(switch.isChecked())
        QTest.keyClick(switch, Qt.Key.Key_Space)
        self.assertFalse(switch.isChecked())
        switch.close()

    def test_playlist_button_has_plain_label_and_icon(self):
        from PyQt6.QtCore import Qt
        button = self.window.rotation_settings_button
        self.assertEqual(button.text(), "Playlist")
        self.assertFalse(button.icon().isNull())
        self.assertEqual(button.iconSize().width(), 16)
        self.assertEqual(button.cursor().shape(), Qt.CursorShape.ArrowCursor)

    def test_monitor_toolbar_is_compact_and_connect_icon_means_link(self):
        from camwall.icons import vector_icon
        self.window.resize(1600, 900)
        self.window._switch_view("monitor")
        self.app.processEvents()
        self.assertLessEqual(self.window.toolbar.height(), 56)
        self.assertGreaterEqual(self.window.controls.height(), 46)
        self.assertLessEqual(self.window.controls.height(), 56)
        self.assertGreaterEqual(self.window.wall_panel.height(), 700)
        link = vector_icon("link", "#081923").pixmap(20, 20).toImage()
        play = vector_icon("play", "#081923").pixmap(20, 20).toImage()
        self.assertNotEqual(link, play)
        self.assertFalse(self.window.connect_button.icon().isNull())

    def test_header_is_full_bleed_and_native_branch_artifact_disabled(self):
        self.window.resize(1280, 720)
        self.app.processEvents()
        header = self.window.toolbar.geometry()
        root_width = self.window.centralWidget().width()
        self.assertEqual(header.x(), 0)
        self.assertEqual(header.width(), root_width)
        self.assertFalse(self.window.tree.rootIsDecorated())
        self.assertTrue(self.window.tree.itemsExpandable())
        self.assertEqual(self.window.tree.indentation(), 0)
        self.assertFalse(hasattr(self.window, "sidebar_manage"))

    def test_sources_sidebar_collapses_without_resetting_camera_sessions(self):
        from camwall.profiles import CameraEntry
        self.window._load_entries([
            CameraEntry("Channel 14", "test.invalid", None, None, "", 14)
        ])
        self.window._switch_view("monitor")
        self.app.processEvents()
        initial_width = self.window.wall_panel.width()
        initial_entries = tuple(self.window._entries)
        initial_page = self.window.page
        initial_tiles = self.window.tiles[:]
        self.assertTrue(self.window.sidebar.isVisible())
        self.assertFalse(self.window.sidebar_rail.isVisible())
        self.window.collapse_sources_button.click()
        self.app.processEvents()
        self.assertFalse(self.window.sidebar.isVisible())
        self.assertTrue(self.window.sidebar_rail.isVisible())
        self.assertGreater(self.window.wall_panel.width(), initial_width + 160)
        self.assertEqual(tuple(self.window._entries), initial_entries)
        self.assertEqual(self.window.page, initial_page)
        self.assertEqual(self.window.tiles, initial_tiles)
        self.assertFalse(self.window._active)
        self.window.expand_sources_button.click()
        self.app.processEvents()
        self.assertTrue(self.window.sidebar.isVisible())
        self.assertFalse(self.window.sidebar_rail.isVisible())
        self.assertEqual(tuple(self.window._entries), initial_entries)

    def test_footer_navigation_stays_centered_during_status_updates(self):
        w = self.window
        w.resize(1500, 900)
        w.show()
        self.app.processEvents()
        for width in (1500, 1280):
            w.resize(width, 900)
            self.app.processEvents()
            before = w.page_navigation.geometry()
            wall_size = w.wall.size()
            self.assertLessEqual(abs(before.center().x() - w.wall_footer.rect().center().x()), 1)
            for status in ("0/16 live", "3/16 live · 1 connecting · 12 retrying",
                           "16/16 live · " + "long diagnostic " * 20):
                w.wall_stats.setText(status)
                for visible in (True, False):
                    w.rotate_countdown_group.setVisible(visible)
                    self.app.processEvents()
                    self.assertEqual(w.page_navigation.geometry(), before)
                    self.assertEqual(w.wall.size(), wall_size)

    def test_preset_header_actions_share_style_and_height(self):
        w = self.window
        self.app.processEvents()
        select = w.preset_select_button
        new = w.sidebar_new_preset
        self.assertEqual(select.objectName(), "sidebarAction")
        self.assertEqual(new.objectName(), select.objectName())
        self.assertEqual(new.styleSheet(), select.styleSheet())
        self.assertEqual(new.height(), select.height())
        self.assertEqual(new.height(), 25)
        self.assertEqual(new.cursor().shape(), select.cursor().shape())
        from PyQt6.QtCore import Qt
        self.assertEqual(select.cursor().shape(), Qt.CursorShape.ArrowCursor)
        self.assertFalse(select.icon().isNull())
        self.assertEqual(select.iconSize(), new.iconSize())
        self.assertEqual(new.geometry().center().y(), select.geometry().center().y())

    def test_sidebar_width_resizes_and_restores_without_restarting_streams(self):
        from camwall.profiles import CameraEntry
        w = self.window
        w.resize(1600, 900)
        w._load_entries([CameraEntry("A", "test.invalid", None, None, "", 1)])
        self.app.processEvents()
        splitter = w.monitor_splitter
        initial = splitter.sizes()
        tiles = list(w.tiles)
        with patch.object(w, "stop_streams") as stop, patch.object(w, "play_imported_page") as play:
            splitter.moveSplitter(initial[0] + 100, 1)
            self.app.processEvents()
            wider = splitter.sizes()
            self.assertGreater(wider[0], initial[0])
            self.assertLess(wider[1], initial[1])
            self.assertEqual(w.tiles, tiles)
            w.set_sources_collapsed(True)
            self.app.processEvents()
            self.assertEqual(splitter.sizes()[0], 0)
            w.set_sources_collapsed(False)
            self.app.processEvents()
            self.assertLessEqual(abs(splitter.sizes()[0] - wider[0]), 2)
            splitter.moveSplitter(0, 1)
            self.assertGreaterEqual(splitter.sizes()[0], 230)
            splitter.moveSplitter(2000, 1)
            self.assertLessEqual(splitter.sizes()[0], 520)
            self.assertEqual(w.tiles, tiles)
            stop.assert_not_called()
            play.assert_not_called()

    def test_sidebar_sections_collapse_independently(self):
        w = self.window
        self.app.processEvents()
        tiles = list(w.tiles)
        w.views_section_button.click()
        self.app.processEvents()
        self.assertTrue(w.views_section_body.isHidden())
        self.assertEqual(w.views_section.height(),34)
        self.assertFalse(w.cameras_section_body.isHidden())
        w.cameras_section_button.click()
        self.app.processEvents()
        self.assertTrue(w.cameras_section_body.isHidden())
        self.assertEqual(w.camera_section.height(),34)
        self.assertTrue(w.sidebar_section_spacer.isVisible())
        w.views_section_button.click()
        self.app.processEvents()
        self.assertFalse(w.views_section_body.isHidden())
        self.assertTrue(w.cameras_section_body.isHidden())
        w.cameras_section_button.click()
        self.app.processEvents()
        self.assertTrue(w.sidebar_splitter.handle(1).isEnabled())
        self.assertEqual(w.tiles,tiles)

    def test_sidebar_splitter_resizes_without_rebuilding_live_wall(self):
        from camwall.profiles import CameraEntry
        w = self.window
        w.resize(1500, 900)
        w._load_entries([CameraEntry("A", "test.invalid", None, None, "", 1)])
        w.show()
        self.app.processEvents()
        splitter = w.sidebar_splitter
        before = splitter.sizes()
        tiles = list(w.tiles)
        wall_size = w.wall_panel.size()
        splitter.moveSplitter(before[0] + 80, 1)
        self.app.processEvents()
        after = splitter.sizes()
        self.assertGreater(after[0], before[0])
        self.assertLess(after[1], before[1])
        self.assertEqual(w.wall_panel.size(), wall_size)
        self.assertEqual(w.tiles, tiles)
        self.assertFalse(w._active)
        w._refresh_preset_sidebar()
        self.app.processEvents()
        self.assertEqual(splitter.sizes(), after)
        splitter.moveSplitter(0, 1)
        self.app.processEvents()
        self.assertGreaterEqual(splitter.sizes()[0], 36)
        self.assertGreaterEqual(splitter.sizes()[1], 150)

    def test_tile_outline_is_overlay_and_visibly_highlights_all_edges(self):
        from PyQt6.QtGui import QColor, QImage
        from camwall.wall_widgets import CameraTile
        tile = CameraTile(0)
        tile.resize(320, 180)
        tile.show()
        try:
            frame = QImage(320, 180, QImage.Format.Format_RGB888)
            frame.fill(QColor("#227766"))
            tile.show_frame(frame)
            tile.outline.set_highlighted(True)
            self.app.processEvents()
            self.assertEqual(tile.outline.size(), tile.size())
            self.assertTrue(tile.outline.testAttribute(
                __import__("PyQt6.QtCore", fromlist=["Qt"]).Qt.WidgetAttribute.WA_TransparentForMouseEvents
            ))
            screenshot = tile.grab().toImage()
            # Look 2px in from each edge, away from rounded corners.
            def bright_edge(x, y):
                c = screenshot.pixelColor(x, y)
                return c.blue() > 145 and c.green() > 160
            self.assertTrue(bright_edge(2, 90), "Left border missing")
            self.assertTrue(bright_edge(317, 90), "Right border missing")
            self.assertTrue(bright_edge(160, 2), "Top border missing")
            self.assertTrue(bright_edge(160, 177), "Bottom border missing")
            tile.outline.set_highlighted(False)
            self.app.processEvents()
            self.assertFalse(tile.outline.highlighted)
        finally:
            tile.close()

    def test_recorder_search_filters_rows_without_changing_stored_profiles(self):
        a = NVRSetup("office.example.invalid", "dahua", "", "", 1, 4)
        b = NVRSetup("warehouse.example.invalid", "dvrip", "", "", 1, 8)
        self.window._saved_nvrs = [a, b]
        self.window._load_entries(a.entries() + b.entries())
        self.window._switch_view("devices")
        self.window.device_search.setText("warehouse")
        self.app.processEvents()
        self.assertEqual(len(self.window._saved_nvrs), 2)
        # Header + filtered row + stretch
        self.assertEqual(self.window.devices_list.count(), 3)
        self.window.device_select_all.setChecked(True)
        self.assertEqual(self.window._selected_hosts, {b.host})
        self.window.device_search.clear()
        self.app.processEvents()
        self.assertEqual(self.window._selected_hosts, {b.host})

    def test_navigation_preserves_worker_state_without_connecting(self):
        self.window._switch_view("monitor")
        self.assertTrue(self.window.monitor_tab.isChecked())
        self.assertIs(self.window.views.currentWidget(), self.window.monitor_view)
        self.window._switch_view("devices")
        self.assertTrue(self.window.devices_tab.isChecked())
        self.assertFalse(self.window._active)
        self.assertFalse(self.window._retry_due)

    def test_recorder_edit_action_routes_to_correct_host(self):
        from PyQt6.QtWidgets import QDialog
        a = NVRSetup("east.example.invalid", "dahua", "", "", 1, 4)
        b = NVRSetup("west.example.invalid", "dvrip", "", "", 1, 8)
        self.window._saved_nvrs = [a, b]
        self.window._load_entries(a.entries() + b.entries())
        self.window._refresh_devices()
        self.assertEqual(self.window.devices_list.count(), 4)
        row = self.window.devices_list.itemAt(2).widget()
        self.assertIn("west.example.invalid", " ".join(
            label.text() for label in row.findChildren(
                __import__("PyQt6.QtWidgets", fromlist=["QLabel"]).QLabel
            )
        ))
        edit_button = next(
            button for button in row.findChildren(QPushButton)
            if button.text() == "Edit"
        )
        self.window._switch_view("devices")
        with patch("camwall.app.AddNVRDialog") as dialog_cls, patch(
            "camwall.app.save_profiles"
        ):
            dialog = dialog_cls.return_value
            dialog.exec.return_value = QDialog.DialogCode.Accepted
            dialog.get_setup.return_value = NVRSetup(
                "west.example.invalid", "dahua", "user", "secret", 3, 2
            )
            edit_button.click()
            self.assertEqual(
                dialog_cls.call_args.kwargs["existing"].host, "west.example.invalid"
            )
        self.assertEqual(
            next(p for p in self.window._saved_nvrs
                 if p.host == "west.example.invalid").first_channel, 3
        )
        self.assertFalse(self.window._active)

    def test_selected_bulk_delete_uses_consistent_danger_palette(self):
        self.window._saved_nvrs = [
            NVRSetup("example.invalid", "dvrip", "", "", 14, 1)
        ]
        self.window._load_entries(self.window._saved_nvrs[0].entries())
        self.window._switch_view("devices")
        self.window.device_select_all.setChecked(True)
        self.app.processEvents()
        button = self.window.delete_selected_button
        self.assertTrue(button.isVisible())
        self.assertFalse(button.icon().isNull())
        self.assertEqual(
            button.grab().toImage().pixelColor(10, button.height() // 2).name(),
            "#934853",
        )

    def test_recorder_hover_border_and_semantic_button_styles(self):
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest
        nvr = NVRSetup("example.invalid", "dvrip", "", "", 14, 1)
        self.window._saved_nvrs = [nvr]
        self.window._load_entries(nvr.entries())
        self.window._switch_view("devices")
        self.window.resize(1450, 760)
        self.app.processEvents()
        row = self.window.devices_list.itemAt(1).widget()
        buttons = {
            button.text(): button
            for button in row.findChildren(QPushButton)
        }
        self.assertEqual(buttons["Edit"].objectName(), "rowEdit")
        self.assertEqual(buttons["Monitor"].objectName(), "rowMonitor")
        self.assertEqual(buttons["Delete"].objectName(), "rowDelete")

        QTest.mouseMove(row, QPoint(3, row.height() // 2))
        self.app.processEvents()
        self.assertTrue(row.underMouse())
        hovered = row.grab().toImage().pixelColor(1, row.height() // 2)
        self.assertGreater(hovered.blue(), 140)
        self.assertGreater(hovered.green(), 120)

        for action in ("Edit", "Monitor", "Delete"):
            button = buttons[action]
            QTest.mouseMove(button, QPoint(button.width() // 2, button.height() // 2))
            self.app.processEvents()
            self.assertTrue(button.underMouse())
            self.assertFalse(button.icon().isNull())
        self.assertFalse(self.window._active)

    def test_recorder_actions_render_filled_semantic_colors(self):
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest
        nvr = NVRSetup("filled.example.invalid", "dvrip", "", "", 14, 1)
        self.window._saved_nvrs = [nvr]
        self.window._load_entries(nvr.entries())
        self.window._switch_view("devices")
        self.app.processEvents()
        row = self.window.devices_list.itemAt(1).widget()
        buttons = {
            button.text(): button for button in row.findChildren(QPushButton)
        }
        expected = {
            "Edit": ("#2b5b7a", "#347097"),
            "Monitor": ("#226d68", "#2a857d"),
            "Delete": ("#934853", "#b15863"),
        }
        for label, (normal, hover) in expected.items():
            button = buttons[label]
            QTest.mouseMove(self.window.add_device_button)
            self.app.processEvents()
            base_pixel = button.grab().toImage().pixelColor(
                6, button.height() // 2
            )
            self.assertEqual(base_pixel.name(), normal, label)
            QTest.mouseMove(button, QPoint(button.width() // 2, button.height() // 2))
            self.app.processEvents()
            hover_pixel = button.grab().toImage().pixelColor(
                6, button.height() // 2
            )
            self.assertEqual(hover_pixel.name(), hover, label)
        self.window.device_select_all.setChecked(True)
        self.app.processEvents()
        delete_all = self.window.delete_selected_button
        self.assertEqual(
            delete_all.grab().toImage().pixelColor(
                10, delete_all.height() // 2
            ).name(),
            "#934853",
        )

    def test_recorder_row_has_direct_monitor_and_confirmed_delete_buttons(self):
        from PyQt6.QtWidgets import QMessageBox
        nvr = NVRSetup("example.invalid", "dvrip", "", "", 14, 1)
        self.window._saved_nvrs = [nvr]
        self.window._load_entries(nvr.entries())
        self.window._switch_view("devices")
        self.app.processEvents()
        row = self.window.devices_list.itemAt(1).widget()
        buttons = {
            button.text(): button for button in row.findChildren(QPushButton)
        }
        self.assertEqual(set(buttons), {"Edit", "Monitor", "Delete"})
        self.assertFalse(any(button.menu() for button in buttons.values()))
        with patch("camwall.app.QMessageBox.question",
                   return_value=QMessageBox.StandardButton.No):
            buttons["Delete"].click()
        self.assertEqual(len(self.window._saved_nvrs), 1)
        buttons["Monitor"].click()
        self.assertIs(self.window.views.currentWidget(), self.window.monitor_view)
        self.assertIsNone(self.window._group_filter)
        self.assertFalse(self.window._active)

    def test_bulk_selection_and_confirmed_deletion(self):
        from PyQt6.QtWidgets import QMessageBox
        a = NVRSetup("east.example.invalid", "dahua", "", "", 1, 4)
        b = NVRSetup("west.example.invalid", "dvrip", "", "", 1, 8)
        self.window._saved_nvrs = [a, b]
        self.window._load_entries(a.entries() + b.entries())
        self.window._switch_view("devices")
        self.window.device_select_all.setChecked(True)
        self.assertEqual(self.window._selected_hosts, {a.host, b.host})
        self.assertTrue(self.window.delete_selected_button.isEnabled())
        with patch("camwall.app.QMessageBox.question",
                   return_value=QMessageBox.StandardButton.No):
            self.window.delete_selected_button.click()
        self.assertEqual(len(self.window._saved_nvrs), 2)
        with patch("camwall.app.QMessageBox.question",
                   return_value=QMessageBox.StandardButton.Yes), patch(
            "camwall.app.save_profiles"
        ):
            self.window.delete_selected_button.click()
        self.assertFalse(self.window._saved_nvrs)
        self.assertFalse(self.window._selected_hosts)
        self.assertFalse(self.window._active)

    def test_video_frame_scales_to_available_surface(self):
        from PyQt6.QtGui import QColor, QImage
        from camwall.wall_widgets import VideoSurface
        label = VideoSurface()
        label.resize(640, 360)
        label.show()
        try:
            sample = QImage(320, 180, QImage.Format.Format_RGB888)
            sample.fill(QColor("#2b9f6b"))
            label.set_video_frame(sample)
            self.app.processEvents()
            painted = label.grab().toImage()
            # The full image uses the available inner area with a 3px border inset.
            for x, y in ((20, 180), (620, 180), (320, 180)):
                self.assertEqual(painted.pixelColor(x, y).name(), "#2b9f6b")
            self.assertEqual(painted.pixelColor(1, 180).name(), "#0a141f")
        finally:
            label.close()

    def test_contain_displays_complete_source_with_letterbox(self):
        from PyQt6.QtCore import QRectF, QSize
        from PyQt6.QtGui import QColor, QImage, QPainter
        from camwall.wall_widgets import VideoSurface
        surface = VideoSurface()
        surface.resize(400, 200)  # 2:1 viewport, 16:9 image
        surface.show()
        try:
            sample = QImage(320, 180, QImage.Format.Format_RGB888)
            sample.fill(QColor("#1d916c"))
            painter = QPainter(sample)
            for color, x, y in (
                ("#ff1111", 0, 0), ("#ffff22", 305, 0),
                ("#1188ff", 0, 165), ("#ee22ff", 305, 165)
            ):
                painter.fillRect(x, y, 15, 15, QColor(color))
            painter.end()
            surface.set_video_frame(sample)
            self.app.processEvents()
            dest = surface.contain_target_rect(
                QSize(320, 180), QRectF(3, 3, 394, 194)
            )
            self.assertAlmostEqual(dest.height(), 194)
            self.assertAlmostEqual(dest.width(), 194 * 320 / 180)
            self.assertGreater(dest.x(), 8)  # letterboxing on left and right
            rendered = surface.grab().toImage()
            for color, x, y in (
                ("#ff1111", 3, 3), ("#ffff22", 313, 3),
                ("#1188ff", 3, 173), ("#ee22ff", 313, 173)
            ):
                px = round(dest.x() + (x + 2) / 320 * dest.width())
                py = round(dest.y() + (y + 2) / 180 * dest.height())
                self.assertEqual(rendered.pixelColor(px, py).name(), color)
            self.assertEqual(rendered.pixelColor(1, 100).name(), "#0a141f")
            self.assertEqual(rendered.pixelColor(200, 3).name(), "#1d916c")
            self.assertEqual(rendered.pixelColor(200, 196).name(), "#1d916c")
            portrait = surface.contain_target_rect(
                QSize(320, 180), QRectF(0, 0, 150, 300)
            )
            self.assertEqual(portrait.width(), 150)
            self.assertAlmostEqual(portrait.height(), 84.375)
            self.assertGreater(portrait.y(), 0)
        finally:
            surface.close()

    def test_camera_metadata_is_overlay_not_video_padding(self):
        from PyQt6.QtGui import QImage, QColor
        self.window._load_entries(
            NVRSetup("lab.example.invalid", "dahua", "", "", 14, 1).entries()
        )
        self.window.layout_combo.setCurrentIndex(3)  # 4x4 like operator screenshot
        self.window.resize(1500, 900)
        self.app.processEvents()
        tile = self.window._visible_tiles[0]
        frame = QImage(320, 180, QImage.Format.Format_RGB888)
        frame.fill(QColor("#1d916c"))
        tile.show_frame(frame)
        self.app.processEvents()
        self.assertGreaterEqual(tile.label.width(), tile.width() - 2)
        self.assertGreaterEqual(tile.label.height(), tile.height() - 2)
        self.assertIn("LIVE", tile.state_label.text())
        self.assertIn("CH 14", tile.foot_label.text())
        tile.show_status("STALLED · STOPPING STREAM")
        self.assertIsNone(tile.label._frame)
        self.assertIn("STALLED", tile.label.text())

    def test_camera_tile_status_has_visible_semantic_state(self):
        self.window._load_entries(
            NVRSetup("lab.example.invalid", "dahua", "", "", 1, 2).entries()
        )
        tile = self.window._visible_tiles[0]
        tile.show_status("DISCONNECTED · RETRY 1/3 IN 2s")
        self.assertIn("RETRY", tile.state_label.text())
        tile.show_status("STALLED · STOPPING STREAM")
        self.assertIn("ALERT", tile.state_label.text())


if __name__ == "__main__":
    unittest.main()
