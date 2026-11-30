"""Local-only decoder smoke test. Never contacts a camera or network endpoint."""
import unittest
import time

from PyQt6.QtCore import QCoreApplication

from camwall.video import VideoWorker


class DemoDecoderTests(unittest.TestCase):
    def test_worker_decodes_and_stops(self):
        app = QCoreApplication.instance()
        if app is None:
            app = QCoreApplication([])
        frames = []
        worker = VideoWorker(0)
        worker.start()
        try:
            deadline = time.monotonic() + 3.5
            while time.monotonic() < deadline and not frames:
                frame = worker.take_latest_frame()
                if frame is not None:
                    frames.append(frame)
                else:
                    time.sleep(0.025)
        finally:
            worker.request_stop()
            self.assertTrue(worker.wait(5000), "Video decoder worker did not terminate")
            app.processEvents()
        self.assertTrue(frames, "No local synthetic frames were decoded")
        self.assertEqual(frames[0].width(), 320)
        self.assertEqual(frames[0].height(), 180)


if __name__ == "__main__":
    unittest.main()
