"""Verify the About dialog has room for every wrapped line at different font sizes."""
import os
import unittest
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtWidgets import QApplication, QDialog, QLabel
from PyQt6.QtGui import QFont
from camwall.app import CamWallWindow

class AboutDialogTests(unittest.TestCase):
    def test_wrapped_details_are_not_clipped(self):
        app=QApplication.instance() or QApplication([])
        original=app.font()
        with patch("camwall.app.load_profiles",return_value=[]), patch("camwall.app.load_auto_connect_preference",return_value=False):
            w=CamWallWindow()
        try:
            for size in (10,12,14):
                font=QFont(original);font.setPointSize(size);app.setFont(font)
                def inspect(dialog):
                    dialog.show()
                    app.processEvents()
                    for label in dialog.findChildren(QLabel):
                        if label.wordWrap():
                            self.assertGreaterEqual(label.height(),label.heightForWidth(label.width()))
                        self.assertTrue(dialog.rect().contains(label.geometry()))
                    dialog.hide()
                    return 0
                with patch.object(QDialog,"exec",inspect):
                    w.show_about()
        finally:
            app.setFont(original)
            w.close()
