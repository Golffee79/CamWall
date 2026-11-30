"""Control Room camera navigator and compact low-glare video tiles."""
from __future__ import annotations

from PyQt6.QtCore import Qt, QRectF, QSize, pyqtSignal, QPoint, QMimeData, QTimer, QEvent
from PyQt6.QtWidgets import (
    QFrame, QLabel, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
    QHBoxLayout, QSizePolicy, QStackedLayout, QWidget, QApplication, QAbstractItemView,
    QStyledItemDelegate, QStyleOptionViewItem, QMenu, QStyle, QLineEdit,
)
from PyQt6.QtGui import QPainter, QImage, QColor, QPen, QDrag, QPixmap, QPalette
from PyQt6 import sip
from .icons import vector_icon
from .design import INVENTORY_HOVER, INVENTORY_SELECTED


# Drag types are local to the live wall; no credentials or RTSP URLs in MIME.
CAMERA_MIME = "application/x-camwall-camera"
RECORDER_MIME = "application/x-camwall-recorder"


def source_drag_pixmap(title: str, subtitle: str) -> QPixmap:
    """Compact accessible visual card dragged from inventory."""
    pix = QPixmap(238, 66)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(23, 50, 69, 230))
    p.setPen(QPen(QColor("#8BDCF2"), 2))
    p.drawRoundedRect(QRectF(2, 2, 234, 62), 9, 9)
    p.setPen(QColor("#F6FBFF"))
    font = p.font()
    font.setBold(True)
    p.setFont(font)
    p.drawText(QRectF(14, 10, 208, 23), Qt.AlignmentFlag.AlignVCenter,
               p.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, 205))
    font.setBold(False)
    p.setFont(font)
    p.setPen(QColor("#AAD0E0"))
    p.drawText(QRectF(14, 34, 208, 22), Qt.AlignmentFlag.AlignVCenter,
               p.fontMetrics().elidedText(subtitle, Qt.TextElideMode.ElideRight, 205))
    p.end()
    return pix


