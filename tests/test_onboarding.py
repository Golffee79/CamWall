"""Generic NVR onboarding and local inventory tests: no network access."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QDialog
from camwall.app import CamWallWindow
from camwall.local_store import load_profiles, save_profiles
from camwall.onboarding import NVRSetup, validate_setup


class OnboardingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.grid_patch = patch("camwall.app.load_grid_preference", return_value=None)
        self.grid_save_patch = patch("camwall.app.save_grid_preference")
        self.grid_patch.start()
        self.grid_save_patch.start()
        self.addCleanup(self.grid_save_patch.stop)
        self.addCleanup(self.grid_patch.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.profile = Path(self.temp.name) / "private" / "nvrs.json"
        self.profile_patch = patch(
            "camwall.app.save_profiles",
            side_effect=lambda setups: save_profiles(setups, self.profile),
        )
        self.profile_patch.start()
        self.addCleanup(self.profile_patch.stop)
        self.load_patch = patch(
            "camwall.app.load_profiles",
            side_effect=lambda: load_profiles(self.profile),
        )
        self.load_patch.start()
        self.addCleanup(self.load_patch.stop)

    def test_first_launch_shows_welcome_instead_of_empty_tiles(self):
        window = CamWallWindow()
        try:
            self.assertEqual(window.camera_count, 0)
            self.assertEqual(window.grid.count(), 1)
            self.assertEqual(window.grid.itemAt(0).widget().objectName(), "emptyState")
            self.assertFalse(window._visible_tiles)
        finally:
            window.stop_streams()
            window.close()

    def test_dialog_protocol_and_password_controls(self):
        from PyQt6.QtWidgets import QLineEdit
        from camwall.onboarding import AddNVRDialog
        from camwall.controls import ChevronComboBox
        dialog = AddNVRDialog()
        try:
            self.assertIsInstance(dialog.protocol_combo, ChevronComboBox)
            self.assertEqual(dialog.password_input.echoMode(), QLineEdit.EchoMode.Password)
            dialog.password_input.setText("demo-secret")
            dialog.password_visibility_action.trigger()
            self.assertEqual(dialog.password_input.echoMode(), QLineEdit.EchoMode.Normal)
            self.assertFalse(dialog.password_visibility_action.icon().isNull())
            self.assertEqual(dialog.password_visibility_action.toolTip(), "Hide password")
            dialog.password_visibility_action.trigger()
            self.assertEqual(dialog.password_input.echoMode(), QLineEdit.EchoMode.Password)
            self.assertEqual(dialog.password_input.text(), "demo-secret")
            self.assertEqual(dialog.password_visibility_action.toolTip(), "Show password")
            self.assertIs(dialog.password_visibility_action.parent(), dialog.password_input)
            self.assertEqual(dialog.first_channel_spin.value(), 1)
            dialog.first_channel_spin.plus_button.click()
            self.assertEqual(dialog.first_channel_spin.value(), 2)
            dialog.first_channel_spin.minus_button.click()
            self.assertEqual(dialog.first_channel_spin.value(), 1)
            self.assertFalse(dialog.first_channel_spin.minus_button.isEnabled())
            self.assertEqual(dialog.channel_count_spin.value(), 16)
            dialog.channel_count_spin.plus_button.click()
            self.assertEqual(dialog.channel_count_spin.value(), 17)
        finally:
            dialog.close()

    def test_edit_form_has_embedded_eye_checked_box_and_modern_actions(self):
        from PyQt6.QtWidgets import QToolButton, QLineEdit
        from camwall.onboarding import AddNVRDialog, NVRSetup
        dialog = AddNVRDialog(
            existing=NVRSetup(
                "example.invalid", "dahua", "operator", "demo-secret",
                1, 4, remember_password=True,
            )
        )
        dialog.show()
        self.app.processEvents()
        try:
            self.assertTrue(dialog.remember_checkbox.isChecked())
            self.assertFalse(dialog.password_visibility_action.icon().isNull())
            tools = dialog.password_input.findChildren(QToolButton)
            self.assertTrue(tools, "Password eye must be in the QLineEdit")
            self.assertTrue(any(tool.geometry().right() <= dialog.password_input.width()
                                for tool in tools))
            self.assertFalse(dialog.save_button.icon().isNull())
            from camwall.icons import vector_icon
            actual = dialog.save_button.icon().pixmap(18, 18).toImage()
            expected = vector_icon("save", "#061923", 18).pixmap(18, 18).toImage()
            self.assertEqual(actual, expected)
            self.assertFalse(dialog.cancel_button.icon().isNull())
            self.assertEqual(dialog.save_button.text(), "Save changes")
            self.assertEqual(dialog.cancel_button.text(), "Cancel")
            self.assertLess(dialog.cancel_button.geometry().x(),
                            dialog.save_button.geometry().x())
            dialog.password_visibility_action.trigger()
            self.assertEqual(dialog.password_input.echoMode(), QLineEdit.EchoMode.Normal)
            dialog.password_visibility_action.trigger()
            self.assertEqual(dialog.password_input.echoMode(), QLineEdit.EchoMode.Password)
        finally:
            dialog.close()

    def test_generic_channel_range(self):
        setup = NVRSetup("example.invalid", "dahua", "admin", "secret", 5, 4)
        validate_setup(setup)
        self.assertEqual([x.nvr_channel for x in setup.entries()], [5, 6, 7, 8])
        self.assertEqual(setup.entries()[0].nvr_group, "example.invalid")

    def test_reject_url_and_bad_channel_range(self):
        for host in ("http://example.invalid", "example.invalid:554",
                     "bad host", "a/../../test", ""):
            with self.subTest(host=host), self.assertRaises(ValueError):
                validate_setup(NVRSetup(host, "dahua", "admin", "", 1, 4))
        with self.assertRaises(ValueError):
            validate_setup(NVRSetup("example.invalid", "dahua", "admin", "", 255, 2))

    def test_profile_storage_never_contains_credentials(self):
        setup = NVRSetup("example.invalid", "dvrip", "administrator", "topsecret", 1, 16)
        save_profiles([setup], self.profile)
        saved = self.profile.read_text()
        self.assertNotIn("administrator", saved)
        self.assertNotIn("topsecret", saved)
        self.assertNotIn("username", saved)
        self.assertNotIn('"password":', saved)
        self.assertIn('"remember_password": false', saved)
        self.assertEqual(load_profiles(self.profile)[0].channel_count, 16)
        if os.name != "nt":
            self.assertEqual(self.profile.stat().st_mode & 0o777, 0o600)

    def test_window_add_restore_and_no_network_autoplay(self):
        window = CamWallWindow()
        try:
            self.assertEqual(window.camera_count, 0)
            self.assertFalse(window._active)
            setup = NVRSetup("example.invalid", "dahua", "admin", "secret", 3, 4)
            with patch("camwall.app.AddNVRDialog") as dialog_cls:
                dialog = dialog_cls.return_value
                dialog.exec.return_value = QDialog.DialogCode.Accepted
                dialog.get_setup.return_value = setup
                window.add_nvr()
            self.assertEqual(window.camera_count, 4)
            self.assertEqual(len(window._saved_nvrs), 1)
            self.assertEqual(window._nvr_logins["example.invalid"].password, "secret")
            self.assertFalse(window._active)
            window.stop_streams()
            window.close()

            restored = CamWallWindow()
            try:
                self.assertEqual(restored.camera_count, 4)
                self.assertEqual(restored._nvr_logins["example.invalid"].username, "")
                self.assertFalse(restored._active)
                restored.play_imported_page()
                self.assertEqual(len(restored._active), 0)
                self.assertIn("need login", restored.info_label.text())
            finally:
                restored.stop_streams()
                restored.close()
        finally:
            window.stop_streams()
            window.close()

    def test_play_uses_nvr_only_after_operator_action(self):
        window = CamWallWindow()
        try:
            setup = NVRSetup("nvr.example.invalid", "dahua", "admin", "secret", 1, 4)
            with patch("camwall.app.AddNVRDialog") as dialog_cls:
                dialog_cls.return_value.exec.return_value = QDialog.DialogCode.Accepted
                dialog_cls.return_value.get_setup.return_value = setup
                window.add_nvr()
            self.assertFalse(window._active)
            with patch.object(window, "_schedule") as schedule:
                window.play_imported_page()
            self.assertEqual(len(schedule.call_args.args[0]), 4)
            self.assertIn("nvr.example.invalid", schedule.call_args.args[0][0].direct.address)
            self.assertEqual(schedule.call_args.args[0][0].direct.protocol, "rtsp")
        finally:
            window.stop_streams()
            window.close()

    def test_remove_nvr_only_updates_local_profile(self):
        from PyQt6.QtWidgets import QMessageBox
        window = CamWallWindow()
        try:
            setup = NVRSetup("example.invalid", "dahua", "admin", "secret", 1, 2)
            with patch("camwall.app.AddNVRDialog") as dialog_cls:
                dialog_cls.return_value.exec.return_value = QDialog.DialogCode.Accepted
                dialog_cls.return_value.get_setup.return_value = setup
                window.add_nvr()
            window.tree.setCurrentItem(window.tree.topLevelItem(0))
            with patch("camwall.app.QMessageBox.question",
                       return_value=QMessageBox.StandardButton.Yes):
                window.remove_nvr()
            self.assertFalse(window._entries)
            self.assertFalse(load_profiles(self.profile))
            self.assertFalse(window._active)
        finally:
            window.stop_streams()
            window.close()

    def test_opt_in_password_saved_only_in_mock_vault_and_restored(self):
        store = {}
        setup = NVRSetup(
            "vault.example.invalid", "dahua", "operator", "vault-secret",
            2, 2, remember_password=True,
        )
        window = CamWallWindow()
        try:
            with patch("camwall.app.AddNVRDialog") as dialog_cls, patch(
                "camwall.app.credential_store.remember",
                side_effect=lambda host, user, password: store.__setitem__(
                    host, (user, password)
                ),
            ):
                dialog_cls.return_value.exec.return_value = QDialog.DialogCode.Accepted
                dialog_cls.return_value.get_setup.return_value = setup
                window.add_nvr()
            self.assertEqual(store[setup.host], ("operator", "vault-secret"))
            saved = self.profile.read_text()
            self.assertNotIn("vault-secret", saved)
            self.assertNotIn('"username":', saved)
            self.assertIn('"remember_password": true', saved)
            window.stop_streams()
            window.close()
            with patch(
                "camwall.app.credential_store.recall",
                side_effect=lambda host: store.get(host),
            ):
                reopened = CamWallWindow()
                try:
                    restored = reopened._nvr_logins[setup.host]
                    self.assertEqual(restored.username, "operator")
                    self.assertEqual(restored.password, "vault-secret")
                    self.assertFalse(reopened._active)
                finally:
                    reopened.stop_streams()
                    reopened.close()
        finally:
            window.stop_streams()
            window.close()

    def test_unavailable_vault_uses_session_only_and_never_saves_secret(self):
        from camwall.credential_store import CredentialUnavailable
        setup = NVRSetup(
            "locked.example.invalid", "dvrip", "operator", "temporary-secret",
            1, 1, remember_password=True,
        )
        window = CamWallWindow()
        try:
            with patch("camwall.app.AddNVRDialog") as dialog_cls, patch(
                "camwall.app.credential_store.remember",
                side_effect=CredentialUnavailable("Vault unavailable"),
            ), patch("camwall.app.QMessageBox.warning") as warning:
                dialog_cls.return_value.exec.return_value = QDialog.DialogCode.Accepted
                dialog_cls.return_value.get_setup.return_value = setup
                window.add_nvr()
            self.assertTrue(warning.called)
            self.assertFalse(window._saved_nvrs[0].remember_password)
            self.assertEqual(
                window._nvr_logins[setup.host].password, "temporary-secret"
            )
            self.assertNotIn("temporary-secret", self.profile.read_text())
            self.assertFalse(window._active)
        finally:
            window.stop_streams()
            window.close()

    def test_edit_can_change_host_channel_protocol_and_cleanup_vault(self):
        original = NVRSetup(
            "old.example.invalid", "dahua", "admin", "first-secret",
            1, 4, remember_password=True,
        )
        updated = NVRSetup(
            "new.example.invalid", "dvrip", "newuser", "second-secret",
            14, 2, remember_password=False,
        )
        window = CamWallWindow()
        try:
            window._rebuild_recorder_inventory(
                [original], {original.host: original.login()}
            )
            with patch("camwall.app.AddNVRDialog") as dialog_cls, patch(
                "camwall.app.credential_store.forget"
            ) as forget:
                dialog_cls.return_value.exec.return_value = QDialog.DialogCode.Accepted
                dialog_cls.return_value.get_setup.return_value = updated
                window.edit_nvr(original.host)
            forget.assert_called_once_with(original.host)
            self.assertEqual(window._saved_nvrs, [updated])
            self.assertEqual(window._entries[0].nvr_channel, 14)
            self.assertEqual(window._entries[1].nvr_channel, 15)
            self.assertNotIn(original.host, window._nvr_logins)
            self.assertEqual(
                window._nvr_logins[updated.host].password, "second-secret"
            )
            self.assertFalse(window._active)
        finally:
            window.stop_streams()
            window.close()

    def test_no_legacy_button_or_demo_controls_by_default(self):
        with patch.dict(os.environ, {"CAMWALL_DEV_MODE": "0"}):
            window = CamWallWindow()
            try:
                labels = [b.text() for b in window.findChildren(
                    __import__("PyQt6.QtWidgets", fromlist=["QPushButton"]).QPushButton
                )]
                self.assertIn("Add NVR", labels)
                self.assertNotIn("Load internal inventory", labels)
                self.assertNotIn("Import CCTV Excel", labels)
                self.assertFalse(window.slots_spin.isVisible())
            finally:
                window.stop_streams()
                window.close()


if __name__ == "__main__":
    unittest.main()
