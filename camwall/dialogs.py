"""Consistent vector icons for native Qt message boxes."""
from PyQt6.QtCore import Qt, QSize
from PyQt6.QtWidgets import QMessageBox as QtMessageBox, QInputDialog as QtInputDialog, QLineEdit, QDialogButtonBox, QDialog
from .icons import vector_icon, set_button_icon, app_icon
from .controls import add_password_visibility


class QMessageBox(QtMessageBox):
    @classmethod
    def build(cls, parent, title, message, kind, buttons, default):
        box = cls(parent)
        box.setWindowTitle(title)
        box.setWindowIcon(app_icon())
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(message)
        box.setStandardButtons(buttons)
        box.setDefaultButton(default)
        symbol, color = {
            "info": ("info", "#77C9E6"),
            "success": ("check", "#70CCA5"),
            "warning": ("warning", "#E6B66B"),
            "question": ("help", "#77C9E6"),
        }[kind]
        box.setIconPixmap(vector_icon(symbol, color, 38).pixmap(QSize(38, 38)))
        for button in box.buttons():
            standard = box.standardButton(button)
            affirmative = standard in (cls.StandardButton.Ok, cls.StandardButton.Yes)
            button.setText({
                cls.StandardButton.Ok: "OK",
                cls.StandardButton.Yes: "Yes",
                cls.StandardButton.No: "No",
                cls.StandardButton.Cancel: "Cancel",
            }.get(standard, button.text()))
            # Dialog buttons use a dedicated local stylesheet; the native
            # QMessageBox style can override inherited primary-button QSS.
            button.setStyleSheet("""
                QPushButton {
                    background: #192837; color: #EAF2F7;
                    border: 1px solid #3E586B; border-radius: 8px;
                    min-height: 25px; padding: 6px 12px;
                }
                QPushButton:hover { background: #294359; border-color: #80D5F1; }
                QPushButton:pressed { background: #34546B; }
                QPushButton:focus { border-color: #80D5F1; }
            """)
            set_button_icon(button, "check" if affirmative else "x",
                            color="#EAF2F7", size=20)
            button.setCursor(Qt.CursorShape.ArrowCursor)
        return box

    @classmethod
    def information(cls, parent, title, text, buttons=QtMessageBox.StandardButton.Ok,
                    defaultButton=QtMessageBox.StandardButton.Ok):
        kind = "success" if title.casefold().endswith("complete") else "info"
        return cls.build(parent, title, text, kind, buttons, defaultButton).exec()

    @classmethod
    def warning(cls, parent, title, text, buttons=QtMessageBox.StandardButton.Ok,
                defaultButton=QtMessageBox.StandardButton.Ok):
        return cls.build(parent, title, text, "warning", buttons, defaultButton).exec()

    @classmethod
    def question(cls, parent, title, text,
                 buttons=QtMessageBox.StandardButton.Yes | QtMessageBox.StandardButton.No,
                 defaultButton=QtMessageBox.StandardButton.No):
        return cls.build(parent, title, text, "question", buttons, defaultButton).exec()


def export_file_recovery(parent, error):
    """Offer recovery without changing or unlocking the existing file."""
    import errno
    if isinstance(error, PermissionError) or getattr(error, "winerror", None) in (5, 32, 33):
        message = ("Windows or the file system denied access to the destination. "
                   "Close the workbook in Excel if it is open, or check that the file "
                   "is not read-only and the folder is writable.")
    elif error.errno == errno.ENOSPC:
        message = "The destination has insufficient free space."
    elif error.errno == errno.ENOENT:
        message = "The destination folder no longer exists."
    else:
        message = "The destination could not be written. Check the folder and available space."
    buttons = QMessageBox.StandardButton
    box = QMessageBox.build(parent, "Cannot save Excel file",
        message + "\n\nThe previous file has not been replaced. Retry or choose another location.",
        "warning", buttons.Retry | buttons.Save | buttons.Cancel, buttons.Cancel)
    for standard, title, symbol in ((buttons.Retry, "Retry", "redo"),
                                     (buttons.Save, "Save As", "save")):
        button = box.button(standard)
        button.setText(title)
        set_button_icon(button, symbol, color="#EAF2F7", size=20)
    result = box.exec()
    return "retry" if result == buttons.Retry else "save_as" if result == buttons.Save else "cancel"


class QInputDialog(QtInputDialog):
    """CamWall-styled text prompt, preserving native keyboard behavior."""

    @classmethod
    def getText(cls, parent, title, label, mode=QLineEdit.EchoMode.Normal, text=""):
        dialog = cls(parent)
        dialog.setWindowTitle(title)
        dialog.setWindowIcon(app_icon())
        dialog.setLabelText(label)
        dialog.setTextEchoMode(mode)
        dialog.setTextValue(text)
        if mode == QLineEdit.EchoMode.Password:
            field = dialog.findChild(QLineEdit)
            if field is not None:
                add_password_visibility(field)
        dialog.setMinimumWidth(400)
        dialog.setOkButtonText("OK")
        dialog.setCancelButtonText("Cancel")
        for box in dialog.findChildren(QDialogButtonBox):
            for standard, symbol in ((QDialogButtonBox.StandardButton.Ok, "check"),
                                     (QDialogButtonBox.StandardButton.Cancel, "x")):
                button = box.button(standard)
                if button:
                    set_button_icon(button, symbol, color="#EAF2F7", size=20)
                    button.setStyleSheet(
                        "QPushButton { background: #192837; color: #EAF2F7; "
                        "border: 1px solid #3E586B; border-radius: 8px; "
                        "min-height: 25px; padding: 6px 12px; }"
                        "QPushButton:hover { background: #294359; border-color: #80D5F1; }"
                        "QPushButton:focus { border-color: #80D5F1; }")
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        return (dialog.textValue() if accepted else "", accepted)
