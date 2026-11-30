"""Pure pagination logic, independent from Qt and camera implementations."""
from dataclasses import dataclass

SUPPORTED_LAYOUTS = (1, 4, 9, 16)


@dataclass(frozen=True)
class Page:
    index: int
    total: int
    camera_indices: range


def page_count(camera_count: int, per_page: int) -> int:
    if camera_count < 0:
        raise ValueError("camera_count must be non-negative")
    if per_page not in SUPPORTED_LAYOUTS:
        raise ValueError(f"Unsupported layout: {per_page}")
    return max(1, (camera_count + per_page - 1) // per_page)


def get_page(camera_count: int, per_page: int, index: int) -> Page:
    total = page_count(camera_count, per_page)
    if not 0 <= index < total:
        raise IndexError("Page out of range")
    start = index * per_page
    return Page(index, total, range(start, min(start + per_page, camera_count)))
