"""Offline regression for bounded decoder IPC and probe responses."""
import io
import json
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from camwall import dvrip_worker
from camwall.connection_probe import RecorderConnectionProbe
from PyQt6.QtCore import QCoreApplication

class SecurityHardeningTests(unittest.TestCase):
    def test_decoder_rejects_invalid_requests_without_connecting(self):
        base = dict(host="example.invalid", username="test", password="placeholder")
        for data in (b"x" * (dvrip_worker.MAX_REQUEST_BYTES + 1),
                     json.dumps(base).encode(),
                     json.dumps(dict(base, channel=True)).encode() + b"\n",
                     b"{}\n", b"null\n"):
            with self.subTest(length=len(data)):
                with patch.object(dvrip_worker.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(data))), patch.object(dvrip_worker, "fail", return_value=1) as fail, patch.object(dvrip_worker, "MonitorCamera") as camera, patch.object(dvrip_worker, "DVRIPCam") as legacy:
                    self.assertEqual(dvrip_worker.run(), 1)
                    fail.assert_called_once_with("INVALID_INPUT")
                    camera.assert_not_called()
                    legacy.assert_not_called()

    def test_probe_reads_bounded_chunk(self):
        app = QCoreApplication.instance() or QCoreApplication([])
        from unittest.mock import Mock
        probe = RecorderConnectionProbe()
        probe._done = False
        probe._rtsp_buffer.extend(b"x" * 4090)
        probe.socket = Mock()
        probe.socket.read.return_value = b"x" * 7
        with patch.object(probe, "_complete") as complete:
            probe._ready_read()
            probe.socket.read.assert_called_once_with(7)
            self.assertEqual(len(probe._rtsp_buffer), 4097)
            self.assertEqual(complete.call_args.args[0], "unverified")
        probe.socket = None
