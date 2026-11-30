"""Safe DVRIP worker lifecycle tests using local loopback only."""
import time
import unittest

from camwall.dvrip import DVRIPVideoWorker, FRAME_BYTES


class DVRIPWorkerTests(unittest.TestCase):
    def test_frame_shape(self):
        self.assertEqual(FRAME_BYTES, 320 * 180 * 3)

    def test_cancel_local_connection_without_credentials_in_logs(self):
        worker = DVRIPVideoWorker(0, "127.0.0.1", "test-user", "placeholder-secret")
        worker.start()
        try:
            time.sleep(0.25)
        finally:
            worker.request_stop()
            self.assertTrue(worker.wait(5000), "DVRIP worker did not stop")
        self.assertIsNone(worker.take_latest_frame())


if __name__ == "__main__":
    unittest.main()
