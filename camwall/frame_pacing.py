"""Deadline pacing without catch-up bursts or cumulative rounding drift."""
from __future__ import annotations

class FramePacer:
    def __init__(self, fps):
        if fps <= 0:
            raise ValueError("fps must be positive")
        self.period = 1.0 / fps
        self.deadline = None

    def allow(self, now):
        if self.deadline is None:
            self.deadline = now + self.period
            return True
        if now + 1e-9 < self.deadline:
            return False
        # Keep phase on moderate jitter; after a long gap restart the clock.
        self.deadline = max(self.deadline + self.period, now + self.period * .5)
        return True
