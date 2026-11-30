"""Local rotation configuration, separate from the live wall."""
from PyQt6.QtCore import Qt, QSize, QPoint, pyqtSignal
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QWidget, QListWidget, QListWidgetItem, QAbstractItemView,
    QLineEdit, QMenu, QWidgetAction, QToolButton, QLayout)
from .dialogs import QMessageBox
from .controls import ChevronComboBox
from .icons import set_button_icon, vector_icon

class PlaylistOrder(QListWidget):
    """Notify the editor after Qt completes an internal drag/drop."""
    order_changed = pyqtSignal()

    def dropEvent(self, event):
        super().dropEvent(event)
        if event.isAccepted():
            self.order_changed.emit()


class PlaylistDialog(QDialog):
    def __init__(self, library, intervals, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Rotation playlist")
        self.setFixedWidth(560)
        self.library = library
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        root.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        title = QLabel("Rotation playlist")
        title.setObjectName("pageTitle")
        root.addWidget(title)
        settings = QHBoxLayout()
        for label, attr, values in (
            ("Rotate through", "mode", [("Current view","current"),("All cameras","all"),("Selected presets","presets")]),
            ("Interval", "interval", [(f"{n} min",n) for n in intervals]),
        ):
            col = QVBoxLayout()
            col.addWidget(QLabel(label))
            combo = ChevronComboBox()
            for name, value in values:
                combo.addItem(name,value)
            setattr(self,attr,combo)
            col.addWidget(combo)
            settings.addLayout(col, 2 if attr == "mode" else 1)
        root.addLayout(settings)
        self.preset_panel = QWidget()
        panel = QVBoxLayout(self.preset_panel)
        panel.setContentsMargins(0,0,0,0)
        panel.setSpacing(10)
        header = QHBoxLayout()
        title = QLabel("Play order")
        title.setObjectName("sectionTitle")
        header.addWidget(title)
        self.count = QLabel()
        self.count.setObjectName("meta")
        header.addWidget(self.count)
        header.addStretch()
        for attr, icon, tip in (
            ("up", "chevron-up", "Move selected preset up"),
            ("down", "chevron-down", "Move selected preset down"),
            ("remove_button", "x", "Remove selected preset"),
        ):
            action = QToolButton()
            action.setFixedSize(30, 30)
            action.setStyleSheet("""
                QToolButton { background: transparent; border: 1px solid transparent;
                    border-radius: 5px; padding: 0; }
                QToolButton:hover { background: #29485C; }
                QToolButton:focus { border-color: #80D5F1; }
            """)
            set_button_icon(action, icon, size=16)
            action.setToolTip(tip)
            action.setAccessibleName(tip)
            action.setCursor(Qt.CursorShape.ArrowCursor)
            setattr(self, attr, action)
            header.addWidget(action)
        self.clear_button = QPushButton("Clear order")
        set_button_icon(self.clear_button, "trash", color="#DCA6AA", size=14)
        self.clear_button.setFixedHeight(30)
        self.clear_button.setAutoDefault(False)
        self.clear_button.setCursor(Qt.CursorShape.ArrowCursor)
        self.clear_button.setToolTip("Remove all presets from the playlist")
        self.clear_button.setStyleSheet("""
            QPushButton { background: transparent; color: #E5B4BA;
                border: 1px solid transparent; border-radius: 5px;
                padding: 0 7px; min-height: 0; }
            QPushButton:hover { background: #39252F; }
            QPushButton:focus { border-color: #80D5F1; }
            QPushButton:disabled { color: #657789; }
        """)
        header.addWidget(self.clear_button)
        panel.addLayout(header)
        self.order = PlaylistOrder()
        self.order.setFixedHeight(196)
        self.order.setIconSize(QSize(16,16))
        self.order.setToolTip("Drag a preset to change its play order")
        self.order.setAccessibleName("Playlist, drag to reorder")
        self.order.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.order.setDefaultDropAction(Qt.DropAction.MoveAction)
        panel.addWidget(self.order, 1)
        self.add_button = QPushButton("Add preset")
        set_button_icon(self.add_button, "plus", size=16)
        self.add_button.setAutoDefault(False)
        self.add_button.setCursor(Qt.CursorShape.ArrowCursor)
        self.add_button.setStyleSheet("""
            QPushButton { background: transparent; border: 1px dashed #426276;
                border-radius: 6px; color: #A6D7E7; padding: 5px 10px;
                min-height: 26px; }
            QPushButton:hover { background: #1D3444; border-color: #75BED4; }
            QPushButton:focus { border-color: #80D5F1; }
            QPushButton:disabled { color: #718595; border-color: #293948; }
        """)
        panel.addWidget(self.add_button)
        self.picker = QMenu(self)
        self.picker.setStyleSheet("QMenu { background: #141C26; border: 1px solid #426276; padding: 6px; border-radius: 7px; }")
        picker_panel = QWidget()
        picker_layout = QVBoxLayout(picker_panel)
        picker_layout.setContentsMargins(4,4,4,4)
        picker_layout.setSpacing(6)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search presets")
        self.search.addAction(vector_icon("search", "#98AABA", 16),
                              QLineEdit.ActionPosition.LeadingPosition)
        picker_layout.addWidget(self.search)
        self.available = QListWidget()
        self.available.setAccessibleName("Available presets")
        self.available.setMinimumHeight(112)
        self.available.setMaximumHeight(220)
        picker_layout.addWidget(self.available)
        self.picker_action = QWidgetAction(self.picker)
        self.picker_action.setDefaultWidget(picker_panel)
        self.picker.addAction(self.picker_action)
        self.search.textChanged.connect(self._refresh_available)
        self.search.returnPressed.connect(self.add_selected)
        self.available.itemClicked.connect(lambda item: self.add_selected())
        self.available.itemActivated.connect(lambda item: self.add_selected())
        self.end = ChevronComboBox()
        for label,key in (("Loop selected presets","presets"),("Play All cameras, then loop","both"),("Stop on last preset","once")):
            self.end.addItem(label,key)
        panel.addWidget(QLabel("After last preset"))
        panel.addWidget(self.end)
        root.addWidget(self.preset_panel,1)
        self.hint = QLabel()
        self.hint.setObjectName("meta")
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.cancel = QPushButton("Cancel")
        set_button_icon(self.cancel, "x", size=16)
        self.cancel.setCursor(Qt.CursorShape.ArrowCursor)
        self.cancel.setAutoDefault(False)
        self.cancel.clicked.connect(self.reject)
        self.save = QPushButton("Save playlist")
        self.save.setObjectName("primary")
        set_button_icon(self.save, "check", color="#07141A", size=16)
        self.save.setCursor(Qt.CursorShape.ArrowCursor)
        self.save.setAutoDefault(False)
        self.save.setStyleSheet("QPushButton:disabled { background: #192837; color: #718595; border: 1px solid #304456; }")
        self.save.clicked.connect(self.accept)
        buttons.addWidget(self.cancel)
        buttons.addWidget(self.save)
        root.addLayout(buttons)
        style = """QListWidget { background: #0D1721; border: 1px solid #33485A;
            border-radius: 7px; padding: 4px; color: #DCEAF3; }
            QListWidget::item { padding: 8px; border-radius: 5px; }
            QListWidget::item:hover { background: #1D3444; }
            QListWidget::item:selected { background: #29485C; color: #F1F9FC; }"""
        self.order.setStyleSheet(style)
        self.available.setStyleSheet(style)
        for ident in library.rotation_ids:
            view = library.get(ident)
            if view is not None:
                self.order.addItem(self._item(view, draggable=True))
        self.mode.setCurrentIndex(self.mode.findData(library.rotation_mode if library.rotation_mode in ("current","all") else "presets"))
        self.end.setCurrentIndex(max(0,self.end.findData(library.rotation_mode)))
        self.interval.setCurrentIndex(self.interval.findData(library.rotation_minutes))
        self.mode.currentIndexChanged.connect(self._sync)
        self.end.currentIndexChanged.connect(self._sync)
        self.order.currentItemChanged.connect(self._sync_buttons)
        self.order.model().rowsMoved.connect(self._sync)
        self.order.order_changed.connect(self._sync)
        self.clear_button.clicked.connect(self.clear_order)
        self.add_button.clicked.connect(self._open_picker)
        self.remove_button.clicked.connect(self.remove_selected)
        self.up.clicked.connect(lambda:self.move_selected(-1))
        self.down.clicked.connect(lambda:self.move_selected(1))
        self._refresh_available()
        self._sync()

    @staticmethod
    def _item(view, *, draggable=False):
        item = QListWidgetItem(view.name)
        item.setData(Qt.ItemDataRole.UserRole,view.id)
        item.setIcon(vector_icon("grip" if draggable else "grid", "#A6C8DA", 16))
        if draggable:
            item.setToolTip("Drag to reorder · " + view.name)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDropEnabled)
        item.setSizeHint(QSize(0,36))
        return item

    def ordered_ids(self):
        return [self.order.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.order.count())]

    def _open_picker(self):
        self.search.clear()
        self._refresh_available()
        if not self.available.count():
            return
        self.picker_action.defaultWidget().setMinimumWidth(max(240, self.add_button.width()-14))
        self.picker.popup(self.add_button.mapToGlobal(QPoint(0, self.add_button.height()+4)))
        self.search.setFocus()

    def _refresh_available(self, *_):
        self.available.clear()
        chosen = set(self.ordered_ids())
        remaining = [view for view in self.library.views if view.id not in chosen]
        query = self.search.text().strip().casefold()
        for view in remaining:
            if query in view.name.casefold():
                self.available.addItem(self._item(view))
        if self.available.count():
            self.available.setCurrentRow(0)
        self.add_button.setEnabled(bool(remaining))
        self.add_button.setText("Add preset" if remaining else "All presets added" if self.library.views else "No saved presets")

    def _sync_buttons(self,*_):
        row = self.order.currentRow()
        self.clear_button.setEnabled(self.order.count() > 0)
        self.remove_button.setEnabled(row >= 0)
        self.up.setEnabled(row > 0)
        self.down.setEnabled(0 <= row < self.order.count()-1)

    def _sync(self,*_):
        mode = self.mode.currentData()
        selected = mode == "presets"
        self.preset_panel.setVisible(selected)
        count = self.order.count()
        self.count.setText(f"{count} preset" + ("s" if count != 1 else ""))
        for index in range(count):
            item = self.order.item(index)
            view = self.library.get(item.data(Qt.ItemDataRole.UserRole))
            if view is not None:
                item.setText(f"{index + 1}.  {view.name}")
        self.save.setEnabled(not selected or count > 0)
        if not selected:
            self.hint.setText("Cycles through pages in the current view." if mode == "current" else "Cycles through all camera pages.")
        elif not count:
            self.hint.setText("Add a preset to start your playlist.")
        else:
            self.hint.setText({"presets":"Drag to reorder. Repeats the playlist.", "both":"After the presets, visits all camera pages before repeating.", "once":"Stops on the last preset; live video stays active."}[self.end.currentData()])
        self._sync_buttons()
        self.layout().activate()
        self.setFixedSize(560, self.layout().sizeHint().height())

    def add_selected(self):
        item = self.available.currentItem()
        ident = item.data(Qt.ItemDataRole.UserRole) if item else None
        view = self.library.get(ident)
        if view is None or ident in self.ordered_ids():
            return
        self.order.addItem(self._item(view, draggable=True))
        self.order.setCurrentRow(self.order.count()-1)
        self.picker.hide()
        self.search.clear()
        self._refresh_available()
        self._sync()

    def clear_order(self):
        if not self.order.count():
            return
        answer = QMessageBox.question(
            self, "Clear play order?",
            "Remove all presets from this playlist? Saved presets will not be deleted.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.order.clear()
        self.search.clear()
        self._refresh_available()
        self._sync()

    def remove_selected(self):
        row = self.order.currentRow()
        if row >= 0:
            self.order.takeItem(row)
            self._refresh_available()
            self._sync()

    def move_selected(self,delta):
        row = self.order.currentRow()
        if row >= 0 and 0 <= row+delta < self.order.count():
            self.order.insertItem(row+delta,self.order.takeItem(row))
            self.order.setCurrentRow(row+delta)
            self._sync()

    def updated_library(self):
        updated = self.library.clone()
        updated.rotation_mode = self.end.currentData() if self.mode.currentData() == "presets" else self.mode.currentData()
        updated.rotation_ids = self.ordered_ids()
        updated.rotation_minutes = self.interval.currentData()
        if updated.rotation_mode in ("presets","both","once") and not updated.rotation_ids:
            raise ValueError("Select at least one preset.")
        updated.validate()
        return updated
