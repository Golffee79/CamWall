"""Explicit, asynchronous, read-only connection probe for one configured NVR.

A successful TCP check is *not* proof that login or a channel stream works.
No credentials are transmitted. No network scan or recorder configuration writes.
"""
from __future__ import annotations

import ipaddress
import re

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtNetwork import QAbstractSocket, QTcpSocket

PORTS = {"dahua": 554, "dvrip": 34567}
_HOSTNAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")


def validate_probe_host(host: str) -> str:
    """Reject URL/port/injection syntax: one explicitly supplied address only."""
    host = host.strip()
    if not host or len(host) > 253 or any(c in host for c in "/:@?#\\ \r\n"):
        raise ValueError("Enter a valid NVR IP address or hostname.")
    try:
        address = ipaddress.ip_address(host)
        if address.version != 4:
            raise ValueError("IPv4 or hostname required.")
    except ValueError as exc:
        if str(exc) == "IPv4 or hostname required.":
            raise
        if not _HOSTNAME.fullmatch(host) or ".." in host:
            raise ValueError("Enter a valid NVR IP address or hostname.") from None
    return host


class RecorderConnectionProbe(QObject):
    finished = pyqtSignal(str, str)  # result status, user-facing explanation

    def __init__(self, parent=None, *, ports: dict[str, int] | None = None):
        super().__init__(parent)
        self._ports = PORTS if ports is None else ports
        self.socket: QTcpSocket | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._timed_out)
        self._done = True
        self._protocol = ""
        self._port = 0
        self._rtsp_buffer = bytearray()

    def start(self, host: str, protocol: str, timeout_ms: int = 3500) -> None:
        if not self._done:
            raise RuntimeError("Connection check already in progress.")
        if protocol not in self._ports:
            raise ValueError("Unsupported recorder protocol.")
        host = validate_probe_host(host)
        self._protocol = protocol
        self._port = self._ports[protocol]
        self._rtsp_buffer.clear()
        self._done = False
        self.socket = QTcpSocket(self)
        self.socket.connected.connect(self._connected)
        self.socket.readyRead.connect(self._ready_read)
        self.socket.errorOccurred.connect(self._error)
        self._timer.start(timeout_ms)
        self.socket.connectToHost(host, self._port)

    def _connected(self) -> None:
        if self._done:
            return
        if self._protocol == "dvrip":
            self._complete(
                "reachable",
                "TCP 34567 reachable. Device login and video have not been verified.",
            )
            return
        if self.socket is None:
            return
        # Unauthenticated read-only RTSP OPTIONS: a response on this socket
        # distinguishes an RTSP service from an unrelated open TCP port.
        self.socket.write(
            b"OPTIONS * RTSP/1.0\r\nCSeq: 1\r\nUser-Agent: CamWall-Check\r\n\r\n"
        )

    def _ready_read(self) -> None:
        if self._done or self.socket is None:
            return
        remaining = 4097 - len(self._rtsp_buffer)
        self._rtsp_buffer.extend(bytes(self.socket.read(remaining)))
        if len(self._rtsp_buffer) > 4096:
            self._complete("unverified", "TCP 554 connected, but RTSP response was not recognized.")
            return
        if b"\r\n" not in self._rtsp_buffer:
            return
        first_line = bytes(self._rtsp_buffer).split(b"\r\n", 1)[0]
        if first_line.startswith(b"RTSP/1.0 ") or first_line.startswith(b"RTSP/2.0 "):
            self._complete(
                "reachable",
                "RTSP service responded on TCP 554. Login and video have not been verified.",
            )
        else:
            self._complete(
                "unverified",
                "TCP 554 connected, but the response was not RTSP.",
            )

    def _error(self, error: QAbstractSocket.SocketError) -> None:
        if self._done:
            return
        if error == QAbstractSocket.SocketError.ConnectionRefusedError:
            reason = "Connection refused"
        elif error == QAbstractSocket.SocketError.HostNotFoundError:
            reason = "Host not found"
        elif error == QAbstractSocket.SocketError.SocketTimeoutError:
            reason = "Connection timed out"
        else:
            reason = "Unable to connect"
        self._complete(
            "unreachable", f"{reason} on TCP {self._port}. Check address, network and recorder service."
        )

    def _timed_out(self) -> None:
        if self._done:
            return
        if self.socket is not None and self.socket.state() == QAbstractSocket.SocketState.ConnectedState:
            self._complete(
                "unverified",
                "TCP 554 connected, but no RTSP response arrived within the timeout.",
            )
        else:
            self._complete(
                "unreachable",
                f"Connection timed out on TCP {self._port}. Check address, network and firewall.",
            )

    def _complete(self, result: str, message: str) -> None:
        if self._done:
            return
        self._done = True
        self._timer.stop()
        if self.socket is not None:
            self.socket.blockSignals(True)
            self.socket.abort()
            self.socket.deleteLater()
            self.socket = None
        self.finished.emit(result, message)

    def cancel(self) -> None:
        self._done = True
        self._timer.stop()
        if self.socket is not None:
            self.socket.blockSignals(True)
            self.socket.abort()
            self.socket.deleteLater()
            self.socket = None
