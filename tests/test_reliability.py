"""Live-wall retry/health policy tests. Synthetic workers only; no network I/O."""
import os
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication

from camwall.app import Assignment, CamWallWindow, STALL_SECONDS
from camwall.profiles import CameraEntry, NVRConfig, Source


class StubWorker(QThread):
    status_changed = pyqtSignal(int, str)
    launched = []

    def __init__(self, camera_index, source=None, **_quality):
        super().__init__()
        self.camera_index = camera_index
        self.last_frame_at = 0.0
        self._next_frame = None
        self.stopped = False
        self.launched.append(self)

    def start(self):
        # No background thread and no camera/NVR connection.
        pass

    def request_stop(self):
        self.stopped = True

    def take_latest_frame(self):
        result, self._next_frame = self._next_frame, None
        return result


class ReliabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication([])

    def setUp(self):
        StubWorker.launched = []
        self.grid_patch = patch("camwall.app.load_grid_preference", return_value=None)
        self.grid_save_patch = patch("camwall.app.save_grid_preference")
        self.grid_patch.start()
        self.grid_save_patch.start()
        self.addCleanup(self.grid_save_patch.stop)
        self.addCleanup(self.grid_patch.stop)
        self.window = CamWallWindow()
        self.window._load_entries([
            CameraEntry("Test camera", "example.invalid", None, None, "Test area", 1),
        ])
        self.window.show()
        self.patch_worker = patch("camwall.app.VideoWorker", StubWorker)
        self.patch_worker.start()
        self.window._schedule([Assignment(0, Source("demo", ""), None)])

    def tearDown(self):
        self.window.stop_streams()
        self.window.close()
        self.patch_worker.stop()
        self.qt_app.processEvents()

    def test_retry_is_bounded_and_delayed(self):
        self.assertEqual(len(StubWorker.launched), 1)
        for attempt in range(3):
            worker = self.window._active[0]
            self.window._worker_finished(worker)
            self.assertEqual(self.window._retry_attempts[0], attempt + 1)
            self.assertIn("RETRY", self.window._visible_tiles[0].label.text())
            self.window._retry_due[0] = 0.0
            self.window._check_stalls()
            self.assertEqual(len(StubWorker.launched), attempt + 2)
        self.window._worker_finished(self.window._active[0])
        self.assertNotIn(0, self.window._retry_due)
        self.assertIn("RETRY LIMIT REACHED", self.window._visible_tiles[0].label.text())

    def test_retry_waits_until_previous_workers_retire(self):
        w = self.window
        previous = w._active[0]
        w._worker_finished(previous)
        w._retry_due[0] = 0.0
        retiring = StubWorker(99)
        w._retiring.add(retiring)
        try:
            count = len(StubWorker.launched)
            w._check_stalls()
            self.assertEqual(len(StubWorker.launched), count)
            self.assertIn(0, w._retry_due)
            w._retiring.remove(retiring)
            w._check_stalls()
            self.assertEqual(len(StubWorker.launched), count + 1)
        finally:
            w._retiring.discard(retiring)

    def test_stop_cancels_a_queued_retry(self):
        self.window._worker_finished(self.window._active[0])
        self.assertIn(0, self.window._retry_due)
        self.window.stop_streams()
        self.window._check_stalls()
        self.assertEqual(len(StubWorker.launched), 1)
        self.assertFalse(self.window._retry_due)

    def test_stall_removes_last_image_and_prevents_late_frame(self):
        worker = self.window._active[0]
        tile = self.window._visible_tiles[0]
        tile.show_frame(QImage(320, 180, QImage.Format.Format_RGB888))
        self.assertIsNotNone(tile._image)
        self.window._started[0] = time.monotonic() - STALL_SECONDS - 2
        self.window._check_stalls()
        self.assertTrue(worker.stopped)
        self.assertIn("STALLED", tile.label.text())
        self.assertIsNone(tile._image)
        worker._next_frame = QImage(320, 180, QImage.Format.Format_RGB888)
        self.window._drain_frames()
        self.assertIsNone(tile._image)

    def test_page_switch_cancels_pending_retry(self):
        entries = [
            CameraEntry(f"Cam {i}", "nvr.invalid", None, None, "Area", i)
            for i in range(1, 18)
        ]
        previous_worker = self.window._active[0]
        self.window._load_entries(entries)
        # Stub workers do not exit automatically; simulate the old page's exit.
        self.window._worker_finished(previous_worker)
        self.window._schedule([Assignment(0, Source("demo", ""), None)])
        self.window._worker_finished(self.window._active[0])
        self.assertIn(0, self.window._retry_due)
        self.window.change_page(1)
        self.assertEqual(self.window.page, 1)
        self.assertFalse(self.window._retry_due)
        self.window._check_stalls()
        self.assertNotIn(0, self.window._active)

    def test_retry_label_keeps_failure_reason(self):
        worker = self.window._active[0]
        self.window._status_arrived(worker, 0, "NVR PACKET READ FAILED")
        self.window._worker_finished(worker)
        visible = self.window._visible_tiles[0].label.text()
        self.assertIn("NVR PACKET READ FAILED", visible)
        self.assertIn("RETRY 1/3", visible)

    def test_rtsp_unauthorized_stops_retries(self):
        worker = self.window._active[0]
        self.window._status_arrived(worker, 0, "UNAUTHORIZED")
        self.window._worker_finished(worker)
        self.assertFalse(self.window._retry_due)
        self.assertIn("AUTHENTICATION REJECTED", self.window._visible_tiles[0].label.text())

    def test_login_failure_does_not_retry(self):
        worker = self.window._active[0]
        self.window._status_arrived(worker, 0, "LOGIN FAILED")
        self.window._worker_finished(worker)
        self.assertFalse(self.window._retry_due)
        self.assertIn("CHECK NVR ACCOUNT", self.window._visible_tiles[0].label.text())


class StreamCapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication([])

    def test_25_cameras_are_paginated_in_4x4_with_16_worker_cap(self):
        window = CamWallWindow()
        try:
            entries = [
                CameraEntry(f"Cam {i}", "nvr.invalid", None, None, "Area", i)
                for i in range(1, 26)
            ]
            window._load_entries(entries)
            window.layout_combo.setCurrentIndex(3)  # 4x4
            self.assertEqual(window.per_page, 16)
            self.assertEqual(window._total_pages(), 2)
            self.assertEqual(len(window._visible_tiles), 16)
            window._nvr_logins["nvr.invalid"] = NVRConfig(
                "dahua", "test-user", "test-password"
            )
            with patch.object(window, "_schedule") as schedule:
                window.play_imported_page()
            self.assertEqual(len(schedule.call_args.args[0]), 16)
            window.change_page(1)
            self.assertEqual(len(window._visible_tiles), 9)
            self.assertEqual(window.page, 1)
            with patch.object(window, "_schedule") as schedule:
                window.play_imported_page()
            self.assertEqual(len(schedule.call_args.args[0]), 9)
        finally:
            window.stop_streams()
            window.close()


if __name__ == "__main__":
    unittest.main()
