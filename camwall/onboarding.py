"""First-run NVR setup. No discovery or network access occurs in this dialog."""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass

from PyQt6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QLabel, QPushButton, QHBoxLayout,
    QLineEdit, QSpinBox, QVBoxLayout,
)

from .controls import ChevronComboBox, NumberStepper, SelectionCheckBox, add_password_visibility
from .icons import set_button_icon
from .connection_probe import RecorderConnectionProbe
from .profiles import CameraEntry, NVRConfig


_HOSTNAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")


@dataclass(frozen=True)
class NVRSetup:
    host: str
    protocol: str
    username: str
    password: str
    first_channel: int
    channel_count: int
    remember_password: bool = False

    def entries(self) -> list[CameraEntry]:
        return [
            CameraEntry(
                name=f"Channel {channel:02d}",
                nvr_group=self.host,
                direct=None,
                fallback=None,
                location="",
                nvr_channel=channel,
            )
            for channel in range(
                self.first_channel, self.first_channel + self.channel_count
            )
        ]

    def login(self) -> NVRConfig:
        return NVRConfig(self.protocol, self.username, self.password)


def validate_setup(setup: NVRSetup) -> None:
    if not isinstance(setup.host, str):
        raise ValueError("Invalid NVR host.")
    host = setup.host.strip()
    if not host or len(host) > 253 or any(x in host for x in "/:@?#\\"):
        raise ValueError("Enter an NVR IP address or hostname (without a URL or port).")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if (not _HOSTNAME.fullmatch(host) or ".." in host
                or host.startswith("-") or host.endswith("-")):
            raise ValueError("Invalid NVR IP address or hostname.") from None
    if setup.protocol not in ("dahua", "dvrip"):
        raise ValueError("Select a supported protocol.")
    if not setup.username.strip():
        raise ValueError("Enter the NVR account name.")
    if not 1 <= setup.first_channel <= 255:
        raise ValueError("First channel must be 1–255.")
    if not 1 <= setup.channel_count <= 64:
        raise ValueError("Channel count must be 1–64.")
    if setup.first_channel + setup.channel_count - 1 > 255:
        raise ValueError("Channels must not exceed 255.")


