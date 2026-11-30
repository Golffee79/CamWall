"""Unified configuration import and export dialogs."""
from pathlib import Path
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QFileDialog, QFrame, QGridLayout)
from .icons import set_button_icon
from .controls import SelectionCheckBox


def label(text, style=None):
    item = QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setWordWrap(True)
    if style:
        item.setObjectName(style)
    return item


def footer(dialog, layout, title):
    row = QHBoxLayout()
    row.addStretch()
    cancel = QPushButton("Cancel")
    set_button_icon(cancel, "x")
    cancel.clicked.connect(dialog.reject)
    accept = QPushButton(title)
    accept.setObjectName("primary")
    set_button_icon(accept, "upload" if title == "Export" else "download", color="#081923")
    accept.clicked.connect(dialog.accept)
    row.addWidget(cancel)
    row.addWidget(accept)
    layout.addLayout(row)
    return accept


class ExportDialog(QDialog):
    def __init__(self, parent=None, *, has_recorders=True):
        super().__init__(parent)
        self.setWindowTitle("Export")
        self.setFixedWidth(460)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        root.addWidget(label("Export Excel", "pageTitle"))
        root.addWidget(label("Save an editable .xlsx workbook with your CamWall configuration.", "meta"))
        root.addWidget(label("Include"))
        self.recorders = SelectionCheckBox("Recorders and cameras")
        self.recorders.setChecked(has_recorders)
        self.recorders.setEnabled(has_recorders)
        self.presets = SelectionCheckBox("Presets and rotation playlist")
        self.presets.setChecked(True)
        root.addWidget(self.recorders)
        root.addWidget(self.presets)
        self.credentials = SelectionCheckBox("Include available login credentials")
        root.addWidget(self.credentials)
        self.notice = label("", "meta")
        root.addWidget(self.notice)
        self.export = footer(self, root, "Export")
        for control in (self.recorders, self.presets, self.credentials):
            control.toggled.connect(self.sync)
        self.sync()

    def sync(self):
        enabled = self.recorders.isChecked()
        if not enabled:
            self.credentials.setChecked(False)
        self.credentials.setVisible(enabled)
        self.notice.setText("Excel stores passwords as plaintext. Keep the file private."
                            if self.credentials.isChecked() else "Login credentials are not included.")
        self.export.setEnabled(self.recorders.isChecked() or self.presets.isChecked())

    def selection(self):
        return (self.recorders.isChecked(), self.presets.isChecked(), self.credentials.isChecked())


