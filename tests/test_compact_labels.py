import os
import unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtWidgets import QApplication
from camwall.wall_widgets import CameraTile

class CompactLabelsTests(unittest.TestCase):
    def test_full_short_title_at_grid_size(self):
        app = QApplication.instance() or QApplication([])
        tile = CameraTile(0)
        tile.resize(280, 165)
        tile.set_camera(11, "Channel 11", host="192.0.2.240", channel=11)
        tile.set_live_drag_enabled(True)
        tile.show()
        app.processEvents()
        image = QImage(280, 165, QImage.Format.Format_RGB32)
        painter = QPainter(image)
        try:
            self.assertEqual(tile.name_label.pill_text(painter), "Channel 11")
            self.assertEqual(tile.foot_label.pill_text(painter), "192.0.2.240 · CH 11")
            tile.update_display_name("A very long camera name " * 20)
            self.assertTrue(tile.name_label.pill_text(painter).endswith("…"))
        finally:
            painter.end()
            tile.close()