class CameraNameInlineEdit(QLineEdit):
    """An Explorer-style editor that fits the label, not the entire row."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._available_width = 0
        self.textChanged.connect(self._fit_to_name)

    def set_edit_area(self, x: int, y: int, width: int, height: int) -> None:
        self._available_width = max(0, width)
        self.move(x, y)
        self.setFixedHeight(max(1, height))
        self._fit_to_name()

    def _fit_to_name(self, _text: str = "") -> None:
        if not self._available_width:
            return
        text_width = self.fontMetrics().horizontalAdvance(self.text() or " ")
        # QLineEdit needs room for its cursor, horizontal layout margins and
        # input-method preedit text. 18px clipped these on Linux/Qt themes.
        desired = max(64, text_width + 36)
        self.setFixedWidth(min(self._available_width, desired))


class InventoryGripDelegate(QStyledItemDelegate):
    """Draw drag grips and edit just the camera-name area inline."""

    def createEditor(self, parent, option, index):
        if not index.isValid() or not index.parent().isValid():
            return None
        editor = CameraNameInlineEdit(parent)
        editor.setObjectName("cameraInlineEditor")
        editor.setMaxLength(64)
        editor.setFrame(False)
        editor.setStyleSheet(
            "QLineEdit#cameraInlineEditor {"
            "background: #29485C; border: none;"
            "border-bottom: 1px solid #74BBD2; border-radius: 0;"
            "color: #F4FAFE; padding: 0 1px; min-height: 0px;"
            "selection-background-color: #397E9D;"
            "selection-color: #FFFFFF; }"
        )
        editor.setToolTip("Enter to save · Esc to cancel")
        return editor

    def setEditorData(self, editor, index):
        if isinstance(editor, QLineEdit):
            editor.setText(index.data(Qt.ItemDataRole.DisplayRole) or "")
            editor.selectAll()
        else:
            super().setEditorData(editor, index)

    def setModelData(self, editor, model, index):
        # Do not write an unvalidated label into the tree model. The window
        # saves the alias atomically first and changes the visible label only
        # after a successful save. Qt will close this inline editor normally.
        if isinstance(editor, QLineEdit) and index.isValid() and index.parent().isValid():
            tree = self.parent()
            item = tree.itemFromIndex(index)
            if item is None:
                return
            host = item.data(0, Qt.ItemDataRole.UserRole + 1)
            camera_index = item.data(0, Qt.ItemDataRole.UserRole)
            if isinstance(host, str) and type(camera_index) is int:
                tree.camera_name_submitted.emit(host, camera_index, editor.text())
            return
        super().setModelData(editor, model, index)

    def updateEditorGeometry(self, editor, option, index):
        # Keep the input as narrow as the name itself, never occupying an
        # entire selected row. Longer text can grow only up to its right edge.
        if (index.isValid() and index.parent().isValid()
                and isinstance(editor, CameraNameInlineEdit)):
            rect = option.rect
            # QTreeWidget paints its item label 3 px lower and 5 px farther
            # right than the QLineEdit's native text in this desktop theme.
            # Align the *text baseline*, not just the input's outer rectangle.
            available = max(0, rect.width() - 85)
            editor.set_edit_area(
                rect.left() + 49, rect.top() + 6,
                available, rect.height() - 9
            )
        else:
            super().updateEditorGeometry(editor, option, index)

    def paint(self, painter, option, index):
        # Draw selection behind the ENTIRE row before insetting the label.
        # Previously Qt filled only the shifted label rectangle, leaving a
        # detached dark strip behind the drag handle.
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        rect = option.rect
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if selected or hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(INVENTORY_SELECTED if selected else INVENTORY_HOVER))
            painter.drawRoundedRect(
                QRectF(rect).adjusted(3, 2, -3, -2), 6, 6
            )
        painter.restore()

        # The regular item renderer only paints its text/icon. It must not
        # independently paint a second, inset selection/hover rectangle.
        shifted = QStyleOptionViewItem(option)
        child = index.parent().isValid()
        offset = 14 if child else 0
        shifted.rect = rect.adjusted(30 + offset, 0, -28, 0)
        shifted.state &= ~(
            QStyle.StateFlag.State_Selected
            | QStyle.StateFlag.State_MouseOver
        )
        if not child:
            shifted.font.setBold(True)
        if selected:
            shifted.palette.setColor(
                QPalette.ColorRole.Text, QColor("#F1F9FC")
            )
        super().paint(painter, shifted, index)

        x = rect.left() + 7 + offset
        y = rect.center().y() - 10
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # Quiet drag affordance: six dots directly on the shared row,
        # without a second boxed button competing with the selection.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(
            "#EFF9FF" if selected else "#99B6C8" if hovered else "#678598"
        ))
        for dx in (8, 15):
            for dy in (5, 10, 15):
                painter.drawEllipse(QRectF(x + dx - 1.45, y + dy - 1.45, 2.9, 2.9))
        if child and (selected or hovered):
            icon = vector_icon("edit", "#DCEAF3", 14)
            icon.paint(painter, rect.right()-23, rect.center().y()-7, 14, 14)
        if not child:
            item = self.parent().itemFromIndex(index)
            cx, cy = rect.right() - 15, rect.center().y()
            painter.setPen(QPen(QColor("#A6C4D4"), 1.6))
            if item.isExpanded():
                painter.drawLine(cx-4, cy-2, cx, cy+2)
                painter.drawLine(cx, cy+2, cx+4, cy-2)
            else:
                painter.drawLine(cx-2, cy-4, cx+2, cy)
                painter.drawLine(cx+2, cy, cx-2, cy+4)
        painter.restore()


class CameraTree(QTreeWidget):
    """Grouped inventory. Item identity is NVR group + camera index."""

    recorder_drag_started = pyqtSignal(str)
    inventory_drag_finished = pyqtSignal()
    camera_name_submitted = pyqtSignal(str, int, str)
    group_expansion_changed = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setHeaderLabel("CAMERAS BY RECORDER")
        self._drag_handle_pressed = False
        self._drag_press_pos = None
        self._handle_item = None
        self._active_inline_editor = None
        self._editing_filter_installed = False
        self.setItemDelegate(InventoryGripDelegate(self))
        self.itemDelegate().closeEditor.connect(self._inline_editor_closed)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setToolTip("Drag using the dots · Click pencil or press F2 to rename")
        # Hide platform-drawn branches: GTK themes draw bright green artifacts
        # around default QTreeWidget disclosure handles on some Linux builds.
        self.setRootIsDecorated(False)
        self.setItemsExpandable(True)
        self.setExpandsOnDoubleClick(False)
        self._collapsed_hosts = set()
        self._searching = False
        self.itemExpanded.connect(self._remember_group_expansion)
        self.itemCollapsed.connect(self._remember_group_expansion)
        # No reserved branch gutter: it triggered green GTK focus artifacts.
        self.setIndentation(0)
        self.setAnimated(False)
        self.setUniformRowHeights(True)
        self.setStyleSheet(
            "QTreeWidget { background: transparent; color: #D7E6EE; border: none; }"
            "QTreeWidget::item { padding: 7px 5px; border-radius: 6px; }"
            "QTreeWidget::item:hover { background: transparent; }"
            "QTreeWidget::item:selected { background: transparent; color: #F1F9FC; }"
            "QTreeWidget::item:focus { outline: none; border: 0px; }"
            "QTreeWidget::branch { image: none; border: none; "
            "background: transparent; }"
            "QTreeWidget::branch:selected { image: none; border: none; "
            "background: transparent; }"
        )

    def eventFilter(self, watched, event):
        editor = self._active_inline_editor
        if (editor is not None and not sip.isdeleted(editor)
                and editor.isVisible()
                and self.state() == QAbstractItemView.State.EditingState
                and event.type() == QEvent.Type.MouseButtonPress
                and isinstance(watched, QWidget)):
            # Clicking the editor itself should still select text normally.
            target = watched
            while target is not None:
                if target is editor:
                    break
                target = target.parentWidget()
            else:
                self._stop_edit_filter()
                delegate = self.itemDelegate()
                delegate.commitData.emit(editor)
                delegate.closeEditor.emit(
                    editor, QStyledItemDelegate.EndEditHint.NoHint
                )
        return super().eventFilter(watched, event)

    def _stop_edit_filter(self) -> None:
        if self._editing_filter_installed:
            self._editing_filter_installed = False
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
        self._active_inline_editor = None

    def _inline_editor_closed(self, _editor, _hint) -> None:
        self._stop_edit_filter()

    def _inline_editor_destroyed(self, _obj=None) -> None:
        self._stop_edit_filter()

    def hideEvent(self, event) -> None:
        self._stop_edit_filter()
        super().hideEvent(event)

    def _hit_grip(self, item, pos) -> bool:
        if item is None:
            return False
        rect = self.visualItemRect(item)
        offset = 14 if item.parent() is not None else 0
        return (
            rect.left() + 5 + offset <= pos.x() <= rect.left() + 32 + offset
            and rect.top() <= pos.y() < rect.bottom()
        )

    def _hit_camera_label(self, item, pos) -> bool:
        if item is None or item.parent() is None:
            return False
        rect = self.visualItemRect(item)
        return (
            rect.left() + 44 <= pos.x() <= rect.right() - 28
            and rect.top() <= pos.y() < rect.bottom()
        )

    def _hit_rename(self, item, pos) -> bool:
        if item is None or item.parent() is None:
            return False
        rect = self.visualItemRect(item)
        return rect.contains(pos) and pos.x() >= rect.right() - 27

    def begin_inline_rename(self, host: str, camera_index: int) -> None:
        """Enter in-place name editing for a camera, never its recorder."""
        if type(camera_index) is not int or camera_index < 0:
            return
        for parent_i in range(self.topLevelItemCount()):
            parent = self.topLevelItem(parent_i)
            for child_i in range(parent.childCount()):
                item = parent.child(child_i)
                if (item.data(0, Qt.ItemDataRole.UserRole) == camera_index
                        and item.data(0, Qt.ItemDataRole.UserRole + 1) == host):
                    self.setCurrentItem(item)
                    self.scrollToItem(item)
                    self.editItem(item, 0)
                    editor = self.findChild(QLineEdit, "cameraInlineEditor")
                    if editor is not None and editor.isVisible():
                        self._active_inline_editor = editor
                        editor.destroyed.connect(self._inline_editor_destroyed)
                        if not self._editing_filter_installed:
                            app = QApplication.instance()
                            if app is not None:
                                app.installEventFilter(self)
                                self._editing_filter_installed = True
                    return

    def update_camera_name(self, host: str, camera_index: int,
                           name: str, channel: int | None) -> None:
        """Update one row in-place without resetting scroll/selection."""
        for parent_i in range(self.topLevelItemCount()):
            parent = self.topLevelItem(parent_i)
            for child_i in range(parent.childCount()):
                item = parent.child(child_i)
                if (item.data(0, Qt.ItemDataRole.UserRole) == camera_index
                        and item.data(0, Qt.ItemDataRole.UserRole + 1) == host):
                    item.setText(0, name)
                    item.setToolTip(
                        0, (f"{name} · {host} / CH {channel:02d}"
                            if channel is not None else name)
                        + " · Select then click or F2 to rename"
                    )
                    return

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_F2:
            item = self.currentItem()
            if item is not None and item.parent() is not None:
                self.begin_inline_rename(
                    item.data(0, Qt.ItemDataRole.UserRole + 1),
                    item.data(0, Qt.ItemDataRole.UserRole)
                )
                event.accept()
                return
        super().keyPressEvent(event)

    def mouseDoubleClickEvent(self, event):
        item = self.itemAt(event.pos())
        if self._hit_camera_label(item, event.pos()):
            self.begin_inline_rename(
                item.data(0, Qt.ItemDataRole.UserRole + 1),
                item.data(0, Qt.ItemDataRole.UserRole)
            )
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event) -> None:
        item = self.itemAt(event.pos())
        if (event.button() == Qt.MouseButton.LeftButton and item is not None
                and item.parent() is None
                and event.pos().x() >= self.visualItemRect(item).right() - 28):
            item.setExpanded(not item.isExpanded())
            host = item.data(0, Qt.ItemDataRole.UserRole + 1)
            if not self._searching:
                if item.isExpanded():
                    self._collapsed_hosts.discard(host)
                else:
                    self._collapsed_hosts.add(host)
            self.viewport().update()
            self.group_expansion_changed.emit()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._hit_rename(item, event.pos()):
            self.begin_inline_rename(
                item.data(0, Qt.ItemDataRole.UserRole + 1),
                item.data(0, Qt.ItemDataRole.UserRole)
            )
            event.accept()
            return
        # Explorer-style: first click selects, subsequent click on its NAME
        # edits in place. Dots are a separate hit target for drag.
        if (event.button() == Qt.MouseButton.LeftButton and
                item is not None and item is self.currentItem() and
                self._hit_camera_label(item, event.pos()) and
                not self.state() == QAbstractItemView.State.EditingState):
            self.begin_inline_rename(
                item.data(0, Qt.ItemDataRole.UserRole + 1),
                item.data(0, Qt.ItemDataRole.UserRole)
            )
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._hit_grip(item, event.pos()):
            self._handle_item = item
            self._drag_press_pos = event.pos()
            self._drag_handle_pressed = False
            event.accept()
            return
        self._handle_item = None
        self._drag_press_pos = None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (self._handle_item is not None
                and self._drag_press_pos is not None
                and event.buttons() & Qt.MouseButton.LeftButton):
            if (event.pos() - self._drag_press_pos).manhattanLength() >= QApplication.startDragDistance():
                item = self._handle_item
                self._handle_item = None
                self._drag_press_pos = None
                self._drag_handle_pressed = True
                self.setCurrentItem(item)
                try:
                    self.startDrag(Qt.DropAction.CopyAction)
                finally:
                    self._drag_handle_pressed = False
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._handle_item is not None and event.button() == Qt.MouseButton.LeftButton:
            self._handle_item = None
            self._drag_press_pos = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def startDrag(self, supported_actions) -> None:
        # Qt's native item view drag would otherwise start anywhere on a row.
        if not self._drag_handle_pressed:
            return
        item = self.currentItem()
        if item is None:
            return
        host = item.data(0, Qt.ItemDataRole.UserRole + 1)
        channel_index = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(host, str) or not host:
            return
        mime = QMimeData()
        if type(channel_index) is int:
            mime.setData(CAMERA_MIME, str(channel_index).encode("ascii"))
            title = item.text(0).strip()
            subtitle = f"Add camera from {host}"
        else:
            mime.setData(RECORDER_MIME, host.encode("utf-8"))
            title = host
            subtitle = "Fill the visible camera grid"
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(source_drag_pixmap(title, subtitle))
        drag.setHotSpot(QPoint(20, 17))
        if type(channel_index) is not int:
            self.recorder_drag_started.emit(host)
        try:
            drag.exec(Qt.DropAction.CopyAction)
        finally:
            self.inventory_drag_finished.emit()

    def contextMenuEvent(self, event) -> None:
        item = self.itemAt(event.pos())
        if item is None:
            return
        host = item.data(0, Qt.ItemDataRole.UserRole + 1)
        index = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(host, str):
            return
        # Recorders are identified by address and never have editable labels.
        if type(index) is not int:
            return
        menu = QMenu(self)
        rename = menu.addAction("Rename camera")
        if menu.exec(event.globalPos()) is rename:
            self.begin_inline_rename(host, index)

    def restore_collapsed_groups(self, hosts):
        """Restore local group preferences before inventory population."""
        self._collapsed_hosts = set(hosts)

    def collapsed_groups(self):
        return set(self._collapsed_hosts)

    def _remember_group_expansion(self, item):
        if self._searching or item.parent() is not None:
            return
        host = item.data(0, Qt.ItemDataRole.UserRole + 1)
        if not isinstance(host, str):
            return
        if item.isExpanded():
            self._collapsed_hosts.discard(host)
        else:
            self._collapsed_hosts.add(host)

    def visible_recorder_groups(self):
        return [self.topLevelItem(i) for i in range(self.topLevelItemCount())
                if not self.topLevelItem(i).isHidden()]

    def toggle_all_recorder_groups(self) -> None:
        """Collapse visible groups, or expand them if all are collapsed."""
        groups = self.visible_recorder_groups()
        expand = not any(item.isExpanded() for item in groups)
        self.setUpdatesEnabled(False)
        try:
            for item in groups:
                item.setExpanded(expand)
                if not self._searching:
                    host = item.data(0, Qt.ItemDataRole.UserRole + 1)
                    if expand:
                        self._collapsed_hosts.discard(host)
                    else:
                        self._collapsed_hosts.add(host)
        finally:
            self.setUpdatesEnabled(True)
        self.group_expansion_changed.emit()

    def filter_cameras(self, matching: set[int], searching: bool = False) -> None:
        """Hide nonmatching rows in-place; preserve canonical drag identities."""
        self._searching = searching
        self.setUpdatesEnabled(False)
        try:
            for i in range(self.topLevelItemCount()):
                parent = self.topLevelItem(i)
                visible = 0
                for j in range(parent.childCount()):
                    child = parent.child(j)
                    matches = child.data(0, Qt.ItemDataRole.UserRole) in matching
                    child.setHidden(not matches)
                    visible += int(matches)
                parent.setHidden(visible == 0)
                host = parent.data(0, Qt.ItemDataRole.UserRole + 1)
                parent.setExpanded(searching or host not in self._collapsed_hosts)
        finally:
            self.setUpdatesEnabled(True)
        self.group_expansion_changed.emit()

    def populate(self, entries, display_names=None) -> None:
        self.clear()
        groups = {}
        for index, entry in enumerate(entries):
            group = entry.nvr_group or "Ungrouped"
            if group not in groups:
                parent = QTreeWidgetItem([group])
                parent.setData(0, Qt.ItemDataRole.UserRole + 1, group)
                self.addTopLevelItem(parent)
                groups[group] = parent
            label = (
                display_names.camera_name(group, entry.nvr_channel, entry.name)
                if display_names is not None and entry.nvr_channel is not None
                else entry.name
            )
            child = QTreeWidgetItem([label])
            child.setFlags(child.flags() | Qt.ItemFlag.ItemIsEditable)
            child.setToolTip(0, (f"{label} · {group} / CH {entry.nvr_channel:02d}"
                                 if entry.nvr_channel is not None else label)
                             + " · Select then click or F2 to rename")
            child.setData(0, Qt.ItemDataRole.UserRole, index)
            child.setData(0, Qt.ItemDataRole.UserRole + 1, group)
            groups[group].addChild(child)
        for parent in groups.values():
            host = parent.data(0, Qt.ItemDataRole.UserRole + 1)
            parent.setText(0, f"{host}   ·   {parent.childCount()}")
            parent.setToolTip(0, host)
            parent.setExpanded(host not in self._collapsed_hosts)
        self.group_expansion_changed.emit()


class VideoSurface(QLabel):
    """Scale the *entire* source image inside each tile without any cropping.

    The aspect ratio is always preserved. Unused space is a dark matte, not
    missing video pixels. A minimal border inset preserves the entire source without adding
    unnecessary top and bottom padding.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._frame: QImage | None = None
        self.loading = False
        self._loading_angle = 0
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(0, 0)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def sizeHint(self) -> QSize:
        return QSize(160, 90)

    def minimumSizeHint(self) -> QSize:
        # Status text must never dictate the geometry of a video tile.
        return QSize(0, 0)

    def set_video_frame(self, image: QImage | None) -> None:
        self._frame = image
        if image is not None and self.text():
            self.setText("")
        self.update()

    def set_loading(self, active: bool) -> None:
        if self.loading != active:
            self.loading = active
            self._loading_angle = 0
            self.update()

    def advance_loading(self) -> None:
        if self.loading and self.isVisible():
            self._loading_angle = (self._loading_angle + 12) % 360
            ring, _, _, stroke = self.loading_geometry(self.size())
            if not ring.isEmpty():
                margin = stroke + 2
                self.update(ring.adjusted(-margin, -margin, margin, margin).toAlignedRect())

    @staticmethod
    def contain_target_rect(image_size: QSize, bounds: QRectF) -> QRectF:
        """Center an entire image inside bounds, preserving its aspect ratio."""
        iw, ih = image_size.width(), image_size.height()
        if min(iw, ih, bounds.width(), bounds.height()) <= 0:
            return QRectF()
        scale = min(bounds.width() / iw, bounds.height() / ih)
        width, height = iw * scale, ih * scale
        return QRectF(
            bounds.x() + (bounds.width() - width) / 2,
            bounds.y() + (bounds.height() - height) / 2,
            width,
            height,
        )

    @staticmethod
    def loading_geometry(size: QSize) -> tuple[QRectF, QRectF, int, float]:
        """Responsive spinner/text layout using actual logical tile dimensions."""
        area = QRectF(8, 26, max(0, size.width()-16), max(0, size.height()-48))
        if area.isEmpty():
            return QRectF(), QRectF(), 10, 1.5
        font_px = max(10, min(18, round(area.height() * .043)))
        diameter = max(14, min(64, round(min(area.width(), area.height()) * .16)))
        gap = max(4, round(diameter * .24))
        text_height = font_px * 2.8
        cx, cy = area.center().x(), area.center().y()
        if area.height() >= diameter + gap + text_height:
            top = cy - (diameter + gap + text_height) / 2
            ring = QRectF(cx-diameter/2, top, diameter, diameter)
            message = QRectF(area.x(), top+diameter+gap, area.width(), text_height)
        else:
            diameter = min(diameter, area.height(), area.width())
            ring = QRectF(area.x(), cy-diameter/2, diameter, diameter)
            message = QRectF(area.x()+diameter+gap, area.y(),
                             max(0, area.width()-diameter-gap), area.height())
        return ring, message, font_px, max(1.5, min(5., diameter*.075))

    def paintEvent(self, event) -> None:
        if self._frame is None or self._frame.isNull():
            if not self.loading:
                super().paintEvent(event)
                return
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.fillRect(event.rect(), QColor("#0A141F"))
            ring, message, font_px, stroke = self.loading_geometry(self.size())
            font = self.font()
            font.setPixelSize(font_px)
            painter.setFont(font)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#29465B"), stroke))
            painter.drawEllipse(ring)
            pen = QPen(QColor("#82D4EC"), stroke)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawArc(ring, self._loading_angle*16, 105*16)
            painter.setPen(QColor("#ADC6D6"))
            # Name is already in the tile header; don't repeat it here.
            status = self.text().split("\n", 1)[-1]
            if not message.isEmpty() and message.intersects(QRectF(event.rect())):
                if message.height() < painter.fontMetrics().height() * 2:
                    status = painter.fontMetrics().elidedText(
                        status, Qt.TextElideMode.ElideRight, int(message.width()))
                    painter.drawText(message, Qt.AlignmentFlag.AlignCenter, status)
                else:
                    painter.drawText(message, Qt.AlignmentFlag.AlignCenter |
                                     Qt.TextFlag.TextWordWrap, status)
            painter.end()
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(self.rect(), QColor("#0A141F"))
        # Keep all four corners of the original video visible while staying
        # entirely inside the decorative rounded border (2px at tile edges).
        bounds = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        destination = self.contain_target_rect(self._frame.size(), bounds)
        if not destination.isEmpty():
            painter.drawImage(destination, self._frame, QRectF(self._frame.rect()))
        painter.end()


