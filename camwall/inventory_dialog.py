"""Small inventory dialogs; preview before changing local configuration."""
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QLineEdit, QCheckBox)
from .dialogs import QMessageBox, QInputDialog
from .icons import set_button_icon


def confirm_import(parent, inventory, existing):
    dialog = QDialog(parent)
    dialog.setWindowTitle("Import inventory")
    dialog.setMinimumWidth(420)
    layout = QVBoxLayout(dialog)
    hosts = {p.host.casefold() for p in existing}
    updates = sum(r.host.casefold() in hosts for r in inventory.recorders)
    total = sum(r.channel_count for r in inventory.recorders)
    title = QLabel("Review import")
    title.setObjectName("pageTitle")
    layout.addWidget(title)
    for message in (
        f"{len(inventory.recorders)} recorders · {total} cameras",
        f"{len(inventory.recorders)-updates} new · {updates} existing recorders",
        "Merge & update · existing recorders not in the file are kept.",
        "Blank credentials preserve existing logins. Blank camera names preserve existing names.",
        "Import stops current live streams. No network connection starts automatically.",
    ):
        label = QLabel(message)
        label.setWordWrap(True)
        layout.addWidget(label)
    remember = QCheckBox("Remember imported passwords on this device")
    layout.addWidget(remember)
    row = QHBoxLayout()
    row.addStretch()
    cancel = QPushButton("Cancel")
    set_button_icon(cancel, "x")
    cancel.clicked.connect(dialog.reject)
    accept = QPushButton("Import")
    accept.setObjectName("primary")
    set_button_icon(accept, "download", color="#081923")
    accept.clicked.connect(dialog.accept)
    row.addWidget(cancel)
    row.addWidget(accept)
    layout.addLayout(row)
    return (dialog.exec() == QDialog.DialogCode.Accepted, remember.isChecked())


def backup_passphrase(parent, exporting=False):
    password, ok = QInputDialog.getText(parent, "Encrypted backup",
        "Backup passphrase (at least 8 characters)" if exporting else "Backup passphrase",
        QLineEdit.EchoMode.Password)
    if not ok:
        return None
    if exporting:
        if len(password) < 8:
            QMessageBox.warning(parent, "Passphrase", "Use at least 8 characters.")
            return None
        confirmation, ok = QInputDialog.getText(parent, "Confirm passphrase",
            "Enter the same passphrase again", QLineEdit.EchoMode.Password)
        if not ok or confirmation != password:
            QMessageBox.warning(parent, "Passphrase", "Passphrases do not match.")
            return None
    return password
