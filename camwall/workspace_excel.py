"""Editable, credential-free Excel workspace; legacy inventory remains separate."""
from pathlib import Path
import tempfile
import uuid
import zipfile

from .inventory_io import (
    MAX_BYTES, MAX_SAVED_NVRS, MAX_CAMERAS, REC_HEADERS, CAM_HEADERS,
    _atomic, _rows, _text, _number, read_excel, write_excel,
)
from .layout_store import LayoutLibrary, ViewLayout, MAX_VIEWS, MAX_PAGES, camera_key, parse_camera_key
from .workspace_io import Workspace

PRESETS = ("Preset key", "Preset name", "Grid", "Pages", "Preset ID")
SLOTS = ("Preset key", "Page", "Slot", "NVR IP", "Channel")
ROTATION = ("Mode", "Interval (min)", "Default preset", "Startup preset", "Play order", "Preset key")
SHEETS = {"Presets", "Preset Layout", "Rotation"}
GRIDS = {"1x1": 1, "2x2": 4, "3x3": 9, "4x4": 16}
MAX_ASSIGNMENTS = MAX_VIEWS * MAX_CAMERAS


def _open(path):
    from openpyxl import load_workbook
    path = Path(path)
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("Workbook is too large.")
    with zipfile.ZipFile(path) as archive:
        if sum(i.file_size for i in archive.infolist()) > 32 * 1024 * 1024:
            raise ValueError("Workbook is too large when unpacked.")
    return load_workbook(path, read_only=True, data_only=False, keep_links=False)


def is_workspace_excel(path):
    wb = _open(path)
    try:
        found = SHEETS.intersection(wb.sheetnames)
        if found and found != SHEETS:
            raise ValueError("Workspace needs Presets, Preset Layout and Rotation sheets.")
        return bool(found)
    finally:
        wb.close()


def write_workspace_excel(path, workspace, *, include_credentials=False):
    from openpyxl import load_workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    from openpyxl.utils import get_column_letter
    workspace.validate(allow_credentials=include_credentials)
    library = workspace.layouts
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder) / "inventory.xlsx"
        write_excel(base, workspace.inventory, include_credentials=include_credentials)
        wb = load_workbook(base)
        try:
            presets = wb.create_sheet("Presets")
            slots = wb.create_sheet("Preset Layout")
            rotation = wb.create_sheet("Rotation")
            keys = {v.id: f"P{i:03d}" for i, v in enumerate(library.views, 1)}
            grids = {v: k for k, v in GRIDS.items()}
            presets.append(PRESETS)
            slots.append(SLOTS)
            rotation.append(ROTATION)
            for view in library.views:
                key = keys[view.id]
                presets.append((key, view.name, grids[view.size], len(view.pages), view.id))
                for page, cells in enumerate(view.pages, 1):
                    for slot, identity in enumerate(cells, 1):
                        if identity is not None:
                            host, channel = parse_camera_key(identity)
                            slots.append((key, page, slot, host, channel))
            rotation.append((library.rotation_mode if workspace.include_layouts else "keep", library.rotation_minutes,
                             keys.get(library.default_id), keys.get(library.startup_id)))
            for order, ident in enumerate(library.rotation_ids, 1):
                rotation.append((None, None, None, None, order, keys[ident]))
            info = wb["Instructions"] if "Instructions" in wb.sheetnames else wb.create_sheet("Instructions")
            info.delete_rows(1, info.max_row)
            for line in (
                "CamWall editable workspace: recorders, camera names, presets and rotation.",
                "Recorders and Cameras: use the existing headers. Login columns are optional.",
                "Excel login columns are plaintext. Keep this workbook private; encrypted backup is recommended.",
                "Presets: unique key (e.g. P001), name, grid, page count. Keep Preset ID when editing.",
                "New presets: leave Preset ID blank. Use a unique key and name.",
                "Preset Layout: one occupied slot per row. Page and Slot start at 1.",
                "Delete a slot row to make it empty. Use Preset key (not name) in the layout and rotation.",
                "Rotation: first data row contains settings; subsequent rows contain play order and key only.",
                "Modes: current, all, presets, both, once; keep = do not change presets or rotation. Interval: 5,10,15,20,25,30 minutes.",
                "Import merges: omitted existing presets and recorders remain. Existing login stays local.",
                "Missing cameras are reported in the preview; their slot references remain saved.",
            ):
                info.append([line])
            info.column_dimensions["A"].width = 110
            for sheet, widths in ((presets, (16, 34, 12, 12, 38)),
                                  (slots, (16, 10, 10, 30, 12)),
                                  (rotation, (16, 18, 20, 20, 15, 16))):
                sheet.freeze_panes = "A2"
                sheet.auto_filter.ref = sheet.dimensions
                for cell in sheet[1]:
                    cell.font = Font(bold=True, color="FFFFFF")
                    cell.fill = PatternFill("solid", fgColor="23465D")
                for i, width in enumerate(widths, 1):
                    sheet.column_dimensions[get_column_letter(i)].width = width
                for row in sheet.iter_rows(min_row=2):
                    for cell in row:
                        if isinstance(cell.value, str):
                            cell.data_type = "s"
                            cell.number_format = "@"
            for sheet, formula, cells in (
                (presets, '"1x1,2x2,3x3,4x4"', "C2:C33"),
                (rotation, '"current,all,presets,both,once,keep"', "A2"),
                (rotation, '"5,10,15,20,25,30"', "B2"),
            ):
                dv = DataValidation(type="list", formula1=formula, allow_blank=False,
                                    showErrorMessage=True)
                sheet.add_data_validation(dv)
                dv.add(cells)
            if slots.max_row > MAX_ASSIGNMENTS + 1:
                raise ValueError("Too many preset assignments for Excel.")
            _atomic(path, wb.save)
        finally:
            wb.close()


