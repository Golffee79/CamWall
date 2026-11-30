"""Isolated, read-only DVRIP decoder process.

Credentials arrive as a single JSON line on stdin (never as CLI arguments).
Stdout contains only fixed-size RGB24 frames. Diagnostic text is suppressed
to avoid leaking credentials via third-party library logs and errors.
This module does not modify device settings or record images.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
import threading

import av
from dvrip import DVRIPCam
from .dvrip_transport import MonitorCamera, HEADER
from .dvrip_media import MediaAssembler, FrameQueue
from .frame_pacing import FramePacer

WIDTH = 320
HEIGHT = 180
FPS_LIMIT = 20
MAX_REQUEST_BYTES = 64 * 1024
logging.disable(logging.CRITICAL)

# These fixed tokens contain no address, username, or password.
def fail(code: str) -> int:
    sys.stderr.write(code + "\n")
    sys.stderr.flush()
    return 1



def run() -> int:
    try:
        raw = sys.stdin.buffer.readline(MAX_REQUEST_BYTES + 1)
        if len(raw) > MAX_REQUEST_BYTES or not raw.endswith(b"\n"):
            return fail("INVALID_INPUT")
        input_data = json.loads(raw)
        host, username, password = (
            input_data["host"], input_data["username"], input_data["password"]
        )
        if not isinstance(host, str) or not host or len(host) > 253:
            return fail("INVALID_INPUT")
        channel = input_data.get("channel", 0)
        if type(channel) is not int or not 0 <= channel <= 254:
            return fail("INVALID_INPUT")
        if not isinstance(username, str) or not isinstance(password, str):
            return fail("INVALID_INPUT")
        width = input_data.get("width", WIDTH)
        height = input_data.get("height", HEIGHT)
        fps = input_data.get("fps", FPS_LIMIT)
        if (width, height) not in (
            (320, 180), (480, 270), (640, 360), (1280, 720)
        ) or type(width) is not int or type(height) is not int:
            return fail("INVALID_INPUT")
        if type(fps) is not int or not 1 <= fps <= FPS_LIMIT:
            return fail("INVALID_INPUT")
        decoder_threads = input_data.get("decoder_threads", 1)
        if type(decoder_threads) is not int or not 1 <= decoder_threads <= 4:
            return fail("INVALID_INPUT")
        stream = input_data.get("stream", "Main")
        if stream not in ("Main", "Extra1"):
            return fail("INVALID_INPUT")
    except (ValueError, KeyError, TypeError):
        return fail("INVALID_INPUT")

    camera = None
    try:
        resilient = os.getenv("CAMWALL_DVRIP_RESILIENT") == "1"
        safe_transport = resilient or os.getenv("CAMWALL_DVRIP_SAFE_TRANSPORT", "1") != "0"
        camera_cls = MonitorCamera if safe_transport else DVRIPCam
        camera = camera_cls(host, user=username, password=password)
        stage = "CONNECT"
        camera.connect(timeout=4)
        stage = "LOGIN"
        if not camera.login():
            return fail("LOGIN_REJECTED")
        stage = "MONITOR"
        if camera.socket is not None:
            camera.socket.settimeout(5.0)
        if safe_transport:
            camera.timeout = 5.0
        decoder = None
        codec_name = None
        pacer = FramePacer(fps)
        corrupt_packets = 0
        waiting_for_keyframe = False

        def on_packet(payload, metadata, unused) -> None:
            nonlocal decoder, codec_name, corrupt_packets, waiting_for_keyframe
            if not payload or "frame" not in metadata:
                return
            if waiting_for_keyframe and metadata["frame"] != "I":
                return
            if waiting_for_keyframe:
                decoder = None
                waiting_for_keyframe = False
            kind = metadata.get("type")
            if kind not in (None, "", "h264", "h265"):
                return
            target = (
                "hevc" if kind == "h265"
                else "h264" if kind == "h264"
                else (codec_name or "h264")
            )
            if decoder is None or codec_name != target:
                decoder = av.CodecContext.create(target, "r")
                decoder.thread_count = decoder_threads
                decoder.thread_type = "SLICE"
                codec_name = target
            try:
                frames = [frame for packet in decoder.parse(bytes(payload)) for frame in decoder.decode(packet)]
                if frames:
                    corrupt_packets = 0
            except av.error.InvalidDataError:
                corrupt_packets += 1
                if corrupt_packets >= 30:
                    raise
                waiting_for_keyframe = True
                return
            for frame in frames:
                if frame.is_corrupt:
                    corrupt_packets += 1
                    waiting_for_keyframe = True
                    continue
                if not pacer.allow(time.monotonic()):
                    continue
                # The raw frame pipe has fixed output dimensions.
                # Letterbox/pillarbox the whole decoded source inside it
                # instead of distorting 4:3 streams into 16:9 previews.
                if frame.width <= 0 or frame.height <= 0:
                    continue
                scale = min(1.0, width / frame.width, height / frame.height)
                image_w = max(1, min(width, round(frame.width * scale)))
                image_h = max(1, min(height, round(frame.height * scale)))
                rgb = frame.reformat(
                    width=image_w, height=image_h, format="rgb24"
                )
                plane = rgb.planes[0]
                # A VideoPlane exports the buffer protocol: avoid another
                # full RGB image allocation/copy for each output frame.
                data = memoryview(plane)
                stride = plane.line_size
                row_bytes = image_w * 3
                if image_w == width and image_h == height and stride == row_bytes:
                    sys.stdout.buffer.write(data[:height * stride])
                    sys.stdout.buffer.flush()
                    continue
                output = bytearray(width * height * 3)
                left = (width - image_w) // 2
                top = (height - image_h) // 2
                for row in range(image_h):
                    begin = (top + row) * width * 3 + left * 3
                    output[begin:begin + row_bytes] = (
                        data[row * stride:row * stride + row_bytes]
                    )
                sys.stdout.buffer.write(output)
                sys.stdout.buffer.flush()

        # python-dvr's built-in start_monitor hardcodes Channel 0.
        # For an NVR, request its mapped 0-based channel explicitly.
        params = {
            "Channel": channel,
            "CombinMode": "NONE",
            "StreamType": stream,
            "TransMode": "TCP",
        }
        stage = "CLAIM"
        result = camera.set_command(
            "OPMonitor", {"Action": "Claim", "Parameter": params}
        )
        if result is None or result.get("Ret") not in camera.OK_CODES:
            return fail("MONITOR_REJECTED")
        stage = "START"
        camera.send(1410, {
            "Name": "OPMonitor",
            "SessionID": "0x%08X" % camera.session,
            "OPMonitor": {"Action": "Start", "Parameter": params},
        }, wait_response=False)
        camera.monitoring = True
        if resilient:
            # Network reads never wait on FFmpeg or the RGB output pipe.
            handoff = FrameQueue()
            assembler = MediaAssembler()
            stopped = threading.Event()
            reader_error = ["NO_VIDEO_FRAMES"]

            def receive_media():
                try:
                    while not stopped.is_set():
                        header = camera.receive_with_timeout(HEADER.size)
                        *_, message, length = HEADER.unpack(header)
                        payload = camera.receive_with_timeout(length)
                        previous_generation = assembler.generation
                        frame = assembler.feed(message, payload)
                        if assembler.generation != previous_generation:
                            handoff.invalidate()
                        if frame is not None:
                            handoff.push(frame)
                except TimeoutError:
                    reader_error[0] = "PACKET_TIMEOUT"
                except EOFError:
                    reader_error[0] = "PACKET_EOF"
                except Exception:
                    reader_error[0] = "PACKET_READ_FAILED"
                finally:
                    handoff.close()

            reader = threading.Thread(target=receive_media, daemon=True)
            reader.start()
            generation = -1
            try:
                while True:
                    item = handoff.pop()
                    if item is None:
                        if handoff.closed:
                            break
                        continue
                    epoch, frame = item
                    if epoch != generation or (decoder is not None and codec_name != frame.codec):
                        decoder = None
                        codec_name = None
                        corrupt_packets = 0
                        generation = epoch
                    if decoder is None and not frame.keyframe:
                        continue
                    stage = "DECODE"
                    on_packet(frame.data, {"frame": "I" if frame.keyframe else "P",
                                          "type": "h265" if frame.codec == "hevc" else "h264"}, {})
                    if corrupt_packets:
                        # Discard damaged decoder references until next keyframe.
                        decoder = None
                        codec_name = None
                        corrupt_packets = 0
            finally:
                stopped.set()
                camera.close()
                reader.join(timeout=1)
            return fail(reader_error[0])
        while camera.monitoring:
            metadata = {}
            stage = "READ"
            payload = camera.reassemble_bin_payload(metadata)
            stage = "DECODE"
            on_packet(payload, metadata, {})
        result = None
        return fail("NO_VIDEO_FRAMES")
    except TimeoutError:
        return fail("PACKET_TIMEOUT" if locals().get("stage") == "READ" else "CONNECTION_FAILED")
    except EOFError:
        return fail("PACKET_EOF" if locals().get("stage") == "READ" else "CONNECTION_FAILED")
    except Exception:
        # Never print the exception: drivers may include credentials in it.
        return fail({
            "CONNECT": "CONNECTION_FAILED",
            "LOGIN": "LOGIN_FAILED",
            "MONITOR": "STREAM_FAILED",
            "CLAIM": "CLAIM_FAILED",
            "START": "MONITOR_START_FAILED",
            "READ": "PACKET_READ_FAILED",
            "DECODE": "DECODER_FAILED",
        }.get(locals().get("stage"), "DECODER_FAILED"))
    finally:
        if camera is not None:
            try:
                camera.close()
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(run())
