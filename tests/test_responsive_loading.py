"""Responsive loading visuals and app icon, entirely offline."""
import os
import unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QSize, QRectF
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication
from camwall.icons import app_icon
from camwall.wall_widgets import VideoSurface, CameraTile

class ResponsiveLoadingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_icon_native_sizes(self):
        icon = app_icon()
        self.assertFalse(icon.isNull())
        for size in (16,32,48,64,128,256):
            self.assertIn(QSize(size,size), icon.availableSizes())
            self.assertFalse(icon.pixmap(size,size).isNull())

    def test_loading_size_decreases_for_each_grid(self):
        diameters = []
        for width,height in ((1152,720),(576,360),(384,240),(288,180)):
            size = QSize(width,height)
            ring,message,font,stroke = VideoSurface.loading_geometry(size)
            self.assertTrue(QRectF(0,0,width,height).contains(ring))
            self.assertTrue(QRectF(0,0,width,height).contains(message))
            self.assertFalse(ring.intersects(message))
            self.assertGreaterEqual(font,10)
            self.assertGreater(stroke,0)
            diameters.append(ring.width())
        self.assertEqual(diameters,sorted(set(diameters),reverse=True))

    def test_small_tile_and_loading_to_live(self):
        tile = CameraTile(0)
        try:
            for width,height in ((104,78),(288,180),(1152,720)):
                tile.resize(width,height)
                tile.show()
                tile.show_status("NVR CONNECTING")
                self.app.processEvents()
                self.assertTrue(tile.label.loading)
                before=tile.label._loading_angle
                tile.label.advance_loading()
                self.assertNotEqual(before,tile.label._loading_angle)
                self.assertFalse(tile.grab().isNull())
                image=QImage(32,18,QImage.Format.Format_RGB888)
                image.fill(0)
                tile.show_frame(image)
                self.assertFalse(tile.label.loading)
                self.assertTrue(tile._live)
                tile.show_status("NOT CONNECTED")
                self.assertFalse(tile.label.loading)
        finally:
            tile.close()

    def test_stale_hides_fps_and_fresh_frame_recovers(self):
        tile = CameraTile(0)
        try:
            tile.show()
            image = QImage(32,18,QImage.Format.Format_RGB888)
            image.fill(0)
            tile.show_frame(image)
            tile.set_display_fps(10)
            self.assertFalse(tile.fps_label.isHidden())
            tile.mark_stale()
            self.assertFalse(tile._live)
            self.assertTrue(tile.fps_label.isHidden())
            self.assertIn("STALE", tile.state_label.text())
            tile.show_frame(image)
            self.assertTrue(tile._live)
            self.assertIn("LIVE", tile.state_label.text())
            tile.set_display_fps(0)
            self.assertTrue(tile.fps_label.isHidden())
            tile.set_display_fps(9.5)
            self.assertFalse(tile.fps_label.isHidden())
        finally:
            tile.close()
