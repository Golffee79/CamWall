"""DVRIP camera source isolated in its own killable process."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading

from .performance import FrameTelemetry
import time

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QImage

from .video import HEIGHT, WIDTH

FRAME_BYTES = WIDTH * HEIGHT * 3
MAX_DISPLAY_FPS = 20


class DVRIPVideoWorker(QThread):
    status_changed = pyqtSignal(int, str)

    def __init__(
        self, camera_index: int, host: str, username: str, password: str, channel: int = 0,
        *, width: int = WIDTH, height: int = HEIGHT, fps: int = MAX_DISPLAY_FPS,
        main_stream: bool = False, decoder_threads: int = 1,
    ) -> None:
        super().__init__()
        self.camera_index = camera_index
        self._host = host
        self._username = username
        self._password = password
        if (width, height) not in ((320, 180), (480, 270), (640, 360), (1280, 720)):
            raise ValueError("Unsupported preview dimensions")
        if not 1 <= fps <= MAX_DISPLAY_FPS:
            raise ValueError("Unsupported preview FPS")
        if type(decoder_threads) is not int or not 1 <= decoder_threads <= 4:
            raise ValueError("Invalid decoder thread budget")
        self._decoder_threads = decoder_threads
        self._width, self._height, self._fps = width, height, fps
        # Extra1 compatibility varies by NVR. Operator must opt in locally;
        # no device changes and 1x1 always requests Main.
        self._stream_type = (
            "Extra1" if (not main_stream and
                         os.environ.get("CAMWALL_DVRIP_SUBSTREAM") == "1")
            else "Main"
        )
        self._main_stream = main_stream
        self._channel = channel
        self._stop = threading.Event()
        self._frame_lock = threading.Lock()
        self._latest_frame: QImage | None = None
        self._process_lock = threading.Lock()
        self._process: subprocess.Popen | None = None
        self._output_stats = FrameTelemetry()
        self.frames_overwritten = 0
        self.frames_sent = 0
        self.last_frame_at = 0.0

    def take_latest_frame(self) -> QImage | None:
        with self._frame_lock:
            frame, self._latest_frame = self._latest_frame, None
            return frame

    def output_health(self, now=None):
        with self._frame_lock:
            return self._output_stats.health(0, now)

    def request_stop(self) -> None:
        self._stop.set()
        with self._process_lock:
            if self._process and self._process.poll() is None:
                try:
                    self._process.kill()
                except ProcessLookupError:
                    pass  # Child exited between poll and kill.

    def run(self) -> None:
        process = None
        stderr_thread = None
        stderr_tail = bytearray()
        try:
            if self._stop.is_set():
                return
            # Local-only optional adapter: an employer-approved decoder can
            # be used without copying its source code into this repository.
            # The operator controls the configuration, not the CSV/DB input.
            external = os.environ.get("CAMWALL_DVRIP_WORKER_SPEC")
            env = None
            if external:
                spec = json.loads(external)
                argv = spec["argv"]
                if (not isinstance(argv, list) or not argv
                        or any(not isinstance(x, str) or not x for x in argv)):
                    raise ValueError("Invalid local decoder command")
                width, height = spec["width"], spec["height"]
                if (width, height) not in ((320, 180), (480, 270), (640, 360), (1280, 720)):
                    raise ValueError("Invalid decoder frame dimensions")
                if spec.get("format") != "legacy-list":
                    raise ValueError("Unsupported local decoder input format")
                worker_input = [
                    self._host, self._username, self._password,
                    {
                        "channel": self._channel, "stream": self._stream_type,
                        "width": width, "height": height, "max_fps": self._fps,
                        "max_reconnects": 0,
                    },
                ]
                env = dict(os.environ)
                if spec.get("pythonpath"):
                    env["PYTHONPATH"] = spec["pythonpath"]
            else:
                if getattr(sys, "frozen", False):
                    if os.name == "nt":
                        argv = [os.path.join(os.path.dirname(sys.executable), "CamWallDecoder.exe")]
                    else:
                        argv = [sys.executable, "--dvrip-worker"]
                else:
                    python = sys.executable
                    if os.name == "nt" and python.lower().endswith("pythonw.exe"):
                        python = os.path.join(os.path.dirname(python), "python.exe")
                    argv = [python, "-m", "camwall.dvrip_worker"]
                width, height = self._width, self._height
                worker_input = {
                    "host": self._host,
                    "username": self._username,
                    "password": self._password,
                    "channel": self._channel,
                    "width": width, "height": height, "fps": self._fps,
                    "stream": self._stream_type,
                    "decoder_threads": self._decoder_threads,
                }

            process = subprocess.Popen(
                argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, bufsize=0, env=env,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            # Drain stderr concurrently: a noisy decoder must never block its
            # video pipe. Retain only a bounded tail in memory, never log it.
            def drain_stderr():
                if process.stderr is None:
                    return
                try:
                    while chunk := process.stderr.read(4096):
                        stderr_tail.extend(chunk)
                        if len(stderr_tail) > 4096:
                            del stderr_tail[:-4096]
                except (OSError, ValueError):
                    pass
            stderr_thread = threading.Thread(target=drain_stderr, daemon=True)
            stderr_thread.start()
            with self._process_lock:
                self._process = process
                if self._stop.is_set():
                    process.kill()
                    return
            payload = json.dumps(worker_input).encode("utf-8") + b"\n"
            del worker_input
            self._password = ""  # prevent duplicate long-lived copies
            if process.stdin is None or process.stdout is None:
                raise RuntimeError("Decoder pipes unavailable")
            process.stdin.write(payload)
            process.stdin.close()
            del payload
            frame_bytes = width * height * 3
            while not self._stop.is_set():
                # Pipes may return partial chunks. Read the complete RGB frame.
                frame_buffer = bytearray(frame_bytes)
                view = memoryview(frame_buffer)
                received = 0
                while received < frame_bytes and not self._stop.is_set():
                    chunk = process.stdout.read(frame_bytes - received)
                    if not chunk:
                        break
                    view[received:received + len(chunk)] = chunk
                    received += len(chunk)
                if received != frame_bytes or self._stop.is_set():
                    break
                raw = frame_buffer
                image = QImage(
                    raw, width, height, width * 3,
                    QImage.Format.Format_RGB888,
                ).copy()
                if self.frames_sent == 0:
                    self.status_changed.emit(self.camera_index, "LIVE")
                with self._frame_lock:
                    if self._latest_frame is not None:
                        self.frames_overwritten += 1
                    self._latest_frame = image
                    self.frames_sent += 1
                    self.last_frame_at = time.monotonic()
                    self._output_stats.received(0, self.last_frame_at)
            if not self._stop.is_set():
                # Worker sends one fixed diagnostic token; never expose the
                # raw third-party exception, URL, username, or password.
                if process.poll() is None:
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=2)
                stderr_thread.join(timeout=1)
                reasons = stderr_tail.decode("ascii", "ignore").splitlines()
                allowed = {
                    "INVALID_INPUT": "INVALID INPUT",
                    "CONNECTION_FAILED": "CONNECTION FAILED",
                    "LOGIN_REJECTED": "LOGIN REJECTED",
                    "LOGIN_FAILED": "LOGIN FAILED",
                    "MONITOR_REJECTED": "MONITOR REJECTED",
                    "NO_VIDEO_FRAMES": "NO VIDEO FRAMES",
                    "STREAM_FAILED": "STREAM FAILED",
                    "DECODER_FAILED": "DECODER FAILED",
                    "DVRIP_TCP_REFUSED": "NVR TCP REFUSED",
                    "DVRIP_TCP_TIMEOUT": "NVR TCP TIMEOUT",
                    "DVRIP_CONNECTION_FAILED": "NVR CONNECTION FAILED",
                    "DVRIP_MONITOR_REJECTED": "NVR MONITOR REJECTED",
                    "DVRIP_LOGIN_FAILED": "NVR LOGIN FAILED",
                    "DVRIP_NO_VIDEO_PACKETS": "NO VIDEO PACKETS",
                    "DVRIP_NO_DECODED_FRAMES": "NO DECODED FRAMES",
                    "DVRIP_WORKER_FAILED": "NVR WORKER FAILED",
                    "CLAIM_FAILED": "NVR CLAIM FAILED",
                    "MONITOR_START_FAILED": "NVR MONITOR START FAILED",
                    "PACKET_READ_FAILED": "NVR PACKET READ FAILED",
                    "PACKET_TIMEOUT": "NVR PACKET TIMEOUT",
                    "PACKET_EOF": "NVR PACKET EOF",
                    "DVRIP_STREAM_ENDED": "NVR STREAM ENDED",
                }
                self.status_changed.emit(
                    self.camera_index, next((allowed[r.strip()] for r in reversed(reasons)
                                             if r.strip() in allowed),
                                            "NVR STREAM ENDED" if self.frames_sent else "DVRIP ERROR")
                )
        except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired):
            if not self._stop.is_set():
                self.status_changed.emit(self.camera_index, "DVRIP ERROR")
        finally:
            if process:
                if process.poll() is None:
                    try:
                        process.kill()
                    except ProcessLookupError:
                        pass
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    pass
                if process.stdin:
                    process.stdin.close()
                if process.stdout:
                    process.stdout.close()
                if stderr_thread is not None:
                    stderr_thread.join(timeout=1)
                if process.stderr:
                    process.stderr.close()
            with self._process_lock:
                self._process = None
            if self._stop.is_set():
                self.status_changed.emit(self.camera_index, "STOPPED")
