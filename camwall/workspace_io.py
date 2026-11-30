"""Versioned, credential-free workspace interchange and local merge planning."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
import json
import os
from pathlib import Path
import tempfile

from .inventory_io import Inventory, Recorder, current_inventory, merge_inventory, MAX_BYTES, _atomic, _key
from .layout_store import LayoutLibrary, ViewLayout, camera_key, parse_camera_key, save_layouts
from .display_names import save_names
from .local_store import default_profile_path, save_profiles

FORMAT = "camwall-workspace"
VERSION = 1
ENCRYPTED_MAGIC = b"CAMWALL-WORKSPACE-1\n"


@dataclass
class Workspace:
    inventory: Inventory | None
    layouts: LayoutLibrary
    include_layouts: bool = True

    def validate(self, *, allow_credentials=False):
        self.layouts.validate()
        if type(self.include_layouts) is not bool or (not self.include_layouts and self.layouts != LayoutLibrary()):
            raise ValueError("Invalid workspace scope.")
        if self.inventory is not None:
            self.inventory.validate()
            if not allow_credentials and any(r.username or r.password is not None for r in self.inventory.recorders):
                raise ValueError("Workspace cannot contain login credentials.")


def build_workspace(profiles, names, layouts, *, include_inventory=True, include_layouts=True):
    inventory = current_inventory(profiles, {}, names) if profiles and include_inventory else None
    workspace = Workspace(inventory, layouts.clone() if include_layouts else LayoutLibrary(), include_layouts)
    workspace.validate()
    return workspace


def _encode_workspace(workspace, *, encrypted=False):
    workspace.validate(allow_credentials=encrypted)
    inv = workspace.inventory
    fields = ("host", "protocol", "first_channel", "channel_count")
    if encrypted:
        fields += ("username", "password")
    doc = {
        "format": FORMAT, "version": VERSION,
        "inventory": None if inv is None else {
            "recorders": [{k: getattr(r, k) for k in fields} for r in inv.recorders],
            "cameras": [[h, c, n] for (h, c), n in sorted(inv.names.items())],
        },
        "layouts": asdict(workspace.layouts) if workspace.include_layouts else None,
    }
    data = json.dumps(doc, ensure_ascii=False, indent=2).encode("utf-8")
    if len(data) > MAX_BYTES - (64 if encrypted else 0):
        raise ValueError("Workspace is too large.")
    return data


def write_workspace(path, workspace):
    data = _encode_workspace(workspace)
    _atomic(path, lambda p: p.write_bytes(data))


def write_encrypted_workspace(path, workspace, passphrase):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if len(passphrase) < 8:
        raise ValueError("Use a passphrase of at least 8 characters.")
    data = _encode_workspace(workspace, encrypted=True)
    salt, nonce = os.urandom(16), os.urandom(12)
    ciphertext = AESGCM(_key(passphrase, salt)).encrypt(nonce, data, ENCRYPTED_MAGIC)
    _atomic(path, lambda p: p.write_bytes(ENCRYPTED_MAGIC + salt + nonce + ciphertext))


def is_encrypted_workspace(path):
    with Path(path).open("rb") as stream:
        return stream.read(len(ENCRYPTED_MAGIC)) == ENCRYPTED_MAGIC


def read_encrypted_workspace(path, passphrase):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.exceptions import InvalidTag
    with Path(path).open("rb") as stream:
        blob = stream.read(MAX_BYTES + 1)
    if len(blob) > MAX_BYTES or not blob.startswith(ENCRYPTED_MAGIC) or len(blob) < len(ENCRYPTED_MAGIC)+44:
        raise ValueError("Invalid encrypted workspace.")
    raw = blob[len(ENCRYPTED_MAGIC):]
    try:
        data = AESGCM(_key(passphrase, raw[:16])).decrypt(raw[16:28], raw[28:], ENCRYPTED_MAGIC)
        return _decode_workspace(data, encrypted=True)
    except (InvalidTag, ValueError):
        raise ValueError("Incorrect passphrase or invalid workspace.") from None


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate workspace field.")
        result[key] = value
    return result


def is_workspace_file(path):
    with Path(path).open("rb") as stream:
        return stream.read(64).lstrip().startswith(b"{")


def read_workspace(path):
    with Path(path).open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Workspace is too large.")
    return _decode_workspace(data)


def _decode_workspace(data, *, encrypted=False):
    try:
        doc = json.loads(data, object_pairs_hook=_unique_object)
        if (not isinstance(doc, dict) or set(doc) != {"format", "version", "inventory", "layouts"}
                or doc["format"] != FORMAT or type(doc["version"]) is not int
                or doc["version"] != VERSION):
            raise ValueError()
        raw = doc["inventory"]
        inventory = None
        if raw is not None:
            if set(raw) != {"recorders", "cameras"} or not isinstance(raw["recorders"], list) or not isinstance(raw["cameras"], list):
                raise ValueError()
            for r in raw["recorders"]:
                fields = {"host", "protocol", "first_channel", "channel_count"}
                if encrypted:
                    fields |= {"username", "password"}
                if set(r) != fields:
                    raise ValueError()
            names = {(h, c): n for h, c, n in raw["cameras"]}
            if len(names) != len(raw["cameras"]):
                raise ValueError()
            inventory = Inventory([Recorder(**r) for r in raw["recorders"]], names)
        raw = doc["layouts"]
        if raw is None:
            workspace = Workspace(inventory, LayoutLibrary(), False)
            workspace.validate(allow_credentials=encrypted)
            return workspace
        if set(raw) != {"views", "default_id", "rotation_mode", "rotation_ids", "rotation_minutes", "startup_id"} or not isinstance(raw["views"], list):
            raise ValueError()
        library = LayoutLibrary(**{**raw, "views": [ViewLayout(**v) for v in raw["views"]]})
        workspace = Workspace(inventory, library)
        workspace.validate(allow_credentials=encrypted)
        return workspace
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
        raise ValueError("Invalid or unsupported workspace file.") from None


@dataclass
class MergePlan:
    profiles: list
    logins: dict
    names: object
    layouts: LayoutLibrary
    changed: set
    missing: int
    new_views: int
    updated_views: int
    supplied: set = field(default_factory=set)


def plan_merge(workspace, profiles, logins, names, layouts, *, import_playlist=True, allow_credentials=False):
    workspace.validate(allow_credentials=allow_credentials)
    changed = set()
    supplied = set()
    if workspace.inventory is not None:
        # Merge must not silently shrink or change an existing recorder.
        existing = {p.host.casefold(): p for p in profiles}
        for r in workspace.inventory.recorders:
            p = existing.get(r.host.casefold())
            if p and (p.protocol, p.first_channel, p.channel_count) != (r.protocol, r.first_channel, r.channel_count):
                raise ValueError("Recorder configuration conflict. Resolve the channel range or protocol in Recorders first.")
        inventory = workspace.inventory
        if allow_credentials:
            inventory = Inventory([
                replace(r, username="", password=None)
                if (existing.get(r.host.casefold()) and
                    (existing[r.host.casefold()].remember_password or
                     getattr(logins.get(existing[r.host.casefold()].host), "username", "")))
                else r for r in inventory.recorders], inventory.names)
        profiles, logins, names, changed, supplied = merge_inventory(
            inventory, profiles, logins, names)
    else:
        profiles, logins = list(profiles), dict(logins)
    result = layouts.clone()
    incoming = workspace.layouts.clone()
    hosts = {p.host.casefold(): p.host for p in profiles}
    available = {camera_key(p.host, ch) for p in profiles
                 for ch in range(p.first_channel, p.first_channel + p.channel_count)}
    missing = set()
    new_views = updated_views = 0
    for view in incoming.views:
        for page in view.pages:
            for index, key in enumerate(page):
                if key is not None:
                    host, channel = parse_camera_key(key)
                    page[index] = camera_key(hosts.get(host.casefold(), host), channel)
                    if page[index] not in available:
                        missing.add(page[index])
        old = result.get(view.id)
        used = {v.name.casefold() for v in result.views if v.id != view.id}
        base = view.name.strip()
        candidate = base
        suffix = 2
        while candidate.casefold() in used:
            tail = f" ({suffix})"
            candidate = base[:64-len(tail)] + tail
            suffix += 1
        view.name = candidate
        if old is None:
            result.views.append(view)
            new_views += 1
        else:
            if old != view:
                updated_views += 1
            result.views[result.views.index(old)] = view
    if import_playlist and workspace.include_layouts:
        result.rotation_mode = incoming.rotation_mode
        result.rotation_ids = incoming.rotation_ids
        result.rotation_minutes = incoming.rotation_minutes
        result.startup_id = incoming.startup_id
        result.default_id = incoming.default_id or result.default_id
    elif workspace.include_layouts and result.default_id is None and result.views:
        result.default_id = result.views[0].id
    result.validate()
    return MergePlan(profiles, logins, names, result, changed, len(missing), new_views, updated_views, supplied)


def commit_merge(plan, root=None):
    """Stage all local config writes, retain a private backup, roll back on I/O failure."""
    root = Path(root) if root is not None else default_profile_path().parent
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    files = {"nvr-profiles.json": (save_profiles, plan.profiles),
             "camera-display-names.json": (save_names, plan.names),
             "camera-layouts.json": (save_layouts, plan.layouts)}
    with tempfile.TemporaryDirectory(prefix=".workspace-stage-", dir=root) as folder:
        stage = Path(folder)
        for name, (writer, value) in files.items():
            writer(value, stage / name)
        backups = root / "workspace-backups"
        backups.mkdir(mode=0o700, exist_ok=True)
        backup = Path(tempfile.mkdtemp(prefix="before-import-", dir=backups))
        for name in files:
            target = root / name
            if target.exists():
                data = target.read_bytes()
                (backup / name).write_bytes(data)
                os.chmod(backup / name, 0o600)
        committed = []
        try:
            for name in files:
                os.replace(stage / name, root / name)
                committed.append(name)
        except OSError:
            for name in reversed(committed):
                old = backup / name
                if old.exists():
                    _atomic(root / name, lambda p: p.write_bytes(old.read_bytes()))
                else:
                    (root / name).unlink(missing_ok=True)
            raise
        return backup
