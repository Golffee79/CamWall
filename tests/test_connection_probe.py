"""Real Qt loopback TCP tests; no actual DVR/NVR or private LAN host contacted."""
from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QTimer
from PyQt6.QtNetwork import QHostAddress, QTcpServer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from camwall.connection_probe import RecorderConnectionProbe, validate_probe_host
from camwall.onboarding import AddNVRDialog


class ProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.server = QTcpServer()
        self.assertTrue(self.server.listen(QHostAddress.SpecialAddress.LocalHost, 0))
        self.addCleanup(self.server.close)
        self.port = self.server.serverPort()

    def _wait(self, condition, milliseconds=1300):
        elapsed = 0
        while not condition() and elapsed < milliseconds:
            QTest.qWait(20)
            elapsed += 20
        self.assertTrue(condition(), "Timed out waiting for local Qt signal")

    def test_dvrip_test_only_connects_one_port_no_login(self):
        probe = RecorderConnectionProbe(ports={"dvrip": self.port})
        received = []
        probe.finished.connect(lambda *args: received.append(args))
        probe.start("127.0.0.1", "dvrip", timeout_ms=800)
        self._wait(lambda: bool(received))
        self.assertEqual(received[0][0], "reachable")
        self.assertIn("not been verified", received[0][1])
        self.assertTrue(self.server.hasPendingConnections())
        accepted = self.server.nextPendingConnection()
        self.assertFalse(accepted.bytesAvailable())
        accepted.close()
        probe.cancel()

    def test_dahua_rtsp_service_response_without_credentials(self):
        probe = RecorderConnectionProbe(ports={"dahua": self.port})
        received = []
        socket_data = []
        probe.finished.connect(lambda *args: received.append(args))

        def accepted():
            remote = self.server.nextPendingConnection()
            self.assertIsNotNone(remote)
            def on_read():
                data = bytes(remote.readAll())
                socket_data.append(data)
                remote.write(b"RTSP/1.0 401 Unauthorized\r\nCSeq: 1\r\n\r\n")
                remote.flush()
            remote.readyRead.connect(on_read)
            self.addCleanup(remote.close)

        self.server.newConnection.connect(accepted)
        probe.start("127.0.0.1", "dahua", timeout_ms=800)
        self._wait(lambda: bool(received))
        self.assertEqual(received[0][0], "reachable")
        self.assertIn("Login and video have not been verified", received[0][1])
        self.assertEqual(len(socket_data), 1)
        self.assertIn(b"OPTIONS * RTSP/1.0", socket_data[0])
        self.assertNotIn(b"Authorization", socket_data[0])
        self.assertNotIn(b"password", socket_data[0])
        probe.cancel()

    def test_non_rtsp_service_not_mislabeled_as_nvr(self):
        probe = RecorderConnectionProbe(ports={"dahua": self.port})
        received = []
        probe.finished.connect(lambda *args: received.append(args))

        def accepted():
            remote = self.server.nextPendingConnection()
            remote.write(b"HTTP/1.0 200 OK\r\n\r\n")
            remote.flush()
            self.addCleanup(remote.close)

        self.server.newConnection.connect(accepted)
        probe.start("127.0.0.1", "dahua", timeout_ms=800)
        self._wait(lambda: bool(received))
        self.assertEqual(received[0][0], "unverified")
        probe.cancel()

    def test_dialog_is_opt_in_and_cancels_when_address_changes(self):
        dialog = AddNVRDialog()
        dialog.show()
        self.app.processEvents()
        try:
            self.assertIsNone(dialog.connection_probe.socket)
            dialog.host_input.setText("127.0.0.1")
            dialog.protocol_combo.setCurrentIndex(1)
            # Local server substitutes for DVRIP's standard TCP service.
            dialog.connection_probe._ports = {"dvrip": self.port}
            dialog.test_connection_button.click()
            self._wait(lambda: dialog.test_connection_button.isEnabled())
            self.assertIn("not been verified", dialog.connection_test_status.text())
            dialog.host_input.setText("192.0.2.10")
            self.assertEqual(dialog.connection_test_status.text(), "")
            self.assertIsNone(dialog.connection_probe.socket)
        finally:
            dialog.close()

    def test_invalid_hosts_rejected_without_network(self):
        for host in ("", "http://example.org", "192.0.2.5:554", "bad host",
                     "nvr.example.org/foo", "host\nnext", "::1"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                validate_probe_host(host)
        self.assertEqual(validate_probe_host("192.0.2.5"), "192.0.2.5")
        self.assertEqual(validate_probe_host("nvr.example.org"), "nvr.example.org")


if __name__ == "__main__":
    unittest.main()
