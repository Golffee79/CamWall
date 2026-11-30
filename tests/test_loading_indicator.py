"""Loading feedback follows the scheduler and first decoded frame."""
import os
import unittest
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QImage
from camwall.app import CamWallWindow, Assignment
from camwall.profiles import CameraEntry, Source
from camwall.wall_widgets import CameraTile

class LoadingIndicatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_tile_loading_transitions_and_animation(self):
        tile = CameraTile(0)
        tile.resize(280,165)
        tile.set_camera(1, "Test")
        tile.show()
        self.app.processEvents()
        try:
            for status, state, animated in (
                ("QUEUED · WAITING FOR CONNECTION", "QUEUED", False),
                ("NVR CONNECTING", "LINKING", True),
                ("DECODER FAILED · RETRY 1/3 IN 5s", "RETRY", True),
                ("DECODER FAILED · RETRY LIMIT REACHED", "", False),
                ("NVR CONNECTION REFUSED", "", False),
                ("NOT CONNECTED", "", False),
            ):
                tile.show_status(status)
                self.assertEqual(tile.loading_state,state)
                self.assertEqual(tile.label.loading,animated)
                before=tile.label._loading_angle
                tile.label.advance_loading()
                self.assertEqual(tile.label._loading_angle,
                                 (before+12)%360 if animated else before)
                tile.grab()
            tile.show_status("NVR CONNECTING")
            tile.show_frame(QImage())
            self.assertTrue(tile.label.loading)
            image=QImage(320,180,QImage.Format.Format_RGB888)
            image.fill(0)
            tile.show_frame(image)
            self.assertTrue(tile._live)
            self.assertFalse(tile.label.loading)
            self.assertEqual(tile.loading_state,"")
        finally:
            tile.close()

    def test_queue_summary_and_stop(self):
        with patch("camwall.app.load_profiles",return_value=[]), patch(
            "camwall.app.load_auto_connect_preference",return_value=False
        ), patch("camwall.app.load_grid_preference",return_value=4):
            w=CamWallWindow()
        try:
            w._load_entries([CameraEntry(f"Camera {i}", "test.invalid",
                            None,None,"",i) for i in range(1,5)])
            with patch.object(w,"_start_pending"):
                w._schedule([Assignment(i,Source("demo",""),None) for i in range(4)])
            w._update_info()
            self.assertIn("4 queued",w.wall_stats.text())
            self.assertIn("0/4 live",w.wall_stats.text())
            tile=w._visible_tiles[0]
            tile.show_status("NVR CONNECTING")
            w._update_info()
            self.assertIn("1 connecting",w.wall_stats.text())
            self.assertIn("3 queued",w.wall_stats.text())
            image=QImage(320,180,QImage.Format.Format_RGB888)
            image.fill(0)
            tile.show_frame(image)
            w._update_info()
            self.assertIn("1/4 live",w.wall_stats.text())
            w.stop_streams()
            self.assertFalse(any(t.loading_state for t in w.tiles))
            self.assertNotIn("queued",w.wall_stats.text())
        finally:
            w.close()
