"""Sensitive stream errors are reduced to safe UI tokens, with no NVR I/O."""
import unittest
from unittest.mock import patch

import av

from camwall.video import VideoWorker


class VideoErrorTests(unittest.TestCase):
    def test_rtsp_auth_failure_has_distinct_safe_token(self):
        worker = VideoWorker(0, source="rtsp://placeholder.invalid/live")
        statuses = []
        worker.status_changed.connect(lambda _slot, status: statuses.append(status))
        with patch(
            "camwall.video.av.open",
            side_effect=av.error.HTTPUnauthorizedError(401, "token-from-url"),
        ):
            worker.run()
        self.assertEqual(statuses, ["UNAUTHORIZED"])
        self.assertNotIn("token-from-url", " ".join(statuses))

    def test_rtsp_timeout_reports_safe_token(self):
        worker = VideoWorker(0, source="rtsp://placeholder.invalid/live")
        statuses = []
        worker.status_changed.connect(lambda _slot, status: statuses.append(status))
        with patch(
            "camwall.video.av.open",
            side_effect=av.error.TimeoutError(110, "private-url-credential"),
        ):
            worker.run()
        self.assertEqual(statuses, ["NVR TIMEOUT"])


if __name__ == "__main__":
    unittest.main()
