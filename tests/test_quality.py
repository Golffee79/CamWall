"""Adaptive CCTV preview fidelity tests. No NVR is contacted."""
from __future__ import annotations

import os
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QApplication

from camwall.quality import quality_for_layout, fit_resolution
from camwall.video import VideoWorker
from camwall.app import CamWallWindow
from camwall.profiles import CameraEntry, NVRConfig


class AdaptivePreviewTests(unittest.TestCase):
    def test_quality_is_bounded_and_focus_has_highest_resolution(self):
        self.assertEqual(
            (quality_for_layout(1).width, quality_for_layout(1).height),
            (1280, 720),
        )
        self.assertEqual(
            (quality_for_layout(16, focused=True).width,
             quality_for_layout(16, focused=True).height),
            (1280, 720),
        )
        self.assertEqual(
            (quality_for_layout(4).width, quality_for_layout(4).height),
            (640, 360),
        )
        self.assertEqual(
            (quality_for_layout(9).width, quality_for_layout(9).height),
            (480, 270),
        )
        self.assertEqual(
            (quality_for_layout(16).width, quality_for_layout(16).height),
            (480, 270),
        )
        with self.assertRaises(ValueError):
            quality_for_layout(25)
        self.assertLessEqual(quality_for_layout(16).fps, 10)

    def test_decoder_budget_is_bounded_by_grid_and_cpu(self):
        from camwall.quality import decoder_thread_budget
        self.assertEqual(decoder_thread_budget(1, cpu_count=12), 4)
        self.assertEqual(decoder_thread_budget(16, True, cpu_count=4), 2)
        for slots in (4, 9, 16):
            self.assertEqual(decoder_thread_budget(slots, cpu_count=12), 1)
        self.assertEqual(decoder_thread_budget(1, cpu_count=1), 1)

    def test_invalid_decoder_budget_is_rejected(self):
        from camwall.dvrip import DVRIPVideoWorker
        for count in (0, 5, True, 1.5):
            with self.assertRaises(ValueError):
                VideoWorker(0, decoder_threads=count)
            with self.assertRaises(ValueError):
                DVRIPVideoWorker(0, "fixture.invalid", "u", "p", decoder_threads=count)

    def test_decoding_preserves_native_aspect_ratio_and_never_upscales(self):
        self.assertEqual(fit_resolution(1920, 1080, 1280, 720), (1280, 720))
        self.assertEqual(fit_resolution(640, 480, 1280, 720), (640, 480))
        self.assertEqual(fit_resolution(704, 576, 640, 360), (440, 360))
        self.assertEqual(fit_resolution(320, 180, 1280, 720), (320, 180))

    def test_dahua_focus_uses_main_stream_and_grid_substream(self):
        app = QApplication.instance() or QApplication([])
        with patch("camwall.app.load_profiles", return_value=[]), (
            patch("camwall.app.load_grid_preference", return_value=None)
        ):
            window = CamWallWindow()
        try:
            window._load_entries([
                CameraEntry("CH14", "nvr.example.invalid", None, None, "", 14)
            ])
            window._nvr_logins["nvr.example.invalid"] = NVRConfig(
                "dahua", "demo-user", "fake-password"
            )
            entry = window._entries[0]
            window.per_page = 16
            self.assertIn("subtype=1", window._nvr_for(entry).address)
            window._single_slot = 0
            self.assertIn("subtype=0", window._nvr_for(entry).address)
            window._single_slot = None
            window.per_page = 1
            self.assertIn("subtype=0", window._nvr_for(entry).address)
            self.assertFalse(window._active)
        finally:
            window.stop_streams()
            window.close()
            app.processEvents()

    def test_high_resolution_synthetic_worker_outputs_real_720p_frame(self):
        app = QCoreApplication.instance() or QCoreApplication([])
        worker = VideoWorker(0, width=1280, height=720, fps=6)
        worker.start()
        frame = None
        try:
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline and frame is None:
                frame = worker.take_latest_frame()
                if frame is None:
                    time.sleep(0.025)
        finally:
            worker.request_stop()
            self.assertTrue(worker.wait(6000))
            app.processEvents()
        self.assertIsNotNone(frame)
        self.assertEqual((frame.width(), frame.height()), (1280, 720))

    def test_dvrip_substream_is_explicit_opt_in_and_focus_always_main(self):
        from camwall.dvrip import DVRIPVideoWorker
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CAMWALL_DVRIP_SUBSTREAM", None)
            grid = DVRIPVideoWorker(0, "nvr.invalid", "test", "placeholder",
                                    main_stream=False)
            self.assertEqual(grid._stream_type, "Main")
        with patch.dict(os.environ, {"CAMWALL_DVRIP_SUBSTREAM": "1"}):
            grid = DVRIPVideoWorker(0, "nvr.invalid", "test", "placeholder",
                                    main_stream=False, fps=8)
            focus = DVRIPVideoWorker(0, "nvr.invalid", "test", "placeholder",
                                     main_stream=True, fps=15)
            self.assertEqual(grid._stream_type, "Extra1")
            self.assertEqual(focus._stream_type, "Main")
            self.assertEqual(focus._fps, 15)

    def test_dvrip_worker_extra1_monitor_claim_uses_expected_stream(self):
        import io
        import json
        from unittest.mock import MagicMock
        from camwall.dvrip_worker import run
        cam = MagicMock()
        cam.login.return_value = True
        cam.session = 123
        cam.OK_CODES = {100}
        cam.set_command.return_value = {"Ret": 100}
        cam.reassemble_bin_payload.side_effect = EOFError("local test")
        stdin = MagicMock()
        stdin.buffer = io.BytesIO(json.dumps({
            "host": "example.invalid", "username": "test",
            "password": "fake", "channel": 3,
            "width": 480, "height": 270, "fps": 10,
            "stream": "Extra1",
        }).encode() + b"\n")
        stdout = MagicMock()
        stdout.buffer = io.BytesIO()
        with patch("camwall.dvrip_worker.MonitorCamera", return_value=cam), (
             patch("camwall.dvrip_worker.sys.stdin", stdin)
        ), patch("camwall.dvrip_worker.sys.stdout", stdout), (
             patch("camwall.dvrip_worker.sys.stderr", io.StringIO())
        ):
            self.assertEqual(run(), 1)
        self.assertEqual(
            cam.set_command.call_args.args[1]["Parameter"]["StreamType"],
            "Extra1"
        )
        self.assertFalse(cam.set_command.call_args.args[1].get("SetConfig", False))

    def test_dvrip_decoder_uses_requested_frame_dimensions_offline(self):
        import io
        import json
        from unittest.mock import MagicMock
        import av
        from types import SimpleNamespace
        from camwall.dvrip_worker import run

        camera = MagicMock()
        camera.login.return_value = True
        camera.OK_CODES = {100}
        camera.session = 1
        camera.set_command.return_value = {"Ret": 100}
        packet_count = 0

        def synthetic_packet(metadata):
            nonlocal packet_count
            packet_count += 1
            if packet_count > 1:
                raise EOFError("end synthetic stream")
            metadata.update({"frame": 1, "type": "h264"})
            return b"synthetic-packet"

        camera.reassemble_bin_payload.side_effect = synthetic_packet
        codec = MagicMock()
        codec.parse.return_value = [object()]
        codec.decode.return_value = [av.VideoFrame(1280, 720, "yuv420p")]
        stdin = MagicMock()
        stdin.buffer = io.BytesIO(
            json.dumps({
                "host": "example.invalid", "username": "test", "password": "fake",
                "channel": 13, "width": 640, "height": 360, "fps": 8,
                "stream": "Main",
            }).encode("utf-8") + b"\n"
        )
        stdout = MagicMock()
        stdout.buffer = io.BytesIO()
        stderr = io.StringIO()
        with patch("camwall.dvrip_worker.MonitorCamera", return_value=camera), (
            patch(
                "camwall.dvrip_worker.av",
                SimpleNamespace(CodecContext=SimpleNamespace(create=lambda *_: codec)),
            )
        ), patch("camwall.dvrip_worker.sys.stdin", stdin), (
            patch("camwall.dvrip_worker.sys.stdout", stdout)
        ), patch("camwall.dvrip_worker.sys.stderr", stderr):
            self.assertEqual(run(), 1)
        self.assertEqual(len(stdout.buffer.getvalue()), 640 * 360 * 3)
        self.assertEqual(
            camera.set_command.call_args.args[1]["Parameter"]["StreamType"],
            "Main",
        )
        self.assertNotIn("fake", stderr.getvalue())

    def test_dvrip_4_by_3_source_is_pillarboxed_not_stretched(self):
        import io
        import json
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        import av
        from camwall.dvrip_worker import run

        camera = MagicMock()
        camera.login.return_value = True
        camera.OK_CODES = {100}
        camera.session = 1
        camera.set_command.return_value = {"Ret": 100}
        n = 0

        def synthetic_packet(metadata):
            nonlocal n
            n += 1
            if n > 1:
                raise EOFError("simulation complete")
            metadata.update({"frame": 1, "type": "h264"})
            return b"synthetic"

        camera.reassemble_bin_payload.side_effect = synthetic_packet
        frame = av.VideoFrame(640, 480, "rgb24")
        # An all-white source makes added black sidebars easy to verify.
        frame.planes[0].update(bytes([255]) * frame.planes[0].buffer_size)
        codec = MagicMock()
        codec.parse.return_value = [object()]
        codec.decode.return_value = [frame]
        stdin = MagicMock()
        stdin.buffer = io.BytesIO(json.dumps({
            "host": "nvr.invalid", "username": "test", "password": "fake",
            "channel": 1, "width": 640, "height": 360, "fps": 8,
        }).encode() + b"\n")
        stdout = MagicMock()
        stdout.buffer = io.BytesIO()
        with patch("camwall.dvrip_worker.MonitorCamera", return_value=camera), (
            patch("camwall.dvrip_worker.av",
                  SimpleNamespace(CodecContext=SimpleNamespace(create=lambda *_: codec)))
        ), patch("camwall.dvrip_worker.sys.stdin", stdin), (
            patch("camwall.dvrip_worker.sys.stdout", stdout)
        ), patch("camwall.dvrip_worker.sys.stderr", io.StringIO()):
            self.assertEqual(run(), 1)
        data = stdout.buffer.getvalue()
        self.assertEqual(len(data), 640 * 360 * 3)
        def pixel(x, y):
            offset = (y * 640 + x) * 3
            return data[offset:offset + 3]
        self.assertEqual(pixel(0, 180), b"\x00\x00\x00")
        self.assertEqual(pixel(639, 180), b"\x00\x00\x00")
        self.assertEqual(pixel(320, 180), b"\xff\xff\xff")
        self.assertEqual(pixel(90, 180), b"\xff\xff\xff")

    def test_bad_quality_rejected_without_network(self):
        for resolution in ((1, 1), (1920, 1080), (0, 0)):
            with self.subTest(resolution=resolution):
                with self.assertRaises(ValueError):
                    VideoWorker(0, width=resolution[0], height=resolution[1])


if __name__ == "__main__":
    unittest.main()
