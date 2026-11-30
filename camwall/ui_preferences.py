"""Versioned local viewer preferences; no credentials or network activity."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .local_store import default_profile_path
from .pagination import SUPPORTED_LAYOUTS

_ALLOWED = frozenset({
    "version", "grid", "auto_connect", "verified_hosts", "verified_channels", "sidebar", "last_session",
})


def preferences_path() -> Path:
    return default_profile_path().with_name("viewer-preferences.json")


def _read(path: Path | None = None) -> dict:
    target = path if path is not None else preferences_path()
    try:
        doc = json.loads(target.read_text(encoding="utf-8"))
        if (not isinstance(doc, dict) or not doc.keys() <= _ALLOWED
                or doc.get("version") != 1 or "grid" not in doc):
            return {}
        grid = doc["grid"]
        if grid is not None and (type(grid) is not int or grid not in SUPPORTED_LAYOUTS):
            return {}
        if type(doc.get("auto_connect", False)) is not bool:
            return {}
        hosts = doc.get("verified_hosts", [])
        if (not isinstance(hosts, list) or len(hosts) > 100
                or any(type(host) is not str or not 0 < len(host) <= 253
                       for host in hosts)):
            return {}
        channels = doc.get("verified_channels", {})
        if (not isinstance(channels, dict) or len(channels) > 100
                or any(type(host) is not str or not 0 < len(host) <= 253
                       or type(ids) is not list or len(ids) > 32
                       or any(type(number) is not int or not 0 <= number <= 9999
                              for number in ids)
                       for host, ids in channels.items())):
            return {}
        sidebar = doc.get("sidebar", {})
        if not isinstance(sidebar, dict):
            sidebar = {}
        ratio = sidebar.get("views_percent", 36)
        width = sidebar.get("width", 250)
        collapsed_hosts = sidebar.get("collapsed_hosts", [])
        if not isinstance(collapsed_hosts, list):
            collapsed_hosts = []
        sidebar = {
            "width": width if type(width) is int and 230 <= width <= 520 else 250,
            "rail_collapsed": sidebar.get("rail_collapsed") is True,
            "preset_search_open": sidebar.get("preset_search_open") is True,
            "collapsed_hosts": sorted({host for host in collapsed_hosts[:100]
                                      if type(host) is str and 0 < len(host) <= 253}),
            "views_collapsed": sidebar.get("views_collapsed") is True,
            "cameras_collapsed": sidebar.get("cameras_collapsed") is True,
            "views_percent": ratio if type(ratio) is int and 10 <= ratio <= 90 else 36,
        }
        session = doc.get("last_session")
        session = _validated_session(session)
        return {"version": 1, "grid": grid,
                **({"last_session": session} if session is not None else {}),
                "auto_connect": doc.get("auto_connect", False),
                "verified_hosts": sorted(set(hosts)),
                "verified_channels": channels, **({"sidebar": sidebar} if "sidebar" in doc else {})}
    except (OSError, ValueError, TypeError, UnicodeError):
        return {}


def _write(doc: dict, path: Path | None = None) -> None:
    target = path if path is not None else preferences_path()
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(
        prefix=".camwall-ui-", suffix=".tmp", dir=target.parent
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(doc, stream, indent=2, ensure_ascii=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def load_grid_preference(path: Path | None = None) -> int | None:
    return _read(path).get("grid")


def save_grid_preference(grid: int | None, path: Path | None = None) -> None:
    if grid is not None and (type(grid) is not int or grid not in SUPPORTED_LAYOUTS):
        raise ValueError("Unsupported grid preference")
    doc = _read(path) or {"version": 1, "grid": None,
                          "auto_connect": False, "verified_hosts": [],
                          "verified_channels": {}}
    doc["grid"] = grid
    _write(doc, path)


def load_auto_connect_preference(path: Path | None = None) -> bool:
    return _read(path).get("auto_connect", False)


def load_verified_hosts(path: Path | None = None) -> set[str]:
    return set(_read(path).get("verified_hosts", []))


def save_auto_connect_preference(enabled: bool, path: Path | None = None) -> None:
    if type(enabled) is not bool:
        raise ValueError("Auto-connect must be boolean")
    doc = _read(path) or {"version": 1, "grid": None,
                          "auto_connect": False, "verified_hosts": [],
                          "verified_channels": {}}
    doc["auto_connect"] = enabled
    _write(doc, path)


def save_verified_hosts(hosts: set[str], path: Path | None = None) -> None:
    if (len(hosts) > 100 or
            any(type(host) is not str or not 0 < len(host) <= 253
                for host in hosts)):
        raise ValueError("Invalid verified hosts")
    doc = _read(path) or {"version": 1, "grid": None,
                          "auto_connect": False, "verified_hosts": [],
                          "verified_channels": {}}
    doc["verified_hosts"] = sorted(hosts)
    _write(doc, path)


def load_verified_channels(path: Path | None = None) -> dict[str, list[int]]:
    """Last-known-working per-NVR channel IDs, not passwords or auth data."""
    return {
        host: list(channels)
        for host, channels in _read(path).get("verified_channels", {}).items()
    }


def save_verified_channels(
    channels: dict[str, list[int]], path: Path | None = None
) -> None:
    if (type(channels) is not dict or len(channels) > 100
            or any(type(host) is not str or not 0 < len(host) <= 253
                   or type(values) is not list or len(values) > 32
                   or any(type(value) is not int or not 0 <= value <= 9999
                          for value in values)
                   for host, values in channels.items())):
        raise ValueError("Invalid verified camera channels")
    doc = _read(path) or {"version": 1, "grid": None, "auto_connect": False,
                          "verified_hosts": [], "verified_channels": {}}
    doc["verified_channels"] = channels
    _write(doc, path)


def load_sidebar_preference(path: Path | None = None) -> tuple[bool, bool, int]:
    sidebar = _read(path).get("sidebar", {})
    return (sidebar.get("views_collapsed", False),
            sidebar.get("cameras_collapsed", False),
            sidebar.get("views_percent", 36))


def load_sidebar_details(path: Path | None = None) -> dict:
    return _read(path).get("sidebar", {})


def save_sidebar_preference(views: bool, cameras: bool, ratio: int,
                            path: Path | None = None, *,
                            width: int | None = None, rail_collapsed: bool | None = None,
                            preset_search_open: bool | None = None,
                            collapsed_hosts: set[str] | None = None) -> None:
    if type(views) is not bool or type(cameras) is not bool or type(ratio) is not int or not 10 <= ratio <= 90:
        raise ValueError("Invalid sidebar preference")
    doc = _read(path) or {"version": 1, "grid": None}
    sidebar = dict(doc.get("sidebar", {}))
    sidebar.update(views_collapsed=views, cameras_collapsed=cameras, views_percent=ratio)
    if width is not None:
        if type(width) is not int or not 230 <= width <= 520:
            raise ValueError("Invalid sidebar width")
        sidebar["width"] = width
    for name, value in (("rail_collapsed", rail_collapsed),
                        ("preset_search_open", preset_search_open)):
        if value is not None:
            if type(value) is not bool:
                raise ValueError("Invalid sidebar toggle")
            sidebar[name] = value
    if collapsed_hosts is not None:
        if len(collapsed_hosts) > 100 or any(type(host) is not str or not 0 < len(host) <= 253 for host in collapsed_hosts):
            raise ValueError("Invalid collapsed recorder groups")
        sidebar["collapsed_hosts"] = sorted(collapsed_hosts)
    doc["sidebar"] = sidebar
    _write(doc, path)


def _validated_session(value: object) -> dict | None:
    if not isinstance(value, dict):
        return None
    view_id = value.get("view_id")
    page = value.get("page")
    rotate = value.get("rotate")
    if (view_id is not None and (type(view_id) is not str or not 0 < len(view_id) <= 128)
            or type(page) is not int or not 0 <= page <= 10000
            or type(rotate) is not bool):
        return None
    return {"view_id": view_id, "page": page, "rotate": rotate}


def load_last_session(path: Path | None = None) -> dict | None:
    return _read(path).get("last_session")


def save_last_session(view_id: str | None, page: int, rotate: bool,
                      path: Path | None = None) -> None:
    session = _validated_session({"view_id": view_id, "page": page, "rotate": rotate})
    if session is None:
        raise ValueError("Invalid last session")
    doc = _read(path) or {"version": 1, "grid": None}
    doc["last_session"] = session
    _write(doc, path)
