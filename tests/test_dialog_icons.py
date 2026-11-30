import os
import unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt
from camwall.dialogs import QMessageBox

class DialogIconsTests(unittest.TestCase):
    def test_success_and_confirmation_icons(self):
        app = QApplication.instance() or QApplication([])
        for kind, buttons, default in (
            ("success", QMessageBox.StandardButton.Ok, QMessageBox.StandardButton.Ok),
            ("question", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
             QMessageBox.StandardButton.No),
        ):
            box = QMessageBox.build(None, "Test", "Saved", kind, buttons, default)
            self.assertFalse(box.iconPixmap().isNull())
            self.assertEqual(box.standardButton(box.defaultButton()), default)
            for btn in box.buttons():
                self.assertFalse(btn.icon().isNull())
                image = btn.icon().pixmap(40, 40).toImage()
                opaque = [image.pixelColor(x, y) for x in range(image.width())
                          for y in range(image.height())
                          if image.pixelColor(x, y).alpha() >= 245]
                self.assertTrue(opaque)
                self.assertTrue(all(c.lightness() >= 210 for c in opaque))
                self.assertIn("#192837", btn.styleSheet())
                self.assertEqual(btn.cursor().shape(), Qt.CursorShape.ArrowCursor)
            box.close()
