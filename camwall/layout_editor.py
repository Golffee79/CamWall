"""Modal camera wall layout editor. All editing is local and connection-free."""
from __future__ import annotations

from PyQt6.QtCore import Qt, QPoint, QMimeData, pyqtSignal, QRect
from PyQt6.QtGui import QDrag, QMouseEvent, QPainter, QColor, QPen, QFont
from PyQt6.QtWidgets import (
    QDialog, QHBoxLayout, QVBoxLayout, QLabel, QPushButton, QListWidget,
    QListWidgetItem, QWidget, QGridLayout,
    QMenu, QLineEdit, QFrame, QStackedWidget, QScrollArea, QSizePolicy,
)

from .dialogs import QMessageBox, QInputDialog
from .layout_store import (
    LayoutLibrary, ViewLayout, camera_key, parse_camera_key, MAX_PAGES,
    SIZES,
)
from .icons import set_button_icon
from .controls import ChevronComboBox

MIME = "application/x-camwall-layout-camera"


class CameraPalette(QListWidget):
    """Only explicit editor interaction can initiate a camera drag."""
    def startDrag(self, supported_actions):
        item = self.currentItem()
        if item is None:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        if not key:
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(MIME, key.encode("utf-8"))
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)


class LayoutSlot(QPushButton):
    dropped = pyqtSignal(int, str, int)
    context_requested = pyqtSignal(int, QPoint)

    def __init__(self, index: int):
        super().__init__()
        self.slot_index = index
        self.key: str | None = None
        self.camera_display = ""
        self.recorder_display = ""
        self._press_position: QPoint | None = None
        self.setAcceptDrops(True)
        self.setMinimumSize(120, 75)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setToolTip("Click to assign selected camera · drag to swap · right-click to remove")

    def update_camera(self, key: str | None, label: str) -> None:
        self.key = key
        self.setText("")
        if key is None:
            self.camera_display = "Add camera"
            self.recorder_display = "Drag a source here"
        else:
            parts = label.split(" · ", 1)
            self.camera_display = parts[0]
            self.recorder_display = parts[1] if len(parts) > 1 else "Camera unavailable"
        self.setToolTip(label if key else "Drop a camera, or select one on the left")
        self.update()

    def paintEvent(self, event) -> None:
        # Render all four edges symmetrically; avoid GTK native button
        # clipping and visually separate camera name from its NVR identity.
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bounds = self.rect().adjusted(2, 2, -2, -2)
        p.setPen(QPen(QColor("#567F98" if self.key else "#36556A"), 2))
        p.setBrush(QColor("#172A39" if self.key else "#101E2B"))
        p.drawRoundedRect(bounds, 9, 9)
        if self.underMouse():
            p.setPen(QPen(QColor("#92DCF0"), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(bounds, 9, 9)
        area = self.rect().adjusted(12, 9, -12, -9)
        p.setPen(QColor("#84BED4"))
        head_font = QFont(self.font())
        head_font.setPointSize(9)
        head_font.setBold(True)
        p.setFont(head_font)
        p.drawText(QRect(area.x(), area.y(), area.width(), 18),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"SLOT {self.slot_index + 1:02d}")
        name_font = QFont(self.font())
        name_font.setPointSize(10)
        name_font.setBold(True)
        p.setFont(name_font)
        p.setPen(QColor("#F0F8FC" if self.key else "#85A5B8"))
        name = p.fontMetrics().elidedText(
            self.camera_display, Qt.TextElideMode.ElideRight, area.width()
        )
        middle = area.y() + max(24, (area.height() - 24) // 2)
        p.drawText(QRect(area.x(), middle, area.width(), 20),
                   Qt.AlignmentFlag.AlignCenter, name)
        p.setPen(QColor("#95B3C5"))
        sub_font = QFont(self.font())
        sub_font.setPointSize(8)
        p.setFont(sub_font)
        recorder = p.fontMetrics().elidedText(
            self.recorder_display, Qt.TextElideMode.ElideMiddle, area.width()
        )
        p.drawText(QRect(area.x(), area.bottom() - 17, area.width(), 17),
                   Qt.AlignmentFlag.AlignCenter, recorder)
        p.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self.context_requested.emit(self.slot_index, event.globalPosition().toPoint())
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_position = event.pos()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if (self.key is not None and self._press_position is not None
                and (event.buttons() & Qt.MouseButton.LeftButton)
                and (event.pos() - self._press_position).manhattanLength() > 8):
            self._press_position = None
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(MIME, self.key.encode("utf-8"))
            mime.setData("application/x-camwall-slot", str(self.slot_index).encode())
            drag.setMimeData(mime)
            drag.exec(Qt.DropAction.MoveAction)
        super().mouseMoveEvent(event)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        self.dragEnterEvent(event)

    def dropEvent(self, event) -> None:
        try:
            key = bytes(event.mimeData().data(MIME)).decode("utf-8")
            parse_camera_key(key)
            source_slot = -1
            if event.mimeData().hasFormat("application/x-camwall-slot"):
                source_slot = int(bytes(event.mimeData().data("application/x-camwall-slot")))
        except (ValueError, UnicodeError):
            event.ignore()
            return
        self.dropped.emit(self.slot_index, key, source_slot)
        event.acceptProposedAction()


class LayoutEditor(QDialog):
    """Transactional editor: only accepted, explicitly saved snapshots apply."""
    def __init__(self, library: LayoutLibrary, entries, parent=None, display_names=None):
        super().__init__(parent)
        self.setWindowTitle("Edit camera layouts")
        self.setMinimumSize(980, 640)
        self.resize(1180, 760)
        self.library = library.clone()
        self.entries = list(entries)
        self.labels = {
            camera_key(e.nvr_group, e.nvr_channel):
                f"{display_names.camera_name(e.nvr_group, e.nvr_channel, e.name) if display_names else e.name} · {e.nvr_group} / CH {e.nvr_channel:02d}"
            for e in entries if e.nvr_channel is not None
        }
        self.current_id = self.library.default_id
        if not self.current_id and self.library.views:
            self.current_id = self.library.views[0].id
        self.page = 0
        self._draft_id = None
        self._undo: list[tuple[LayoutLibrary, str | None, int]] = []
        self._redo: list[tuple[LayoutLibrary, str | None, int]] = []

        self.setObjectName("layoutEditor")
        self.setStyleSheet("""
            QDialog#layoutEditor { background: #0A1018; color: #EAF2F7; }
            QFrame#editorHeader, QFrame#editorBottom {
                background: #111B26; border: none;
            }
            QFrame#editorHeader { border-bottom: 1px solid #293948; }
            QFrame#editorBottom { border-top: 1px solid #293948; }
            QFrame#editorSources, QFrame#editorCanvas {
                background: #111D29; border: 1px solid #304456;
                border-radius: 10px;
            }
            QLabel#editorEyebrow { color: #75BED4; font-size: 10px; font-weight: 700; }
            QLabel#editorTitle { color: #F5F9FB; font-size: 19px; font-weight: 700; }
            QLabel#editorSection { color: #EDF6FA; font-size: 13px; font-weight: 700; }
            QLabel#editorMuted { color: #9FB5C5; font-size: 11px; }
            QLabel#editorEmptyTitle { color: #F0F7FA; font-size: 21px; font-weight: 700; }
            QLineEdit#cameraSearch {
                background: #132332; border: 1px solid #38566B;
                border-radius: 8px; min-height: 25px; padding: 7px 12px;
                color: #EAF2F7; selection-background-color: #3B91AE;
            }
            QLineEdit#cameraSearch:hover { border-color: #6795AE; }
            QLineEdit#cameraSearch:focus { border: 2px solid #78D3EE; padding: 6px 11px; }
            QPushButton#editorAction {
                background: #1B2D3D; color: #E4F1F8;
                border: 1px solid #365269; border-radius: 8px;
                min-height: 29px; padding: 6px 12px;
            }
            QPushButton#editorAction:hover {
                background: #2B485D; border: 1px solid #78BDDB;
            }
            QPushButton#editorAction:disabled { color: #708899; background: #15212D; border-color: #273B4A; }
            QPushButton#editorPrimary {
                background: #3B91AE; color: #07141A;
                border: 1px solid #6BC7E0; border-radius: 8px;
                min-height: 30px; padding: 7px 16px; font-weight: 700;
            }
            QPushButton#editorPrimary:hover { background: #6AC2DC; border-color: #B5E8F6; }
            QPushButton#editorDanger {
                background: #38252F; color: #F0B1BB;
                border: 1px solid #7B4756; border-radius: 8px;
                min-height: 29px; padding: 6px 11px;
            }
            QPushButton#editorDanger:hover { background: #75414D; color: white; border-color: #D990A0; }
            QComboBox {
                background: #172735; color: #EAF2F7;
                border: 1px solid #45657A; border-radius: 8px;
                min-height: 30px; padding: 5px 34px 5px 10px;
            }
            QComboBox:hover { border-color: #73B4CF; }
            QComboBox:focus { border: 1px solid #78D3EE; }
            QComboBox:disabled { color: #738999; background: #13212C; border-color: #2A4150; }
            QComboBox::drop-down {
                background: #263E50; border-left: 1px solid #3F6378;
                width: 30px; border-top-right-radius: 7px;
                border-bottom-right-radius: 7px;
            }
            QComboBox::down-arrow { image: none; }
            QComboBox QAbstractItemView {
                background: #172735; color: #EAF2F7;
                selection-background-color: #326181;
                border: 1px solid #47667B;
            }
            QScrollBar:vertical { width: 8px; background: #111F2B; }
            QScrollBar::handle:vertical {
                background: #416277; border-radius: 4px; min-height: 30px;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
        """)

        main = QVBoxLayout(self)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)

        header_bar = QFrame()
        header_bar.setObjectName("editorHeader")
        header_layout = QHBoxLayout(header_bar)
        header_layout.setContentsMargins(20, 13, 20, 13)
        header_layout.setSpacing(12)
        title_block = QVBoxLayout()
        title_block.setSpacing(3)
        eyebrow = QLabel("CAMWALL / LAYOUT MANAGER")
        eyebrow.setObjectName("editorEyebrow")
        title_block.addWidget(eyebrow)
        title = QLabel("Arrange cameras")
        title.setObjectName("editorTitle")
        title_block.addWidget(title)
        header_layout.addLayout(title_block)
        header_layout.addStretch()
        subtitle = QLabel("Changes are saved locally · NVR settings unchanged")
        subtitle.setObjectName("editorMuted")
        header_layout.addWidget(subtitle)
        main.addWidget(header_bar)

        work = QVBoxLayout()
        work.setContentsMargins(18, 14, 18, 14)
        work.setSpacing(12)
        main.addLayout(work, 1)

        # First row: choose a named layout or manage saved views.
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        views_label = QLabel("SAVED VIEW")
        views_label.setObjectName("editorEyebrow")
        toolbar.addWidget(views_label)
        self.views_combo = ChevronComboBox()
        self.views_combo.setMinimumWidth(220)
        self.views_combo.setToolTip("Switch between saved layouts")
        self.views_combo.currentIndexChanged.connect(self._choose_view)
        toolbar.addWidget(self.views_combo)
        for label, icon, callback, kind in (
            ("New preset", "plus", self.new_view, "editorPrimary"),
            ("Duplicate", "grid", self.duplicate_view, "editorAction"),
            ("Rename", "edit", self.rename_view, "editorAction"),
            ("Delete", "trash", self.delete_view, "editorDanger"),
            ("Set startup", "check", self.set_default, "editorAction"),
        ):
            button = QPushButton(label)
            button.setObjectName(kind)
            set_button_icon(button, icon,
                            color="#07141A" if kind == "editorPrimary" else "#DCEAF3")
            button.clicked.connect(callback)
            toolbar.addWidget(button)
        toolbar.addStretch()
        work.addLayout(toolbar)

        # Main content mirrors CamWall's normal camera sidebar + video wall.
        body = QHBoxLayout()
        body.setSpacing(12)
        left_panel = QFrame()
        left_panel.setObjectName("editorSources")
        left_panel.setFixedWidth(294)
        left = QVBoxLayout(left_panel)
        left.setContentsMargins(12, 14, 12, 12)
        left.setSpacing(10)
        left_heading = QLabel("CAMERA SOURCES")
        left_heading.setObjectName("editorEyebrow")
        left.addWidget(left_heading)
        self.search = QLineEdit()
        self.search.setObjectName("cameraSearch")
        self.search.setPlaceholderText("Search cameras or recorders...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter_palette)
        left.addWidget(self.search)
        hint = QLabel("Drag a camera onto any slot")
        hint.setObjectName("editorMuted")
        left.addWidget(hint)
        self.palette = CameraPalette()
        self.palette.setObjectName("layoutCameraPalette")
        self.palette.setStyleSheet(
            "QListWidget#layoutCameraPalette { background: #0E1925;"
            " color: #DCEBF4; border: none; border-radius: 8px; outline: 0; }"
            "QListWidget#layoutCameraPalette::item { color: #DCEBF4;"
            " background: #192B3B; padding: 9px 9px; margin: 2px 1px;"
            " border-radius: 6px; }"
            "QListWidget#layoutCameraPalette::item:hover { background: #2A4B60; }"
            "QListWidget#layoutCameraPalette::item:selected {"
            " background: #326181; color: white; }"
        )
        self.palette.setDragEnabled(True)
        self.palette.itemDoubleClicked.connect(self._add_next)
        for key, label in self.labels.items():
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.palette.addItem(item)
        left.addWidget(self.palette, 1)
        body.addWidget(left_panel)

        canvas = QFrame()
        canvas.setObjectName("editorCanvas")
        right = QVBoxLayout(canvas)
        right.setContentsMargins(12, 12, 12, 12)
        right.setSpacing(10)

        controls = QHBoxLayout()
        controls.setSpacing(7)
        label = QLabel("CAMERA WALL")
        label.setObjectName("editorSection")
        controls.addWidget(label)
        controls.addStretch()
        grid_label = QLabel("GRID")
        grid_label.setObjectName("editorEyebrow")
        controls.addWidget(grid_label)
        self.grid_combo = ChevronComboBox()
        self.grid_combo.setFixedWidth(105)
        self.grid_combo.setToolTip("Choose 1×1, 2×2, 3×3 or 4×4 grid")
        for count in SIZES:
            side = int(count ** .5)
            self.grid_combo.addItem(f"{side} × {side}", count)
        self.grid_combo.currentIndexChanged.connect(self.change_grid)
        controls.addWidget(self.grid_combo)
        self.page_label = QLabel("01 / 01")
        self.page_label.setObjectName("editorMuted")
        self.page_label.setMinimumWidth(64)
        self.page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        controls.addWidget(self.page_label)
        for text, icon, cb, tip in (
            ("", "chevron-left", self.previous_page, "Previous page"),
            ("", "chevron-right", self.next_page, "Next page"),
            ("Add page", "plus", self.add_page, "Add a blank page"),
            ("", "trash", self.remove_page, "Remove current page"),
            ("", "arrow-left", self.move_page_left, "Move page earlier"),
            ("", "chevron-right", self.move_page_right, "Move page later"),
        ):
            button = QPushButton(text)
            button.setObjectName("editorAction")
            set_button_icon(button, icon)
            button.setToolTip(tip)
            if not text:
                button.setFixedWidth(39)
            button.clicked.connect(cb)
            controls.addWidget(button)
        right.addLayout(controls)

        # True empty state: no misleading disabled grid without any view.
        self.wall_stack = QStackedWidget()
        empty = QWidget()
        empty_layout = QVBoxLayout(empty)
        empty_layout.setContentsMargins(16, 16, 16, 16)
        empty_layout.setSpacing(10)
        empty_layout.addStretch()
        empty_icon = QLabel("▦")
        empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_icon.setStyleSheet("color: #78BDDB; font-size: 48px;")
        empty_layout.addWidget(empty_icon)
        empty_title = QLabel("Create your first camera layout")
        empty_title.setObjectName("editorEmptyTitle")
        empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(empty_title)
        empty_copy = QLabel(
            "Group cameras from different recorders into your own wall.\n"
            "Choose a grid, arrange positions, and save it for next time."
        )
        empty_copy.setObjectName("editorMuted")
        empty_copy.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(empty_copy)
        new_first = QPushButton("Create layout")
        new_first.setObjectName("editorPrimary")
        set_button_icon(new_first, "plus", color="#07141A")
        new_first.clicked.connect(self.new_view)
        empty_layout.addWidget(new_first, alignment=Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addStretch()
        self.wall_stack.addWidget(empty)
        self.wall = QWidget()
        self.grid = QGridLayout(self.wall)
        self.grid.setContentsMargins(2, 2, 2, 2)
        self.grid.setSpacing(8)
        self.wall_stack.addWidget(self.wall)
        right.addWidget(self.wall_stack, 1)

        footer = QHBoxLayout()
        footer.setSpacing(7)
        self.undo_button = QPushButton("Undo")
        self.redo_button = QPushButton("Redo")
        for button, icon, callback in (
            (self.undo_button, "arrow-left", self.undo),
            (self.redo_button, "chevron-right", self.redo),
        ):
            button.setObjectName("editorAction")
            set_button_icon(button, icon)
            button.clicked.connect(callback)
            footer.addWidget(button)
        clear = QPushButton("Clear page")
        clear.setObjectName("editorAction")
        set_button_icon(clear, "trash")
        clear.setToolTip("Remove all cameras from this page; Undo restores them")
        clear.clicked.connect(self.reset_page)
        footer.addWidget(clear)
        footer.addStretch()
        footer_hint = QLabel("Drag to swap · Right-click to remove")
        footer_hint.setObjectName("editorMuted")
        footer.addWidget(footer_hint)
        right.addLayout(footer)
        body.addWidget(canvas, 1)
        work.addLayout(body, 1)

        bottom_bar = QFrame()
        bottom_bar.setObjectName("editorBottom")
        bottom = QHBoxLayout(bottom_bar)
        bottom.setContentsMargins(20, 11, 20, 11)
        bottom.setSpacing(9)
        note = QLabel("Changes apply only after saving")
        note.setObjectName("editorMuted")
        bottom.addWidget(note)
        bottom.addStretch()
        cancel = QPushButton("Cancel")
        cancel.setObjectName("editorAction")
        set_button_icon(cancel, "x")
        cancel.clicked.connect(self.reject)
        bottom.addWidget(cancel)
        save = QPushButton("Save layouts")
        save.setObjectName("editorPrimary")
        set_button_icon(save, "save", color="#07141A")
        save.clicked.connect(self._save)
        bottom.addWidget(save)
        main.addWidget(bottom_bar)

        self._refresh()

    def _view(self) -> ViewLayout | None:
        return self.library.get(self.current_id)

    def _snapshot(self):
        self._undo.append((self.library.clone(), self.current_id, self.page))
        if len(self._undo) > 80:
            self._undo.pop(0)
        self._redo.clear()

    def _refresh(self):
        self.views_combo.blockSignals(True)
        self.views_combo.clear()
        for view in self.library.views:
            self.views_combo.addItem(
                ("★ " if view.id == self.library.default_id else "") + view.name,
                view.id,
            )
        pos = self.views_combo.findData(self.current_id)
        if pos >= 0:
            self.views_combo.setCurrentIndex(pos)
        self.views_combo.blockSignals(False)
        self._render()

    def _render(self):
        while self.grid.count():
            item = self.grid.takeAt(0)
            if widget := item.widget():
                widget.deleteLater()
        view = self._view()
        self.undo_button.setEnabled(bool(self._undo))
        self.redo_button.setEnabled(bool(self._redo))
        self.grid_combo.blockSignals(True)
        if view:
            self.grid_combo.setCurrentIndex(self.grid_combo.findData(view.size))
        self.grid_combo.setEnabled(bool(view))
        self.grid_combo.blockSignals(False)
        if not view:
            self.wall_stack.setCurrentIndex(0)
            self.page_label.setText("— / —")
            return
        self.wall_stack.setCurrentIndex(1)
        self.page = min(self.page, len(view.pages) - 1)
        self.page_label.setText(f"Page {self.page + 1:02d} / {len(view.pages):02d}")
        side = int(view.size ** .5)
        for i, key in enumerate(view.pages[self.page]):
            slot = LayoutSlot(i)
            slot.update_camera(key, self.labels.get(key, "Camera unavailable · " + (str(key)[:30] if key else "")))
            slot.clicked.connect(lambda _=False, index=i: self.assign_selected(index))
            slot.dropped.connect(self.drop_camera)
            slot.context_requested.connect(self.slot_menu)
            self.grid.addWidget(slot, i // side, i % side)

    def _choose_view(self, index: int):
        self.current_id = self.views_combo.itemData(index)
        self.page = 0
        self._render()

    def _filter_palette(self, term: str):
        for i in range(self.palette.count()):
            item = self.palette.item(i)
            item.setHidden(term.casefold() not in item.text().casefold())

    def begin_blank_preset(self, size):
        """Create an unsaved blank draft. Naming is deferred until Save."""
        self._snapshot()
        view = self.library.new_view("Untitled preset", size)
        self._draft_id = view.id
        self.current_id, self.page = view.id, 0
        self._refresh()

    def new_view(self):
        name, ok = QInputDialog.getText(self, "New layout", "Layout name:")
        if not ok or not name.strip():
            return
        self._snapshot()
        try:
            view = self.library.new_view(name.strip())
        except ValueError as exc:
            self.undo()
            QMessageBox.warning(self, "Invalid layout", str(exc))
            return
        self.current_id, self.page = view.id, 0
        self._refresh()

    def duplicate_view(self):
        view = self._view()
        if not view:
            return
        self._snapshot()
        try:
            other = self.library.new_view(view.name + " copy", view.size)
        except ValueError as exc:
            self.undo()
            QMessageBox.warning(self, "Cannot duplicate", str(exc))
            return
        other.pages = [page[:] for page in view.pages]
        self.current_id, self.page = other.id, 0
        self._refresh()

    def rename_view(self):
        view = self._view()
        if not view:
            return
        name, ok = QInputDialog.getText(self, "Rename layout", "Layout name:", text=view.name)
        if not ok or not 0 < len(name.strip()) <= 64:
            return
        self._snapshot()
        view.name = name.strip()
        self._refresh()

    def delete_view(self):
        if not self._view():
            return
        if QMessageBox.question(self, "Delete layout", "Delete this saved layout?",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self._snapshot()
        self.library.remove(self.current_id)
        self.current_id = self.library.default_id
        self.page = 0
        self._refresh()

    def set_default(self):
        if self._view() and (self.library.default_id != self.current_id or self.library.startup_id != self.current_id):
            self._snapshot()
            self.library.default_id = self.current_id
            self.library.startup_id = self.current_id
            self._refresh()

    def change_grid(self, _index: int):
        view = self._view()
        if not view:
            return
        size = self.grid_combo.currentData()
        if view.size == size:
            return
        self._snapshot()
        old = view.flatten()
        view.size = size
        view.pages = [old[i:i + size] + [None] * max(0, size - len(old[i:i + size]))
                      for i in range(0, len(old), size)]
        if len(view.pages) > MAX_PAGES:
            self.undo()
            QMessageBox.warning(self, "Too many pages", f"Grid change would exceed {MAX_PAGES} pages.")
            return
        self.page = 0
        self._render()

    def previous_page(self):
        if self._view() and self.page > 0:
            self.page -= 1
            self._render()

    def next_page(self):
        if self._view() and self.page + 1 < len(self._view().pages):
            self.page += 1
            self._render()

    def add_page(self):
        view = self._view()
        if not view or len(view.pages) >= MAX_PAGES:
            return
        self._snapshot()
        view.pages.insert(self.page + 1, [None] * view.size)
        self.page += 1
        self._render()

    def remove_page(self):
        view = self._view()
        if not view or len(view.pages) == 1:
            return
        self._snapshot()
        view.pages.pop(self.page)
        self.page = min(self.page, len(view.pages) - 1)
        self._render()

    def reset_page(self):
        view = self._view()
        if view and any(key is not None for key in view.pages[self.page]):
            self._snapshot()
            view.pages[self.page] = [None] * view.size
            self._render()

    def move_page_left(self):
        view = self._view()
        if view and self.page > 0:
            self._snapshot()
            view.pages[self.page - 1], view.pages[self.page] = view.pages[self.page], view.pages[self.page - 1]
            self.page -= 1
            self._render()

    def move_page_right(self):
        view = self._view()
        if view and self.page + 1 < len(view.pages):
            self._snapshot()
            view.pages[self.page + 1], view.pages[self.page] = view.pages[self.page], view.pages[self.page + 1]
            self.page += 1
            self._render()

    def _add_next(self, item):
        view = self._view()
        if not view:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        for page_index, page in enumerate(view.pages):
            if key in page:
                self.page = page_index
                self._render()
                return
        for page_index, page in enumerate(view.pages):
            if None in page:
                self._snapshot()
                self.page = page_index
                page[page.index(None)] = key
                self._render()
                return
        if len(view.pages) < MAX_PAGES:
            self.add_page()
            view.pages[self.page][0] = key
            self._render()

    def assign_selected(self, index: int):
        item = self.palette.currentItem()
        if item and not item.isHidden():
            self.drop_camera(index, item.data(Qt.ItemDataRole.UserRole), -1)

    def drop_camera(self, target: int, key: str, origin: int):
        view = self._view()
        if not view or not 0 <= target < view.size:
            return
        try:
            parse_camera_key(key)
        except ValueError:
            return
        page = view.pages[self.page]
        if origin == target:
            return
        self._snapshot()
        if 0 <= origin < view.size and page[origin] == key:
            page[origin], page[target] = page[target], page[origin]
        else:
            # Dragging from the source list moves a camera already assigned
            # anywhere in this view, rather than opening the same stream twice.
            old_position = next((
                (page_index, slot_index)
                for page_index, slots in enumerate(view.pages)
                for slot_index, existing in enumerate(slots)
                if existing == key
            ), None)
            if old_position is not None:
                old_page, old_slot = old_position
                view.pages[old_page][old_slot] = page[target]
            page[target] = key
        self._render()

    def slot_menu(self, index: int, location: QPoint):
        view = self._view()
        if not view:
            return
        menu = QMenu(self)
        remove = menu.addAction("Remove camera")
        left = menu.addAction("Swap with previous")
        right = menu.addAction("Swap with next")
        remove.setEnabled(view.pages[self.page][index] is not None)
        left.setEnabled(index > 0)
        right.setEnabled(index + 1 < view.size)
        chosen = menu.exec(location)
        if chosen is None:
            return
        self._snapshot()
        page = view.pages[self.page]
        if chosen == remove:
            page[index] = None
        elif chosen == left:
            page[index], page[index - 1] = page[index - 1], page[index]
        elif chosen == right:
            page[index], page[index + 1] = page[index + 1], page[index]
        self._render()

    def undo(self):
        if not self._undo:
            return
        self._redo.append((self.library.clone(), self.current_id, self.page))
        self.library, self.current_id, self.page = self._undo.pop()
        self._refresh()

    def redo(self):
        if not self._redo:
            return
        self._undo.append((self.library.clone(), self.current_id, self.page))
        self.library, self.current_id, self.page = self._redo.pop()
        self._refresh()

    def _save(self):
        draft = self.library.get(self._draft_id)
        if draft is not None:
            if not any(draft.flatten()):
                QMessageBox.warning(self, "Empty preset", "Add at least one camera before saving.")
                return
            name, ok = QInputDialog.getText(self, "Save preset", "Preset name:", text=draft.name if draft.name != "Untitled preset" else "")
            if not ok:
                return
            name = name.strip()
            if not 0 < len(name) <= 64 or any(v.id != draft.id and v.name.casefold() == name.casefold() for v in self.library.views):
                QMessageBox.warning(self, "Invalid name", "Use a unique preset name (1–64 characters).")
                return
            draft.name = name
            self.current_id = draft.id
        try:
            self.library.validate()
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid layout", str(exc))
            return
        self.accept()
