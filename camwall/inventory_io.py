"""Portable recorder inventory. No network access or automatic credential reads."""
from __future__ import annotations
from dataclasses import dataclass, field, replace
from pathlib import Path
import json
import os
import tempfile
import zipfile

from .onboarding import NVRSetup, validate_setup
from .profiles import NVRConfig, MAX_CAMERAS
from .display_names import DisplayNames, clean_alias
from .layout_store import camera_key
from .local_store import MAX_SAVED_NVRS

REC_HEADERS = ("NVR IP", "Protocol", "Username", "Password", "First CH", "Channels")
CAM_HEADERS = ("NVR IP", "Channel", "Camera Name")
MAGIC = b"CAMWALL-BACKUP-1\n"
MAX_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class Recorder:
    host: str
    protocol: str
    first_channel: int
    channel_count: int
    username: str = ""
    password: str | None = field(default=None, repr=False)

    def setup(self):
        return NVRSetup(self.host, self.protocol, self.username or "session-only",
                        self.password or "", self.first_channel, self.channel_count)


@dataclass
class Inventory:
    recorders: list[Recorder]
    names: dict[tuple[str, int], str]

    def validate(self):
        if not 1 <= len(self.recorders) <= MAX_SAVED_NVRS:
            raise ValueError("Inventory must contain 1–100 recorders.")
        hosts = {}
        total = 0
        for i, r in enumerate(self.recorders, 2):
            try:
                if type(r.first_channel) is not int or type(r.channel_count) is not int:
                    raise ValueError()
                validate_setup(r.setup())
                if r.host != r.host.strip() or r.host.casefold() in hosts:
                    raise ValueError()
                if not isinstance(r.username, str) or len(r.username) > 256:
                    raise ValueError()
                if r.password is not None and (not isinstance(r.password, str)
                        or not r.username.strip() or len(r.password) > 4096):
                    raise ValueError()
            except (ValueError, TypeError, AttributeError):
                raise ValueError(f"Recorders row {i}: invalid or duplicate recorder.") from None
            hosts[r.host.casefold()] = r
            total += r.channel_count
        if total > MAX_CAMERAS or len(self.names) > MAX_CAMERAS:
            raise ValueError("Maximum 1000 cameras.")
        for (host, ch), name in self.names.items():
            r = hosts.get(host.casefold())
            if (r is None or type(ch) is not int
                    or not r.first_channel <= ch < r.first_channel + r.channel_count
                    or clean_alias(name) != name):
                raise ValueError("Cameras: invalid recorder, channel or name.")


def _text(value, *, secret=False):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("Expected text (format passwords as Text in Excel).")
    return value if secret else value.strip()


def _number(value):
    if type(value) is not int:
        raise ValueError("Expected a whole number.")
    return value


def _rows(sheet, headers, limit):
    if sheet.max_row is None or sheet.max_column is None:
        raise ValueError(f"{sheet.title}: missing worksheet dimensions.")
    if sheet.max_row > limit + 1 or sheet.max_column > len(headers):
        raise ValueError(f"{sheet.title}: too many rows or columns.")
    sheet.reset_dimensions()
    rows = sheet.iter_rows(max_col=len(headers)+1)
    first = next(rows, ())
    if tuple(c.value for c in first[:len(headers)]) != headers or any(c.value is not None for c in first[len(headers):]):
        raise ValueError(f"{sheet.title}: incorrect headers. Use the template.")
    for i, row in enumerate(rows, 2):
        if i > limit + 1 or any(c.value is not None for c in row[len(headers):]):
            raise ValueError(f"{sheet.title}: invalid worksheet dimensions.")
        if all(c.value is None for c in row):
            continue
        if any(c.data_type in ("f", "e") for c in row):
            raise ValueError(f"{sheet.title} row {i}: formulas/errors are not allowed.")
        yield i, [c.value for c in row[:len(headers)]]


