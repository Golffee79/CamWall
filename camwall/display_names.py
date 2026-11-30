"""Local CAMERA display names, keyed by immutable recorder/channel identities.

Existing version 1 files containing recorder aliases are read for backwards
compatibility, but recorder aliases are ignored. NVRs always display their host.
No credentials are stored, and nothing is transmitted to any device.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import json
import os
import tempfile

from .layout_store import camera_key, parse_camera_key
from .local_store import default_profile_path

MAX_ALIAS_LENGTH = 64


def clean_alias(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("Name must be text")
    name = value.strip()
    if len(name) > MAX_ALIAS_LENGTH or any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        raise ValueError("Names must be at most 64 characters, on one line")
    return name


@dataclass
class DisplayNames:
    cameras: dict[str, str] = field(default_factory=dict)

    def validate(self) -> None:
        if len(self.cameras) > 1000:
            raise ValueError("Too many camera names")
        for key, label in self.cameras.items():
            parse_camera_key(key)
            if clean_alias(label) != label or not label:
                raise ValueError("Invalid camera name")

    def camera_name(self, host: str, channel: int, fallback: str) -> str:
        return self.cameras.get(camera_key(host, channel), fallback)

    def set_camera(self, host: str, channel: int, text: str, fallback: str) -> None:
        key = camera_key(host, channel)
        alias = clean_alias(text)
        if alias and alias != fallback:
            self.cameras[key] = alias
        else:
            self.cameras.pop(key, None)
        self.validate()


def name_path() -> Path:
    return default_profile_path().with_name("camera-display-names.json")


def load_names(path: Path | None = None) -> DisplayNames:
    path = path if path is not None else name_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return DisplayNames()
        # Legacy v1 stored both recorder and camera aliases. Ignore old NVR
        # labels, retaining camera names without rewriting the user's file.
        version = data.get("version")
        if version == 1:
            if set(data) != {"version", "recorders", "cameras"}:
                return DisplayNames()
            if not isinstance(data["recorders"], dict):
                return DisplayNames()
        elif version == 2:
            if set(data) != {"version", "cameras"}:
                return DisplayNames()
        else:
            return DisplayNames()
        if not isinstance(data["cameras"], dict):
            return DisplayNames()
        names = DisplayNames(data["cameras"])
        names.validate()
        return names
    except (OSError, UnicodeError, ValueError, TypeError):
        return DisplayNames()


def save_names(names: DisplayNames, path: Path | None = None) -> None:
    names.validate()
    target = path if path is not None else name_path()
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=target.parent, prefix=".camwall-names-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"version": 2, "cameras": names.cameras},
                      stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp, 0o600)
        os.replace(temp, target)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
