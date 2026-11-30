"""Safe opt-in startup only; all stream operations are mocked, no NVR traffic."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication
from camwall.app import CamWallWindow
from camwall.onboarding import NVRSetup
from camwall.ui_preferences import (
    load_auto_connect_preference, load_grid_preference, load_verified_hosts,
    save_auto_connect_preference, save_grid_preference, save_verified_hosts,
    load_verified_channels, save_verified_channels,
)


class SafeAutoStartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "preferences.json"
        layout_patch = patch("camwall.layout_store.layout_path", return_value=Path(self.temp.name) / "layouts.json")
        layout_patch.start()
        self.addCleanup(layout_patch.stop)
        path_patch = patch("camwall.ui_preferences.preferences_path", return_value=self.path)
        path_patch.start()
        self.addCleanup(path_patch.stop)
        self.profiles = [
            NVRSetup("recorder-one.invalid", "dvrip", "", "", 1, 3, True),
            NVRSetup("recorder-two.invalid", "dahua", "", "", 1, 2, True),
        ]
        self.nvr_patch = patch("camwall.app.load_profiles", return_value=self.profiles)
        self.nvr_patch.start()
        self.addCleanup(self.nvr_patch.stop)

    def _window(self):
        with patch("camwall.app.credential_store.recall",
                   return_value=("admin", "synthetic-secret")):
            return CamWallWindow()

    def test_auto_start_disabled_by_default_even_with_verified_hosts(self):
        save_verified_hosts({self.profiles[0].host})
        save_verified_channels({self.profiles[0].host: [1]})
        window = self._window()
        try:
            with patch.object(window, "_launch") as launch:
                self.app.processEvents()
            launch.assert_not_called()
            self.assertFalse(window.startup_toggle.isChecked())
            self.assertFalse(window._auto_session)
        finally:
            window.close()

    def test_grid_preference_does_not_discard_autostart_consent(self):
        save_auto_connect_preference(True)
        save_verified_hosts({"recorder-one.invalid"})
        save_grid_preference(9)
        self.assertTrue(load_auto_connect_preference())
        self.assertEqual(load_verified_hosts(), {"recorder-one.invalid"})
        self.assertEqual(load_grid_preference(), 9)

    def test_startup_requires_vault_password_and_verified_live_frame(self):
        save_auto_connect_preference(True)
        save_verified_hosts({self.profiles[0].host, self.profiles[1].host})
        with patch("camwall.app.credential_store.recall", return_value=None):
            window = CamWallWindow()
        try:
            with patch.object(window, "_launch") as launch:
                self.app.processEvents()
            launch.assert_not_called()
            self.assertFalse(window._auto_session)
        finally:
            window.close()

    def test_first_frame_gates_channels_and_cross_recorder_probe(self):
        save_auto_connect_preference(True)
        save_verified_hosts({p.host for p in self.profiles})
        save_verified_channels({p.host: [1] for p in self.profiles})
        window = self._window()
        launched = []
        try:
            with patch.object(
                window, "_launch",
                side_effect=lambda slot, src, phase: launched.append((slot, phase)),
            ):
                self.app.processEvents()
                self.assertEqual(launched, [(0, "NVR")])
                self.assertEqual(window._auto_wait_host, self.profiles[0].host)
                self.assertEqual(len(window._auto_queued[self.profiles[0].host]), 2)
                window._auto_first_frame(0)
                self.assertEqual(launched, [(0, "NVR"), (3, "NVR")])
                self.assertEqual(window._auto_wait_host, self.profiles[1].host)
                window._auto_first_frame(3)
                self.assertEqual(launched[2][0], 1)
                window._advance_auto_start()
                self.assertEqual([slot for slot, _ in launched], [0, 3, 1, 2])
                window._advance_auto_start()
                self.assertEqual([slot for slot, _ in launched], [0, 3, 1, 2, 4])
                self.assertTrue(window._auto_session)
                for slot in (1, 2, 4):
                    window._auto_first_frame(slot)
                self.assertFalse(window._auto_session)
        finally:
            window.close()

    def test_auth_failure_blocks_remaining_channels_on_recorder(self):
        save_auto_connect_preference(True)
        save_verified_hosts({p.host for p in self.profiles})
        save_verified_channels({p.host: [1] for p in self.profiles})
        window = self._window()
        launched = []
        try:
            with patch.object(window, "_launch",
                              side_effect=lambda slot, src, phase: launched.append(slot)):
                self.app.processEvents()
                self.assertEqual(launched, [0])
                window._auto_failed_host(self.profiles[0].host, "UNAUTHORIZED")
                self.assertEqual(launched, [0, 3])
                self.assertNotIn(self.profiles[0].host, window._auto_queued)
                self.assertNotIn(self.profiles[0].host, [h for h, _ in window._auto_ready])
                self.assertEqual(window._auto_wait_host, self.profiles[1].host)
        finally:
            window.close()

    def test_transient_probe_failure_tries_another_verified_channel(self):
        save_auto_connect_preference(True)
        save_verified_hosts({self.profiles[0].host})
        save_verified_channels({self.profiles[0].host: [1, 2]})
        window = self._window()
        launched = []
        try:
            with patch.object(window, "_launch",
                              side_effect=lambda slot, *_: launched.append(slot)), (
                 patch("camwall.app.time.monotonic", return_value=100.0)
            ):
                self.app.processEvents()
                self.assertEqual(launched, [1])  # newest working CH02 first
                window._auto_failed_probe(1, "NVR PACKET READ FAILED")
                self.assertEqual(launched, [1])
                self.assertTrue(window._auto_session)
                self.assertEqual(window._auto_probe_queue[0][1].slot, 0)
                with patch("camwall.app.time.monotonic", return_value=101.0):
                    window._advance_auto_start()
                self.assertEqual(launched, [1])
                with patch("camwall.app.time.monotonic", return_value=103.0):
                    window._advance_auto_start()
                self.assertEqual(launched, [1, 0])
                window._auto_first_frame(0)
                self.assertNotIn(self.profiles[0].host, window._auto_probe_alternates)
                self.assertEqual(window._auto_wait_host, None)
                self.assertIn(1, [a.slot for _, a in window._auto_ready])
        finally:
            window.close()

    def test_bounded_transient_probe_failure_then_stop_single_host(self):
        save_auto_connect_preference(True)
        save_verified_hosts({p.host for p in self.profiles})
        save_verified_channels({p.host: [1] for p in self.profiles})
        window = self._window()
        launched = []
        try:
            with patch.object(window, "_launch",
                              side_effect=lambda slot, *_: launched.append(slot)), (
                 patch("camwall.app.time.monotonic", return_value=100.0)
            ):
                self.app.processEvents()
                window._auto_failed_probe(0, "DECODER FAILED")
                # A different recorder can begin while first one cools down.
                self.assertEqual(launched, [0, 3])
                window._auto_first_frame(3)
                with patch("camwall.app.time.monotonic", return_value=103.0):
                    window._advance_auto_start()
                self.assertEqual(launched.count(0), 2)
                window._auto_failed_probe(0, "NVR PACKET READ FAILED")
                with patch("camwall.app.time.monotonic", return_value=109.0):
                    window._advance_auto_start()
                self.assertEqual(launched.count(0), 3)
                window._auto_failed_probe(0, "DECODER FAILED")
                self.assertNotIn(self.profiles[0].host, window._auto_probe_alternates)
                self.assertEqual(launched.count(0), 3)
                self.assertIn(self.profiles[1].host, window._trusted_startup_hosts)
        finally:
            window.close()

    def test_explicit_auth_rejection_does_not_retry_even_verified_probe(self):
        save_auto_connect_preference(True)
        save_verified_hosts({self.profiles[0].host})
        save_verified_channels({self.profiles[0].host: [1, 2]})
        window = self._window()
        launched = []
        try:
            with patch.object(window, "_launch",
                              side_effect=lambda slot, *_: launched.append(slot)):
                self.app.processEvents()
                worker = Mock()
                window._active[1] = worker
                window._status_arrived(worker, 1, "LOGIN REJECTED")
                self.assertEqual(launched, [1])
                self.assertFalse(window._auto_probe_queue)
                self.assertNotIn(self.profiles[0].host, window._auto_probe_alternates)
                window._active.clear()
                window._retiring.clear()
        finally:
            window.close()

    def test_finished_worker_routes_transient_probe_to_bounded_recovery(self):
        save_auto_connect_preference(True)
        save_verified_hosts({self.profiles[0].host})
        save_verified_channels({self.profiles[0].host: [1, 2]})
        window = self._window()
        launched = []
        try:
            with patch.object(window, "_launch",
                              side_effect=lambda slot, *_: launched.append(slot)), (
                 patch("camwall.app.time.monotonic", return_value=100.0)
            ):
                self.app.processEvents()
                worker = Mock()
                worker.camera_index = 1
                window._active[1] = worker
                window._last_status[1] = "NVR PACKET READ FAILED"
                window._retry_targets[1] = (window._nvr_for(window._entries[1]), "NVR")
                window._worker_finished(worker)
                self.assertEqual(launched, [1])
                self.assertTrue(window._auto_session)
                self.assertEqual(window._auto_probe_queue[0][1].slot, 0)
                self.assertNotIn(1, window._active)
                self.assertNotIn(1, window._retry_targets)
                self.assertIn("QUEUED", window._visible_tiles[1].state_label.text())
                self.assertIn("RETRY", window._visible_tiles[0].state_label.text())
                with patch("camwall.app.time.monotonic", return_value=103.0):
                    window._advance_auto_start()
                self.assertEqual(launched, [1, 0])
        finally:
            window.close()

    def test_stop_cancels_all_delayed_startup_retries(self):
        save_auto_connect_preference(True)
        save_verified_hosts({self.profiles[0].host})
        save_verified_channels({self.profiles[0].host: [1]})
        window = self._window()
        launched = []
        try:
            with patch.object(window, "_launch",
                              side_effect=lambda slot, *_: launched.append(slot)), (
                 patch("camwall.app.time.monotonic", return_value=100.0)
            ):
                self.app.processEvents()
                window._auto_failed_probe(0, "DECODER FAILED")
                self.assertTrue(window._auto_probe_queue)
                window.stop_streams()
                self.assertFalse(window._auto_session)
                self.assertFalse(window._auto_probe_queue)
                self.assertFalse(window._auto_probe_due)
                self.assertFalse(window._auto_channel_due)
                self.assertFalse(window._auto_launch_timer.isActive())
                with patch("camwall.app.time.monotonic", return_value=999.0):
                    window._advance_auto_start()
                self.assertEqual(launched, [0])
        finally:
            window.close()

    def test_secondary_failure_retries_with_delay_and_keeps_other_channels(self):
        save_auto_connect_preference(True)
        save_verified_hosts({self.profiles[0].host})
        save_verified_channels({self.profiles[0].host: [2]})
        window = self._window()
        launched = []
        try:
            with patch.object(window, "_launch",
                              side_effect=lambda slot, *_: launched.append(slot)), (
                 patch("camwall.app.time.monotonic", return_value=100.0)
            ):
                self.app.processEvents()
                window._auto_first_frame(1)
                window._advance_auto_start()
                self.assertIn(0, launched)
                # A real _launch() keeps the stream target for recovery.
                source = window._nvr_for(window._entries[0])
                window._retry_targets[0] = (source, "NVR")
                window._auto_failed_channel(0, "DECODER FAILED")
                self.assertEqual(launched.count(0), 1)
                self.assertIn(0, window._auto_channel_due)
                self.assertIn(self.profiles[0].host, window._trusted_startup_hosts)
                with patch("camwall.app.time.monotonic", return_value=103.0):
                    window._advance_auto_start()
                self.assertEqual(launched.count(0), 2)
                window._auto_first_frame(0)
                self.assertNotIn(0, window._auto_channel_due)
                self.assertNotIn(0, window._auto_channel_attempts)
        finally:
            window.close()

    def test_startup_uses_last_known_working_channel_not_first(self):
        save_auto_connect_preference(True)
        save_verified_hosts({self.profiles[0].host})
        save_verified_channels({self.profiles[0].host: [2]})
        window = self._window()
        launched = []
        try:
            with patch.object(window, "_launch", side_effect=lambda slot, *_: launched.append(slot)):
                self.app.processEvents()
            self.assertEqual(launched, [1])  # CH02 is slot 1
            self.assertEqual(window._auto_wait_slot, 1)
            self.assertNotIn(1, [item.slot for item in window._auto_queued[self.profiles[0].host]])
        finally:
            window.close()

    def test_old_verified_hosts_without_channel_do_not_guess_first_channel(self):
        save_auto_connect_preference(True)
        save_verified_hosts({self.profiles[0].host})
        window = self._window()
        try:
            with patch.object(window, "_launch") as launch:
                self.app.processEvents()
            launch.assert_not_called()
            self.assertFalse(window._auto_session)
        finally:
            window.close()

    def test_changing_grid_retains_working_channel_preferences(self):
        save_verified_channels({self.profiles[0].host: [1, 2]})
        save_grid_preference(16)
        self.assertEqual(load_verified_channels(), {self.profiles[0].host: [1, 2]})

    def test_bad_secondary_channel_keeps_first_successful_camera(self):
        save_auto_connect_preference(True)
        save_verified_hosts({self.profiles[0].host})
        save_verified_channels({self.profiles[0].host: [2]})
        window = self._window()
        try:
            with patch.object(window, "_launch"):
                self.app.processEvents()
                self.assertEqual(window._auto_wait_slot, 1)
                window._auto_first_frame(1)
                self.assertTrue(window._auto_session)
                window._advance_auto_start()
                self.assertIn(0, window._auto_inflight)
                # A dead camera must not kill the proven working CH02.
                window._auto_failed_channel(0, "NVR PACKET READ FAILED")
                self.assertNotIn(0, window._auto_inflight)
                self.assertIn(self.profiles[0].host, window._trusted_startup_hosts)
                self.assertFalse(window._auto_probe_queue)
        finally:
            window.close()

    def test_manual_decoded_video_records_actual_channel_for_next_launch(self):
        from PyQt6.QtGui import QImage, QColor
        from unittest.mock import Mock
        window = self._window()
        try:
            window._playing_profiles = True
            frame = QImage(8, 8, QImage.Format.Format_RGB32)
            frame.fill(QColor("#b8c8d8"))
            fake_worker = Mock()
            fake_worker.take_latest_frame.side_effect = [frame, None]
            window._active = {1: fake_worker}
            window._phases = {1: "NVR"}
            window._drain_frames()
            window._flush_verification()
            self.assertIn(2, load_verified_channels()[self.profiles[0].host])
            self.assertIn(self.profiles[0].host, load_verified_hosts())
            window._drain_frames()
            self.assertEqual(load_verified_channels()[self.profiles[0].host], [2])
            window._active.clear()
        finally:
            window.close()

    def test_disabling_startup_persists_and_cancels_pending(self):
        save_auto_connect_preference(True)
        save_verified_hosts({self.profiles[0].host})
        save_verified_channels({self.profiles[0].host: [1]})
        window = self._window()
        try:
            with patch.object(window, "_launch"):
                self.app.processEvents()
            self.assertTrue(window._auto_session)
            window.startup_toggle.setChecked(False)
            self.assertFalse(load_auto_connect_preference())
            self.assertFalse(window._auto_session)
            self.assertFalse(window._auto_launch_timer.isActive())
        finally:
            window.close()


if __name__ == "__main__":
    unittest.main()
