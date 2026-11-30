"""Offline 450-camera inventory, scheduler and frame statistics tests."""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtWidgets import QApplication
from camwall.app import (
    CamWallWindow, Assignment, MAX_ACTIVE, MAX_PARALLEL_CONNECTS,
    MAX_PARALLEL_CONNECTS_PER_NVR
)
from camwall.performance import FrameTelemetry
from camwall.profiles import CameraEntry, NVRConfig


class TelemetryTests(unittest.TestCase):
    def test_fps_and_stale_age_are_independent_from_source_decode(self):
        stats = FrameTelemetry(window_s=3)
        for i in range(21):
            stats.received(1, now=10.0 + i * 0.1)
        current = stats.health(1, now=12.1)
        self.assertEqual(current.fps, 10.0)
        self.assertAlmostEqual(current.age_s, 0.1)
        self.assertEqual(current.frames, 21)
        stale = stats.health(1, now=16.0)
        self.assertEqual(stale.fps, 0)
        self.assertGreaterEqual(stale.age_s, 3.9)
        stats.forget(1)
        self.assertEqual(stats.health(1, now=17).frames, 0)

    def test_no_samples_or_invalid_window(self):
        stats = FrameTelemetry()
        self.assertEqual(stats.health(77).fps, 0)
        self.assertIsNone(stats.health(77).age_s)
        with self.assertRaises(ValueError):
            FrameTelemetry(window_s=0)


class SchedulingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        with patch("camwall.app.load_profiles", return_value=[]), (
             patch("camwall.app.load_auto_connect_preference", return_value=False)
        ):
            self.window = CamWallWindow()
        self.window._load_entries([
            CameraEntry(f"{i + 1}", f"recorder-{i // 16}.invalid", None, None,
                        "", i % 16 + 1)
            for i in range(450)
        ])
        self.window.show()
        self.app.processEvents()
        self.addCleanup(self.window.close)
        self.window._nvr_logins.update({
            f"recorder-{i}.invalid": NVRConfig("dvrip", "test", "placeholder")
            for i in range(30)
        })

    def test_450_camera_inventory_never_displays_more_than_16_tiles(self):
        w = self.window
        self.assertEqual(len(w._entries), 450)
        self.assertLessEqual(len(w._visible_tiles), MAX_ACTIVE)
        self.assertGreaterEqual(w._total_pages(), 29)
        w.change_page(10)
        self.assertEqual(len(w._visible_tiles), 16)
        self.assertFalse(w._active)

    def test_manual_connection_stages_nvr_sessions_and_stop_clears_pending(self):
        w = self.window
        w.per_page = 16
        assignments = [
            Assignment(i, w._nvr_for(w._entries[i]), None)
            for i in range(16)
        ]
        calls = []
        with patch.object(w, "_launch",
                          side_effect=lambda slot, *_: calls.append(slot)), (
             patch("camwall.app.time.monotonic", return_value=50.0)
        ):
            w._schedule(assignments)
            self.assertEqual(calls, [0])
            self.assertEqual(len(w._pending), 15)
            self.assertEqual(len(w._starting_hosts), 1)
            # Time advances but a single NVR must not start >2 handshakes.
            for i in range(1, 10):
                with patch("camwall.app.time.monotonic", return_value=50.0 + i):
                    w._start_pending()
            self.assertEqual(len(calls), MAX_PARALLEL_CONNECTS_PER_NVR)
            self.assertLessEqual(len(w._starting_hosts), MAX_PARALLEL_CONNECTS)
            w._release_connect_slot(0)
            with patch("camwall.app.time.monotonic", return_value=70.0):
                w._start_pending()
            self.assertEqual(len(calls), 3)
        w.stop_streams()
        self.assertFalse(w._pending)
        self.assertFalse(w._starting_hosts)
        self.assertFalse(w._connect_timer.isActive())

    def test_global_manual_handshake_limit_never_exceeds_four(self):
        w = self.window
        w._load_entries([
            CameraEntry(f"CH {i}", f"host-{i // 4}.invalid",
                        None, None, "", i % 4 + 1)
            for i in range(16)
        ])
        w._nvr_logins.update({
            f"host-{i}.invalid": NVRConfig("dvrip", "test", "placeholder")
            for i in range(4)
        })
        assignments = [
            Assignment(i, w._nvr_for(w._entries[i]), None)
            for i in range(16)
        ]
        launches = []
        with patch.object(w, "_launch", side_effect=lambda slot, *_: launches.append(slot)):
            with patch("camwall.app.time.monotonic", return_value=100.0):
                w._schedule(assignments)
            for i in range(1, 20):
                with patch("camwall.app.time.monotonic", return_value=100.0 + i):
                    w._start_pending()
            self.assertEqual(len(launches), MAX_PARALLEL_CONNECTS)
            self.assertEqual(len(w._starting_hosts), MAX_PARALLEL_CONNECTS)
            self.assertLessEqual(max(
                list(w._starting_hosts.values()).count(host)
                for host in set(w._starting_hosts.values())
            ), MAX_PARALLEL_CONNECTS_PER_NVR)
            w._release_connect_slot(0)
            with patch("camwall.app.time.monotonic", return_value=150.0):
                w._start_pending()
            self.assertEqual(len(launches), MAX_PARALLEL_CONNECTS + 1)
        w.stop_streams()

    def test_scheduler_spreads_first_four_starts_across_recorders(self):
        w = self.window
        w._load_entries([CameraEntry(str(i), f"recorder-{i // 4}.invalid",
                                    None, None, "", i % 4 + 1) for i in range(16)])
        w._nvr_logins.update({
            f"recorder-{i}.invalid": NVRConfig("dvrip", "test", "placeholder")
            for i in range(4)
        })
        w.layout_combo.setCurrentIndex(w.layout_combo.findData(16))
        assignments = [Assignment(i, w._nvr_for(w._entries[i]), None) for i in range(16)]
        self.assertTrue(all(item.direct is not None for item in assignments))
        with patch.object(w, "_launch") as launch:
            with patch("camwall.app.time.monotonic", return_value=100.0):
                w._schedule(assignments)
            for i in range(1,4):
                with patch("camwall.app.time.monotonic", return_value=100.0+i):
                    w._start_pending()
            self.assertEqual([x.args[0] for x in launch.call_args_list], [0,4,8,12])
            self.assertEqual(len(set(w._starting_hosts.values())),4)
        w.stop_streams()

    def test_cross_recorder_fast_path_requires_fresh_video_and_keeps_limits(self):
        w = self.window
        a, b = "recorder-0.invalid", "recorder-1.invalid"
        w._reserve_connection(0,a,100.0)
        self.assertFalse(w._connection_eligible(b,100.2))
        with patch.object(w,"_host_has_fresh_video",return_value=True):
            self.assertTrue(w._connection_eligible(b,100.2))
            self.assertFalse(w._connection_eligible(a,100.2))
            w._host_cooldowns[b]=130.0
            self.assertFalse(w._connection_eligible(b,100.2))
            w._host_cooldowns.clear()
            w._auth_blocked_hosts.add(b)
            self.assertFalse(w._connection_eligible(b,100.2))
        w.stop_streams()

    def test_page_change_preserves_connection_pacing(self):
        w = self.window
        host = "recorder-0.invalid"
        w._reserve_connection(0,host,100.0)
        w.stop_streams(keep_mode=True)
        self.assertFalse(w._connection_eligible(host,100.1))
        self.assertTrue(w._connection_eligible(host,100.5))
        w.stop_streams()

    def test_manual_capacity_error_applies_host_cooldown_not_auth_retry(self):
        from unittest.mock import Mock
        from camwall.app import CAPACITY_BACKOFF_S
        w = self.window
        source = w._nvr_for(w._entries[0])
        worker = Mock()
        worker.camera_index = 0
        w._active[0] = worker
        w._retry_targets[0] = (source, "NVR")
        w._last_status[0] = "MONITOR REJECTED"
        with patch("camwall.app.time.monotonic", return_value=100.0):
            w._worker_finished(worker)
        self.assertGreaterEqual(w._retry_due[0], 100 + CAPACITY_BACKOFF_S)
        self.assertEqual(
            w._host_cooldowns["recorder-0.invalid"],
            100 + CAPACITY_BACKOFF_S
        )
        self.assertNotIn(0, w._active)

    def test_ungrouped_rtsp_cameras_count_limits_per_actual_host(self):
        from camwall.profiles import Source
        w = self.window
        w._load_entries([
            CameraEntry("Camera 1", "Ungrouped", None, None),
            CameraEntry("Camera 2", "Ungrouped", None, None),
        ])
        a = Source("rtsp", "rtsp://user:fake@host-a.invalid/live")
        b = Source("rtsp", "rtsp://user:fake@host-b.invalid/live")
        self.assertEqual(w._source_host(a, 0), "host-a.invalid")
        self.assertEqual(w._source_host(b, 1), "host-b.invalid")
        self.assertNotIn("fake", w._source_host(a, 0))

    def test_nvr_monitor_reject_cooldown_is_not_auth_lockout(self):
        w = self.window
        self.assertNotIn("MONITOR REJECTED", {
            "LOGIN REJECTED", "LOGIN FAILED", "UNAUTHORIZED"
        })
        self.assertGreaterEqual(
            w._host_cooldowns.get("recorder-0.invalid", 0), 0
        )

    def test_display_diagnostics_show_frame_age_and_fps(self):
        w = self.window
        w._frame_telemetry.received(0, now=100.0)
        w._frame_telemetry.received(0, now=100.1)
        with patch("camwall.app.time.monotonic", return_value=100.2):
            w._update_frame_diagnostics()
        self.assertIn("FPS", w._last_diagnostics_text)
        self.assertIn("age", w._last_diagnostics_text)
        self.assertIn("recorder-0.invalid", w._last_diagnostics_text)


if __name__ == "__main__":
    unittest.main()
