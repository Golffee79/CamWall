#!/usr/bin/env python3
"""Read-only local decoder benchmark. NEVER contacts an NVR or camera.

Examples:
  .venv/bin/python scripts/benchmark_offline.py --seconds 8 --streams 4
  .venv/bin/python scripts/benchmark_offline.py --seconds 86400 --streams 16
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PyQt6.QtCore import QCoreApplication

from camwall.performance import FrameTelemetry
from camwall.profiles import CameraEntry
from camwall.video import VideoWorker

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=8)
    parser.add_argument("--streams", type=int, default=4)
    args = parser.parse_args()
    if not (1 <= args.streams <= 16 and 1 <= args.seconds <= 86400):
        parser.error("streams must be 1..16 and seconds must be 1..86400")
    inventory = [
        CameraEntry(f"Channel {i % 16 + 1:02d}", f"offline-nvr-{i // 16:02d}",
                    None, None, "", i % 16 + 1)
        for i in range(450)
    ]
    app = QCoreApplication.instance() or QCoreApplication([])
    workers = [
        VideoWorker(i, source=None, width=480, height=270, fps=8)
        for i in range(args.streams)
    ]
    telemetry = FrameTelemetry()
    begin = time.monotonic()
    for worker in workers:
        worker.start()
    try:
        deadline = begin + args.seconds
        while time.monotonic() < deadline:
            app.processEvents()
            for worker in workers:
                frame = worker.take_latest_frame()
                if frame is not None:
                    telemetry.received(worker.camera_index)
            time.sleep(0.02)
    finally:
        for worker in workers:
            worker.request_stop()
        stopped = all(worker.wait(5000) for worker in workers)
        app.processEvents()
    elapsed = time.monotonic() - begin
    results = {
        "type": "offline_synthetic_only",
        "network_connections": 0,
        "nvr_inventory": 30,
        "camera_inventory": len(inventory),
        "worker_count": len(workers),
        "elapsed_seconds": round(elapsed, 2),
        "clean_shutdown": stopped,
        "frames_ui_received": [telemetry.health(i).frames for i in range(args.streams)],
        "frames_worker_produced": [worker.frames_sent for worker in workers],
    }
    print(json.dumps(results, indent=2))
    return 0 if stopped and all(x > 0 for x in results["frames_ui_received"]) else 1

if __name__ == "__main__":
    raise SystemExit(main())
