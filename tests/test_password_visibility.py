"""Themed text prompts use the same masked password toggle as recorder forms."""
import unittest
from unittest.mock import patch
from PyQt6.QtWidgets import QApplication, QLineEdit, QDialog, QToolButton
from camwall.dialogs import QInputDialog
from camwall.inventory_dialog import backup_passphrase

class PasswordVisibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_all_backup_password_prompts(self):
        for exporting in (False, True):
            with self.subTest(exporting=exporting):
                titles = []
                def inspect(dialog):
                    titles.append(dialog.windowTitle())
                    field = dialog.findChild(QLineEdit)
                    self.assertEqual(field.echoMode(), QLineEdit.EchoMode.Password)
                    actions = field.actions()
                    self.assertEqual(len(actions), 1)
                    action = actions[0]
                    self.assertEqual(action.toolTip(), "Show password")
                    self.assertFalse(action.icon().isNull())
                    field.setText("fixture8")
                    action.trigger()
                    self.assertEqual(field.echoMode(), QLineEdit.EchoMode.Normal)
                    self.assertEqual(action.toolTip(), "Hide password")
                    action.trigger()
                    self.assertEqual(field.echoMode(), QLineEdit.EchoMode.Password)
                    self.assertEqual(field.text(), "fixture8")
                    self.assertTrue(field.findChildren(QToolButton))
                    return QDialog.DialogCode.Accepted
                with patch.object(QInputDialog, "exec", inspect):
                    self.assertEqual(backup_passphrase(None, exporting=exporting), "fixture8")
                self.assertEqual(titles, ["Encrypted backup", "Confirm passphrase"] if exporting else ["Encrypted backup"])

    def test_normal_text_prompt_has_no_password_action(self):
        def inspect(dialog):
            field = dialog.findChild(QLineEdit)
            self.assertEqual(field.echoMode(), QLineEdit.EchoMode.Normal)
            self.assertEqual(field.actions(), [])
            return QDialog.DialogCode.Rejected
        with patch.object(QInputDialog, "exec", inspect):
            self.assertEqual(QInputDialog.getText(None, "Rename", "Name"), ("", False))
