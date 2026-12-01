"""Verify the About dialog has room for every wrapped line at different font sizes."""
import os
import unittest
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtWidgets import QApplication, QDialog, QLabel, QPushButton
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

    def test_sponsor_link_requires_click(self):
        app = QApplication.instance() or QApplication([])
        with patch("camwall.app.load_profiles", return_value=[]), patch("camwall.app.load_auto_connect_preference", return_value=False):
            w = CamWallWindow()
        try:
            with patch("camwall.app.QDesktopServices.openUrl", return_value=True) as open_url:
                def inspect(dialog):
                    open_url.assert_not_called()
                    button = dialog.findChild(QPushButton, "supportDevelopment")
                    self.assertIsNotNone(button)
                    button.click()
                    open_url.assert_called_once()
                    self.assertEqual(open_url.call_args.args[0].toString(),
                                     "https://github.com/sponsors/Golffee79")
                    return 0
                with patch.object(QDialog, "exec", inspect):
                    w.show_about()
        finally:
            w.close()

    def test_sponsor_link_failure_shows_fallback(self):
        app = QApplication.instance() or QApplication([])
        with patch("camwall.app.load_profiles", return_value=[]), patch("camwall.app.load_auto_connect_preference", return_value=False):
            w = CamWallWindow()
        try:
            with patch("camwall.app.QDesktopServices.openUrl", return_value=False), patch("camwall.app.QMessageBox.warning") as warning:
                w._open_sponsors(w)
                warning.assert_called_once()
                self.assertIn("https://github.com/sponsors/Golffee79", warning.call_args.args[2])
        finally:
            w.close()