def read_excel(path):
    from openpyxl import load_workbook
    path = Path(path)
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("Workbook is too large.")
    with zipfile.ZipFile(path) as z:
        if sum(x.file_size for x in z.infolist()) > 32 * 1024 * 1024:
            raise ValueError("Workbook is too large when unpacked.")
    wb = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    try:
        if not {"Recorders", "Cameras"} <= set(wb.sheetnames):
            raise ValueError("Workbook needs Recorders and Cameras sheets.")
        recs = []
        for i, row in _rows(wb["Recorders"], REC_HEADERS, MAX_SAVED_NVRS):
            try:
                host, proto, user, pw, first, count = row
                recs.append(Recorder(_text(host), _text(proto).lower(), _number(first),
                                     _number(count), _text(user),
                                     _text(pw, secret=True) if pw is not None else None))
            except (ValueError, TypeError):
                raise ValueError(f"Recorders row {i}: invalid value or type.") from None
        names = {}
        lookup = {r.host.casefold(): r for r in recs}
        for i, row in _rows(wb["Cameras"], CAM_HEADERS, MAX_CAMERAS):
            try:
                host, ch, name = row
                r = lookup[_text(host).casefold()]
                ch = _number(ch)
                key = (r.host, ch)
                if key in names or not r.first_channel <= ch < r.first_channel+r.channel_count:
                    raise ValueError()
                names[key] = clean_alias(_text(name))
            except (ValueError, KeyError, TypeError):
                raise ValueError(f"Cameras row {i}: invalid/duplicate mapping or name.") from None
        inventory = Inventory(recs, names)
        inventory.validate()
        return inventory
    finally:
        wb.close()


def _atomic(path, writer):
    path = Path(path)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".camwall-export-")
    os.close(fd)
    try:
        writer(Path(temp))
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def write_excel(path, inventory=None, *, include_credentials=False):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = Workbook()
    rec = wb.active
    rec.title = "Recorders"
    cam = wb.create_sheet("Cameras")
    rec.append(REC_HEADERS)
    cam.append(CAM_HEADERS)
    if inventory is not None:
        inventory.validate()
        for r in inventory.recorders:
            # Export passwords only after explicit opt-in.
            rec.append((r.host, r.protocol, r.username, r.password if include_credentials else None, r.first_channel, r.channel_count))
        for (host, ch), name in inventory.names.items():
            cam.append((host, ch, name))
    else:
        # Blank template with instructions; no fake recorder can be imported.
        info = wb.create_sheet("Instructions")
        for line in (
            "One recorder per row. Protocol: dahua or dvrip.",
            "First CH and Channels are whole numbers; channels use 1-based numbering.",
            "Cameras: NVR IP must match Recorders; optional names (max 64 characters).",
            "Blank password preserves existing credentials; new recorders need login.",
            "Passwords in Excel are plaintext. Keep this workbook private.",
        ):
            info.append([line])
        info.column_dimensions["A"].width = 95
    for sheet, widths in ((rec, (27, 17, 20, 24, 13, 13)), (cam, (27, 13, 45))):
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="23465D")
        for i, width in enumerate(widths, 1):
            sheet.column_dimensions[chr(64+i)].width = width
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                # Force literal strings to prevent spreadsheet formula injection.
                if isinstance(cell.value, str):
                    cell.data_type = "s"
                    cell.number_format = "@"
    for column in ("A", "B", "C", "D"):
        rec.column_dimensions[column].number_format = "@"
    cam.column_dimensions["A"].number_format = "@"
    cam.column_dimensions["C"].number_format = "@"
    dv = DataValidation(type="list", formula1='"dahua,dvrip"', allow_blank=False)
    rec.add_data_validation(dv)
    dv.add("B2:B101")
    try:
        _atomic(path, wb.save)
    finally:
        wb.close()


