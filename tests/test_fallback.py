"""Tests for source preference and NVR fallback. All sources are fabricated."""
import io
import unittest
from unittest.mock import MagicMock, patch


from camwall.profiles import (
    CameraEntry, Source, NVRConfig, csv_entries, nvr_source,
)
from camwall.dvrip_worker import run


class ImportTests(unittest.TestCase):
    def test_csv_direct_and_nvr_url(self):
        records = csv_entries(io.StringIO(
            "name,rtsp_url,nvr_group,fallback_rtsp_url\n"
            "A,rtsp://example.invalid/a,NVR-A,rtsp://example.invalid/fallback\n"
        ))
        self.assertEqual(records[0].direct.protocol, "rtsp")
        self.assertEqual(records[0].fallback.label, "NVR")
        self.assertFalse(records[0].fallback.needs_login)

    def test_generic_nvr_mapping_only(self):
        entry = CameraEntry(
            "TEST-A", "nvr.example.invalid", None, None, "Test", 4
        )
        x = nvr_source(entry, NVRConfig("dvrip", "user", "secret"))
        self.assertEqual(x.protocol, "dvrip")
        self.assertEqual(x.address, "nvr.example.invalid")
        self.assertEqual(x.channel, 3)
        y = nvr_source(entry, NVRConfig("dahua", "user", "secret"))
        self.assertEqual(y.protocol, "rtsp")
        self.assertIn("channel=4", y.address)
        self.assertEqual(y.label, "NVR")

    @patch("camwall.dvrip_worker.MonitorCamera")
    @patch("sys.stdin")
    @patch("sys.stderr", new_callable=io.StringIO)
    def test_dvrip_channel_request_uses_main(self, stderr, stdin, fake_cls):
        stdin.buffer = io.BytesIO(
            b'{"host":"example.invalid","username":"u","password":"p","channel":6}\n'
        )
        camera = MagicMock()
        fake_cls.return_value = camera
        camera.login.return_value = True
        camera.socket.settimeout.return_value = None
        camera.OK_CODES = {100}
        camera.session = 1
        camera.set_command.return_value = {"Ret": 100}
        camera.reassemble_bin_payload.side_effect = EOFError("fake stop")
        run()
        params = camera.set_command.call_args.args[1]["Parameter"]
        self.assertEqual(params["Channel"], 6)
        self.assertEqual(params["StreamType"], "Main")
        self.assertIn("PACKET_EOF", stderr.getvalue())
        self.assertNotIn("example.invalid", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
