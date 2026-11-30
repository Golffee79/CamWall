"""Bounded DVRIP media assembly and decoder handoff.

No device inventory, credentials, UI or storage dependencies.
"""
from __future__ import annotations
from collections import deque
from dataclasses import dataclass
import struct
import threading

MAX_FRAME = 4 * 1024 * 1024
VIDEO = {2: "h264", 3: "hevc"}

@dataclass(frozen=True)
class MediaFrame:
    data: bytes
    codec: str
    keyframe: bool

class MediaAssembler:
    """Ignore unrelated control packets; assemble only bounded video frames."""
    def __init__(self):
        self.codec = None
        self.pending = None
        self.wait_key = True
        self.generation = 0

    def _discontinuity(self):
        self.pending = None
        self.wait_key = True
        self.generation += 1

    def feed(self, message, payload):
        # Keepalive replies never enter the media assembly state.
        if message in (1006, 1007):
            return None
        kind = int.from_bytes(payload[:4], "big")
        if kind in (0x1fc, 0x1fd, 0x1fe, 0x1fa, 0x1f9):
            header = 16 if kind in (0x1fc, 0x1fe) else 8
            if kind not in (0x1fc, 0x1fd):
                return None
            if self.pending is not None:
                self._discontinuity()
            if len(payload) < header:
                self._discontinuity()
                return None
            if kind == 0x1fc:
                self.codec = VIDEO.get(payload[4])
                length = struct.unpack_from("<I", payload, 12)[0]
            else:
                length = struct.unpack_from("<I", payload, 4)[0]
            if not self.codec or not 0 < length <= MAX_FRAME:
                self._discontinuity()
                return None
            if self.wait_key and kind != 0x1fc:
                return None
            self.pending = (message, length, self.codec, kind == 0x1fc, bytearray())
            payload = payload[header:]
        elif self.pending is None or message != self.pending[0]:
            return None
        msg, length, codec, key, buf = self.pending
        if len(buf) + len(payload) > length:
            self._discontinuity()
            return None
        buf.extend(payload)
        if len(buf) == length:
            self.pending = None
            if key:
                self.wait_key = False
            return MediaFrame(bytes(buf), codec, key)
        return None

class FrameQueue:
    """Bound both queued bytes and frame count; recover only at keyframes."""
    def __init__(self, max_frames=24, max_bytes=8*1024*1024):
        self.max_frames = max_frames
        self.max_bytes = max_bytes
        self.items = deque()
        self.size = 0
        self.wait_key = True
        self.closed = False
        self.generation = 0
        self.condition = threading.Condition()

    def invalidate(self):
        """Discard queued dependent frames after a media discontinuity."""
        with self.condition:
            self.items.clear()
            self.size = 0
            self.wait_key = True
            self.generation += 1

    def push(self, frame):
        with self.condition:
            if self.closed:
                return
            size = len(frame.data)
            if size > self.max_bytes or len(self.items) >= self.max_frames or self.size + size > self.max_bytes:
                self.items.clear()
                self.size = 0
                self.wait_key = True
                self.generation += 1
            if size > self.max_bytes or (self.wait_key and not frame.keyframe):
                return
            self.wait_key = False
            self.items.append((self.generation, frame))
            self.size += size
            self.condition.notify()

    def pop(self, timeout=.25):
        with self.condition:
            self.condition.wait_for(lambda: self.items or self.closed, timeout)
            if not self.items:
                return None
            item = self.items.popleft()
            self.size -= len(item[1].data)
            return item

    def close(self):
        with self.condition:
            self.closed = True
            self.condition.notify_all()
