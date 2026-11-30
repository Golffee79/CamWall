"""Reusable Qt controls with explicit, accessible interactions."""
from __future__ import annotations

from PyQt6.QtCore import Qt, QPointF, QRectF, QSize
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QAbstractButton, QCheckBox, QComboBox, QHBoxLayout, QPushButton,
    QSpinBox, QLineEdit, QWidget, QStyle, QStyleOptionButton, QStyleOptionComboBox,
)
from .icons import set_button_icon, vector_icon


def add_password_visibility(field: QLineEdit):
    """Attach the shared, initially masked password visibility control."""
    field.setEchoMode(QLineEdit.EchoMode.Password)
    action = field.addAction(vector_icon("eye", "#BFD2DF"),
                             QLineEdit.ActionPosition.TrailingPosition)
    action.setText("Show password")
    action.setToolTip("Show password")

    def toggle():
        visible = field.echoMode() == QLineEdit.EchoMode.Password
        field.setEchoMode(QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password)
        action.setIcon(vector_icon("eye-off" if visible else "eye", "#BFD2DF"))
        label = "Hide password" if visible else "Show password"
        action.setText(label)
        action.setToolTip(label)

    action.triggered.connect(toggle)
    return action


class ChevronComboBox(QComboBox):
    """Paint a high-contrast chevron independent of the current Qt theme."""

    def chevron_center(self) -> QPointF:
        """Center in the actual styled arrow button."""
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        rect = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option,
            QStyle.SubControl.SC_ComboBoxArrow, self
        )
        return QRectF(rect).center()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Draw a single inset outline around the *whole* control. The native
        # Qt/GTK focus outline can otherwise be clipped on its left edge.
        outline_color = (
            "#233340" if not self.isEnabled()
            else "#56B3D0" if self.hasFocus()
            else "#52748C" if self.underMouse()
            else "#33485A"
        )
        painter.setPen(QPen(QColor(outline_color), 1.4))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(
            QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0), 6, 6
        )

        pen = QPen(QColor("#EAF2F7" if self.isEnabled() else "#70818E"), 2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        center = self.chevron_center()
        x, y = center.x(), center.y()
        path = QPainterPath(QPointF(x - 5, y - 2.5))
        path.lineTo(QPointF(x, y + 2.5))
        path.lineTo(QPointF(x + 5, y - 2.5))
        painter.drawPath(path)
        painter.end()


class ToggleSwitch(QAbstractButton):
    """Checkable, keyboard-operable switch; preserves QPushButton-style API."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(40, 28)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Auto rotate")
        self.setToolTip("Enable or disable automatic camera page rotation")

    def sizeHint(self) -> QSize:
        return QSize(40, 28)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        active = self.isChecked()
        enabled = self.isEnabled()
        rail = QColor("#3B91AE" if active else "#314454")
        if not enabled:
            rail = QColor("#25323D")
        painter.setPen(QPen(QColor("#68C3DD" if active else "#536B7C"), 1))
        painter.setBrush(rail)
        painter.drawRoundedRect(QRectF(1, 4, 38, 20), 10, 10)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#F4FBFF" if enabled else "#8495A1"))
        painter.drawEllipse(QRectF(22 if active else 4, 7, 14, 14))
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#C5F0FF"), 1))
            painter.drawRoundedRect(QRectF(0.5, 2.5, 39, 23), 11, 11)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            event.accept()
            return
        super().keyPressEvent(event)


def eye_icon(visible: bool) -> QIcon:
    """Draw an open eye or slashed eye locally; no image asset dependency."""
    pixmap = QPixmap(26, 26)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor("#D8E8F1"), 1.9))
    outline = QPainterPath()
    outline.moveTo(3, 13)
    outline.cubicTo(7, 5, 19, 5, 23, 13)
    outline.cubicTo(19, 21, 7, 21, 3, 13)
    painter.drawPath(outline)
    painter.drawEllipse(QPointF(13, 13), 3.6, 3.6)
    if visible:
        painter.setPen(QPen(QColor("#F7C779"), 2.4))
        painter.drawLine(QPointF(4, 23), QPointF(22, 3))
    painter.end()
    return QIcon(pixmap)


class NumberStepper(QWidget):
    """Editable integer input with large visible minus/plus controls."""

    def __init__(self, minimum: int, maximum: int, value: int, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.spin = QSpinBox()
        self.spin.setRange(minimum, maximum)
        self.spin.setValue(value)
        self.spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.spin.setMinimumWidth(100)
        layout.addWidget(self.spin, 1)
        self.minus_button = QPushButton()
        set_button_icon(self.minus_button, "minus")
        self.minus_button.setAccessibleName("Decrease value")
        self.minus_button.setFixedWidth(36)
        self.minus_button.setToolTip("Decrease value")
        self.minus_button.clicked.connect(self.spin.stepDown)
        layout.addWidget(self.minus_button)
        self.plus_button = QPushButton()
        set_button_icon(self.plus_button, "plus")
        self.plus_button.setAccessibleName("Increase value")
        self.plus_button.setFixedWidth(36)
        self.plus_button.setToolTip("Increase value")
        self.plus_button.clicked.connect(self.spin.stepUp)
        layout.addWidget(self.plus_button)
        self.spin.valueChanged.connect(self._update_buttons)
        self._update_buttons()

    def _update_buttons(self, *_):
        self.minus_button.setEnabled(self.spin.value() > self.spin.minimum())
        self.plus_button.setEnabled(self.spin.value() < self.spin.maximum())

    def value(self) -> int:
        return self.spin.value()

    def setValue(self, value: int):
        self.spin.setValue(value)


class SelectionCheckBox(QCheckBox):
    """A clear native checkbox with a high-contrast tick in the selected state."""

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self.isChecked():
            return
        option = QStyleOptionButton()
        self.initStyleOption(option)
        indicator = self.style().subElementRect(
            QStyle.SubElement.SE_CheckBoxIndicator, option, self
        )
        if not indicator.isValid():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        stroke = QPen(QColor("#F5FCFF"), 2.1)
        stroke.setCapStyle(Qt.PenCapStyle.RoundCap)
        stroke.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(stroke)
        x, y = indicator.left(), indicator.top()
        scale = min(indicator.width(), indicator.height()) / 17
        p.drawLine(
            QPointF(x + 4 * scale, y + 9 * scale),
            QPointF(x + 7 * scale, y + 12 * scale)
        )
        p.drawLine(
            QPointF(x + 7 * scale, y + 12 * scale),
            QPointF(x + 13 * scale, y + 5 * scale)
        )
        p.end()
