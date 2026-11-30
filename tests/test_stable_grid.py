"""Regression: tile geometry must not depend on stream status or FPS."""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QImage
from camwall.app import CamWallWindow
from camwall.profiles import CameraEntry
from camwall.layout_store import LayoutLibrary


class StableGridTests(unittest.TestCase):
    def test_loading_live_retry_and_fps_do_not_resize_tiles(self):
        app = QApplication.instance() or QApplication([])
        with patch("camwall.app.load_profiles", return_value=[]), patch(
            "camwall.app.load_auto_connect_preference", return_value=False
        ), patch("camwall.app.load_layouts", return_value=LayoutLibrary()), patch(
            "camwall.app.load_grid_preference", return_value=16
        ):
            w = CamWallWindow()
        try:
            w._load_entries([
                CameraEntry(f"Channel {i} with a longer name", "test.invalid",
                            None, None, "", i)
                for i in range(1, 17)
            ])
            w.resize(1500, 900)
            w.show()
            app.processEvents()
            original = [tile.geometry().getRect() for tile in w.tiles]
            self.assertLessEqual(max(g[2] for g in original) -
                                 min(g[2] for g in original), 1)
            self.assertLessEqual(max(g[3] for g in original) -
                                 min(g[3] for g in original), 1)
            image = QImage(480, 270, QImage.Format.Format_RGB888)
            image.fill(0)
            for tile in w.tiles:
                tile.show_status("NVR PACKET READ FAILED · RETRY 3/3 IN 15s")
                app.processEvents()
                self.assertEqual(original, [t.geometry().getRect() for t in w.tiles])
                tile.show_frame(image)
                tile.set_display_fps(8.0)
                app.processEvents()
                self.assertTrue(tile.fps_label.isVisible())
                self.assertEqual(tile.fps_label.text(), "8.0 FPS")
                self.assertEqual(original, [t.geometry().getRect() for t in w.tiles])
            w.tiles[0].set_display_fps(15.0)
            app.processEvents()
            self.assertEqual(original, [t.geometry().getRect() for t in w.tiles])
            w.tiles[0].show_status("DECODER FAILED")
            self.assertFalse(w.tiles[0].fps_label.isVisible())
            app.processEvents()
            self.assertEqual(original, [t.geometry().getRect() for t in w.tiles])
        finally:
            w.close()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