class TileOutline(QWidget):
    """Uniform on-top outline, unaffected by child video/overlay clipping.

    Draw the four edges from the same inset rectangle; the line stays visible
    even where adjacent Qt layouts would otherwise hide border corners.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.highlighted = False
        self.drop_target = False
        self.saved_flash = False
        self.normal_border = "#36566C"
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._end_flash)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_highlighted(self, highlighted: bool) -> None:
        if self.highlighted != highlighted:
            self.highlighted = highlighted
            self.update()

    def set_drop_target(self, active: bool) -> None:
        if self.drop_target != active:
            self.drop_target = active
            self.update()

    def flash_saved(self) -> None:
        self.saved_flash = True
        self._flash_timer.start(180)
        self.update()

    def _end_flash(self) -> None:
        self.saved_flash = False
        self.update()

    def paintEvent(self, event) -> None:
        if self.width() < 6 or self.height() < 6:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # In a dense 4x4 wall a 1px native frame looks broken. Use a single
        # consistent 2px vector stroke, inset to avoid widget-edge clipping.
        if self.drop_target:
            border, thickness = "#86E5F8", 3.0
            painter.setBrush(QColor(43, 156, 202, 34))
        elif self.saved_flash:
            border, thickness = "#79DEB9", 3.0
            painter.setBrush(Qt.BrushStyle.NoBrush)
        else:
            border, thickness = (
                "#78D3EE" if self.highlighted else self.normal_border
            ), 2.0
            painter.setBrush(Qt.BrushStyle.NoBrush)
        pen = QPen(QColor(border), thickness)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawRoundedRect(
            QRectF(2, 2, self.width() - 4, self.height() - 4), 7, 7
        )
        painter.end()


class TileDragHandle(QWidget):
    """Visible six-dot grip: the only place that starts a tile drag."""

    def __init__(self, tile: "CameraTile") -> None:
        super().__init__(tile)
        self.tile = tile
        self.setObjectName("cameraDragHandle")
        self.setFixedSize(30, 27)
        self.setToolTip("Drag to reorder cameras")
        self.setAccessibleName("Drag camera to reorder")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._hovered = False
        self._pressed_at: QPoint | None = None

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#80CBE4" if self._hovered else "#4B748B"), 1))
        painter.setBrush(QColor(35, 71, 92, 245) if self._hovered
                         else QColor(13, 31, 45, 228))
        painter.drawRoundedRect(QRectF(1, 1, self.width() - 2, self.height() - 2),
                                6, 6)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#F2FCFF" if self._hovered else "#A6C4D4"))
        # Two columns of three dots: standard compact grip affordance.
        for x in (self.width() / 2 - 3.6, self.width() / 2 + 3.6):
            for y in (self.height() / 2 - 6, self.height() / 2,
                      self.height() / 2 + 6):
                painter.drawEllipse(QRectF(x - 1.65, y - 1.65, 3.3, 3.3))
        painter.end()

    def mousePressEvent(self, event) -> None:
        if (event.button() == Qt.MouseButton.LeftButton
                and self.tile._drag_enabled
                and self.tile.camera_index is not None):
            self._pressed_at = event.position().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
        else:
            event.ignore()

    def mouseMoveEvent(self, event) -> None:
        if (self._pressed_at is not None
                and event.buttons() & Qt.MouseButton.LeftButton
                and (event.position().toPoint() - self._pressed_at).manhattanLength()
                >= QApplication.startDragDistance()):
            self._pressed_at = None
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(self.tile.MIME, str(self.tile.slot).encode("ascii"))
            drag.setMimeData(mime)
            # Qt does not create a visual ghost automatically. Explicitly
            # attach a scaled, partially transparent snapshot of this tile.
            drag.setPixmap(self.tile.drag_preview_pixmap())
            drag.setHotSpot(QPoint(20, 13))
            drag.exec(Qt.DropAction.MoveAction)
            # Drop can rebuild the wall while QDrag is running in its nested
            # event loop. The old handle may already be deleted by Qt.
            if not sip.isdeleted(self):
                self.setCursor(Qt.CursorShape.OpenHandCursor)
                self.update()
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._pressed_at = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        event.accept()


class ElidedLabel(QLabel):
    """Paint a compact floating pill inside a shrinkable layout cell."""
    def pill_text(self, painter):
        # Custom QWidget painting does not reliably inherit the QSS font.
        # Measure and draw using exactly the same font and paint device.
        painter.setFont(self.font())
        metrics = painter.fontMetrics()
        available = max(0, self.width() - 10)
        text = self.text()
        if max(metrics.horizontalAdvance(text), metrics.boundingRect(text).width()) + 2 <= available:
            return text
        return metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(0, available - 2))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        text = self.pill_text(painter)
        metrics = painter.fontMetrics()
        width = min(self.width(), max(metrics.horizontalAdvance(text), metrics.boundingRect(text).width()) + 12)
        if width <= 10 or not text:
            return
        rect = QRectF(0, 0, width, self.height())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(5, 13, 22, 175))
        painter.drawRoundedRect(rect, 4, 4)
        painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
        text_rect = rect.adjusted(5, 0, -5, 0)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextSingleLine, text)

class CameraTile(QFrame):
    clicked = pyqtSignal(int)
    swap_requested = pyqtSignal(int, int)
    source_camera_dropped = pyqtSignal(int, int)
    source_recorder_dropped = pyqtSignal(int, str)
    MIME = "application/x-camwall-live-slot"

    def __init__(self, slot: int, parent=None) -> None:
        super().__init__(parent)
        self.slot = slot
        self.camera_index: int | None = None
        self.camera_name = ""
        self._image: QImage | None = None
        self._drag_enabled = False
        self._source_drop_enabled = False
        self._press_position: QPoint | None = None
        self._drag_started = False
        self.setAcceptDrops(False)
        # The video surface behaves like a monitoring canvas: clicking it
        # still focuses the camera, but it must not look like a web link.
        # Only the six-dot drag handle uses a hand cursor.
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setObjectName("cameraTile")
        self.setStyleSheet(
            "QFrame#cameraTile { background: #0A141F; border: none;"
            "border-radius: 9px; }"
            "QLabel { border: none; background: transparent; color: #E4EFF5; }"
        )
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(104, 78)
        # Ignore changing child size hints (status, camera title and FPS).
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self._live = False
        self.loading_state = ""
        # All elements share the same full tile geometry. Labels are overlays,
        # not separate layout rows that shrink the usable camera image.
        stack = QStackedLayout(self)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(0)
        stack.setStackingMode(QStackedLayout.StackingMode.StackAll)

        self.label = VideoSurface()
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.label.setStyleSheet(
            "background: #0A141F; color: #879AA9; font-size: 11px;"
        )
        stack.addWidget(self.label)

        overlays = TileOutline()
        self.outline = overlays
        overlays.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        overlays.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(overlays)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(0)
        header = QHBoxLayout()
        header.setSpacing(5)
        self.name_label = ElidedLabel("CAMERA")
        self.name_label.setStyleSheet(
            "background: transparent; border-radius: 4px;"
            "padding: 1px 5px; font-size: 11px; font-weight: 700;"
            "color: #F0F7FA;"
        )
        self.name_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._header_layout = header
        self.name_label.setTextFormat(Qt.TextFormat.PlainText)
        header.addWidget(self.name_label, 1)
        self.state_label = QLabel("IDLE")
        self.state_label.setStyleSheet(
            "background: rgba(5, 13, 22, 175); border-radius: 4px;"
            "padding: 1px 5px; font-size: 10px; font-weight: 700;"
            "color: #A4B6C5;"
        )
        self.state_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.state_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.name_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        header.addWidget(self.state_label)
        layout.addLayout(header)
        layout.addStretch()
        footer = QHBoxLayout()
        self.foot_label = ElidedLabel("CAMWALL  ·  LOCAL PREVIEW")
        self.foot_label.setStyleSheet(
            "background: transparent; border-radius: 4px;"
            "padding: 1px 5px; font-size: 9px; color: #C2D5E0;"
        )
        self.foot_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.foot_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        footer.addWidget(self.foot_label, 1)
        self.fps_label = QLabel("")
        self.fps_label.setStyleSheet(
            "background: rgba(5, 13, 22, 175); border-radius: 4px;"
            "padding: 1px 5px; font-size: 9px; color: #C2D5E0;"
        )
        self.fps_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.fps_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.fps_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.fps_label.hide()
        footer.addWidget(self.fps_label)
        layout.addLayout(footer)
        stack.addWidget(overlays)
        stack.setCurrentWidget(overlays)

        # A separate direct child stays above the mouse-transparent overlays
        # and intercepts the grip only, never the rest of the live picture.
        self.drag_handle = TileDragHandle(self)
        self.drag_handle.move(9, 8)
        self.drag_handle.hide()
        self.drag_handle.raise_()

    def set_editor_appearance(self, *, assigned: bool) -> None:
        """Use a static layout palette without changing the live tile theme."""
        background = "#091923" if assigned else "#061019"
        foreground = "#C6DBE8" if assigned else "#8DAABC"
        self.outline.normal_border = "#356079" if assigned else "#25465A"
        self.setStyleSheet(
            f"QFrame#cameraTile {{ background: {background}; border: none; border-radius: 9px; }}"
            "QLabel { border: none; background: transparent; color: #E4EFF5; }"
        )
        self.label.setStyleSheet(
            f"background: {background}; color: {foreground}; font-size: 13px;"
            f"font-weight: {600 if assigned else 400};"
        )
        self.outline.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.drag_handle.move(9, 8)
        self.drag_handle.raise_()

    def enterEvent(self, event) -> None:
        self.outline.set_highlighted(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.outline.set_highlighted(False)
        super().leaveEvent(event)

    def set_camera(self, number: int | None, name: str | None = None, *, host: str = "", channel: int | None = None) -> None:
        self.camera_index = number - 1 if number is not None else None
        self.camera_name = name or (
            f"CAM {number:03d}" if number is not None else "EMPTY SLOT"
        )
        self.name_label.setText(self.camera_name)
        self.name_label.setToolTip(self.camera_name)
        self.foot_label.setText(
            f"{host} · CH {channel:02d}" if host and channel is not None
            else host if host else f"CH {number:02d}" if number is not None
            else "NO CAMERA ASSIGNED"
        )
        self.foot_label.setToolTip(self.foot_label.text())
        self._image = None
        self._sync_drag_handle()
        self.show_status("NOT CONNECTED" if number is not None else "EMPTY")

    def show_status(self, status: str) -> None:
        self._live = False
        self.fps_label.hide()
        self._image = None
        self.label.set_video_frame(None)
        self.label.setText(f"{self.camera_name}\n{status}" if status in
                           ("Camera assigned", "UNAVAILABLE · SAVED SLOT") else status)
        upper = status.upper()
        if any(token in upper for token in
               ("LIMIT REACHED", "RETRIES EXHAUSTED", "STARTUP STOPPED",
                "CHANNEL UNAVAILABLE", "AUTHENTICATION REJECTED")):
            caption, color = "ALERT", "#E58C8C"
        elif "RETRY" in upper:
            caption, color = "RETRY", "#E7B96D"
        elif upper.startswith("QUEUED"):
            caption, color = "QUEUED", "#8BC9E0"
        elif "WAITING FOR FRAME" in upper:
            caption, color = "LINKING", "#E7B96D"
        elif (any(token in upper for token in
                  ("STALLED", "ERROR", "FAILED", "REJECTED",
                   "UNAUTHORIZED", "UNAVAILABLE", "LIMIT REACHED"))):
            caption, color = "ALERT", "#E58C8C"
        elif "CONNECTING" in upper:
            caption, color = "LINKING", "#E7B96D"
        elif upper == "EMPTY":
            caption, color = "EMPTY", "#687E8C"
        else:
            caption, color = "IDLE", "#98AABA"
        self.loading_state = caption if caption in ("QUEUED", "LINKING", "RETRY") else ""
        self.label.set_loading(caption in ("LINKING", "RETRY"))
        self.state_label.setText("●  " + caption)
        self.state_label.setVisible(upper not in ("NOT CONNECTED", "EMPTY"))
        self.state_label.setStyleSheet(
            "background: rgba(5, 13, 22, 175); border-radius: 4px;"
            f"padding: 1px 5px; font-size: 10px; font-weight: 700; color: {color};"
        )

    def show_frame(self, image: QImage) -> None:
        if image.isNull():
            return
        self._image = image
        self.loading_state = ""
        self.label.set_loading(False)
        if not self._live:
            self._live = True
            self.state_label.setText("●  LIVE")
            self.state_label.show()
            self.state_label.setStyleSheet(
                "background: rgba(5, 13, 22, 175); border-radius: 4px;"
                "padding: 1px 5px; font-size: 10px; font-weight: 700;"
                "color: #6DCCA4;"
            )
        self.label.set_video_frame(image)

    def mark_stale(self) -> None:
        """Keep the last image visible but never label a frozen image LIVE."""
        if not self._live:
            return
        self._live = False
        self.fps_label.hide()
        self.state_label.setText("●  STALE")
        self.state_label.setStyleSheet(
            "background: rgba(5, 13, 22, 210); border-radius: 4px;"
            "padding: 1px 5px; font-size: 10px; font-weight: 700;"
            "color: #E7B96D;"
        )
        self.state_label.show()

    def set_display_fps(self, fps: float | None) -> None:
        if not self._live or fps is None or fps <= 0:
            self.fps_label.hide()
            return
        caption = f"{fps:.1f} FPS"
        if self.fps_label.text() != caption:
            self.fps_label.setText(caption)
        self.fps_label.show()

    def _sync_drag_handle(self) -> None:
        enabled = self._drag_enabled and self.camera_index is not None
        self.drag_handle.setVisible(enabled)
        self.drag_handle.setAccessibleName(
            f"Drag {self.camera_name} to reorder"
        )
        self._header_layout.setContentsMargins(
            36 if enabled else 0, 0, 0, 0
        )
        if enabled:
            self.drag_handle.raise_()

    def set_live_drag_enabled(self, enabled: bool, *, source_drop: bool | None = None) -> None:
        self._drag_enabled = bool(enabled)
        self._source_drop_enabled = bool(enabled if source_drop is None else source_drop)
        # Focused 1x1 blocks tile-to-tile swapping, but accepts inventory
        # channels and NVR drops from the sidebar.
        self.setAcceptDrops(self._drag_enabled or self._source_drop_enabled)
        self.setToolTip(
            "Drag using the six-dot handle; click the video to focus"
            if self._source_drop_enabled else "Click to focus camera"
        )
        self._sync_drag_handle()

    def drag_preview_pixmap(self) -> QPixmap:
        """Capture the currently displayed tile as a lightweight drag ghost.

        Never crop the source image; keep the whole tile's aspect ratio.
        The preview only exists in memory during the local drag operation.
        """
        source = self.grab()
        thumbnail = source.scaled(
            280, 180, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        # Two-pixel transparent padding leaves room for an uncut outline.
        preview = QPixmap(thumbnail.width() + 4, thumbnail.height() + 4)
        preview.fill(Qt.GlobalColor.transparent)
        painter = QPainter(preview)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(0.76)
        painter.drawPixmap(2, 2, thumbnail)
        painter.setOpacity(1.0)
        painter.setPen(QPen(QColor("#8DDDF3"), 2.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(
            QRectF(2, 2, preview.width() - 4, preview.height() - 4), 8, 8
        )
        painter.end()
        return preview

    def update_display_name(self, name: str) -> None:
        # Preserve the last frame and live worker when renaming.
        self.camera_name = name
        self.name_label.setText(name)
        self.name_label.setToolTip(name)
        self.drag_handle.setAccessibleName(f"Drag {name} to reorder")

    def flash_swap_saved(self) -> None:
        self.outline.flash_saved()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_position = event.position().toPoint()
            self._drag_started = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        # Dragging anywhere except the grip never starts a reordering operation
        # or accidentally opens 1x1 when released after moving the pointer.
        if (self._press_position is not None
                and event.buttons() & Qt.MouseButton.LeftButton
                and (event.position().toPoint() - self._press_position).manhattanLength()
                >= QApplication.startDragDistance()):
            self._press_position = None
            self._drag_started = True
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            should_click = self._press_position is not None and not self._drag_started
            self._press_position = None
            if should_click:
                self.clicked.emit(self.slot)
        super().mouseReleaseEvent(event)

    def _drop_payload(self, event):
        if not (self._drag_enabled or self._source_drop_enabled):
            return None
        mime = event.mimeData()
        if self._drag_enabled and mime.hasFormat(self.MIME):
            try:
                source = int(bytes(mime.data(self.MIME)).decode("ascii"))
                return ("tile", source) if source >= 0 and source != self.slot else None
            except (ValueError, UnicodeError):
                return None
        if self._source_drop_enabled and mime.hasFormat(CAMERA_MIME):
            try:
                source = int(bytes(mime.data(CAMERA_MIME)).decode("ascii"))
                return ("camera", source) if source >= 0 else None
            except (ValueError, UnicodeError):
                return None
        if self._source_drop_enabled and mime.hasFormat(RECORDER_MIME):
            try:
                host = bytes(mime.data(RECORDER_MIME)).decode("utf-8")
                return ("recorder", host) if host else None
            except UnicodeError:
                return None
        return None

    def dragEnterEvent(self, event) -> None:
        if self._drop_payload(event) is None:
            event.ignore()
            return
        self.outline.set_drop_target(True)
        event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        if self._drop_payload(event) is None:
            self.outline.set_drop_target(False)
            event.ignore()
            return
        self.outline.set_drop_target(True)
        event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        self.outline.set_drop_target(False)
        event.accept()

    def dropEvent(self, event) -> None:
        payload = self._drop_payload(event)
        self.outline.set_drop_target(False)
        if payload is None:
            event.ignore()
            return
        event.acceptProposedAction()
        kind, source = payload
        if kind == "tile":
            self.swap_requested.emit(source, self.slot)
        elif kind == "camera":
            self.source_camera_dropped.emit(source, self.slot)
        else:
            self.source_recorder_dropped.emit(self.slot, source)


class RecorderDropWall(QWidget):
    """Accept recorder drops in the gaps of the video wall, not just tiles."""

    recorder_dropped = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self._recorder_hover = False
        self.setToolTip("Drop a recorder to fill the visible grid")

    def set_recorder_drag_active(self, active: bool) -> None:
        if self._recorder_hover != active:
            self._recorder_hover = active
            self.update()

    def paintEvent(self, event) -> None:
        if not self._recorder_hover:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(42, 134, 171, 22))
        painter.setPen(QPen(QColor("#8DDDF3"), 3))
        painter.drawRoundedRect(
            QRectF(2, 2, self.width() - 4, self.height() - 4), 9, 9
        )
        painter.end()

    @staticmethod
    def _host(event) -> str | None:
        if not event.mimeData().hasFormat(RECORDER_MIME):
            return None
        try:
            return bytes(event.mimeData().data(RECORDER_MIME)).decode("utf-8") or None
        except UnicodeError:
            return None

    def dragEnterEvent(self, event) -> None:
        if self._host(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        self.dragEnterEvent(event)

    def dropEvent(self, event) -> None:
        host = self._host(event)
        if host is None:
            event.ignore()
            return
        event.acceptProposedAction()
        self.recorder_dropped.emit(host)
