"""Startup is always safe and non-connecting; grid preferences are local only."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication
from camwall.app import CamWallWindow
from camwall.onboarding import NVRSetup
from camwall.ui_preferences import load_grid_preference, save_grid_preference


class StartupPreferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.preferences = Path(self.tmp.name) / "viewer-preferences.json"
        layout_patch = patch("camwall.layout_store.layout_path", return_value=Path(self.tmp.name) / "layouts.json")
        layout_patch.start()
        self.addCleanup(layout_patch.stop)
        self.preferences_path_patch = patch(
            "camwall.ui_preferences.preferences_path",
            return_value=self.preferences
        )
        self.preferences_path_patch.start()
        self.addCleanup(self.preferences_path_patch.stop)

    def test_layout_preferences_round_trip_without_secrets(self):
        self.assertIsNone(load_grid_preference())
        for value in (None, 1, 4, 9, 16):
            save_grid_preference(value)
            self.assertEqual(load_grid_preference(), value)
        stored = self.preferences.read_text(encoding="utf-8")
        self.assertEqual(
            set(json.loads(stored)),
            {"version", "grid", "auto_connect", "verified_hosts", "verified_channels"},
        )
        self.assertEqual(json.loads(stored)["verified_hosts"], [])
        self.assertNotIn("password", stored)
        if os.name != "nt":
            self.assertEqual(self.preferences.stat().st_mode & 0o777, 0o600)

    def test_sidebar_preferences_survive_other_preference_updates(self):
        from camwall.ui_preferences import load_sidebar_preference, save_sidebar_preference
        save_sidebar_preference(True,False,42)
        save_grid_preference(9)
        self.assertEqual(load_sidebar_preference(),(True,False,42))
        self.assertEqual(load_grid_preference(),9)

    def test_sidebar_details_restore_on_reopen(self):
        from camwall.ui_preferences import save_sidebar_preference, load_sidebar_details
        from camwall.profiles import CameraEntry
        save_sidebar_preference(False,True,42,width=320,rail_collapsed=False,
                                preset_search_open=True,collapsed_hosts={"alpha.invalid"})
        with patch("camwall.app.load_profiles",return_value=[]):
            w = CamWallWindow()
            w.show()
            self.app.processEvents()
            self.assertTrue(w.preset_search_box.isVisible())
            self.assertEqual(w.preset_search_box.text(),"")
            self.assertTrue(w.cameras_section_body.isHidden())
            w.set_sidebar_section_collapsed("cameras",False)
            w._load_entries([CameraEntry("A","alpha.invalid",None,None,"",1),
                             CameraEntry("B","bravo.invalid",None,None,"",1)])
            self.app.processEvents()
            self.assertFalse(w.tree.topLevelItem(0).isExpanded())
            self.assertTrue(w.tree.topLevelItem(1).isExpanded())
            w.tree.topLevelItem(1).setExpanded(False)
            w.preset_search_box.setText("temporary")
            w.close()
            self.app.processEvents()
            details = load_sidebar_details()
            self.assertTrue(details["preset_search_open"])
            self.assertEqual(set(details["collapsed_hosts"]),{"alpha.invalid","bravo.invalid"})
            self.assertNotIn("temporary",self.preferences.read_text())
            w = CamWallWindow()
            w.show()
            self.app.processEvents()
            self.assertTrue(w.preset_search_box.isVisible())
            self.assertEqual(w.preset_search_box.text(),"")
            self.assertFalse(w.cameras_section_body.isHidden())
            w.close()

    def test_invalid_preferences_fall_back_to_auto(self):
        for document in ('not json', '{"version":1,"grid":25}',
                         '{"version":1,"grid":true}',
                         '{"version":1,"grid":"16"}',
                         '{"version":2,"grid":16}',
                         '{"version":1,"grid":16,"password":"bad"}'):
            with self.subTest(document=document):
                self.preferences.write_text(document, encoding="utf-8")
                self.assertIsNone(load_grid_preference())
        with self.assertRaises(ValueError):
            save_grid_preference(25)

    def test_first_launch_empty_and_saved_nvr_both_open_monitor(self):
        scenarios = ([], [
            NVRSetup("nvr.example.invalid", "dahua", "admin", "", 1, 16, False)
        ])
        for profiles in scenarios:
            with self.subTest(recorder_count=len(profiles)), (
                patch("camwall.app.load_profiles", return_value=profiles)
            ), patch("camwall.app.credential_store.recall") as recall:
                window = CamWallWindow()
                try:
                    self.assertIs(window.views.currentWidget(), window.monitor_view)
                    self.assertTrue(window.monitor_tab.isChecked())
                    self.assertFalse(window.devices_tab.isChecked())
                    self.assertEqual(window.camera_count, len(profiles) * 16)
                    self.assertFalse(window._active)
                    self.assertFalse(window._pending)
                    self.assertFalse(window._playing_profiles)
                    self.assertFalse(window.rotate_button.isChecked())
                    self.assertEqual(window.rotate_interval_combo.currentData(), 5)
                    if profiles:
                        self.assertIn("need login", window.info_label.text())
                    else:
                        self.assertEqual(
                            window.grid.itemAt(0).widget().objectName(), "emptyState"
                        )
                    recall.assert_not_called()
                finally:
                    window.close()

    def test_remembers_manual_grid_after_reopening_with_recorder(self):
        profiles = [
            NVRSetup("nvr.example.invalid", "dahua", "admin", "", 1, 16, False)
        ]
        with patch("camwall.app.load_profiles", return_value=profiles):
            window = CamWallWindow()
            window.layout_combo.setCurrentIndex(2)  # 3x3
            self.assertEqual(window.per_page, 9)
            self.assertEqual(load_grid_preference(), 9)
            window.close()

            reopened = CamWallWindow()
            try:
                self.assertEqual(reopened.layout_combo.currentData(), 9)
                self.assertEqual(reopened.per_page, 9)
                self.assertEqual(reopened._total_pages(), 2)
                self.assertIs(reopened.views.currentWidget(), reopened.monitor_view)
                self.assertFalse(reopened._active)
                self.assertFalse(reopened._playing_profiles)
                self.assertEqual(reopened.rotate_interval_combo.currentData(), 5)
            finally:
                reopened.close()

    def test_restores_vault_profile_without_automatic_connection(self):
        saved = NVRSetup(
            "nvr.example.invalid", "dahua", "admin", "", 1, 4, True
        )
        with patch("camwall.app.load_profiles", return_value=[saved]), (
            patch("camwall.app.credential_store.recall", return_value=("admin", "fake"))
        ), patch("camwall.app.VideoWorker") as worker:
            window = CamWallWindow()
            try:
                self.assertEqual(window._nvr_logins[saved.host].username, "admin")
                self.assertIs(window.views.currentWidget(), window.monitor_view)
                self.assertFalse(window._active)
                self.assertFalse(window._playing_profiles)
                self.assertEqual(window.info_label.text(), "")
                worker.assert_not_called()
            finally:
                window.close()


    def test_session_round_trip_preserves_other_preferences(self):
        from camwall.ui_preferences import save_last_session, load_last_session
        save_grid_preference(9)
        save_last_session("preset-id", 2, True)
        save_grid_preference(16)
        self.assertEqual(load_grid_preference(), 16)
        self.assertEqual(load_last_session(), {"view_id":"preset-id","page":2,"rotate":True})
        with self.assertRaises(ValueError):
            save_last_session(None, -1, False)

    def test_restore_named_preset_page_rotation_and_deleted_fallback(self):
        from camwall.layout_store import LayoutLibrary, save_layouts
        from camwall.ui_preferences import save_last_session
        lib = LayoutLibrary()
        view = lib.new_view("Preset 2", 4)
        view.pages.append([None]*4)
        save_layouts(lib)
        profiles = [NVRSetup("test.invalid", "dahua", "", "", 1, 16, False)]
        with patch("camwall.app.load_profiles", return_value=profiles), patch("camwall.app.load_auto_connect_preference", return_value=False):
            w = CamWallWindow()
            w._set_custom_view(view.id)
            w.change_page(1)
            w.rotate_button.setChecked(True)
            w.close()
            w = CamWallWindow()
            try:
                self.assertEqual(w._custom_view_id, view.id)
                self.assertEqual(w.page, 1)
                self.assertEqual(w.per_page, 4)
                self.assertTrue(w.rotate_button.isChecked())
                self.assertFalse(w._active)
            finally:
                w.close()
            lib.remove(view.id)
            save_layouts(lib)
            w = CamWallWindow()
            try:
                self.assertIsNone(w._custom_view_id)
                self.assertEqual(w.page, 0)
            finally:
                w.close()

    def test_explicit_startup_wins_over_last_session(self):
        from camwall.layout_store import LayoutLibrary, save_layouts
        from camwall.ui_preferences import save_last_session
        lib = LayoutLibrary()
        a = lib.new_view("A", 4)
        b = lib.new_view("B", 9)
        lib.startup_id = a.id
        save_layouts(lib)
        save_last_session(b.id, 2, False)
        with patch("camwall.app.load_profiles", return_value=[]):
            w = CamWallWindow()
            try:
                self.assertEqual(w._custom_view_id, a.id)
                self.assertEqual(w.page, 0)
            finally:
                w.close()

if __name__ == "__main__":
    unittest.main()