def current_inventory(profiles, logins, names, *, credentials=False):
    recs, aliases = [], {}
    for p in profiles:
        login = logins.get(p.host)
        user = login.username if login else ""
        recs.append(Recorder(p.host, p.protocol, p.first_channel, p.channel_count,
                             user, login.password if credentials and user else None))
        for entry in p.entries():
            ch = entry.nvr_channel
            aliases[(p.host, ch)] = names.camera_name(p.host, ch, entry.name)
    return Inventory(recs, aliases)


def merge_inventory(inventory, profiles, logins, names, remember=False):
    """Pure preview: never touches disk/vault/network."""
    inventory.validate()
    by_host = {p.host.casefold(): p for p in profiles}
    result = dict(by_host)
    new_logins = dict(logins)
    new_names = DisplayNames(dict(names.cameras))
    changed = set()
    supplied = set()
    for r in inventory.recorders:
        key = r.host.casefold()
        old = by_host.get(key)
        host = old.host if old else r.host
        previous = logins.get(host)
        if r.password is None and old and r.username and previous and previous.username and r.username != previous.username:
            raise ValueError("A changed username requires a password.")
        if r.password is not None:
            cfg = NVRConfig(r.protocol, r.username, r.password)
            saved = bool(remember)
            supplied.add(host)
        elif previous and previous.username:
            cfg = NVRConfig(r.protocol, previous.username, previous.password)
            saved = old.remember_password if old else False
        else:
            cfg = NVRConfig(r.protocol, "", "")
            saved = old.remember_password if old else False
        setup = NVRSetup(host, r.protocol, cfg.username or "session-only", cfg.password,
                         r.first_channel, r.channel_count, saved)
        if old is None or (old.protocol, old.first_channel, old.channel_count) != (
                setup.protocol, setup.first_channel, setup.channel_count) or cfg != previous:
            changed.add(host)
        result[key] = setup
        new_logins[host] = cfg
        if old:
            for ch in range(old.first_channel, old.first_channel + old.channel_count):
                if not r.first_channel <= ch < r.first_channel + r.channel_count:
                    new_names.cameras.pop(camera_key(host, ch), None)
        for (source, ch), name in inventory.names.items():
            if source.casefold() == key and name:
                new_names.set_camera(host, ch, name, f"Channel {ch:02d}")
    final = list(result.values())
    if len(final) > MAX_SAVED_NVRS or sum(p.channel_count for p in final) > MAX_CAMERAS:
        raise ValueError("Merged inventory exceeds 100 recorders or 1000 cameras.")
    new_names.validate()
    return final, new_logins, new_names, changed, supplied


def _key(passphrase, salt):
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(passphrase.encode("utf-8"))


def write_backup(path, inventory, passphrase):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if len(passphrase) < 8:
        raise ValueError("Use a backup passphrase of at least 8 characters.")
    inventory.validate()
    data = json.dumps({"recorders": [vars(r) for r in inventory.recorders],
                       "cameras": [[h, c, n] for (h, c), n in inventory.names.items()]},
                      ensure_ascii=False).encode()
    salt, nonce = os.urandom(16), os.urandom(12)
    encrypted = AESGCM(_key(passphrase, salt)).encrypt(nonce, data, MAGIC)
    _atomic(path, lambda p: p.write_bytes(MAGIC + salt + nonce + encrypted))


def read_backup(path, passphrase):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.exceptions import InvalidTag
    path = Path(path)
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("Backup is too large.")
    blob = path.read_bytes()
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC)+44:
        raise ValueError("Unsupported backup format.")
    raw = blob[len(MAGIC):]
    try:
        data = json.loads(AESGCM(_key(passphrase, raw[:16])).decrypt(
            raw[16:28], raw[28:], MAGIC))
        inventory = Inventory([Recorder(**r) for r in data["recorders"]],
                              {(h, c): n for h, c, n in data["cameras"]})
        if len(inventory.names) != len(data["cameras"]):
            raise ValueError()
        inventory.validate()
        return inventory
    except (InvalidTag, ValueError, TypeError, KeyError, AttributeError):
        raise ValueError("Incorrect passphrase or invalid backup.") from None
