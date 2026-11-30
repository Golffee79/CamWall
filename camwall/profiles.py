"""Camera inventory model and NVR-only source mapping.

No filesystem writes or network I/O. Secrets remain session-local. Camera
records may be loaded from user-selected CSV or CCTV inventory XLSX.
"""
from __future__ import annotations
import csv
from dataclasses import dataclass
from typing import TextIO
from urllib.parse import quote

MAX_CAMERAS = 1000
MAX_NAME_LENGTH = 120
MAX_URL_LENGTH = 4096


@dataclass(frozen=True)
class CameraProfile:
    name: str
    rtsp_url: str


@dataclass(frozen=True)
class Source:
    protocol: str                # "dvrip" or "rtsp"
    address: str                 # host or RTSP URL
    username: str = ""
    password: str = ""
    channel: int = 0            # DVRIP channel, 0-based
    label: str = "CAMERA"
    needs_login: bool = False


@dataclass(frozen=True)
class CameraEntry:
    name: str
    nvr_group: str
    direct: Source | None
    fallback: Source | None
    location: str = ""
    nvr_channel: int | None = None  # 1-based inventory mapping


@dataclass(frozen=True)
class NVRConfig:
    protocol: str                 # "dvrip" or "dahua"
    username: str
    password: str


def nvr_source(
    entry: CameraEntry, config: NVRConfig, *, main_stream: bool = False
) -> Source | None:
    """Convert NVR/Channel mapping into a live source without touching camera IP.

    Does not verify whether NVR actually owns the requested channel.
    """
    if (entry.nvr_group == "Ungrouped" or entry.nvr_channel is None):
        return None
    channel = entry.nvr_channel
    if config.protocol == "dvrip":
        return Source(
            "dvrip", entry.nvr_group, config.username, config.password,
            channel=channel - 1, label="NVR",
        )
    if config.protocol == "dahua":
        return Source(
            "rtsp", _dahua_url(
                entry.nvr_group, channel, config.username, config.password,
                subtype=0 if main_stream else 1,
            ), label="NVR",
        )
    return None


def read_profiles_csv(handle: TextIO) -> list[CameraProfile]:
    """Legacy name,rtsp_url CSV import. No connections or local persistence."""
    reader = csv.DictReader(handle)
    if not reader.fieldnames:
        raise ValueError("CSV is empty or missing a header")
    fields = {field.strip().lower() for field in reader.fieldnames if field}
    if not {"name", "rtsp_url"} <= fields:
        raise ValueError("CSV needs name and rtsp_url header columns")
    lookup = {field.strip().lower(): field for field in reader.fieldnames if field}
    profiles: list[CameraProfile] = []
    for line, row in enumerate(reader, start=2):
        if len(profiles) >= MAX_CAMERAS:
            raise ValueError("Maximum 1000 cameras per import")
        if None in row:
            raise ValueError(f"Unexpected extra column at row {line}")
        name = (row.get(lookup["name"]) or "").strip()
        url = (row.get(lookup["rtsp_url"]) or "").strip()
        if not name and not url:
            continue
        if not name or len(name) > MAX_NAME_LENGTH:
            raise ValueError(f"Invalid camera name at row {line}")
        if not url.startswith("rtsp://") or len(url) > MAX_URL_LENGTH:
            raise ValueError(f"Invalid RTSP URL at row {line}")
        profiles.append(CameraProfile(name=name, rtsp_url=url))
    if not profiles:
        raise ValueError("No camera records in CSV")
    return profiles


def csv_entries(handle: TextIO) -> list[CameraEntry]:
    """Imports legacy URLs with optional nvr_group and fallback_rtsp_url.

    Values are never included in validation errors.
    """
    reader = csv.DictReader(handle)
    if not reader.fieldnames:
        raise ValueError("CSV needs headers")
    keys = {x.strip().lower(): x for x in reader.fieldnames if x}
    if not {"name", "rtsp_url"} <= keys.keys():
        raise ValueError("CSV needs name and rtsp_url headers")
    result = []
    for line, row in enumerate(reader, 2):
        if len(result) >= MAX_CAMERAS:
            raise ValueError("Maximum 1000 cameras per import")
        if None in row:
            raise ValueError(f"Invalid CSV row {line}")
        def field(key):
            return str(row.get(keys[key]) or "").strip() if key in keys else ""
        name = field("name")
        direct_url = field("rtsp_url")
        nvr_url = field("fallback_rtsp_url")
        if not name and not direct_url:
            continue
        if not name or len(name) > MAX_NAME_LENGTH:
            raise ValueError(f"Invalid camera name at row {line}")
        for url in (direct_url, nvr_url):
            if url and (not url.startswith("rtsp://") or len(url) > MAX_URL_LENGTH):
                raise ValueError(f"Invalid RTSP URL at row {line}")
        result.append(CameraEntry(
            name=name,
            nvr_group=field("nvr_group") or "Ungrouped",
            direct=Source("rtsp", direct_url) if direct_url else None,
            fallback=Source("rtsp", nvr_url, label="NVR") if nvr_url else None,
        ))
    if not result:
        raise ValueError("No camera records found")
    return result


def _dahua_url(
    host: str, channel: int, username: str, password: str, *, subtype: int = 1
) -> str:
    # Standard Dahua RTSP template. Device-specific compatibility not yet proven.
    auth = (f"{quote(username, safe='')}:{quote(password, safe='')}@"
            if username else "")
    return (
        f"rtsp://{auth}{host}:554/cam/realmonitor"
        f"?channel={channel}&subtype={subtype}"
    )
