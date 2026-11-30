"""External frame adapter contract test: local fake worker, no network access."""
import json
import os
import sys
import time
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication

from camwall.dvrip import DVRIPVideoWorker


class ExternalAdapterTests(unittest.TestCase):
    def test_external_decoder_receives_channel_and_frame(self):
        app = QCoreApplication.instance() or QCoreApplication([])
        fake = (
            "import json,sys;"
            "r=json.loads(sys.stdin.readline());"
            "assert r[3]['channel']==13;"
            "assert r[3]['stream']=='Main';"
            "sys.stdout.buffer.write(bytes([24,96,144])*640*360);"
            "sys.stdout.buffer.flush()"
        )
        config = json.dumps({
            "argv": [sys.executable, "-c", fake],
            "width": 640, "height": 360,
            "format": "legacy-list",
        })
        with patch.dict(os.environ, {"CAMWALL_DVRIP_WORKER_SPEC": config}):
            worker = DVRIPVideoWorker(0, "example.invalid", "test-user",
                                     "placeholder-only", channel=13)
            worker.start()
            try:
                deadline = time.monotonic()+5
                image = None
                while time.monotonic()<deadline and image is None:
                    image=worker.take_latest_frame()
                    if image is None:time.sleep(0.02)
                self.assertIsNotNone(image, "Fake external worker did not produce a frame")
                self.assertEqual((image.width(),image.height()),(640,360))
                self.assertEqual((image.pixelColor(0,0).red(),image.pixelColor(0,0).green(),
                                  image.pixelColor(0,0).blue()),(24,96,144))
            finally:
                worker.request_stop()
                self.assertTrue(worker.wait(5000))
                app.processEvents()


if __name__=="__main__":
    unittest.main()