def read_workspace_excel(path, *, allow_credentials=False):
    wb = _open(path)
    try:
        if not (SHEETS | {"Recorders", "Cameras"}) <= set(wb.sheetnames):
            raise ValueError("Incomplete workspace workbook.")
        recorders = list(_rows(wb["Recorders"], REC_HEADERS, MAX_SAVED_NVRS))
        # A workspace never carries credentials. Legacy inventory handles login imports.
        if not allow_credentials and any(_text(row[2]) or row[3] not in (None, "") for _, row in recorders):
            raise ValueError("Leave Username and Password blank in a workspace workbook.")
        cameras = list(_rows(wb["Cameras"], CAM_HEADERS, MAX_CAMERAS))
        if not recorders and cameras:
            raise ValueError("Camera names require matching recorder rows.")
        inventory = read_excel(path) if recorders else None
        # read_excel interprets an explicitly empty password string differently from None.
        if inventory:
            inventory.validate()
        library = LayoutLibrary()
        views = {}
        names = set()
        for i, row in _rows(wb["Presets"], PRESETS, MAX_VIEWS):
            key, name, grid, pages, ident = row
            try:
                key, name, ident = _text(key), _text(name), _text(ident)
                if not key or len(key) > 64 or key.casefold() in views or name.casefold() in names:
                    raise ValueError()
                size = GRIDS[_text(grid).lower()]
                pages = _number(pages)
                if not 1 <= pages <= MAX_PAGES:
                    raise ValueError()
                view = ViewLayout(ident or uuid.uuid4().hex, name, size, [[None]*size for _ in range(pages)])
                view.validate()
                views[key.casefold()] = view
                names.add(name.casefold())
                library.views.append(view)
            except (ValueError, KeyError, TypeError):
                raise ValueError(f"Presets row {i}: invalid key, name, grid, page count or ID.") from None
        occupied = set()
        for i, row in _rows(wb["Preset Layout"], SLOTS, MAX_ASSIGNMENTS):
            try:
                key, page, slot, host, channel = row
                view = views[_text(key).casefold()]
                page, slot = _number(page), _number(slot)
                if not 1 <= page <= len(view.pages) or not 1 <= slot <= view.size:
                    raise ValueError()
                position = (view.id, page, slot)
                if position in occupied:
                    raise ValueError()
                occupied.add(position)
                view.pages[page-1][slot-1] = camera_key(_text(host), _number(channel))
            except (ValueError, KeyError, TypeError):
                raise ValueError(f"Preset Layout row {i}: invalid or duplicate slot.") from None
        rows = list(_rows(wb["Rotation"], ROTATION, MAX_VIEWS+1))
        if not rows or rows[0][0] != 2:
            raise ValueError("Rotation needs settings in row 2.")
        def ref(value):
            key = _text(value).casefold()
            return views[key].id if key else None
        try:
            mode, minutes, default, startup, order, key = rows[0][1]
            if order is not None or key is not None:
                raise ValueError()
            if _text(mode).lower() == "keep":
                if library.views or len(rows) != 1 or default is not None or startup is not None:
                    raise ValueError()
                workspace = Workspace(inventory, LayoutLibrary(), False)
                workspace.validate(allow_credentials=allow_credentials)
                return workspace
            library.rotation_mode = _text(mode).lower()
            library.rotation_minutes = _number(minutes)
            library.default_id = ref(default)
            library.startup_id = ref(startup)
            playlist = {}
            for _, row in rows[1:]:
                if any(v is not None for v in row[:4]):
                    raise ValueError()
                order, ident = _number(row[4]), ref(row[5])
                if order < 1 or order in playlist or not ident:
                    raise ValueError()
                playlist[order] = ident
            if sorted(playlist) != list(range(1, len(playlist)+1)):
                raise ValueError()
            library.rotation_ids = [playlist[i] for i in sorted(playlist)]
            if library.rotation_mode in ("presets", "once", "both") and not library.rotation_ids:
                raise ValueError()
            workspace = Workspace(inventory, library)
            workspace.validate(allow_credentials=allow_credentials)
            return workspace
        except (ValueError, KeyError, TypeError):
            raise ValueError("Invalid rotation settings, duplicate camera assignment or preset ID.") from None
    finally:
        wb.close()