class ImportDialog(QDialog):
    def __init__(self, parent=None, *, template_callback=None):
        super().__init__(parent)
        self.setWindowTitle("Import")
        self.setFixedWidth(460)
        self.setAcceptDrops(True)
        self.path = None
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        root.addWidget(label("Import configuration", "pageTitle"))
        panel = QFrame()
        panel.setObjectName("importDropZone")
        panel.setStyleSheet("""
            QFrame#importDropZone { background: #16232F; border: 1px solid #304456; border-radius: 8px; }
            QFrame#importDropZone QLabel { background: transparent; border: none; }
        """)
        area = QVBoxLayout(panel)
        area.setContentsMargins(24, 26, 24, 26)
        title = label("Drop a file here")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        area.addWidget(title)
        desc = label("Excel (.xlsx) · legacy .camwall accepted", "meta")
        desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        area.addWidget(desc)
        browse = QPushButton("Browse files")
        set_button_icon(browse, "download")
        browse.clicked.connect(self.browse)
        area.addWidget(browse)
        root.addWidget(panel)
        row = QHBoxLayout()
        row.addWidget(label("Starting from scratch?", "meta"), 1)
        template = QPushButton("Excel template")
        template.setObjectName("importTemplate")
        set_button_icon(template, "download", size=18)
        if template_callback:
            template.clicked.connect(template_callback)
        else:
            template.setEnabled(False)
        row.addWidget(template)
        root.addLayout(row)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("importCancel")
        set_button_icon(cancel, "x", size=18)
        cancel.clicked.connect(self.reject)
        root.addWidget(cancel, alignment=Qt.AlignmentFlag.AlignRight)

    @staticmethod
    def valid_path(path):
        return Path(path).suffix.lower() in (".xlsx", ".camwall") and Path(path).is_file()

    def choose(self, path):
        if self.valid_path(path):
            self.path = path
            self.accept()
            return True
        return False

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import configuration", "",
                                              "Excel workbook (*.xlsx);;Legacy CamWall backup (*.camwall)")
        if path:
            self.choose(path)

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile() and self.valid_path(urls[0].toLocalFile()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile() and self.choose(urls[0].toLocalFile()):
            event.acceptProposedAction()
        else:
            event.ignore()


def review_workspace(parent, path, workspace, plan, profiles, names, layouts, *, encrypted=False):
    dialog = QDialog(parent)
    dialog.setWindowTitle("Review import")
    dialog.setMinimumWidth(480)
    root = QVBoxLayout(dialog)
    root.setContentsMargins(20, 18, 20, 18)
    root.setSpacing(12)
    root.addWidget(label("Review import", "pageTitle"))
    root.addWidget(label(Path(path).name))
    root.addWidget(label("File validated successfully", "meta"))
    grid = QGridLayout()
    for i, text in enumerate(("", "New", "Updated", "Unchanged")):
        grid.addWidget(label(text, "meta"), 0, i)
    previous = {p.host.casefold(): p for p in profiles}
    incoming = workspace.inventory
    recs = incoming.recorders if incoming else []
    new_recs = sum(r.host.casefold() not in previous for r in recs)
    old_cameras = {(p.host.casefold(), ch): names.camera_name(p.host, ch, f"Channel {ch:02d}")
                   for p in profiles for ch in range(p.first_channel, p.first_channel+p.channel_count)}
    new_cams = updated_cams = same_cams = 0
    if incoming:
        for r in recs:
            for ch in range(r.first_channel, r.first_channel+r.channel_count):
                key = (r.host.casefold(), ch)
                name = incoming.names.get((r.host, ch))
                if key not in old_cameras:
                    new_cams += 1
                elif name and name != old_cameras[key]:
                    updated_cams += 1
                else:
                    same_cams += 1
    count = len(workspace.layouts.views)
    for row, (name, new, changed, same) in enumerate((
        ("Recorders", new_recs, 0, len(recs)-new_recs),
        ("Cameras", new_cams, updated_cams, same_cams),
        ("Presets", plan.new_views, plan.updated_views, count-plan.new_views-plan.updated_views),
    ), 1):
        for col, value in enumerate((name, new, changed, same)):
            grid.addWidget(label(str(value)), row, col)
    root.addLayout(grid)
    root.addWidget(label(f"{plan.missing} unavailable camera references. Empty slots remain saved."
                         if plan.missing else "No configuration conflicts."))
    root.addWidget(label("Existing presets and recorders omitted from the file are kept."))
    if workspace.include_layouts:
        root.addWidget(label("Rotation playlist and startup view will be updated."))
    remember = SelectionCheckBox("Remember imported logins on this device")
    remember.setObjectName("rememberImportedLogins")
    if plan.supplied:
        root.addWidget(label(f"{len(plan.supplied)} recorder(s) include new login credentials."))
        if Path(path).suffix.lower() == ".xlsx":
            root.addWidget(label("This Excel file contains plaintext logins. Keep it private.", "meta"))
        root.addWidget(remember)
        root.addWidget(label("Save securely in the system vault; otherwise logins are session-only.", "meta"))
    else:
        root.addWidget(label("Existing logins are preserved.", "meta"))
    root.addWidget(label("Automatic backup before import. Live streams will stop; no connection starts automatically.", "meta"))
    footer(dialog, root, "Import")
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    return accepted, bool(accepted and plan.supplied and remember.isChecked())
