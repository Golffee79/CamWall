"""Versioned, non-secret, editable CCTV camera view layouts.

Layouts are only local UI preferences. Camera identity is recorder host plus
one-based channel; it remains stable as the inventory list is reordered.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import copy
import json
import os
import tempfile
import uuid

from .local_store import default_profile_path

MAX_VIEWS = 32
MAX_PAGES = 1000  # Up to 1000 cameras in a 1x1 grid.
MAX_SLOTS = 16
SIZES = (1, 4, 9, 16)


def camera_key(host: str, channel: int) -> str:
    if not host or not isinstance(host, str) or len(host) > 253:
        raise ValueError("Invalid recorder host")
    if type(channel) is not int or not 1 <= channel <= 10000:
        raise ValueError("Invalid channel number")
    return json.dumps([host, channel], separators=(",", ":"), ensure_ascii=True)


def parse_camera_key(key: str) -> tuple[str, int]:
    if not isinstance(key, str) or len(key) > 320:
        raise ValueError("Invalid camera key")
    try:
        host, channel = json.loads(key)
    except (ValueError, TypeError) as exc:
        raise ValueError("Invalid camera key") from exc
    if camera_key(host, channel) != key:
        raise ValueError("Non-canonical camera key")
    return host, channel


@dataclass
class ViewLayout:
    id: str
    name: str
    size: int = 16
    pages: list[list[str | None]] = field(default_factory=lambda: [[None] * 16])

    def validate(self) -> None:
        if not isinstance(self.id, str) or len(self.id) != 32 or any(c not in "0123456789abcdef" for c in self.id):
            raise ValueError("Invalid view ID")
        if not isinstance(self.name, str) or not 0 < len(self.name.strip()) <= 64:
            raise ValueError("Invalid view name")
        if type(self.size) is not int or self.size not in SIZES:
            raise ValueError("Invalid view grid")
        if not isinstance(self.pages, list) or not 1 <= len(self.pages) <= MAX_PAGES:
            raise ValueError("Invalid number of view pages")
        seen = set()
        for page in self.pages:
            if not isinstance(page, list) or len(page) != self.size:
                raise ValueError("Every page needs exactly grid-size slots")
            for key in page:
                if key is not None:
                    parse_camera_key(key)
                    if key in seen:
                        raise ValueError("Camera is assigned more than once in a view")
                    seen.add(key)

    def flatten(self) -> list[str | None]:
        return [key for page in self.pages for key in page]


@dataclass
class LayoutLibrary:
    views: list[ViewLayout] = field(default_factory=list)
    default_id: str | None = None
    rotation_mode: str = "current"
    rotation_ids: list[str] = field(default_factory=list)
    rotation_minutes: int = 5
    startup_id: str | None = None

    def validate(self) -> None:
        if len(self.views) > MAX_VIEWS:
            raise ValueError("Too many views")
        ids = set()
        for view in self.views:
            view.validate()
            if view.id in ids:
                raise ValueError("Duplicate view ID")
            ids.add(view.id)
        if self.default_id is not None and self.default_id not in ids:
            raise ValueError("Default layout not found")
        if self.startup_id is not None and self.startup_id not in ids:
            raise ValueError("Startup layout not found")
        if self.rotation_mode not in ("current", "all", "presets", "both", "once"):
            raise ValueError("Invalid rotation mode")
        if type(self.rotation_minutes) is not int or self.rotation_minutes not in (5, 10, 15, 20, 25, 30):
            raise ValueError("Invalid rotation interval")
        if not isinstance(self.rotation_ids, list) or any(not isinstance(x, str) or x not in ids for x in self.rotation_ids) or len(set(self.rotation_ids)) != len(self.rotation_ids):
            raise ValueError("Invalid rotation playlist")

    def new_view(self, name: str, size: int = 16) -> ViewLayout:
        view = ViewLayout(uuid.uuid4().hex, name, size, [[None] * size])
        view.validate()
        if len(self.views) >= MAX_VIEWS:
            raise ValueError("Maximum 32 views")
        self.views.append(view)
        if self.default_id is None:
            self.default_id = view.id
        return view

    def get(self, view_id: str | None) -> ViewLayout | None:
        return next((v for v in self.views if v.id == view_id), None)

    def remove(self, view_id: str) -> None:
        self.views = [v for v in self.views if v.id != view_id]
        self.rotation_ids = [x for x in self.rotation_ids if x != view_id]
        if self.startup_id == view_id:
            self.startup_id = None
        if self.default_id == view_id:
            self.default_id = self.views[0].id if self.views else None

    def clone(self) -> "LayoutLibrary":
        return copy.deepcopy(self)


def layout_path() -> Path:
    return default_profile_path().with_name("camera-layouts.json")


def load_layouts(path: Path | None = None) -> LayoutLibrary:
    target = path if path is not None else layout_path()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("version") != 1:
            return LayoutLibrary()
        views = []
        for raw in data["views"]:
            if not isinstance(raw, dict) or set(raw) != {"id", "name", "size", "pages"}:
                return LayoutLibrary()
            views.append(ViewLayout(**raw))
        library = LayoutLibrary(views, data.get("default_id"),
                                data.get("rotation_mode", "current"),
                                data.get("rotation_ids", []),
                                data.get("rotation_minutes", 5),
                                data.get("startup_id"))
        library.validate()
        return library
    except (OSError, UnicodeError, ValueError, TypeError, KeyError):
        return LayoutLibrary()


def save_layouts(library: LayoutLibrary, path: Path | None = None) -> None:
    library.validate()
    target = path if path is not None else layout_path()
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".camwall-layout-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({
                "version": 1, "default_id": library.default_id,
                "rotation_mode": library.rotation_mode,
                "rotation_ids": library.rotation_ids,
                "rotation_minutes": library.rotation_minutes,
                "startup_id": library.startup_id,
                "views": [
                    {"id": v.id, "name": v.name, "size": v.size, "pages": v.pages}
                    for v in library.views
                ],
            }, stream, ensure_ascii=True, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
