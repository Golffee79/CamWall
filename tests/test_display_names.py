"""Local aliases and six-dot grip-only inventory dragging."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import Qt, QPoint, QPointF
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6 import sip
from PyQt6.QtWidgets import QLineEdit
from PyQt6.QtWidgets import QApplication

from camwall.display_names import DisplayNames, load_names, save_names, clean_alias
from camwall.app import CamWallWindow
from camwall.profiles import CameraEntry


class AliasStoreTests(unittest.TestCase):
    def test_camera_alias_roundtrip_and_legacy_recorder_names_ignored(self):
        import json
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "names.json"
            names = DisplayNames()
            names.set_camera("192.0.2.240", 14, "ห้อง IT", "Channel 14")
            save_names(names, path)
            restored = load_names(path)
            self.assertEqual(restored.camera_name(
                "192.0.2.240", 14, "Channel 14"), "ห้อง IT")
            self.assertEqual(restored.camera_name(
                "192.0.2.240", 12, "Channel 12"), "Channel 12")
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["version"], 2)
            self.assertNotIn("recorders", data)
            self.assertNotIn("password", str(data).casefold())
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            # Existing installations may still have NVR aliases in v1.
            path.write_text(json.dumps({
                "version": 1, "recorders": {"192.0.2.240": "Old NVR alias"},
                "cameras": data["cameras"]
            }), encoding="utf-8")
            self.assertEqual(load_names(path).camera_name(
                "192.0.2.240", 14, "Channel 14"), "ห้อง IT")
            restored.set_camera("192.0.2.240", 14, "", "Channel 14")
            save_names(restored, path)
            self.assertEqual(load_names(path), DisplayNames())

    def test_invalid_names_and_corrupt_file_fail_closed(self):
        for value in ("x" * 65, "hello\nworld", "x\x00y"):
            with self.subTest(value=repr(value)):
                with self.assertRaises(ValueError):
                    clean_alias(value)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "names.json"
            path.write_text('{"version":1,"recorders":{"a":"invalid\\nname"},"cameras":{}}', encoding="utf-8")
            self.assertEqual(load_names(path), DisplayNames())
            path.write_text("not json", encoding="utf-8")
            self.assertEqual(load_names(path), DisplayNames())


class AliasWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "names.json"
        for helper in (
            patch("camwall.app.load_names", side_effect=lambda: load_names(self.path)),
            patch("camwall.app.save_names", side_effect=lambda aliases: save_names(aliases, self.path)),
            patch("camwall.app.load_profiles", return_value=[]),
            patch("camwall.app.load_auto_connect_preference", return_value=False),
            patch("camwall.app.load_grid_preference", return_value=4),
        ):
            helper.start()
            self.addCleanup(helper.stop)
        self.w = CamWallWindow()
        self.w._load_entries([
            CameraEntry("Channel 01", "nvr-a.invalid", None, None, "Office", 1),
            CameraEntry("Channel 02", "nvr-a.invalid", None, None, "Office", 2),
            CameraEntry("Channel 01", "nvr-b.invalid", None, None, "Factory", 1),
        ])
        self.w.show()
        self.app.processEvents()
        self.addCleanup(self.w.close)

    def test_renaming_camera_updates_live_tree_search_and_preserves_frame(self):
        from PyQt6.QtGui import QImage, QColor
        w = self.w
        frame = QImage(4, 4, QImage.Format.Format_RGB32)
        frame.fill(QColor("#00AACC"))
        w.tiles[0].show_frame(frame)
        worker = Mock()
        worker.camera_index = 0
        w._active[0] = worker
        w.save_inline_camera_name("nvr-a.invalid", 0, "Entrance Lobby")
        self.assertEqual(w.tiles[0].camera_name, "Entrance Lobby")
        self.assertIs(w._active[0], worker)
        self.assertIsNotNone(w.tiles[0]._image)
        worker.request_stop.assert_not_called()
        self.assertEqual(w.tree.topLevelItem(0).child(0).text(0), "Entrance Lobby")
        w._search_text = "entrance"
        self.assertEqual(w._matching_camera_indices(), [0])
        self.assertEqual(load_names(self.path).camera_name(
            "nvr-a.invalid", 1, "Channel 01"), "Entrance Lobby")
        w._active.clear()

    def test_recorder_has_no_rename_action_and_always_shows_host(self):
        w = self.w
        with patch.object(w.tree, "begin_inline_rename") as editor:
            w.rename_inventory_item("nvr-a.invalid", -1)
            editor.assert_called_once_with("nvr-a.invalid", -1)
        row = w.tree.topLevelItem(0)
        self.assertIn("nvr-a.invalid", row.text(0))
        self.assertNotIn("Right-click to rename", row.toolTip(0))
        self.assertEqual(row.data(0, Qt.ItemDataRole.UserRole + 1),
                         "nvr-a.invalid")
        self.assertFalse(self.path.exists())
        w._search_text = "north"
        self.assertEqual(w._matching_camera_indices(), [])

    def test_cancel_or_failed_save_preserves_name_and_stream(self):
        w = self.w
        self.assertFalse(self.path.exists())
        with patch("camwall.app.save_names", side_effect=OSError("disk full")), (
             patch("camwall.app.QMessageBox.warning")
        ):
            w.save_inline_camera_name("nvr-a.invalid", 0, "Bad")
        self.assertEqual(w.tree.topLevelItem(0).child(0).text(0), "Channel 01")
        self.assertFalse(self.path.exists())

    def test_inline_editor_enter_saves_and_preserves_selected_row(self):
        w = self.w
        tree = w.tree
        item = tree.topLevelItem(0).child(0)
        tree.begin_inline_rename("nvr-a.invalid", 0)
        self.app.processEvents()
        editor = tree.findChild(QLineEdit, "cameraInlineEditor")
        self.assertIsNotNone(editor)
        self.assertTrue(editor.isVisible())
        self.assertEqual(editor.selectedText(), "Channel 01")
        editor.setText("  Office Entrance  ")
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.app.processEvents()
        self.assertEqual(item.text(0), "Office Entrance")
        self.assertIs(tree.currentItem(), item)
        self.assertEqual(w.tiles[0].camera_name, "Office Entrance")
        self.assertEqual(load_names(self.path).camera_name(
            "nvr-a.invalid", 1, "Channel 01"), "Office Entrance")

    def test_inline_name_editor_stays_within_selected_row(self):
        tree = self.w.tree
        item = tree.topLevelItem(0).child(0)
        tree.begin_inline_rename("nvr-a.invalid", 0)
        self.app.processEvents()
        editor = tree.findChild(QLineEdit, "cameraInlineEditor")
        self.assertIsNotNone(editor)
        self.assertTrue(editor.isVisible())
        rect = tree.visualItemRect(item)
        original_row_height = rect.height()
        self.assertLess(editor.width(), rect.width() - 60)
        self.assertGreaterEqual(editor.geometry().top(), rect.top())
        self.assertLessEqual(editor.geometry().bottom(), rect.bottom())
        self.assertEqual(tree.visualItemRect(item).height(), original_row_height)
        self.assertIn("background: #29485C", editor.styleSheet())
        self.assertIn("border: none", editor.styleSheet())
        start_width = editor.width()
        editor.setText("Long camera label for the production entrance")
        self.app.processEvents()
        rect = tree.visualItemRect(item)
        self.assertGreater(editor.width(), start_width)
        self.assertLessEqual(editor.geometry().right(), rect.right())
        self.assertLessEqual(editor.geometry().bottom(), rect.bottom())
        self.assertEqual(rect.height(), original_row_height)
        QTest.keyClick(editor, Qt.Key.Key_Escape)

    def test_edit_text_stays_at_exact_original_label_position(self):
        tree = self.w.tree
        item = tree.topLevelItem(0).child(0)
        tree.setCurrentItem(item)
        self.app.processEvents()
        rect = tree.visualItemRect(item)
        original = tree.viewport().grab().toImage()
        tree.begin_inline_rename("nvr-a.invalid", 0)
        self.app.processEvents()
        editor = tree.findChild(QLineEdit, "cameraInlineEditor")
        editor.deselect()
        self.app.processEvents()
        editing = tree.viewport().grab().toImage()

        def text_bounds(image):
            # Inspect white glyph pixels, avoiding dots at the far left,
            # underline at the bottom and the selected-row background.
            pixels = []
            for y in range(rect.top() + 2, rect.bottom() - 5):
                for x in range(rect.left() + 64, rect.left() + 160):
                    color = image.pixelColor(x, y)
                    if (color.red() > 175 and color.green() > 180
                            and color.blue() > 185):
                        pixels.append((x, y))
            self.assertTrue(pixels)
            return min(y for _, y in pixels), max(y for _, y in pixels)

        # Native QLineEdit and item delegates rasterize text differently.
        # Allow up to three logical pixels across Qt platform/font styles;
        # keep the independent exact editor geometry and row bounds checks.
        for before, after in zip(text_bounds(original), text_bounds(editing)):
            self.assertLessEqual(abs(before - after), 3)
        self.assertLessEqual(editor.geometry().bottom(), rect.bottom())
        self.assertEqual(editor.geometry().top(), rect.top() + 6)
        QTest.keyClick(editor, Qt.Key.Key_Escape)

    def test_editor_reserves_space_for_cursor_at_end(self):
        # The Qt line editor is drawn on top of the selected item. Its
        # background must cover the original label, and the cursor must
        # remain inside the field for Latin and Thai input.
        from PyQt6.QtCore import Qt
        tree = self.w.tree
        item = tree.topLevelItem(0).child(0)
        tree.begin_inline_rename("nvr-a.invalid", 0)
        self.app.processEvents()
        editor = tree.findChild(QLineEdit, "cameraInlineEditor")
        self.assertIn("background: #29485C", editor.styleSheet())
        for name in ("Channel 03z", "กล้องทางเข้า", "WWWWWWWWWW"):
            editor.setText(name)
            editor.setCursorPosition(len(name))
            self.app.processEvents()
            cursor = editor.inputMethodQuery(Qt.InputMethodQuery.ImCursorRectangle)
            self.assertGreaterEqual(cursor.left(), 0)
            self.assertLessEqual(cursor.right() + 4, editor.width())
        QTest.keyClick(editor, Qt.Key.Key_Escape)

    def test_clicking_empty_sidebar_commits_and_closes_rename(self):
        tree = self.w.tree
        item = tree.topLevelItem(0).child(0)
        tree.begin_inline_rename("nvr-a.invalid", 0)
        self.app.processEvents()
        editor = tree.findChild(QLineEdit, "cameraInlineEditor")
        editor.setText("Shipping Entrance")
        self.app.processEvents()
        # This blank spot does not normally accept focus in Qt.
        QTest.mouseClick(
            tree.viewport(), Qt.MouseButton.LeftButton,
            pos=QPoint(tree.viewport().width() - 6,
                       tree.viewport().height() - 8)
        )
        self.app.processEvents()
        self.assertTrue(sip.isdeleted(editor) or not editor.isVisible())
        self.assertEqual(item.text(0), "Shipping Entrance")
        self.assertEqual(
            load_names(self.path).camera_name("nvr-a.invalid", 1, "Channel 01"),
            "Shipping Entrance"
        )

    def test_clicking_other_nonfocus_widget_commits_and_closes(self):
        tree = self.w.tree
        item = tree.topLevelItem(0).child(0)
        tree.begin_inline_rename("nvr-a.invalid", 0)
        self.app.processEvents()
        editor = tree.findChild(QLineEdit, "cameraInlineEditor")
        editor.setText("Packaging Station")
        self.app.processEvents()
        target = self.w.wall_arrange_hint
        QTest.mouseClick(
            target, Qt.MouseButton.LeftButton, pos=QPoint(4, 4)
        )
        self.app.processEvents()
        self.assertTrue(sip.isdeleted(editor) or not editor.isVisible())
        self.assertEqual(item.text(0), "Packaging Station")
        self.assertEqual(
            load_names(self.path).camera_name("nvr-a.invalid", 1, "Channel 01"),
            "Packaging Station"
        )

    def test_click_inside_editor_keeps_editing_until_escape(self):
        tree = self.w.tree
        tree.begin_inline_rename("nvr-a.invalid", 0)
        self.app.processEvents()
        editor = tree.findChild(QLineEdit, "cameraInlineEditor")
        QTest.mouseClick(
            editor, Qt.MouseButton.LeftButton,
            pos=QPoint(max(2, editor.width() // 2), editor.height() // 2)
        )
        self.app.processEvents()
        self.assertTrue(editor.isVisible())
        self.assertTrue(editor.hasFocus())
        QTest.keyClick(editor, Qt.Key.Key_Escape)
        self.app.processEvents()
        self.assertFalse(self.path.exists())

    def test_inline_escape_cancels_without_saving(self):
        tree = self.w.tree
        item = tree.topLevelItem(0).child(0)
        tree.begin_inline_rename("nvr-a.invalid", 0)
        self.app.processEvents()
        editor = tree.findChild(QLineEdit, "cameraInlineEditor")
        self.assertIsNotNone(editor)
        editor.setText("DO NOT SAVE")
        QTest.keyClick(editor, Qt.Key.Key_Escape)
        self.app.processEvents()
        self.assertEqual(item.text(0), "Channel 01")
        self.assertFalse(self.path.exists())

    def test_edit_item_keyboard_f2_and_no_nvr_rename(self):
        tree = self.w.tree
        parent = tree.topLevelItem(0)
        tree.setCurrentItem(parent)
        QTest.keyClick(tree, Qt.Key.Key_F2)
        self.app.processEvents()
        self.assertIsNone(tree.findChild(QLineEdit, "cameraInlineEditor"))
        item = parent.child(1)
        tree.setCurrentItem(item)
        QTest.keyClick(tree, Qt.Key.Key_F2)
        self.app.processEvents()
        editor = tree.findChild(QLineEdit, "cameraInlineEditor")
        self.assertIsNotNone(editor)
        QTest.keyClick(editor, Qt.Key.Key_Escape)

    def test_selected_camera_name_click_enters_inline_edit(self):
        tree = self.w.tree
        item = tree.topLevelItem(0).child(0)
        tree.setCurrentItem(item)
        self.app.processEvents()
        rect = tree.visualItemRect(item)
        # Click over the label (not the grip); the editor occupies the row.
        QTest.mouseClick(
            tree.viewport(), Qt.MouseButton.LeftButton,
            pos=QPoint(rect.left() + 100, rect.center().y())
        )
        self.app.processEvents()
        editor = tree.findChild(QLineEdit, "cameraInlineEditor")
        self.assertIsNotNone(editor)
        self.assertTrue(editor.isVisible())
        editor_rect = editor.geometry()
        self.assertGreaterEqual(editor_rect.left(), rect.left() + 49)
        editor.setText("Lobby")
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.app.processEvents()
        self.assertEqual(item.text(0), "Lobby")

    def test_rename_retains_sidebar_scroll_and_live_worker(self):
        from PyQt6.QtGui import QImage, QColor
        w = self.w
        tree = w.tree
        tree.verticalScrollBar().setValue(1)
        scroll_before = tree.verticalScrollBar().value()
        tile = w.tiles[0]
        image = QImage(8, 8, QImage.Format.Format_RGB32)
        image.fill(QColor("#227799"))
        tile.show_frame(image)
        worker = Mock()
        worker.camera_index = 0
        w._active[0] = worker
        item = tree.topLevelItem(0).child(0)
        w.save_inline_camera_name("nvr-a.invalid", 0, "Loading Dock")
        self.assertEqual(tree.verticalScrollBar().value(), scroll_before)
        self.assertIs(tree.topLevelItem(0).child(0), item)
        self.assertIs(w._active[0], worker)
        self.assertIsNotNone(tile._image)
        worker.request_stop.assert_not_called()
        w._active.clear()

    def test_inline_rename_invalid_value_restores_name(self):
        w = self.w
        with patch("camwall.app.QMessageBox.warning"):
            w.save_inline_camera_name("nvr-a.invalid", 0, "Name\nInvalid")
        self.assertFalse(self.path.exists())
        self.assertEqual(w.tree.topLevelItem(0).child(0).text(0), "Channel 01")

    def test_selected_row_highlight_extends_behind_grip_and_text(self):
        tree = self.w.tree
        tree.show()
        self.app.processEvents()
        item = tree.topLevelItem(0).child(0)
        tree.setCurrentItem(item)
        self.app.processEvents()
        rect = tree.visualItemRect(item)
        image = tree.viewport().grab().toImage()
        y = rect.center().y()
        # Compare unobstructed background samples on both sides of the grip.
        # This failed with the old delegate, which painted a selected strip
        # starting at x=44 instead of covering the whole row.
        left = image.pixelColor(rect.left() + 7, y).name()
        # A platform-specific font may place a glyph at x=160. Sample a
        # horizontal span instead of assuming one pixel is unobstructed.
        right_samples = [image.pixelColor(x, y).name()
                         for x in range(rect.left() + 150, min(rect.left() + 185, rect.right() - 8))]
        self.assertGreater(right_samples.count(left), len(right_samples) / 2)
        self.assertEqual(left, "#29485c")
        self.assertEqual(
            image.pixelColor(rect.right() - 7, y).name(), left
        )

    def test_inventory_grip_only_drags_after_threshold(self):
        tree = self.w.tree
        tree.show()
        self.app.processEvents()
        item = tree.topLevelItem(0).child(0)
        rect = tree.visualItemRect(item)
        self.assertTrue(rect.isValid())
        point = QPoint(rect.left() + 27, rect.center().y())
        self.assertTrue(tree._hit_grip(item, point))
        with patch.object(tree, "startDrag") as start_drag:
            tree.mousePressEvent(QMouseEvent(
                QMouseEvent.Type.MouseButtonPress, QPointF(point),
                Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier
            ))
            tree.mouseMoveEvent(QMouseEvent(
                QMouseEvent.Type.MouseMove,
                QPointF(point.x() + 35, point.y() + 18),
                Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier
            ))
        start_drag.assert_called_once()
        self.assertFalse(tree._drag_handle_pressed)
        # Qt's native drag request is ignored without explicit handle press.
        with patch("camwall.wall_widgets.QDrag.exec") as execute:
            tree.setCurrentItem(item)
            tree.startDrag(Qt.DropAction.CopyAction)
            execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
