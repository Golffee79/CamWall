"""Custom camera layouts: local-only persistence, editor actions and UI mapping."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt
from camwall.app import CamWallWindow
from camwall.layout_store import (
    LayoutLibrary, ViewLayout, camera_key, parse_camera_key,
    load_layouts, save_layouts,
)
from camwall.layout_editor import LayoutEditor
from camwall.profiles import CameraEntry


def entries():
    return [
        CameraEntry(f"Alpha CH{i:02d}", "alpha.example.invalid", None, None, "", i)
        for i in range(1, 17)
    ] + [
        CameraEntry(f"Bravo CH{i:02d}", "bravo.example.invalid", None, None, "", i)
        for i in range(1, 17)
    ]


class LayoutStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.target = Path(self.temp.name) / "layouts.json"

    def test_local_roundtrip_with_empty_slots_and_multiple_pages(self):
        lib = LayoutLibrary()
        view = lib.new_view("Night Shift", 4)
        view.pages[0][:] = [
            camera_key("alpha.example.invalid", 14),
            camera_key("bravo.example.invalid", 2), None, None,
        ]
        view.pages.append([camera_key("bravo.example.invalid", 8)] + [None] * 3)
        save_layouts(lib, self.target)
        found = load_layouts(self.target)
        self.assertEqual(found.default_id, view.id)
        self.assertEqual(found.views[0].pages, view.pages)
        self.assertEqual(len(found.views[0].flatten()), 8)
        if os.name != "nt":
            self.assertEqual(os.stat(self.target).st_mode & 0o777, 0o600)
        serialized = self.target.read_text()
        self.assertNotIn("password", serialized)
        self.assertNotIn("username", serialized)

    def test_invalid_missing_corrupt_or_excessive_storage_fails_closed(self):
        self.assertFalse(load_layouts(self.target).views)
        for blob in ("{", "{}", '{"version":2,"views":[]}', '{"version":1,"views":{}}'):
            self.target.write_text(blob)
            self.assertFalse(load_layouts(self.target).views)
        with self.assertRaises(ValueError):
            parse_camera_key("http://some.invalid/live")
        with self.assertRaises(ValueError):
            camera_key("", 1)
        with self.assertRaises(ValueError):
            ViewLayout("x"*32, "Bad", 25, [[None] * 25]).validate()

    def test_default_view_changes_and_removal(self):
        lib = LayoutLibrary()
        a = lib.new_view("Office")
        b = lib.new_view("Night")
        lib.default_id = b.id
        lib.remove(b.id)
        self.assertEqual(lib.default_id, a.id)
        lib.remove(a.id)
        self.assertIsNone(lib.default_id)


class LayoutEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        lib = LayoutLibrary()
        self.view = lib.new_view("Main", 4)
        self.dialog = LayoutEditor(lib, entries())
        self.dialog.show()
        self.app.processEvents()
        self.addCleanup(self.dialog.close)

    def test_drop_swap_replace_undo_redo_and_cancel(self):
        a, b = camera_key("alpha.example.invalid", 14), camera_key("bravo.example.invalid", 2)
        self.dialog.drop_camera(0, a, -1)
        self.dialog.drop_camera(1, b, -1)
        self.assertEqual(self.dialog._view().pages[0][:2], [a, b])
        self.dialog.drop_camera(1, a, 0)  # drag tile -> swap
        self.assertEqual(self.dialog._view().pages[0][:2], [b, a])
        self.dialog.undo()
        self.assertEqual(self.dialog._view().pages[0][:2], [a, b])
        self.dialog.redo()
        self.assertEqual(self.dialog._view().pages[0][:2], [b, a])
        self.dialog.reset_page()
        self.assertEqual(self.dialog._view().pages[0], [None] * 4)
        self.dialog.undo()
        self.assertEqual(self.dialog._view().pages[0][:2], [b, a])
        # The underlying library given to the editor is immutable until Save.
        self.assertEqual(self.view.pages[0], [None] * 4)
        self.dialog.reject()

    def test_add_pages_reorder_and_default_multiple_views(self):
        self.dialog.add_page()
        self.assertEqual(len(self.dialog._view().pages), 2)
        self.assertEqual(self.dialog.page, 1)
        self.dialog.drop_camera(0, camera_key("bravo.example.invalid", 2), -1)
        self.dialog.move_page_left()
        self.assertEqual(self.dialog.page, 0)
        self.assertEqual(self.dialog._view().pages[0][0], camera_key("bravo.example.invalid", 2))
        self.dialog.undo()
        self.assertEqual(self.dialog._view().pages[1][0], camera_key("bravo.example.invalid", 2))
        self.dialog.next_page()
        self.dialog.remove_page()
        self.assertEqual(len(self.dialog._view().pages), 1)
        self.dialog.library.new_view("Night", 9)
        self.dialog.current_id = self.dialog.library.views[1].id
        self.dialog.set_default()
        self.assertEqual(self.dialog.library.default_id, self.dialog.current_id)
        self.dialog.library.validate()

    def test_assign_existing_camera_moves_instead_of_duplicate(self):
        a = camera_key("alpha.example.invalid", 14)
        b = camera_key("bravo.example.invalid", 2)
        self.dialog.drop_camera(0, a, -1)
        self.dialog.drop_camera(1, b, -1)
        self.dialog.drop_camera(2, a, -1)
        self.assertEqual(self.dialog._view().pages[0], [None, b, a, None])
        self.dialog.add_page()
        self.dialog.drop_camera(0, b, -1)
        self.assertEqual(self.dialog._view().pages[0][1], None)
        self.assertEqual(self.dialog._view().pages[1][0], b)
        self.dialog.library.validate()

    def test_editor_controls_match_monitor_design_system(self):
        from PyQt6.QtWidgets import QLineEdit
        from camwall.controls import ChevronComboBox
        self.assertIsInstance(self.dialog.views_combo, ChevronComboBox)
        self.assertIsInstance(self.dialog.grid_combo, ChevronComboBox)
        self.assertIsInstance(self.dialog.search, QLineEdit)
        self.assertFalse(self.dialog.search.isReadOnly())
        self.assertEqual(self.dialog.wall_stack.currentIndex(), 1)
        self.assertIn("#172735", self.dialog.styleSheet())
        self.assertEqual(self.dialog.views_combo.currentData(), self.view.id)

    def test_empty_layout_has_clear_new_view_action(self):
        from PyQt6.QtWidgets import QPushButton
        empty = LayoutEditor(LayoutLibrary(), entries())
        try:
            empty.show()
            self.app.processEvents()
            self.assertEqual(empty.wall_stack.currentIndex(), 0)
            create = [button for button in empty.findChildren(QPushButton)
                      if button.text() == "Create layout"]
            self.assertEqual(len(create), 1)
            self.assertTrue(create[0].isVisible())
            self.assertEqual(empty.page_label.text(), "— / —")
        finally:
            empty.close()

    def test_source_palette_and_buttons_render_dark(self):
        color = self.dialog.palette.palette().color(self.dialog.palette.backgroundRole())
        self.assertIn("#0e1925", self.dialog.palette.styleSheet().lower())
        self.assertEqual(self.dialog.palette.count(), 32)
        self.assertEqual(self.dialog.grid.count(), 4)


class LayoutWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "layouts.json"
        self.lib = LayoutLibrary()
        view = self.lib.new_view("Main Wall", 4)
        view.pages[0] = [
            camera_key("alpha.example.invalid", 14),
            camera_key("bravo.example.invalid", 2), None,
            camera_key("alpha.example.invalid", 3),
        ]
        view.pages.append([camera_key("bravo.example.invalid", 8)] + [None] * 3)
        self.view_id = view.id
        patchers = [
            patch("camwall.app.load_layouts", side_effect=lambda: load_layouts(self.path)),
            patch("camwall.app.save_layouts", side_effect=lambda lib: save_layouts(lib, self.path)),
            patch("camwall.app.load_profiles", return_value=[]),
            patch("camwall.app.load_grid_preference", return_value=None),
            patch("camwall.app.save_grid_preference"),
            patch("camwall.app.load_auto_connect_preference", return_value=False),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        save_layouts(self.lib, self.path)
        self.window = CamWallWindow()
        self.window._load_entries(entries())
        self.window._set_custom_view(self.view_id, resume=False)
        self.window.show()
        self.app.processEvents()
        self.addCleanup(self.window.close)

    def test_preset_search_filters_only_sidebar_and_closes_on_escape(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest
        w = self.window
        w._layouts.new_view("Warehouse", 4)
        w._refresh_view_options()
        tiles = list(w.tiles)
        with patch.object(w, "stop_streams") as stop:
            w.preset_search_button.click()
            self.app.processEvents()
            self.assertTrue(w.preset_search_box.isVisible())
            w.preset_search_box.setText("WARE")
            self.assertTrue(w.preset_rows.itemAt(0).widget().isHidden())
            self.assertFalse(w.preset_rows.itemAt(1).widget().isHidden())
            self.assertTrue(w.all_button.isVisible())
            w.preset_search_box.setText("missing")
            self.assertFalse(w._preset_empty_hint.isHidden())
            self.assertEqual(w._preset_empty_hint.text(), "No presets found")
            QTest.keyClick(w.preset_search_box, Qt.Key.Key_Escape)
            self.assertTrue(w.preset_search_box.isHidden())
            self.assertFalse(w.preset_rows.itemAt(0).widget().isHidden())
            self.assertEqual(w._custom_view_id, self.view_id)
            self.assertEqual(w.tiles, tiles)
            stop.assert_not_called()
        w.preset_search_button.click()
        w.preset_search_box.setText("WARE")
        w._toggle_preset_selection()
        self.assertFalse(w.preset_search_button.isEnabled())
        self.assertEqual(w.preset_search_box.text(),"")
        w._toggle_preset_selection()

    def test_custom_view_mapping_empty_slots_and_page_navigation(self):
        w = self.window
        self.assertEqual(w.view_combo.currentData(), self.view_id)
        self.assertTrue(w.layout_combo.isEnabled())
        self.assertEqual(w.per_page, 4)
        self.assertEqual(w._total_pages(), 2)
        self.assertEqual([w._camera_for_slot(i) for i in range(4)], [13, 17, None, 2])
        self.assertEqual(
            w.tiles[1].camera_name, "Bravo CH02"
        )
        self.assertEqual(w.tiles[2].camera_name, "EMPTY SLOT")
        w.change_page(1)
        self.assertEqual(w._camera_for_slot(4), 23)
        self.assertEqual(
            w.tiles[0].camera_name, "Bravo CH08"
        )

    def test_missing_recorder_keeps_slot_and_shows_unavailable(self):
        w = self.window
        w._load_entries(entries()[:16])
        w._set_custom_view(self.view_id, resume=False)
        self.assertEqual(w._camera_for_slot(0), 13)
        self.assertIsNone(w._camera_for_slot(1))
        self.assertEqual(w.tiles[1].foot_label.text(), "bravo.example.invalid · CH 02")
        self.assertIn("UNAVAILABLE", w.tiles[1].label.text())
        self.assertEqual(w._camera_for_slot(3), 2)

    def test_custom_focus_rotation_respects_saved_sequence_across_nvrs(self):
        w = self.window
        w.toggle_single(0)  # Alpha CH14
        self.assertEqual(w._single_slot, 13)
        self.assertEqual(w.page_label.text(), "01 / 04")
        w.navigate(1)
        self.assertEqual(w._single_slot, 17)
        w.navigate(1)
        self.assertEqual(w._single_slot, 2)
        w.next_rotated_page()
        self.assertEqual(w._single_slot, 23)
        w.navigate(1)
        self.assertEqual(w._single_slot, 13)

    def test_save_layout_button_commits_local_data_and_cancel_does_not(self):
        w = self.window
        previous_bytes = self.path.read_bytes()
        w.open_layout_editor(view_id=self.view_id)
        editor = w._inline_editor
        self.assertIs(w.content_stack.currentWidget(), editor)
        editor.swap(0,1)
        self.assertEqual(self.path.read_bytes(), previous_bytes)
        w._save_inline_preset()
        self.assertNotEqual(self.path.read_bytes(), previous_bytes)
        self.assertEqual(w._camera_for_slot(0), 17)
        self.assertEqual(w._camera_for_slot(1), 13)
        self.assertFalse(w._active)
        changed = self.path.read_bytes()
        w.open_layout_editor(view_id=self.view_id)
        w._inline_editor.clear_page()
        w._cancel_inline_preset(confirm=False)
        self.assertEqual(self.path.read_bytes(), changed)
        self.assertIs(w.content_stack.currentWidget(),w.live_content)

    def test_preset_row_actions_fit_with_clear_margins(self):
        from PyQt6.QtWidgets import QPushButton, QWidget
        w = self.window
        w.show()
        self.app.processEvents()
        for width in (230, 350):
            w.monitor_splitter.moveSplitter(width, 1)
            self.app.processEvents()
            card = w.preset_rows.itemAt(0).widget()
            self.assertEqual(card.objectName(), "presetCard")
            name = card.findChild(QPushButton, "presetName")
            edit = card.findChild(QPushButton, "presetEdit")
            delete = card.findChild(QPushButton, "presetDelete")
            self.assertEqual(card.height(), 40)
            for action in (edit, delete):
                self.assertEqual(action.height(), 28)
                self.assertLessEqual(action.geometry().bottom(), card.height() - 5)
                self.assertGreaterEqual(action.geometry().top(), 4)
                self.assertGreaterEqual(action.height(), action.minimumSizeHint().height())
                self.assertLessEqual(abs(action.geometry().center().y() - card.rect().center().y()), 1)
            self.assertLess(name.geometry().right(), edit.geometry().left())
            self.assertLess(edit.geometry().right(), delete.geometry().left())

    def test_preset_actions_reveal_without_layout_shift(self):
        from PyQt6.QtCore import QEvent, Qt, QPointF
        from PyQt6.QtGui import QEnterEvent
        from PyQt6.QtWidgets import QApplication, QPushButton
        w = self.window
        other = w._layouts.new_view("Other", 4)
        w._refresh_view_options()
        w.all_button.setFocus()
        self.app.processEvents()
        selected = w.preset_rows.itemAt(0).widget()
        row = w.preset_rows.itemAt(1).widget()
        edit = row.findChild(QPushButton, "presetEdit")
        delete = row.findChild(QPushButton, "presetDelete")
        name = row.findChild(QPushButton, "presetName")
        QApplication.sendEvent(row, QEvent(QEvent.Type.Leave))
        self.app.processEvents()
        self.assertTrue(edit.isHidden())
        self.assertTrue(delete.isHidden())
        self.assertFalse(selected.findChild(QPushButton,"presetEdit").isHidden())
        geometry = name.geometry()
        pos = QPointF(5,5)
        QApplication.sendEvent(row, QEnterEvent(pos,pos,pos))
        self.app.processEvents()
        self.assertFalse(edit.isHidden())
        self.assertFalse(delete.isHidden())
        self.assertEqual(name.geometry(),geometry)
        QApplication.sendEvent(row, QEvent(QEvent.Type.Leave))
        self.app.processEvents()
        self.assertTrue(edit.isHidden())
        self.assertEqual(name.geometry(),geometry)
        name.setFocus(Qt.FocusReason.TabFocusReason)
        self.app.processEvents()
        self.assertFalse(edit.isHidden())
        edit.setFocus(Qt.FocusReason.TabFocusReason)
        self.app.processEvents()
        self.assertFalse(delete.isHidden())
        w.all_button.setFocus()
        self.app.processEvents()
        self.assertTrue(edit.isHidden())
        w.open_layout_editor(view_id=other.id)
        self.app.processEvents()
        editor_row = w._inline_editor.name.parentWidget()
        self.assertFalse(editor_row.findChild(QPushButton,"presetDelete").isHidden())
        self.assertIsNone(editor_row.findChild(QPushButton,"presetEdit"))
        self.assertFalse(editor_row.findChild(QPushButton,"presetCancel").isHidden())
        w._cancel_inline_preset(confirm=False)
        w._toggle_preset_selection()
        self.app.processEvents()
        row = w.preset_rows.itemAt(0).widget()
        self.assertIsNone(row.findChild(QPushButton,"presetEdit"))
        self.assertIsNone(row.findChild(QPushButton,"presetDelete"))

    def test_preset_hover_and_selection_use_inventory_palette(self):
        from PyQt6.QtCore import QEvent, QPointF
        from PyQt6.QtGui import QEnterEvent
        from PyQt6.QtWidgets import QApplication
        w = self.window
        w._layouts.new_view("Other", 4)
        w._refresh_view_options()
        self.app.processEvents()
        selected = w.preset_rows.itemAt(0).widget()
        row = w.preset_rows.itemAt(1).widget()
        def color(widget, x):
            return widget.grab().toImage().pixelColor(x, 3).name()
        QApplication.sendEvent(row, QEvent(QEvent.Type.Leave))
        self.app.processEvents()
        self.assertEqual(color(row, row.width()//2), "#141c26")
        for x in (20, selected.width()//2, selected.width()-20):
            self.assertEqual(color(selected,x), "#29485c")
        pos = QPointF(5,5)
        QApplication.sendEvent(row, QEnterEvent(pos,pos,pos))
        self.app.processEvents()
        for x in (20, row.width()//2, row.width()-20):
            self.assertEqual(color(row,x), "#1d3444")
        QApplication.sendEvent(row, QEvent(QEvent.Type.Leave))
        self.app.processEvents()
        self.assertEqual(color(row,row.width()//2), "#141c26")
        w.open_layout_editor(view_id=self.view_id)
        self.app.processEvents()
        row = w._inline_editor.name.parentWidget()
        self.assertEqual(color(row,row.width()//2), "#29485c")
        w._cancel_inline_preset(confirm=False)

    def test_preset_row_geometry_matches_monitor_and_edit(self):
        from PyQt6.QtWidgets import QPushButton
        w = self.window
        w.show()
        self.app.processEvents()
        for width in (230, 350):
            w.monitor_splitter.moveSplitter(width, 1)
            self.app.processEvents()
            card = w.preset_rows.itemAt(0).widget()
            names = ("presetName", "presetEdit", "presetDelete")
            before = [card.findChild(QPushButton, name).geometry() for name in names]
            w.open_layout_editor(view_id=self.view_id)
            self.app.processEvents()
            card = w.preset_rows.itemAt(0).widget()
            field = w._inline_editor.name
            delete = card.findChild(QPushButton, "presetDelete")
            self.assertFalse(field.isHidden())
            self.assertTrue(delete.isEnabled())
            self.assertEqual(delete.geometry(), before[2])
            self.assertEqual(card.findChild(QPushButton, "presetCancel").geometry(), before[1])
            self.assertEqual(field.geometry().left(), before[0].left() + 6)
            self.assertGreaterEqual(field.geometry().left() - 3, 7)
            self.assertEqual(field.geometry().width(), before[0].width() - 6)
            before_field = field.geometry()
            w._begin_preset_rename()
            self.app.processEvents()
            w._finish_preset_rename()
            self.app.processEvents()
            self.assertEqual(field.geometry(), before_field)
            self.assertFalse(field.isHidden())
            w._cancel_inline_preset(confirm=False)
            self.app.processEvents()

    def test_inline_cancel_action_uses_existing_discard_confirmation(self):
        from PyQt6.QtWidgets import QPushButton, QMessageBox
        w = self.window
        before = self.path.read_bytes()
        w.open_layout_editor(view_id=self.view_id)
        editor = w._inline_editor
        cancel = editor.name.parentWidget().findChild(QPushButton,"presetCancel")
        self.app.processEvents()
        self.assertTrue(cancel.isVisible())
        self.assertEqual(cancel.iconSize().width(), 16)
        self.assertFalse(cancel.icon().isNull())
        editor.name.setText("Unsaved rename")
        with patch("camwall.app.QMessageBox.question",return_value=QMessageBox.StandardButton.No) as ask:
            cancel.click()
            self.assertEqual(ask.call_count,1)
            self.assertEqual(ask.call_args.args[-1],QMessageBox.StandardButton.No)
        self.assertIs(w._inline_editor,editor)
        self.assertEqual(editor.name.text(),"Unsaved rename")
        with patch("camwall.app.QMessageBox.question",return_value=QMessageBox.StandardButton.Yes):
            cancel.click()
        self.assertIsNone(w._inline_editor)
        self.assertEqual(self.path.read_bytes(),before)
        w.open_layout_editor(blank=True)
        editor = w._inline_editor
        editor.assign(0,0)
        cancel = editor.name.parentWidget().findChild(QPushButton,"presetCancel")
        with patch("camwall.app.QMessageBox.question",return_value=QMessageBox.StandardButton.Yes) as ask:
            cancel.click()
            self.assertEqual(ask.call_count,1)
        self.assertIsNone(w._inline_editor)
        self.assertEqual(self.path.read_bytes(),before)

    def test_delete_saved_preset_from_editor_requires_confirmation(self):
        from PyQt6.QtWidgets import QPushButton, QMessageBox
        w = self.window
        w._layouts.startup_id = self.view_id
        w._layouts.rotation_ids = [self.view_id]
        w._layouts.rotation_mode = "presets"
        save_layouts(w._layouts, self.path)
        before = self.path.read_bytes()
        entries_before = list(w._entries)
        w.open_layout_editor(view_id=self.view_id)
        editor = w._inline_editor
        editor.name.setText("Unsaved rename")
        delete = editor.name.parentWidget().findChild(QPushButton, "presetDelete")
        with patch("camwall.app.QMessageBox.question",return_value=QMessageBox.StandardButton.No) as ask:
            delete.click()
            self.assertEqual(ask.call_count,1)
            self.assertEqual(ask.call_args.args[-1],QMessageBox.StandardButton.No)
        self.assertIs(w._inline_editor,editor)
        self.assertEqual(editor.name.text(),"Unsaved rename")
        self.assertEqual(self.path.read_bytes(),before)
        with patch("camwall.app.QMessageBox.question",return_value=QMessageBox.StandardButton.Yes):
            with patch("camwall.app.save_layouts",side_effect=OSError("disk full")):
                delete.click()
                self.assertIs(w._inline_editor,editor)
                self.assertEqual(self.path.read_bytes(),before)
            delete.click()
        self.assertIsNone(w._inline_editor)
        self.assertIsNone(w._layouts.get(self.view_id))
        self.assertIsNone(w._layouts.startup_id)
        self.assertEqual(w._layouts.rotation_ids,[])
        self.assertEqual(w._layouts.rotation_mode,"all")
        self.assertIsNone(w._custom_view_id)
        self.assertEqual(w._entries,entries_before)
        self.assertEqual(load_layouts(self.path),w._layouts)

    def test_delete_new_draft_from_editor_does_not_write_saved_presets(self):
        from PyQt6.QtWidgets import QPushButton, QMessageBox
        w = self.window
        before = self.path.read_bytes()
        w.open_layout_editor(blank=True)
        editor = w._inline_editor
        editor.assign(0,0)
        delete = editor.name.parentWidget().findChild(QPushButton, "presetDelete")
        with patch("camwall.app.QMessageBox.question",return_value=QMessageBox.StandardButton.No):
            delete.click()
        self.assertIs(w._inline_editor,editor)
        with patch("camwall.app.QMessageBox.question",return_value=QMessageBox.StandardButton.Yes) as ask:
            delete.click()
            self.assertEqual(ask.call_count,1)
        self.assertIsNone(w._inline_editor)
        self.assertEqual(self.path.read_bytes(),before)
        self.assertIsNotNone(w._layouts.get(self.view_id))

    def test_bulk_delete_is_compact_and_disabled_without_selection(self):
        from PyQt6.QtCore import Qt
        w = self.window
        w._toggle_preset_selection()
        self.app.processEvents()
        button = w.preset_bulk_delete
        self.assertTrue(button.isVisible())
        self.assertFalse(button.isEnabled())
        self.assertEqual(button.text(), "Delete (0)")
        self.assertEqual(button.height(), w.sidebar_new_preset.height())
        self.assertEqual(button.height(), 25)
        self.assertEqual(button.iconSize(), w.sidebar_new_preset.iconSize())
        self.assertEqual(button.cursor().shape(), Qt.CursorShape.ArrowCursor)
        self.assertEqual(button.font().pixelSize(), w.sidebar_new_preset.font().pixelSize())
        w._select_all_presets(True)
        self.app.processEvents()
        self.assertTrue(button.isEnabled())
        self.assertEqual(button.text(), "Delete (1)")
        self.assertEqual(button.height(), 25)

    def test_bulk_preset_delete_preserves_inventory_and_cleans_playlist(self):
        from PyQt6.QtWidgets import QMessageBox
        w = self.window
        other = w._layouts.new_view("Other", 4)
        w._layouts.rotation_mode = "presets"
        w._layouts.rotation_ids = [self.view_id, other.id]
        w._layouts.startup_id = self.view_id
        w._refresh_view_options()
        original_entries = list(w._entries)
        w._toggle_preset_selection()
        w._select_all_presets(True)
        self.assertEqual(len(w._selected_presets), 2)
        with patch("camwall.app.QMessageBox.question", return_value=QMessageBox.StandardButton.No):
            w._delete_presets(w._selected_presets)
        self.assertEqual(len(w._layouts.views),2)
        with patch("camwall.app.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            w._delete_presets(w._selected_presets)
        self.assertFalse(w._layouts.views)
        self.assertFalse(w._layouts.rotation_ids)
        self.assertIsNone(w._layouts.startup_id)
        self.assertEqual(w._layouts.rotation_mode,"all")
        self.assertEqual(w._entries,original_entries)
        self.assertIsNone(w._custom_view_id)
        self.assertEqual(load_layouts(self.path),w._layouts)

    def test_editor_palette_distinguishes_assigned_slots_without_changing_monitor(self):
        w = self.window
        live_style = w.tiles[0].label.styleSheet()
        live_border = w.tiles[0].outline.normal_border
        w.open_layout_editor(blank=True)
        editor = w._inline_editor
        empty = editor.tiles[0]
        self.assertIn("#061019", empty.label.styleSheet())
        self.assertEqual(empty.outline.normal_border, "#25465A")
        editor.assign(0,0)
        assigned = editor.tiles[0]
        self.assertIn("#091923", assigned.label.styleSheet())
        self.assertIn("font-weight: 600", assigned.label.styleSheet())
        self.assertEqual(assigned.outline.normal_border, "#356079")
        self.assertTrue(assigned.state_label.isHidden())
        editor.undo_change()
        self.assertIn("#061019", editor.tiles[0].label.styleSheet())
        w._cancel_inline_preset(confirm=False)
        self.assertEqual(w.tiles[0].label.styleSheet(), live_style)
        self.assertEqual(w.tiles[0].outline.normal_border, live_border)

    def test_inline_new_preset_blank_and_rotation_paused(self):
        w = self.window
        w.rotate_button.setChecked(True)
        before = self.path.read_bytes()
        w.open_layout_editor(blank=True)
        editor = w._inline_editor
        self.assertFalse(w.timer.isActive())
        self.assertEqual(editor.view.flatten(), [None]*4)
        editor.name.setText("Entrance")
        editor.assign(1,2)
        editor.add_page()
        self.assertEqual(len(editor.view.pages),1)
        editor.assign(4,0)
        editor.undo_change()
        editor.redo_change()
        self.assertEqual(self.path.read_bytes(),before)
        w._save_inline_preset()
        view = w._layouts.get(w._custom_view_id)
        self.assertEqual(view.name,"Entrance")
        self.assertEqual(len(view.pages),1)
        self.assertEqual(w._camera_for_slot(2),1)
        self.assertEqual(w._camera_for_slot(0),4)
        self.assertFalse(w.timer.isActive())

    def test_new_preset_draft_default_name_and_cancel(self):
        w = self.window
        original = self.path.read_bytes()
        original_id = w._custom_view_id
        w.open_layout_editor(blank=True)
        editor = w._inline_editor
        self.assertEqual(editor.name.text(), "Preset 1")
        self.assertEqual(editor.name.selectedText(), "Preset 1")
        self.assertEqual(w._draft_preset_label.text(), "Preset 1")
        self.assertFalse(editor.dirty())
        self.assertIsNone(w._layouts.get(editor.view.id))
        self.assertEqual(w._custom_view_id, original_id)
        editor.name.setText("Entrance")
        self.assertEqual(w._draft_preset_label.text(), "Entrance")
        self.assertEqual(self.path.read_bytes(), original)
        w._cancel_inline_preset(confirm=False)
        self.assertIsNone(w._draft_preset_label)
        self.assertEqual(w._custom_view_id, original_id)
        self.assertEqual(self.path.read_bytes(), original)

    def test_preset_name_is_editable_in_sidebar_and_survives_refresh(self):
        from PyQt6.QtWidgets import QLineEdit
        w = self.window
        original = self.path.read_bytes()
        w.open_layout_editor(view_id=self.view_id)
        editor = w._inline_editor
        field = editor.name
        self.assertIsInstance(field, QLineEdit)
        self.assertTrue(w.preset_list.isAncestorOf(field))
        self.assertFalse(editor.isAncestorOf(field))
        self.assertTrue(field.isEnabled())
        self.assertFalse(field.isHidden())
        self.assertFalse(field.hasFocus())
        w._begin_preset_rename()
        self.assertEqual(field.selectedText(), "Main Wall")
        field.setText("Renamed")
        w._refresh_preset_sidebar()
        self.assertIs(w._preset_name_input, field)
        self.assertEqual(field.text(), "Renamed")
        self.assertEqual(self.path.read_bytes(), original)
        w._save_inline_preset()
        self.assertEqual(w._layouts.get(self.view_id).name, "Renamed")
        self.assertIsNone(w._preset_name_input)

    def test_name_enter_escape_and_click_do_not_save_layout(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest
        w = self.window
        before = self.path.read_bytes()
        w.open_layout_editor(blank=True)
        editor = w._inline_editor
        editor.assign(0,0)
        editor.name.setText("Entrance")
        QTest.keyClick(editor.name, Qt.Key.Key_Return)
        self.assertFalse(editor.name.isHidden())
        self.assertFalse(editor.name.hasFocus())
        self.assertEqual(editor.name.text(), "Entrance")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIs(w._inline_editor, editor)
        QTest.mouseClick(editor.name, Qt.MouseButton.LeftButton)
        self.assertTrue(editor.name.hasFocus())
        editor.name.setText("Temporary")
        QTest.keyClick(editor.name, Qt.Key.Key_Escape)
        self.assertEqual(editor.name.text(), "Entrance")
        self.assertEqual(editor.view.pages[0][0], camera_key("alpha.example.invalid",1))
        self.assertIs(w._inline_editor, editor)
        self.assertEqual(self.path.read_bytes(), before)
        editor.save_shortcut.activated.emit()
        self.assertEqual(w._layouts.get(w._custom_view_id).name, "Entrance")
        self.assertIsNone(w._inline_editor)

    def test_invalid_name_remains_editable_and_focus_out_confirms_valid_name(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest
        w = self.window
        w.open_layout_editor(blank=True)
        editor = w._inline_editor
        editor.name.setText("Main Wall")
        QTest.keyClick(editor.name, Qt.Key.Key_Return)
        self.assertFalse(editor.name.isHidden())
        self.assertIn("unique", w.info_label.text())
        editor.name.setText("Warehouse")
        w._confirm_name_on_focus_out(editor) if not editor.name.hasFocus() else editor.save.setFocus()
        self.app.processEvents()
        self.assertFalse(editor.name.isHidden())
        self.assertEqual(editor.name.text(), "Warehouse")
        w._cancel_inline_preset(confirm=False)

    def test_preset_rename_row_no_marker_and_canvas_click_confirms(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest
        from PyQt6.QtWidgets import QLabel, QPushButton
        w = self.window
        before = self.path.read_bytes()
        w.open_layout_editor(blank=True)
        editor = w._inline_editor
        row = editor.name.parentWidget()
        self.assertEqual(row.height(), 40)
        self.assertFalse(any(label.text() in ("Edit", "Draft") for label in row.findChildren(QLabel)))
        self.assertIsNone(row.findChild(QPushButton, "presetEdit"))
        editor.name.setText("Warehouse")
        QTest.mouseClick(editor.tiles[0], Qt.MouseButton.LeftButton)
        self.assertFalse(editor.name.isHidden())
        self.assertEqual(editor.name.text(), "Warehouse")
        self.assertFalse(editor.name.hasFocus())
        self.assertEqual(row.height(), 40)
        QTest.mouseClick(editor.name, Qt.MouseButton.LeftButton)
        editor.name.setText("Main Wall")
        QTest.mouseClick(editor.tiles[0], Qt.MouseButton.LeftButton)
        self.assertFalse(editor.name.isHidden())
        self.assertEqual(editor.name.text(), "Warehouse")
        self.assertIn("restored", w.info_label.text())
        self.assertEqual(self.path.read_bytes(), before)
        w._cancel_inline_preset(confirm=False)

    def test_new_preset_name_skips_existing_and_saves_default(self):
        w = self.window
        w._layouts.new_view("preset 1", 4)
        w.open_layout_editor(blank=True)
        editor = w._inline_editor
        self.assertEqual(editor.name.text(), "Preset 2")
        editor.assign(0, 0)
        w._save_inline_preset()
        self.assertEqual(w._layouts.get(w._custom_view_id).name, "Preset 2")
        self.assertIsNone(w._draft_preset_label)
        self.assertEqual(load_layouts(self.path), w._layouts)

    def test_inline_failed_save_retains_draft(self):
        w = self.window
        w.open_layout_editor(blank=True)
        editor = w._inline_editor
        editor.name.setText("Draft")
        editor.assign(0,0)
        with patch("camwall.app.save_layouts",side_effect=OSError("disk full")):
            w._save_inline_preset()
        self.assertIs(w._inline_editor,editor)
        self.assertIn("retained",w.info_label.text())
        w._cancel_inline_preset(confirm=False)

    def test_legacy_named_default_is_preserved_but_not_auto_opened(self):
        from camwall.onboarding import NVRSetup
        lib = load_layouts(self.path)
        library_id = lib.default_id
        original = self.path.read_bytes()
        profiles = [
            NVRSetup("alpha.example.invalid", "dvrip", "", "", 1, 16, False),
            NVRSetup("bravo.example.invalid", "dahua", "", "", 1, 16, False),
        ]
        with patch("camwall.app.load_profiles", return_value=profiles):
            reopened = CamWallWindow()
        try:
            # Named multi-view layouts are dormant while the UI is paused.
            self.assertIsNone(reopened._custom_view_id)
            self.assertIsNotNone(reopened._layouts.get(library_id))
            self.assertTrue(reopened.layout_combo.isEnabled())
            self.assertTrue(reopened.view_combo.isHidden())
            self.assertFalse(reopened.preset_select_button.isHidden())
            self.assertEqual(reopened.camera_count, 32)
            self.assertEqual(reopened._camera_for_slot(0), 0)
            self.assertFalse(reopened._active)
            self.assertFalse(reopened._playing_profiles)
            self.assertEqual(self.path.read_bytes(), original)
        finally:
            reopened.close()

    def test_saved_view_restores_on_restart_without_starting_workers(self):
        with patch("camwall.app.load_layouts", side_effect=lambda: load_layouts(self.path)):
            restarted = CamWallWindow()
        try:
            restarted._load_entries(entries())
            restarted._set_custom_view(self.view_id, resume=False)
            self.assertIsNotNone(restarted._layouts.get(self.view_id))
            self.assertEqual(restarted._camera_for_slot(1), 17)
            self.assertFalse(restarted._active)
        finally:
            restarted.close()

    def test_rearranged_live_tiles_keep_existing_workers(self):
        from unittest.mock import Mock
        w = self.window
        first = Mock()
        first.camera_index = 0
        second = Mock()
        second.camera_index = 1
        w._active = {0: first, 1: second}
        w._phases = {0: "NVR", 1: "NVR"}
        w._playing_profiles = True
        w._layouts.get(self.view_id).pages[0][:2] = [
            camera_key("bravo.example.invalid", 2),
            camera_key("alpha.example.invalid", 14),
        ]
        w._reconcile_custom_page(self.view_id, 0, True)
        self.assertIs(w._active[0], second)
        self.assertIs(w._active[1], first)
        self.assertEqual(first.camera_index, 1)
        self.assertEqual(second.camera_index, 0)
        first.request_stop.assert_not_called()
        second.request_stop.assert_not_called()
        self.assertFalse(w._retiring)
        w._active.clear()


if __name__ == "__main__":
    unittest.main()
