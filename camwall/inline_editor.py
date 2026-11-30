"""Connection-free preset editor embedded in the existing monitor canvas."""
from __future__ import annotations

import copy
import math
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QLineEdit, QSizePolicy,
    QPushButton, QMenu, QCheckBox, QFrame,
)
from .controls import ChevronComboBox
from .icons import set_button_icon
from .layout_store import camera_key, parse_camera_key, MAX_PAGES, SIZES
from .wall_widgets import CameraTile, RecorderDropWall

class InlinePresetEditor(QWidget):
    save_requested = pyqtSignal()
    cancel_requested = pyqtSignal()
    delete_requested = pyqtSignal()
    duplicate_requested = pyqtSignal()
    changed = pyqtSignal()

    def __init__(self, library, view, entries, names, *, is_new=False, parent=None):
        super().__init__(parent)
        self.library = library
        self.view = view
        self.entries = list(entries)
        self.names = names
        self.is_new = is_new
        self.page = 0
        self.legacy = len(view.pages) > 1 or view.size == 1
        self.history = []
        self.redo_history = []
        self.original = copy.deepcopy(view)
        self.original_startup = library.startup_id == view.id
        self.keys = {camera_key(e.nvr_group,e.nvr_channel): e for e in entries
                     if e.nvr_channel is not None}
        root = QVBoxLayout(self)
        root.setContentsMargins(0,0,0,0)
        root.setSpacing(8)
        bar = QWidget()
        bar.setObjectName("panel")
        self.toolbar = bar
        tools = QHBoxLayout(bar)
        tools.setContentsMargins(12,7,12,7)
        tools.setSpacing(9)
        # The monitor sidebar hosts this field while editing. Keep a single
        # authoritative name input, rather than synchronizing two widgets.
        self.confirmed_name = view.name
        self.name = QLineEdit(view.name, self)
        self.name.setAccessibleName("Preset name")
        self.name.setPlaceholderText("Preset name")
        self.name.setMaxLength(64)
        self.name.setMinimumWidth(0)
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.name.hide()
        tools.addWidget(QLabel("GRID"))
        self.size = ChevronComboBox()
        self.size.setMinimumWidth(120)
        self.size.setToolTip("Choose how many cameras appear in the grid")
        for n in ((1,4,9,16) if self.legacy else (4,9,16)):
            self.size.addItem(f"{math.isqrt(n)} × {math.isqrt(n)}", n)
        self.size.setCurrentIndex(self.size.findData(view.size))
        self.size.currentIndexChanged.connect(self.change_size)
        tools.addWidget(self.size)
        def separator():
            line = QFrame()
            line.setFrameShape(QFrame.Shape.VLine)
            line.setStyleSheet("color: #33485A;")
            tools.addWidget(line)
        separator()
        self.undo = QPushButton()
        self.undo.setText("Undo")
        set_button_icon(self.undo,"undo",size=16)
        self.undo.setToolTip("Undo (Ctrl+Z)")
        self.undo.setAccessibleName("Undo")
        self.undo.clicked.connect(self.undo_change)
        tools.addWidget(self.undo)
        self.redo = QPushButton()
        self.redo.setText("Redo")
        set_button_icon(self.redo,"redo",size=16)
        self.redo.setToolTip("Redo (Ctrl+Shift+Z)")
        self.redo.setAccessibleName("Redo")
        self.redo.clicked.connect(self.redo_change)
        tools.addWidget(self.redo)
        separator()
        self.clear = QPushButton("Clear all")
        set_button_icon(self.clear,"trash",size=14)
        self.clear.clicked.connect(self.clear_page)
        tools.addWidget(self.clear)
        tools.addStretch(1)
        self.startup = QCheckBox("Startup view")
        self.startup.setChecked(self.original_startup)
        self.startup.toggled.connect(self.changed)
        tools.addWidget(self.startup)
        self.cancel = QPushButton("Cancel", self)
        self.cancel.setObjectName("ghost")
        self.cancel.clicked.connect(self.cancel_requested)
        self.save = QPushButton("Save preset", self)
        self.save.setObjectName("primary")
        set_button_icon(self.save,"check",color="#07141A",size=16)
        self.save.clicked.connect(self.save_requested)
        self.cancel.hide()
        self.save.hide()
        root.addWidget(bar)
        self.canvas = RecorderDropWall()
        self.canvas.recorder_dropped.connect(self.fill_recorder)
        self.grid = QGridLayout(self.canvas)
        self.grid.setContentsMargins(0,0,0,0)
        self.grid.setSpacing(7)
        root.addWidget(self.canvas,1)
        self.footer = QWidget()
        footer = QHBoxLayout(self.footer)
        footer.setContentsMargins(0,0,0,0)
        self.count = QLabel()
        self.count.setObjectName("meta")
        footer.addWidget(self.count)
        footer.addStretch()
        self.previous = QPushButton("‹")
        self.previous.clicked.connect(lambda: self.step(-1))
        self.page_label = QLabel()
        self.next = QPushButton("›")
        self.next.clicked.connect(lambda: self.step(1))
        self.remove = QPushButton("Remove page")
        self.remove.clicked.connect(self.remove_page)
        for widget in (self.previous,self.page_label,self.next,self.remove):
            if self.legacy:
                footer.addWidget(widget)
            else:
                widget.hide()
                widget.setParent(self)
        hint = QLabel("Drag to arrange · Ctrl+S to save")
        hint.setObjectName("meta")
        footer.addWidget(hint)
        root.addWidget(self.footer)
        self.render()

    def dirty(self):
        return (self.view != self.original or self.name.text().strip() !=
                self.original.name
                or self.startup.isChecked() != self.original_startup)

    def snapshot(self):
        self.history.append((self.view.size, copy.deepcopy(self.view.pages), self.page))
        self.history = self.history[-80:]
        self.redo_history.clear()

    def _restore(self, origin, dest):
        if not origin:
            return
        dest.append((self.view.size, copy.deepcopy(self.view.pages), self.page))
        self.view.size, self.view.pages, self.page = origin.pop()
        self.render()

    def undo_change(self):
        self._restore(self.history, self.redo_history)

    def redo_change(self):
        self._restore(self.redo_history, self.history)

    def step(self, delta):
        target = self.page + delta
        if 0 <= target < len(self.view.pages):
            self.page = target
            self.render()

    def change_size(self, _index):
        size = self.size.currentData()
        if size == self.view.size:
            return
        keys = self.view.flatten()
        while keys and keys[-1] is None:
            keys.pop()
        if not self.legacy and len(keys) > size:
            # Preserve assigned cameras, including those in sparse slots.
            occupied = [key for key in keys if key is not None]
            if len(occupied) > size:
                self.render()
                return
            keys = occupied
        if math.ceil(len(keys)/size) > MAX_PAGES:
            self.render()
            return
        self.snapshot()
        self.view.size = size
        self.view.pages = [keys[i:i+size] + [None]*max(0,size-len(keys[i:i+size]))
                           for i in range(0,len(keys),size)] or [[None]*size]
        self.page = min(self.page,len(self.view.pages)-1)
        self.render()

    def add_page(self):
        if not self.legacy or len(self.view.pages) >= MAX_PAGES:
            return
        self.snapshot()
        self.view.pages.append([None]*self.view.size)
        self.page = len(self.view.pages)-1
        self.render()

    def remove_page(self):
        if len(self.view.pages) <= 1:
            return
        self.snapshot()
        self.view.pages.pop(self.page)
        self.page = min(self.page,len(self.view.pages)-1)
        self.render()

    def clear_page(self):
        if any(self.view.pages[self.page]):
            self.snapshot()
            self.view.pages[self.page] = [None]*self.view.size
            self.render()

    def remove_slot(self, slot):
        if 0 <= slot < self.view.size and self.view.pages[self.page][slot] is not None:
            self.snapshot()
            self.view.pages[self.page][slot] = None
            self.render()

    def assign(self, camera, target):
        if not (0 <= camera < len(self.entries) and 0 <= target < self.view.size):
            return
        entry = self.entries[camera]
        if entry.nvr_channel is None:
            return
        key = camera_key(entry.nvr_group,entry.nvr_channel)
        if self.view.pages[self.page][target] == key:
            return
        self.snapshot()
        old = self.view.pages[self.page][target]
        for page in self.view.pages:
            for i, value in enumerate(page):
                if value == key:
                    page[i] = old
                    break
            else:
                continue
            break
        self.view.pages[self.page][target] = key
        self.render()

    def swap(self, source, target):
        if source == target or not (0 <= source < self.view.size and 0 <= target < self.view.size):
            return
        self.snapshot()
        page = self.view.pages[self.page]
        page[source],page[target] = page[target],page[source]
        self.render()

    def fill_recorder(self, host):
        keys = [camera_key(e.nvr_group,e.nvr_channel) for e in self.entries
                if e.nvr_group == host and e.nvr_channel is not None][:self.view.size]
        if not keys:
            return
        self.snapshot()
        used = set(keys)
        for i,page in enumerate(self.view.pages):
            if i != self.page:
                self.view.pages[i] = [None if k in used else k for k in page]
        self.view.pages[self.page] = keys + [None]*(self.view.size-len(keys))
        self.render()

    def render(self):
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        for i in range(4):
            self.grid.setRowStretch(i,0)
            self.grid.setColumnStretch(i,0)
        n = math.isqrt(self.view.size)
        for i in range(n):
            self.grid.setRowStretch(i,1)
            self.grid.setColumnStretch(i,1)
        self.tiles = []
        for i,key in enumerate(self.view.pages[self.page]):
            tile = CameraTile(i)
            entry = self.keys.get(key)
            if entry:
                label = self.names.camera_name(entry.nvr_group,entry.nvr_channel,entry.name)
                tile.set_camera(entry.nvr_channel,label,host=entry.nvr_group,channel=entry.nvr_channel)
                tile.show_status("Camera assigned")
            elif key:
                host,ch = parse_camera_key(key)
                tile.set_camera(ch,f"Channel {ch:02d}",host=host,channel=ch)
                tile.show_status("UNAVAILABLE · SAVED SLOT")
            else:
                tile.set_camera(None,f"Slot {i+1:02d}")
                tile.show_status("Drop camera here")
                tile.label.setText("+\nDrop camera here")
            tile.state_label.hide()
            tile.set_editor_appearance(assigned=bool(key))
            # Keep the monitor's geometry and overlays; use a static editor palette.
            if not key:
                tile.foot_label.setText("NO CAMERA ASSIGNED")
            tile.set_live_drag_enabled(True,source_drop=True)
            if key:
                remove = QPushButton("×",tile)
                remove.setObjectName("editorRemove")
                remove.setFixedSize(24,24)
                remove.setToolTip("Remove camera")
                remove.clicked.connect(lambda _checked=False,slot=i:self.remove_slot(slot))
                tile._header_layout.setContentsMargins(36,0,28,0)
                remove.move(max(0,tile.width()-30),6)
                remove.raise_()
                # Position on each resize, independent of video overlays.
                old_resize = tile.resizeEvent
                def resize(event,t=tile,btn=remove,base=old_resize):
                    base(event)
                    btn.move(max(0,t.width()-30),6)
                    btn.raise_()
                tile.resizeEvent = resize
            tile.setToolTip("Drag from Cameras • drag handle to swap • right-click to remove")
            tile.source_camera_dropped.connect(self.assign)
            tile.swap_requested.connect(self.swap)
            tile.source_recorder_dropped.connect(lambda _slot,host:self.fill_recorder(host))
            tile.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            tile.customContextMenuRequested.connect(lambda pos,t=tile:self.slot_menu(t,pos))
            self.grid.addWidget(tile,i//n,i%n)
            self.tiles.append(tile)
        self.size.blockSignals(True)
        self.size.setCurrentIndex(self.size.findData(self.view.size))
        self.size.blockSignals(False)
        assigned = sum(k is not None for k in self.view.pages[self.page])
        self.count.setText(f"{assigned} / {self.view.size} cameras assigned")
        self.clear.setEnabled(bool(assigned))
        if not self.legacy:
            for index in range(self.size.count()):
                item = self.size.model().item(index)
                allowed = self.size.itemData(index) >= assigned
                item.setEnabled(allowed)
                item.setToolTip("" if allowed else "Remove cameras before choosing a smaller grid")
        self.changed.emit()
        self.page_label.setText(f"{self.page+1:02d} / {len(self.view.pages):02d}")
        self.previous.setEnabled(self.page>0)
        self.next.setEnabled(self.page+1<len(self.view.pages))
        self.remove.setEnabled(len(self.view.pages)>1)
        self.undo.setEnabled(bool(self.history))
        self.redo.setEnabled(bool(self.redo_history))

    def slot_menu(self,tile,pos):
        if self.view.pages[self.page][tile.slot] is None:
            return
        menu = QMenu(tile)
        menu.addAction("Remove camera",lambda:self.remove_slot(tile.slot))
        menu.exec(tile.mapToGlobal(pos))
