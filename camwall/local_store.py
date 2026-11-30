"""Local NVR inventory storage: addresses/channels only, never credentials."""
from __future__ import annotations

import json
import os
from pathlib import Path

from PyQt6.QtCore import QStandardPaths

from .onboarding import NVRSetup, validate_setup

SCHEMA_VERSION = 1
MAX_SAVED_NVRS = 100


def default_profile_path() -> Path:
    directory = QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppConfigLocation
    )
    return Path(directory) / "camwall" / "nvr-profiles.json"


def load_profiles(path: Path | None = None) -> list[NVRSetup]:
    destination = path or default_profile_path()
    try:
        blob = destination.read_text(encoding="utf-8")
        doc = json.loads(blob)
        if (not isinstance(doc, dict)
                or doc.get("version") != SCHEMA_VERSION
                or not isinstance(doc.get("nvrs"), list)
                or len(doc["nvrs"]) > MAX_SAVED_NVRS):
            return []
        setups = []
        hosts = set()
        total = 0
        for record in doc["nvrs"]:
            if not isinstance(record, dict):
                return []
            # Secrets are intentionally not read, even if extra keys are supplied.
            if (not isinstance(record.get("host"), str)
                    or not isinstance(record.get("protocol"), str)
                    or type(record.get("first_channel")) is not int
                    or type(record.get("channel_count")) is not int):
                return []
            setup = NVRSetup(
                host=record["host"],
                protocol=record["protocol"],
                username="session-only",
                password="",
                first_channel=record["first_channel"],
                channel_count=record["channel_count"],
                remember_password=record.get("remember_password") is True,
            )
            validate_setup(setup)
            if setup.host in hosts:
                return []
            hosts.add(setup.host)
            total += setup.channel_count
            if total > 1000:
                return []
            setups.append(setup)
        return setups
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return []


def save_profiles(setups: list[NVRSetup], path: Path | None = None) -> None:
    if len(setups) > MAX_SAVED_NVRS:
        raise ValueError("Too many NVR profiles")
    hosts = set()
    total = 0
    records = []
    for setup in setups:
        validate_setup(setup)
        if setup.host in hosts:
            raise ValueError("Duplicate NVR host")
        hosts.add(setup.host)
        total += setup.channel_count
        if total > 1000:
            raise ValueError("Too many cameras")
        records.append({
            "host": setup.host,
            "protocol": setup.protocol,
            "first_channel": setup.first_channel,
            "channel_count": setup.channel_count,
            "remember_password": setup.remember_password,
        })
    destination = path or default_profile_path()
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    data = json.dumps(
        {"version": SCHEMA_VERSION, "nvrs": records},
        ensure_ascii=True, indent=2,
    )
    # Atomic replacement prevents half-written inventory on power loss.
    import tempfile
    fd, temporary = tempfile.mkstemp(
        dir=destination.parent, prefix=".camwall-", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(data + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
