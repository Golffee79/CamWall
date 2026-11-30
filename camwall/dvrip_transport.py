"""Opt-in bounded DVRIP TCP transport; the monitor has a single reader."""
from __future__ import annotations

import json
import socket
import struct
import time

from dvrip import DVRIPCam

HEADER = struct.Struct("<BB2xIIBBHI")
MAX_PAYLOAD = 16 * 1024 * 1024
KEEPALIVE_REPLY = 1007


def recv_exact(sock, length, timeout):
    if not 0 <= length <= MAX_PAYLOAD:
        raise ValueError("invalid payload length")
    deadline = time.monotonic() + timeout
    data = bytearray()
    while len(data) < length:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("packet deadline")
        sock.settimeout(remaining)
        chunk = sock.recv(length - len(data))
        if not chunk:
            raise EOFError("peer closed")
        data.extend(chunk)
    return data


class MonitorCamera(DVRIPCam):
    def connect(self, timeout=4):
        self.timeout = timeout
        self.socket = socket.create_connection((self.ip, self.port), timeout=timeout)
        self.socket_recv = lambda n: recv_exact(self.socket, n, self.timeout)
        self.socket_send = self.socket.sendall
        self._next_keepalive = float("inf")
        self._pending_length = None

    def _keepalive_interval(self):
        try:
            return max(1.0, min(60.0, float(self.alive_time) * .5))
        except (TypeError, ValueError):
            return 10.0

    def _keepalive_data(self):
        return {"Name": "KeepAlive", "SessionID": "0x%08X" % self.session}

    def keep_alive(self):
        # The parent login calls this once. Preserve the initial handshake,
        # but never start the parent's competing socket-reader timer.
        reply = self.send(self.QCODES["KeepAlive"], self._keepalive_data())
        if reply is None or reply.get("Ret") not in self.OK_CODES:
            raise ConnectionError("initial keepalive rejected")
        self._next_keepalive = time.monotonic() + self._keepalive_interval()

    def close(self):
        sock, self.socket = self.socket, None
        if sock is not None:
            sock.close()

    def send(self, msg, data=None, wait_response=True):
        payload = json.dumps(data or {}, ensure_ascii=False).encode() + b"\x0a\x00"
        self.socket.sendall(HEADER.pack(
            255, 0, self.session, self.packet_count, 0, 0, msg, len(payload)
        ) + payload)
        self.packet_count = (self.packet_count + 1) & 0xFFFFFFFF
        if not wait_response:
            return None
        head, version, session, seq, total, cur, kind, length = HEADER.unpack(
            self.socket_recv(HEADER.size)
        )
        if head != 255 or not 2 <= length <= MAX_PAYLOAD:
            raise ValueError("invalid command response")
        raw = self.socket_recv(length)
        self.session = session
        return json.loads(raw[:-2])

    def receive_with_timeout(self, length):
        # python-dvr calls this alternately for a media header and its payload.
        # Track that boundary explicitly: a 20-byte payload is NOT a header.
        if self._pending_length is not None:
            if length != self._pending_length:
                raise ValueError("unexpected media payload length")
            self._pending_length = None
            return recv_exact(self.socket, length, self.timeout)
        if length != HEADER.size:
            raise ValueError("unexpected media header length")
        deadline = time.monotonic() + self.timeout
        while True:
            now = time.monotonic()
            if now >= deadline:
                raise TimeoutError("media header deadline")
            if now >= self._next_keepalive:
                # Same thread sends and consumes all media/control responses.
                self.send(self.QCODES["KeepAlive"], self._keepalive_data(),
                          wait_response=False)
                self._next_keepalive = now + self._keepalive_interval()
            header = recv_exact(self.socket, HEADER.size, deadline - now)
            head, version, session, seq, total, cur, kind, size = HEADER.unpack(header)
            if head != 255 or not 0 < size <= MAX_PAYLOAD:
                raise ValueError("invalid media header")
            if kind == KEEPALIVE_REPLY:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("keepalive response deadline")
                body = recv_exact(self.socket, size, remaining)
                reply = json.loads(body.rstrip(b"\x00\n"))
                if reply.get("Ret") not in self.OK_CODES:
                    raise ConnectionError("monitor keepalive rejected")
                continue
            self._pending_length = size
            return header
