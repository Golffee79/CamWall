"""Bounded live-preview output profiles by actual visible grid, never source upscaling."""
from __future__ import annotations

from dataclasses import dataclass
import os


@dataclass(frozen=True)
class PreviewQuality:
    width: int
    height: int
    fps: int
    main_stream: bool


def quality_for_layout(slots: int, focused: bool = False) -> PreviewQuality:
    """Prioritize 1x1 detail without flooding the viewer with 16 HD decodes."""
    if focused or slots <= 1:
        return PreviewQuality(1280, 720, 20, True)
    if slots <= 4:
        return PreviewQuality(640, 360, 15, False)
    if slots <= 9:
        return PreviewQuality(480, 270, 12, False)
    if slots <= 16:
        return PreviewQuality(480, 270, 10, False)
    raise ValueError("Grid layout cannot exceed 4x4")



def fit_resolution(
    source_width: int, source_height: int, max_width: int, max_height: int
) -> tuple[int, int]:
    """Fit the source into a bounded preview without upscaling or distortion."""
    if min(source_width, source_height, max_width, max_height) <= 0:
        raise ValueError("Frame dimensions must be positive")
    scale = min(
        1.0,
        max_width / source_width,
        max_height / source_height,
    )
    return max(1, round(source_width * scale)), max(
        1, round(source_height * scale)
    )


def decoder_thread_budget(slots: int, focused: bool = False, *, cpu_count: int | None = None) -> int:
    """Keep dense walls at one codec thread; use spare CPU for focus mode.

    Slice decoding avoids introducing frame-thread buffering in live preview.
    Multi-camera profiles retain the measured conservative setting.
    """
    count = cpu_count if cpu_count is not None else (os.cpu_count() or 1)
    if focused or slots == 1:
        return max(1, min(4, count // 2))
    return 1
