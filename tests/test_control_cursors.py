"""Desktop controls use normal arrow cursors, not web-link pointers."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from camwall.controls import ToggleSwitch
from camwall.layout_editor import LayoutSlot


class ControlCursorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_toggle_uses_arrow_in_both_states_and_remains_clickable(self):
        switch = ToggleSwitch()
        try:
            switch.show()
            self.app.processEvents()
            self.assertEqual(switch.cursor().shape(), Qt.CursorShape.ArrowCursor)
            QTest.mouseClick(switch, Qt.MouseButton.LeftButton)
            self.assertTrue(switch.isChecked())
            self.assertEqual(switch.cursor().shape(), Qt.CursorShape.ArrowCursor)
            QTest.mouseClick(switch, Qt.MouseButton.LeftButton)
            self.assertFalse(switch.isChecked())
            switch.setDisabled(True)
            self.assertEqual(switch.cursor().shape(), Qt.CursorShape.ArrowCursor)
        finally:
            switch.close()

    def test_legacy_layout_slot_uses_arrow(self):
        slot = LayoutSlot(0)
        try:
            self.assertEqual(slot.cursor().shape(), Qt.CursorShape.ArrowCursor)
        finally:
            slot.close()
