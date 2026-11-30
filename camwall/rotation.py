"""Pure playlist navigation. None identifies the all-camera inventory."""
from __future__ import annotations

def playlist_views(library, current, available_ids, has_inventory):
    mode = library.rotation_mode
    if mode == "current":
        return [current]
    if mode == "all":
        return [None] if has_inventory else []
    result = [v for v in library.rotation_ids if v in available_ids]
    if mode == "both" and has_inventory:
        result.append(None)
    return result

def next_page(views, current, page, counts, *, loop=True):
    """Advance across pages and views, skipping unavailable/empty views."""
    views = [v for v in views if counts.get(v, 0) > 0]
    if not views:
        return None
    if current not in views:
        return views[0], 0
    if page + 1 < counts[current]:
        return current, page + 1
    index = views.index(current) + 1
    if index == len(views) and not loop:
        return None
    return views[index % len(views)], 0