class AddNVRDialog(QDialog):
    """Collect host, login and expected channel range; connects only after Play."""

    def __init__(self, parent=None, existing: NVRSetup | None = None):
        super().__init__(parent)
        self._existing = existing
        self.setWindowTitle("Edit recorder" if existing else "Add NVR")
        self.setMinimumWidth(430)
        outer = QVBoxLayout(self)
        intro = QLabel(
            ("Edit the recorder connection and channel range."
             if existing else "Add a recorder connection and channel range.")
            + " CamWall does not scan your network or change device settings."
        )
        intro.setWordWrap(True)
        outer.addWidget(intro)
        form = QFormLayout()
        self.host_input = QLineEdit()
        self.host_input.setPlaceholderText("192.0.2.10 or nvr.example.org")
        form.addRow("NVR host", self.host_input)
        self.protocol_combo = ChevronComboBox()
        self.protocol_combo.addItem("Dahua · RTSP (554)", "dahua")
        self.protocol_combo.addItem("DVRIP / Xiongmai · experimental", "dvrip")
        form.addRow("Protocol", self.protocol_combo)
        self.username_input = QLineEdit()
        self.username_input.setText("admin")
        form.addRow("Username", self.username_input)
        self.password_input = QLineEdit()
        self.password_visibility_action = add_password_visibility(self.password_input)
        form.addRow("Password", self.password_input)
        self.first_channel_spin = NumberStepper(1, 255, 1)
        form.addRow("First channel", self.first_channel_spin)
        self.channel_count_spin = NumberStepper(1, 64, 16)
        form.addRow("Number of channels", self.channel_count_spin)
        outer.addLayout(form)
        self.channel_preview = QLabel()
        self.channel_preview.setObjectName("meta")
        outer.addWidget(self.channel_preview)
        self.first_channel_spin.spin.valueChanged.connect(self._update_preview)
        self.channel_count_spin.spin.valueChanged.connect(self._update_preview)
        self.remember_checkbox = SelectionCheckBox(
            "Remember password on this device"
        )
        self.remember_checkbox.setToolTip(
            "Store credentials in the operating system's secure credential vault"
        )
        outer.addWidget(self.remember_checkbox)
        if existing:
            self.host_input.setText(existing.host)
            self.username_input.setText(existing.username if existing.username != "session-only" else "")
            self.password_input.setText(existing.password)
            self.protocol_combo.setCurrentIndex(
                1 if existing.protocol == "dvrip" else 0
            )
            self.first_channel_spin.setValue(existing.first_channel)
            self.channel_count_spin.setValue(existing.channel_count)
            self.remember_checkbox.setChecked(existing.remember_password)
        self._update_preview()
        note = QLabel(
            "Device settings are local. Passwords are saved only if you opt in "
            "and your system credential vault is available. "
            "No connection starts when you save these settings."
        )
        note.setWordWrap(True)
        outer.addWidget(note)
        self.error_label = QLabel("")
        self.error_label.setStyleSheet("color: #d35b5b;")
        self.error_label.setWordWrap(True)
        outer.addWidget(self.error_label)

        # A network check is explicitly initiated by the operator only.
        # This verifies a TCP/RTSP service, NOT camera stream or credentials.
        self.connection_probe = RecorderConnectionProbe(self)
        self.connection_probe.finished.connect(self._connection_test_finished)
        self.connection_test_status = QLabel("")
        self.connection_test_status.setObjectName("connectionTestStatus")
        self.connection_test_status.setWordWrap(True)
        outer.addWidget(self.connection_test_status)
        for field in (self.host_input, self.username_input, self.password_input):
            field.textChanged.connect(self._clear_connection_test_result)
        self.protocol_combo.currentIndexChanged.connect(
            self._clear_connection_test_result
        )

        # Explicit action ordering independent of platform Qt dialog defaults.
        footer = QHBoxLayout()
        self.test_connection_button = QPushButton("Test connection")
        set_button_icon(self.test_connection_button, "link")
        self.test_connection_button.setToolTip(
            "Check this NVR's service on its configured port. No login or video test."
        )
        self.test_connection_button.clicked.connect(self._start_connection_test)
        footer.addWidget(self.test_connection_button)
        footer.addStretch()
        self.cancel_button = QPushButton("Cancel")
        set_button_icon(self.cancel_button, "x")
        self.cancel_button.clicked.connect(self.reject)
        footer.addWidget(self.cancel_button)
        self.save_button = QPushButton(
            "Save changes" if existing else "Add NVR"
        )
        self.save_button.setObjectName("primary")
        set_button_icon(
            self.save_button, "save" if existing else "plus",
            color="#061923",
        )
        self.save_button.clicked.connect(self._validate_and_accept)
        footer.addWidget(self.save_button)
        outer.addLayout(footer)

    def _update_preview(self, *_args) -> None:
        first = self.first_channel_spin.value()
        last = first + self.channel_count_spin.value() - 1
        self.channel_preview.setText(
            f"Camera channels to add: CH {first}–{last}"
        )

    def _clear_connection_test_result(self, *_args) -> None:
        if self.connection_probe.socket is not None:
            self.connection_probe.cancel()
            self.test_connection_button.setEnabled(True)
        self.connection_test_status.clear()

    def _start_connection_test(self) -> None:
        host = self.host_input.text().strip()
        protocol = str(self.protocol_combo.currentData())
        try:
            self.connection_probe.start(host, protocol)
        except (ValueError, RuntimeError) as exc:
            # Local validation only; no raw socket/network diagnostics or secrets.
            self.connection_test_status.setText(str(exc))
            self.connection_test_status.setStyleSheet("color: #E7B96D;")
            return
        self.test_connection_button.setEnabled(False)
        self.connection_test_status.setStyleSheet("color: #B9CEDC;")
        self.connection_test_status.setText("Checking recorder service…")

    def _connection_test_finished(self, status: str, message: str) -> None:
        self.test_connection_button.setEnabled(True)
        colors = {
            "reachable": "#6DCCA4",
            "unverified": "#E7B96D",
            "unreachable": "#E58C8C",
        }
        self.connection_test_status.setStyleSheet(
            f"color: {colors.get(status, '#B9CEDC')};"
        )
        self.connection_test_status.setText(message)

    def reject(self) -> None:
        self.connection_probe.cancel()
        super().reject()

    def accept(self) -> None:
        self.connection_probe.cancel()
        super().accept()

    def get_setup(self) -> NVRSetup:
        return NVRSetup(
            host=self.host_input.text().strip(),
            protocol=str(self.protocol_combo.currentData()),
            username=self.username_input.text().strip(),
            password=self.password_input.text(),
            first_channel=self.first_channel_spin.value(),
            channel_count=self.channel_count_spin.value(),
            remember_password=self.remember_checkbox.isChecked(),
        )

    def _validate_and_accept(self) -> None:
        try:
            validate_setup(self.get_setup())
        except ValueError as exc:
            self.error_label.setText(str(exc))
            return
        self.accept()
