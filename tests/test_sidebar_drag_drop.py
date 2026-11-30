"""Local drag/drop camera assignment and NVR page fill, without NVR I/O."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt, QPoint, QPointF, QMimeData
from PyQt6.QtGui import QDragEnterEvent, QDropEvent
from PyQt6.QtWidgets import QApplication

from camwall.app import CamWallWindow
from camwall.layout_store import (
    LayoutLibrary, camera_key, load_layouts, save_layouts,
)
from camwall.wall_widgets import CAMERA_MIME, RECORDER_MIME, CameraTree
from camwall.profiles import CameraEntry


def camera(host, channel):
    return CameraEntry(f"CH {channel:02d}", host, None, None, "", channel)


class SidebarDragDropTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "layout.json"
        for p in (
            patch("camwall.app.load_layouts",
                  side_effect=lambda: load_layouts(self.path)),
            patch("camwall.app.save_layouts",
                  side_effect=lambda lib: save_layouts(lib, self.path)),
            patch("camwall.app.load_profiles", return_value=[]),
            patch("camwall.app.load_auto_connect_preference", return_value=False),
            patch("camwall.app.load_grid_preference", return_value=4),
            patch("camwall.app.save_grid_preference"),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.w = CamWallWindow()
        self.w._load_entries(
            [camera("recorder-a.invalid", i) for i in range(1, 4)]
            + [camera("recorder-b.invalid", i) for i in range(1, 7)]
        )
        self.w.show()
        self.app.processEvents()
        self.addCleanup(self.w.close)

    def test_recorder_chevron_collapses_without_interrupting_wall(self):
        from PyQt6.QtTest import QTest
        w = self.w
        tree = w.tree
        parent = tree.topLevelItem(0)
        rect = tree.visualItemRect(parent)
        with patch.object(w, "stop_streams") as stop:
            QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton,
                             pos=QPoint(rect.right()-15, rect.center().y()))
            self.assertFalse(parent.isExpanded())
            w.search_box.setText("recorder-a")
            w._apply_sidebar_search()
            self.assertTrue(parent.isExpanded())
            w.search_box.clear()
            w._apply_sidebar_search()
            self.assertFalse(parent.isExpanded())
            stop.assert_not_called()

    def test_collapse_all_and_expand_all_preserve_wall_and_search(self):
        w = self.w
        w._load_entries([camera(f"recorder-{i:02d}.invalid", ch)
                         for i in range(29) for ch in range(1,17)])
        tree = w.tree
        button = w.toggle_recorder_groups_button
        original = dict(w._slot_camera)
        tiles = list(w.tiles)
        with patch.object(w, "stop_streams") as stop, patch.object(
            w, "play_imported_page"
        ) as play:
            self.assertEqual(button.text(), "Collapse all")
            button.click()
            self.assertTrue(all(not tree.topLevelItem(i).isExpanded()
                                for i in range(29)))
            self.assertEqual(button.text(), "Expand all")
            w.search_box.setText("recorder-01")
            w._apply_sidebar_search()
            self.assertTrue(tree.topLevelItem(1).isExpanded())
            self.assertEqual(button.text(), "Collapse all")
            button.click()
            self.assertFalse(tree.topLevelItem(1).isExpanded())
            button.click()
            self.assertTrue(tree.topLevelItem(1).isExpanded())
            w.search_box.clear()
            w._apply_sidebar_search()
            self.assertTrue(all(not tree.topLevelItem(i).isExpanded()
                                for i in range(29)))
            button.click()
            self.assertTrue(all(tree.topLevelItem(i).isExpanded()
                                for i in range(29)))
            w.search_box.setText("no-matches")
            w._apply_sidebar_search()
            self.assertFalse(button.isEnabled())
            w.search_box.clear()
            w._apply_sidebar_search()
            self.assertTrue(button.isEnabled())
            self.assertEqual(w._slot_camera, original)
            self.assertEqual(w.tiles, tiles)
            stop.assert_not_called()
            play.assert_not_called()

    def test_search_preserves_wall_and_filtered_camera_drag_identity(self):
        w = self.w
        original = dict(w._slot_camera)
        tiles = list(w.tiles)
        with patch.object(w, "stop_streams") as stop, patch.object(
            w, "play_imported_page"
        ) as play:
            w.search_box.setText("recorder-b")
            w._apply_sidebar_search()
            self.assertTrue(w.tree.topLevelItem(0).isHidden())
            parent = w.tree.topLevelItem(1)
            self.assertFalse(parent.isHidden())
            item = parent.child(1)
            self.assertFalse(item.isHidden())
            camera_index = item.data(0, Qt.ItemDataRole.UserRole)
            self.assertEqual(camera_index, 4)
            w.search_box.setText("nonexistent")
            w._apply_sidebar_search()
            self.assertTrue(w.search_empty_label.isVisible())
            w.search_box.clear()
            w._apply_sidebar_search()
            self.assertFalse(w.search_empty_label.isVisible())
            self.assertFalse(w.tree.topLevelItem(0).isHidden())
            self.assertEqual(w._slot_camera, original)
            self.assertEqual(w.tiles, tiles)
            stop.assert_not_called()
            play.assert_not_called()
        w.search_box.setText("recorder-b")
        w._apply_sidebar_search()
        w.assign_sidebar_camera(camera_index, 0)
        self.assertEqual(w._camera_for_slot(0), 4)

    def test_camera_move_replaces_target_without_duplicate(self):
        w = self.w
        w.assign_sidebar_camera(4, 0)  # B channel 2 replaces A channel 1
        view = w._layouts.get(w._custom_view_id)
        self.assertEqual(view.pages[0][0], camera_key("recorder-b.invalid", 2))
        self.assertEqual(w._camera_for_slot(0), 4)
        w.assign_sidebar_camera(0, 2)  # move A1 from outside displayed page
        self.assertEqual(w._camera_for_slot(2), 0)
        w.assign_sidebar_camera(4, 1)  # B2 moves, previous slot becomes empty
        self.assertIsNone(w._camera_for_slot(0))
        self.assertEqual(w._camera_for_slot(1), 4)
        flattened = view.flatten()
        self.assertEqual(flattened.count(camera_key("recorder-b.invalid", 2)), 1)
        self.assertEqual(
            load_layouts(self.path).get(w._custom_view_id).pages,
            w._layouts.get(w._custom_view_id).pages,
        )

    def test_recorder_fill_replaces_entire_page_and_clears_excess_slots(self):
        w = self.w
        w.fill_wall_from_recorder("recorder-a.invalid")
        view = w._layouts.get(w._custom_view_id)
        self.assertEqual(view.pages[0], [
            camera_key("recorder-a.invalid", 1),
            camera_key("recorder-a.invalid", 2),
            camera_key("recorder-a.invalid", 3), None,
        ])
        self.assertEqual(w._camera_for_slot(0), 0)
        self.assertIsNone(w._camera_for_slot(3))
        self.assertEqual(
            load_layouts(self.path).get(w._custom_view_id).pages,
            w._layouts.get(w._custom_view_id).pages,
        )

    def test_recorder_fill_follows_page_and_grid_size(self):
        w = self.w
        w.fill_wall_from_recorder("recorder-b.invalid")
        w.change_page(1)
        w.fill_wall_from_recorder("recorder-a.invalid")
        view = w._layouts.get(w._custom_view_id)
        self.assertEqual(view.pages[1][-1], None)
        self.assertEqual(view.pages[1][0], camera_key("recorder-a.invalid", 1))
        self.assertEqual(view.pages[0][:4], [
            camera_key("recorder-b.invalid", i) for i in range(1, 5)
        ])
        for page in view.pages:
            self.assertEqual(len(page), 4)

    def test_all_grid_sizes_are_filled_exactly(self):
        w = self.w
        for size in (1, 4, 9, 16):
            with self.subTest(slots=size):
                w._layouts = LayoutLibrary()
                w._custom_view_id = None
                w._slot_camera = {
                    i: i for i in range(len(w._entries))
                }
                w.camera_count = len(w._entries)
                w.layout_combo.setEnabled(True)
                index = w.layout_combo.findData(size)
                w.layout_combo.setCurrentIndex(index)
                w.page = 0
                w.render_page()
                self.assertEqual(w.per_page, size)
                w.fill_wall_from_recorder("recorder-b.invalid")
                view = w._layouts.get(w._custom_view_id)
                self.assertEqual(view.size, size)
                self.assertEqual(len(view.pages[0]), size)
                expected = [
                    camera_key("recorder-b.invalid", i)
                    for i in range(1, min(size, 6) + 1)
                ]
                self.assertEqual(view.pages[0][:len(expected)], expected)
                self.assertTrue(
                    all(key is None for key in view.pages[0][len(expected):])
                )

    def test_recorder_drag_shows_full_wall_drop_feedback(self):
        w = self.w
        self.assertFalse(w.wall._recorder_hover)
        w._recorder_drag_preview("recorder-a.invalid")
        self.assertTrue(w.wall._recorder_hover)
        self.assertIn("4 slots", w.wall_arrange_hint.text())
        w._end_inventory_drag()
        self.assertFalse(w.wall._recorder_hover)
        self.assertIn("Drag cameras to swap", w.wall_arrange_hint.text())

    def test_recorder_fill_removes_duplicate_channels_from_other_pages(self):
        w = self.w
        w.fill_wall_from_recorder("recorder-b.invalid")
        w.change_page(1)
        w.fill_wall_from_recorder("recorder-b.invalid")
        view = w._layouts.get(w._custom_view_id)
        self.assertEqual(view.pages[0], [None] * 4)
        self.assertEqual(view.pages[1], [
            camera_key("recorder-b.invalid", i) for i in range(1, 5)
        ])
        view.validate()

    def test_drop_events_accept_camera_or_recorder_and_reject_bad_sources(self):
        tile = self.w.tiles[0]
        camera_calls, recorder_calls = Mock(), Mock()
        tile.source_camera_dropped.connect(camera_calls)
        tile.source_recorder_dropped.connect(recorder_calls)

        def enter(mime):
            return QDragEnterEvent(
                QPoint(20, 20), Qt.DropAction.CopyAction, mime,
                Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
            )

        def drop(mime):
            return QDropEvent(
                QPointF(20, 20), Qt.DropAction.CopyAction, mime,
                Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
            )

        cm = QMimeData()
        cm.setData(CAMERA_MIME, b"3")
        e = enter(cm)
        tile.dragEnterEvent(e)
        self.assertTrue(e.isAccepted())
        self.assertTrue(tile.outline.drop_target)
        tile.dropEvent(drop(cm))
        camera_calls.assert_called_once_with(3, 0)
        self.assertFalse(tile.outline.drop_target)

        nm = QMimeData()
        nm.setData(RECORDER_MIME, b"recorder-a.invalid")
        tile.dragEnterEvent(enter(nm))
        tile.dropEvent(drop(nm))
        recorder_calls.assert_called_once_with(0, "recorder-a.invalid")
        self.assertFalse(tile.outline.drop_target)

        invalid = QMimeData()
        invalid.setData(CAMERA_MIME, b"-1")
        e = enter(invalid)
        tile.dragEnterEvent(e)
        self.assertFalse(e.isAccepted())

        # Wall gutters also accept NVR drops to fill full grid.
        e = enter(nm)
        self.w.wall.dragEnterEvent(e)
        self.assertTrue(e.isAccepted())
        self.w.wall.dropEvent(drop(nm))
        self.assertEqual(self.w._layouts.get(self.w._custom_view_id).pages[0][0],
                         camera_key("recorder-a.invalid", 1))

    def test_sidebar_source_tree_emits_safe_ghost_without_secrets(self):
        tree = self.w.tree
        self.assertTrue(tree.dragEnabled())
        child = tree.topLevelItem(0).child(0)
        parent = tree.topLevelItem(0)
        with patch("camwall.wall_widgets.QDrag.exec",
                   return_value=Qt.DropAction.CopyAction) as run, (
             patch("camwall.wall_widgets.QDrag.setMimeData")
        ) as set_data:
            tree._drag_handle_pressed = True
            tree.setCurrentItem(child)
            tree.startDrag(Qt.DropAction.CopyAction)
            tree.setCurrentItem(parent)
            tree.startDrag(Qt.DropAction.CopyAction)
            tree._drag_handle_pressed = False
        self.assertEqual(run.call_count, 2)
        first = set_data.call_args_list[0].args[0]
        second = set_data.call_args_list[1].args[0]
        self.assertEqual(bytes(first.data(CAMERA_MIME)), b"0")
        self.assertEqual(bytes(second.data(RECORDER_MIME)), b"recorder-a.invalid")

    def test_failed_disk_write_leaves_current_wall_unchanged(self):
        w = self.w
        with patch("camwall.app.save_layouts", side_effect=OSError("disk full")):
            w.fill_wall_from_recorder("recorder-b.invalid")
            w.assign_sidebar_camera(4, 0)
        self.assertIsNone(w._custom_view_id)
        self.assertEqual(w._camera_for_slot(0), 0)
        self.assertFalse(self.path.exists())

    def test_changed_camera_only_retires_affected_worker(self):
        w = self.w
        workers = {0: Mock(), 1: Mock()}
        for slot, worker in workers.items():
            worker.camera_index = slot
        w._active = dict(workers)
        w._phases = {0: "NVR", 1: "NVR"}
        w._playing_profiles = True
        w.assign_sidebar_camera(4, 0)
        self.assertIs(w._active[1], workers[1])
        self.assertNotIn(0, w._active)
        workers[0].request_stop.assert_called_once()
        workers[1].request_stop.assert_not_called()
        w._active.clear()
        w._retiring.clear()

    def test_reject_unknown_recorder_out_of_bounds_and_invalid_focus_target(self):
        w = self.w
        w.fill_wall_from_recorder("unknown.invalid")
        w.assign_sidebar_camera(900, 0)
        w.assign_sidebar_camera(4, 100)
        self.assertFalse(self.path.exists())
        w.toggle_single(0)
        w.assign_sidebar_camera(4, 999)
        w.fill_wall_from_recorder("unknown.invalid")
        self.assertFalse(self.path.exists())

    def test_focused_1x1_accepts_sidebar_camera_and_stays_focused(self):
        w = self.w
        w.toggle_single(0)
        self.assertEqual(w._single_slot, 0)
        tile = w.tiles[0]
        self.assertTrue(tile.acceptDrops())
        self.assertFalse(tile._drag_enabled)
        self.assertFalse(tile.drag_handle.isVisible())
        # Real tile drop path emits global focused inventory index.
        tile.source_camera_dropped.emit(4, 0)
        self.assertEqual(w._single_slot, 4)
        self.assertEqual(w._camera_for_slot(w._single_slot), 4)
        self.assertEqual(w._visible_slots(), [4])
        view = w._layouts.get(w._custom_view_id)
        self.assertEqual(view.pages[0][0], camera_key("recorder-b.invalid", 2))
        self.assertFalse(w._active)
        w.back_to_grid()
        self.assertIsNone(w._single_slot)
        self.assertEqual(w._camera_for_slot(0), 4)
        self.assertEqual(load_layouts(self.path).get(view.id).pages, view.pages)

    def test_focused_1x1_recorder_drop_replaces_only_one_camera(self):
        w = self.w
        w.toggle_single(1)
        original = list(w._slot_camera.values())
        tile = w.tiles[0]
        tile.source_recorder_dropped.emit(1, "recorder-b.invalid")
        self.assertEqual(w._single_slot, 3)
        view = w._layouts.get(w._custom_view_id)
        self.assertEqual(view.pages[0][1], camera_key("recorder-b.invalid", 1))
        self.assertEqual(view.pages[0][0], camera_key("recorder-a.invalid", 1))
        self.assertEqual(view.pages[0][2], camera_key("recorder-a.invalid", 3))
        self.assertEqual(w._visible_slots(), [3])

    def test_focused_drop_on_custom_wall_preserves_layout_other_positions(self):
        w = self.w
        w.fill_wall_from_recorder("recorder-b.invalid")
        w.toggle_single(1)
        self.assertEqual(w._single_slot, 4)
        w.assign_sidebar_camera(7, 4)
        self.assertEqual(w._single_slot, 7)
        view = w._layouts.get(w._custom_view_id)
        self.assertEqual(view.pages[0][1], camera_key("recorder-b.invalid", 5))
        self.assertEqual(view.pages[0][0], camera_key("recorder-b.invalid", 1))
        self.assertEqual(view.pages[0][2], camera_key("recorder-b.invalid", 3))
        w.back_to_grid()
        self.assertEqual(w._camera_for_slot(1), 7)

    def test_focused_tile_drop_events_use_camera_and_recorder_mime(self):
        w = self.w
        w.toggle_single(1)
        tile = w.tiles[0]
        self.assertTrue(tile.acceptDrops())
        self.assertFalse(tile._drag_enabled)
        def drop(payload, value):
            mime = QMimeData()
            mime.setData(payload, value)
            event = QDropEvent(
                QPointF(50, 50), Qt.DropAction.CopyAction, mime,
                Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
            )
            tile.dropEvent(event)
            self.assertTrue(event.isAccepted())
        drop(CAMERA_MIME, b"4")
        self.assertEqual(w._single_slot, 4)
        tile = w.tiles[0]
        drop(RECORDER_MIME, b"recorder-a.invalid")
        self.assertEqual(w._single_slot, 0)
        self.assertEqual(w._visible_slots(), [0])
        self.assertTrue(w.back_button.isVisible())
        self.assertIn("Drop a camera", w.wall_arrange_hint.text())

    def test_replacing_camera_while_focused_retires_only_focus_worker(self):
        w = self.w
        w.toggle_single(0)
        worker = Mock()
        worker.camera_index = 0
        w._active[0] = worker
        w._playing_profiles = True
        with patch.object(w, "play_imported_page") as resume:
            w.assign_sidebar_camera(4, 0)
        worker.request_stop.assert_called_once()
        resume.assert_called_once()
        self.assertEqual(w._single_slot, 4)
        self.assertTrue(w.back_button.isVisible())
        w._active.clear()
        w._retiring.clear()

    def test_focused_drop_rejected_if_saving_fails(self):
        w = self.w
        w.toggle_single(0)
        with patch("camwall.app.save_layouts", side_effect=OSError("disk full")):
            w.assign_sidebar_camera(4, 0)
        self.assertEqual(w._single_slot, 0)
        self.assertIsNone(w._custom_view_id)
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
