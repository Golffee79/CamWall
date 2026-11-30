"""Bounded live-video worker for one camera. No recording or database writes.

Network credentials remain in process memory and are never included in UI error
messages. RTSP connectivity is opt-in, limited to one camera in the pilot.
"""
from __future__ import annotations

import threading

from .performance import FrameTelemetry
import time

import av

from .quality import fit_resolution
from .frame_pacing import FramePacer
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QImage

WIDTH = 320
HEIGHT = 180
MAX_DISPLAY_FPS = 20
CONNECT_TIMEOUT_S = 4.0
READ_TIMEOUT_S = 4.0


class VideoWorker(QThread):
    status_changed = pyqtSignal(int, str)

    def __init__(
        self, camera_index: int, source: str | None = None, *,
        width: int = WIDTH, height: int = HEIGHT, fps: int = MAX_DISPLAY_FPS, decoder_threads: int = 1,
    ) -> None:
        super().__init__()
        self.camera_index = camera_index
        self._source = source  # None => entirely local synthetic stream
        if (width, height) not in ((320, 180), (480, 270), (640, 360), (1280, 720)):
            raise ValueError("Unsupported preview dimensions")
        if not 1 <= fps <= MAX_DISPLAY_FPS:
            raise ValueError("Unsupported preview FPS")
        if type(decoder_threads) is not int or not 1 <= decoder_threads <= 4:
            raise ValueError("Invalid decoder thread budget")
        self.decoder_threads = decoder_threads
        self.width, self.height, self.fps = width, height, fps
        self._stop = threading.Event()
        self._frame_lock = threading.Lock()
        self._latest_frame: QImage | None = None
        self._output_stats = FrameTelemetry()
        self.frames_overwritten = 0
        self.frames_sent = 0
        self.last_frame_at = 0.0

    def output_health(self, now=None):
        with self._frame_lock:
            return self._output_stats.health(0, now)

    def request_stop(self) -> None:
        self._stop.set()

    def take_latest_frame(self) -> QImage | None:
        """Return the latest frame, dropping older frames if the UI is busy."""
        with self._frame_lock:
            frame = self._latest_frame
            self._latest_frame = None
            return frame

    def _decoded_frames(self, container):
        """A bad compressed packet should not tear down a healthy RTSP session."""
        if self._source is None:
            yield from container.decode(video=0)
            return
        consecutive_errors = 0
        for packet in container.demux(video=0):
            if self._stop.is_set():
                return
            try:
                frames = packet.decode()
            except av.error.InvalidDataError:
                consecutive_errors += 1
                if consecutive_errors >= 30:
                    raise
                continue
            if frames:
                consecutive_errors = 0
            yield from frames

    def run(self) -> None:
        if self._stop.is_set():
            return
        container = None
        failure = False
        try:
            if self._source is None:
                container = av.open(
                    f"testsrc2=size={self.width}x{self.height}:rate={self.fps}",
                    format="lavfi",
                )
            else:
                container = av.open(
                    self._source,
                    options={"rtsp_transport": "tcp", "rw_timeout": "4000000"},
                    timeout=(CONNECT_TIMEOUT_S, READ_TIMEOUT_S),
                )
            if self._stop.is_set():
                return
            pacer = FramePacer(self.fps)
            # Bound FFmpeg decoder threads per camera; avoid 16 x CPU-count threads.
            if self._source is not None and container.streams.video:
                codec = container.streams.video[0].codec_context
                codec.thread_count = self.decoder_threads
                codec.thread_type = "SLICE"
            for frame in self._decoded_frames(container):
                if self._stop.is_set():
                    break
                if frame.is_corrupt:
                    continue
                now = time.monotonic()
                if not pacer.allow(now):
                    if self._source is None:
                        time.sleep(0.025)
                    continue
                # Do not enlarge the decoded source: magnification belongs in the
                # Qt viewport, not in FFmpeg's CPU-heavy conversion path.
                width, height = fit_resolution(
                    frame.width, frame.height, self.width, self.height
                )
                rgb = frame.reformat(width=width, height=height, format="rgb24")
                plane = rgb.planes[0]
                # QImage.copy() detaches the frame from PyAV's managed memory.
                image = QImage(
                    bytes(plane), width, height, plane.line_size,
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
                if self._source is None:
                    time.sleep(1.0 / self.fps)
        except av.error.HTTPUnauthorizedError:
            failure = True
            # The RTSP endpoint is reachable but rejected authentication.
            # Never expose a credential-bearing URL or exception message.
            if not self._stop.is_set():
                self.status_changed.emit(self.camera_index, "UNAUTHORIZED")
        except av.error.PermissionError:
            failure = True
            if not self._stop.is_set():
                self.status_changed.emit(self.camera_index, "UNAUTHORIZED")
        except av.error.ConnectionRefusedError:
            failure = True
            if not self._stop.is_set():
                self.status_changed.emit(self.camera_index, "NVR CONNECTION REFUSED")
        except av.error.TimeoutError:
            failure = True
            if not self._stop.is_set():
                self.status_changed.emit(self.camera_index, "NVR TIMEOUT")
        except Exception:
            failure = True
            # PyAV exception messages may contain source URLs and credentials.
            if not self._stop.is_set():
                self.status_changed.emit(self.camera_index, "STREAM ERROR")
        finally:
            if container is not None:
                try:
                    container.close()
                except Exception:
                    # Cleanup must not mask the original diagnostic.
                    pass
            if self._stop.is_set():
                self.status_changed.emit(self.camera_index, "STOPPED")
            elif not failure and self._source is not None:
                self.status_changed.emit(self.camera_index, "STREAM ENDED" if self.frames_sent else "NO DECODED FRAMES")
