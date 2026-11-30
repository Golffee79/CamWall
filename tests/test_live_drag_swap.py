"""Drag-and-drop reorder directly in Live View, with no recorder writes."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt, QPointF
from PyQt6.QtGui import QMouseEvent

from camwall.app import CamWallWindow
from camwall.layout_store import LayoutLibrary, camera_key, load_layouts, save_layouts
from camwall.profiles import CameraEntry


class LiveSwapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.layout_path = Path(self.temp.name) / "camera-layouts.json"
        patchers = [
            patch("camwall.app.load_layouts",
                  side_effect=lambda: load_layouts(self.layout_path)),
            patch("camwall.app.save_layouts",
                  side_effect=lambda lib: save_layouts(lib, self.layout_path)),
            patch("camwall.app.load_profiles", return_value=[]),
            patch("camwall.app.load_auto_connect_preference", return_value=False),
            patch("camwall.app.load_grid_preference", return_value=4),
            patch("camwall.app.save_grid_preference"),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.window = CamWallWindow()
        self.window._load_entries([
            CameraEntry("Alpha 01", "nvr-alpha.invalid", None, None, "", 1),
            CameraEntry("Alpha 02", "nvr-alpha.invalid", None, None, "", 2),
            CameraEntry("Bravo 01", "nvr-bravo.invalid", None, None, "", 1),
            CameraEntry("Bravo 02", "nvr-bravo.invalid", None, None, "", 2),
        ])
        self.window.show()
        self.app.processEvents()
        self.addCleanup(self.window.close)

    def test_all_cameras_drag_creates_default_saved_view_and_crosses_nvrs(self):
        w = self.window
        self.assertIsNone(w._custom_view_id)
        w.tiles[0].swap_requested.emit(0, 2)
        view = w._layouts.get(w._custom_view_id)
        self.assertIsNotNone(view)
        self.assertEqual(w._layouts.default_id, view.id)
        self.assertEqual(w.view_combo.currentText(), "My Wall")
        self.assertEqual(w._camera_for_slot(0), 2)
        self.assertEqual(w._camera_for_slot(2), 0)
        self.assertEqual(view.pages[0][0], camera_key("nvr-bravo.invalid", 1))
        self.assertEqual(view.pages[0][2], camera_key("nvr-alpha.invalid", 1))
        self.assertTrue(self.layout_path.exists())
        restored = load_layouts(self.layout_path)
        self.assertEqual(restored.views[0].pages, view.pages)
        self.assertFalse(w._playing_profiles)

    def test_large_saved_wall_retiles_without_losing_order(self):
        w = self.window
        w._load_entries([CameraEntry(f"CH {i}", f"nvr-{i//16}.invalid",
                                    None, None, "", i%16+1)
                         for i in range(485)])
        w.layout_combo.setCurrentIndex(w.layout_combo.findData(16))
        w.swap_live_tiles(0, 1)
        view = w._layouts.get(w._custom_view_id)
        expected = [key for key in view.flatten() if key is not None]
        self.assertEqual(len(expected), 485)
        for size, count in ((1,485),(4,122),(9,54),(16,31)):
            w.layout_combo.setCurrentIndex(w.layout_combo.findData(size))
            view = w._layouts.get(w._custom_view_id)
            self.assertEqual(w.per_page, size)
            self.assertEqual(w._total_pages(), count)
            self.assertEqual([key for key in view.flatten() if key is not None], expected)
            self.assertEqual(len(w._visible_tiles), size)
            self.assertEqual(load_layouts(self.layout_path).get(view.id).pages, view.pages)

    def test_existing_live_worker_objects_and_last_frame_survive_drag(self):
        from PyQt6.QtGui import QImage, QColor
        w = self.window
        workers = [Mock(), Mock()]
        for slot, worker in enumerate(workers):
            worker.camera_index = slot
            w._active[slot] = worker
            w._phases[slot] = "NVR"
            frame = QImage(4, 4, QImage.Format.Format_RGB32)
            frame.fill(QColor("#00AAFF") if slot == 0 else QColor("#FFAA00"))
            w._visible_tiles[slot].show_frame(frame)
        w._playing_profiles = True
        w.swap_live_tiles(0, 1)
        self.assertIs(w._active[0], workers[1])
        self.assertIs(w._active[1], workers[0])
        self.assertEqual(workers[0].camera_index, 1)
        self.assertEqual(workers[1].camera_index, 0)
        workers[0].request_stop.assert_not_called()
        workers[1].request_stop.assert_not_called()
        self.assertIsNotNone(w._visible_tiles[0]._image)
        self.assertIsNotNone(w._visible_tiles[1]._image)
        w._active.clear()  # avoid involving mocks in Qt close

    def test_failed_persistence_makes_no_in_memory_change(self):
        w = self.window
        with patch("camwall.app.save_layouts", side_effect=OSError("disk full")):
            w.swap_live_tiles(0, 2)
        self.assertIsNone(w._custom_view_id)
        self.assertEqual(w._camera_for_slot(0), 0)
        self.assertEqual(w._camera_for_slot(2), 2)
        self.assertFalse(self.layout_path.exists())

    def test_out_of_view_self_drag_and_focused_mode_are_ignored(self):
        w = self.window
        w.swap_live_tiles(0, 0)
        w.swap_live_tiles(0, 99)
        self.assertFalse(self.layout_path.exists())
        w.toggle_single(0)
        w.swap_live_tiles(0, 1)
        self.assertFalse(self.layout_path.exists())
        self.assertFalse(w.tiles[0]._drag_enabled)

    def test_regular_click_emits_on_release_not_on_press(self):
        tile = self.window.tiles[0]
        click = Mock()
        tile.clicked.connect(click)
        point = QPointF(10, 10)
        press = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress, point,
            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        release = QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease, point,
            Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        tile.mousePressEvent(press)
        click.assert_not_called()
        tile.mouseReleaseEvent(release)
        click.assert_called_once_with(0)

    def test_drag_motion_does_not_trigger_focus_click(self):
        from PyQt6.QtGui import QMouseEvent
        from PyQt6.QtCore import QPointF
        from unittest.mock import patch
        tile = self.window.tiles[0]
        click = Mock()
        tile.clicked.connect(click)
        def event(kind, pos, buttons):
            return QMouseEvent(
                kind, QPointF(*pos),
                Qt.MouseButton.LeftButton, buttons,
                Qt.KeyboardModifier.NoModifier,
            )
        tile.mousePressEvent(event(
            QMouseEvent.Type.MouseButtonPress, (10, 10),
            Qt.MouseButton.LeftButton
        ))
        with patch("camwall.wall_widgets.QDrag.exec", return_value=Qt.DropAction.MoveAction):
            tile.mouseMoveEvent(event(
                QMouseEvent.Type.MouseMove, (45, 40),
                Qt.MouseButton.LeftButton
            ))
        tile.mouseReleaseEvent(event(
            QMouseEvent.Type.MouseButtonRelease, (45, 40),
            Qt.MouseButton.NoButton
        ))
        click.assert_not_called()
        self.assertTrue(tile._drag_started)

    def test_recorder_jump_preserves_full_wall_when_rearranged(self):
        w = self.window
        w.select_tree_item(w.tree.topLevelItem(1), 0)
        self.assertEqual(w.camera_count, 4)
        w.swap_live_tiles(2, 3)
        self.assertIsNotNone(w._custom_view_id)
        self.assertEqual(w._camera_for_slot(2), 3)
        self.assertEqual(w._camera_for_slot(3), 2)
        self.assertEqual(w._layouts.get(w._custom_view_id).pages[0][2:4],
            [camera_key("nvr-bravo.invalid", 2),
             camera_key("nvr-bravo.invalid", 1)])

    def test_camera_picture_uses_arrow_cursor_and_drag_grip_stays_hand(self):
        tile = self.window.tiles[0]
        self.assertEqual(tile.cursor().shape(), Qt.CursorShape.ArrowCursor)
        self.assertEqual(tile.label.cursor().shape(), Qt.CursorShape.ArrowCursor)
        self.assertEqual(tile.drag_handle.cursor().shape(),
                         Qt.CursorShape.OpenHandCursor)
        tile.set_live_drag_enabled(False, source_drop=True)
        self.assertEqual(tile.cursor().shape(), Qt.CursorShape.ArrowCursor)
        self.assertFalse(tile.drag_handle.isVisible())
        tile.set_live_drag_enabled(True, source_drop=True)
        self.assertEqual(tile.cursor().shape(), Qt.CursorShape.ArrowCursor)
        self.assertTrue(tile.drag_handle.isVisible())

    def test_visible_grip_and_header_never_overlap(self):
        tile = self.window.tiles[0]
        handle = tile.drag_handle
        self.assertTrue(handle.isVisible())
        self.assertEqual(handle.toolTip(), "Drag to reorder cameras")
        self.assertIn("Drag Alpha 01", handle.accessibleName())
        self.assertLessEqual(
            handle.geometry().right(), tile.name_label.geometry().left()
        )
        self.assertEqual(tile._header_layout.contentsMargins().left(), 36)
        # A camera removed from the grid has no affordance, but remains
        # eligible as a drop target for camera assignment.
        tile.set_camera(None)
        self.assertFalse(handle.isVisible())
        self.assertTrue(tile.acceptDrops())
        tile.set_camera(1, "Alpha 01")
        self.assertTrue(handle.isVisible())
        tile.set_live_drag_enabled(False)
        self.assertFalse(handle.isVisible())
        self.assertEqual(tile._header_layout.contentsMargins().left(), 0)

    def test_drag_starts_only_from_handle_not_camera_body(self):
        from PyQt6.QtCore import QPointF
        from PyQt6.QtGui import QMouseEvent
        tile = self.window.tiles[0]
        grip = tile.drag_handle
        focused = Mock()
        tile.clicked.connect(focused)
        def ev(kind, x, y, buttons):
            return QMouseEvent(
                kind, QPointF(x, y), Qt.MouseButton.LeftButton, buttons,
                Qt.KeyboardModifier.NoModifier
            )
        with patch("camwall.wall_widgets.QDrag.exec",
                   return_value=Qt.DropAction.MoveAction) as drag:
            # Merely moving the video with the mouse down cannot reorder.
            tile.mousePressEvent(ev(
                QMouseEvent.Type.MouseButtonPress, 60, 60,
                Qt.MouseButton.LeftButton))
            tile.mouseMoveEvent(ev(
                QMouseEvent.Type.MouseMove, 110, 110,
                Qt.MouseButton.LeftButton))
            tile.mouseReleaseEvent(ev(
                QMouseEvent.Type.MouseButtonRelease, 110, 110,
                Qt.MouseButton.NoButton))
            drag.assert_not_called()
            focused.assert_not_called()
            # Dragging the small grip starts exactly one QDrag.
            grip.mousePressEvent(ev(
                QMouseEvent.Type.MouseButtonPress, 4, 4,
                Qt.MouseButton.LeftButton))
            grip.mouseMoveEvent(ev(
                QMouseEvent.Type.MouseMove, 40, 30,
                Qt.MouseButton.LeftButton))
            drag.assert_called_once()
            self.assertIsNone(grip._pressed_at)
            focused.assert_not_called()

    def test_drag_preview_floats_with_scaled_uncropped_tile(self):
        from PyQt6.QtGui import QImage, QColor
        tile = self.window.tiles[0]
        tile.resize(320, 175)
        frame = QImage(640, 480, QImage.Format.Format_RGB32)
        frame.fill(QColor("#CC7755"))
        tile.show_frame(frame)
        self.app.processEvents()
        preview = tile.drag_preview_pixmap()
        self.assertFalse(preview.isNull())
        self.assertLessEqual(preview.width(), 284)
        self.assertLessEqual(preview.height(), 184)
        self.assertTrue(preview.hasAlphaChannel())
        self.assertEqual(preview.toImage().pixelColor(0, 0).alpha(), 0)
        self.assertGreater(preview.toImage().pixelColor(
            preview.width() // 2, preview.height() // 2).alpha(), 0)

    def test_handle_drag_attaches_preview_and_cursor_hotspot(self):
        from PyQt6.QtCore import QPoint, QPointF
        from PyQt6.QtGui import QMouseEvent
        tile = self.window.tiles[0]
        grip = tile.drag_handle
        def ev(kind, x, y, buttons):
            return QMouseEvent(
                kind, QPointF(x, y), Qt.MouseButton.LeftButton, buttons,
                Qt.KeyboardModifier.NoModifier
            )
        tile.drag_preview_pixmap = Mock(return_value=tile.grab())
        with patch("camwall.wall_widgets.QDrag.exec",
                   return_value=Qt.DropAction.MoveAction) as execute, (
             patch("camwall.wall_widgets.QDrag.setPixmap")
        ) as set_pixmap, patch("camwall.wall_widgets.QDrag.setHotSpot") as set_hotspot:
            grip.mousePressEvent(ev(
                QMouseEvent.Type.MouseButtonPress, 4, 4,
                Qt.MouseButton.LeftButton))
            grip.mouseMoveEvent(ev(
                QMouseEvent.Type.MouseMove, 34, 35,
                Qt.MouseButton.LeftButton))
        execute.assert_called_once()
        set_pixmap.assert_called_once()
        set_hotspot.assert_called_once_with(QPoint(20, 13))
        tile.drag_preview_pixmap.assert_called_once()

    def test_drop_target_highlight_only_valid_different_slot(self):
        from PyQt6.QtCore import QPoint, QPointF, QMimeData
        from PyQt6.QtGui import QDragEnterEvent, QDropEvent
        source = self.window.tiles[0]
        target = self.window.tiles[1]
        signal = Mock()
        target.swap_requested.connect(signal)
        mime = QMimeData()
        mime.setData(source.MIME, b"0")
        enter = QDragEnterEvent(
            QPoint(60, 60), Qt.DropAction.MoveAction, mime,
            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        )
        target.dragEnterEvent(enter)
        self.assertTrue(enter.isAccepted())
        self.assertTrue(target.outline.drop_target)
        drop = QDropEvent(
            QPointF(60, 60), Qt.DropAction.MoveAction, mime,
            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        )
        target.dropEvent(drop)
        self.assertTrue(drop.isAccepted())
        self.assertFalse(target.outline.drop_target)
        signal.assert_called_once_with(0, 1)
        # Same-slot and unknown payloads cannot highlight/drop.
        invalid = QDragEnterEvent(
            QPoint(20, 20), Qt.DropAction.MoveAction, mime,
            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        )
        source.dragEnterEvent(invalid)
        self.assertFalse(invalid.isAccepted())
        self.assertFalse(source.outline.drop_target)

    def test_successful_swap_flashes_both_outlines(self):
        self.window.swap_live_tiles(0, 1)
        self.assertTrue(self.window.tiles[0].outline.saved_flash)
        self.assertTrue(self.window.tiles[1].outline.saved_flash)
        self.assertIn("Position saved", self.window.info_label.text())
        self.window.tiles[0].outline._end_flash()
        self.window.tiles[1].outline._end_flash()
        self.assertFalse(self.window.tiles[0].outline.saved_flash)

    def test_saved_wall_stays_selected_after_restart(self):
        w = self.window
        w.swap_live_tiles(0, 2)
        profile_entries = list(w._entries)
        with patch("camwall.app.load_profiles", return_value=[]):
            reopened = CamWallWindow()
        try:
            reopened._load_entries(profile_entries)
            reopened._set_custom_view(reopened._layouts.default_id, resume=False)
            self.assertEqual(reopened._camera_for_slot(0), 2)
            self.assertEqual(reopened._camera_for_slot(2), 0)
            self.assertFalse(reopened._active)
        finally:
            reopened.close()


if __name__ == "__main__":
    unittest.main()
