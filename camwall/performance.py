"""Low-overhead, local-only performance telemetry (no NVR polling).

Samples arrive only after the Qt UI has accepted a decoded frame.
No frames, credentials, device addresses, or personal footage are logged.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import time

# Match the FPS freshness window and the visual stale state.
FRAME_STALE_SECONDS = 2.0


@dataclass(frozen=True)
class FrameHealth:
    fps: float
    age_s: float | None
    frames: int


class FrameTelemetry:
    def __init__(self, *, window_s: float = 4.0) -> None:
        if window_s <= 0:
            raise ValueError("window_s must be positive")
        self.window_s = window_s
        self._samples: dict[int, deque[float]] = {}
        self._total: dict[int, int] = {}
        self._last: dict[int, float] = {}

    def received(self, slot: int, now: float | None = None) -> None:
        instant = time.monotonic() if now is None else now
        samples = self._samples.setdefault(slot, deque(maxlen=120))
        samples.append(instant)
        self._last[slot] = instant
        self._total[slot] = self._total.get(slot, 0) + 1
        self._prune(samples, instant)

    def _prune(self, samples: deque[float], instant: float) -> None:
        while samples and instant - samples[0] > self.window_s:
            samples.popleft()

    def health(self, slot: int, now: float | None = None) -> FrameHealth:
        instant = time.monotonic() if now is None else now
        samples = self._samples.get(slot)
        last = self._last.get(slot)
        if last is None:
            return FrameHealth(0.0, None, self._total.get(slot, 0))
        self._prune(samples, instant)
        fps = 0.0
        if len(samples) >= 2 and instant - last < FRAME_STALE_SECONDS:
            span = samples[-1] - samples[0]
            if span > 0:
                fps = (len(samples) - 1) / span
        return FrameHealth(round(fps, 1), max(0.0, instant - last),
                           self._total.get(slot, 0))

    def clear(self) -> None:
        self._samples.clear()
        self._total.clear()
        self._last.clear()

    def forget(self, slot: int) -> None:
        self._samples.pop(slot, None)
        self._total.pop(slot, None)
        self._last.pop(slot, None)

    def remap(self, mapping: dict[int, int]) -> None:
        for attr in ("_samples", "_total", "_last"):
            values = getattr(self, attr)
            setattr(self, attr, {mapping[k]: v for k, v in values.items() if k in mapping})


def diagnose_frames(display, producer, *, now, target_fps):
    """Separate viewer delivery from upstream decode; never guess network cause."""
    if producer is None or producer.age_s is None:
        return "WAITING FOR FIRST FRAME"
    if producer.age_s >= FRAME_STALE_SECONDS:
        return "NO DECODER OUTPUT"
    if display.age_s is None or display.age_s >= FRAME_STALE_SECONDS:
        return "VIEWER DELIVERY STALLED"
    if producer.fps >= 2 and display.fps < producer.fps * .7:
        return "VIEWER DELIVERY LIMITED"
    if producer.fps < target_fps * .65:
        return "LOW DECODER OUTPUT"
    return "NORMAL"
