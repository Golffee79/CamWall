#!/usr/bin/env python3
"""Offline release dashboard; no NVR access, no real configuration or footage.

Use --rotation-ms 5000 for real five-second timer checks. Reports are updated
atomically as each case completes. Baseline uses previous output caps, not old
source code; synthetic FPS is not a hardware compatibility measurement.
"""
import argparse
import html
import json
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def publish(root, report):
    def write(name, content):
        dest = root / name
        temp = dest.with_suffix(dest.suffix + ".tmp")
        temp.write_text(content, encoding="utf-8")
        os.replace(temp, dest)
    write("results.json", json.dumps(report, indent=2))
    rows = []
    for row in report["benchmarks"]:
        rows.append("<tr>" + "".join(f"<td>{html.escape(str(row[k]))}</td>" for k in
            ("profile","streams","target_fps","mean_fps","min_fps","first_frame_p95_ms",
             "cpu_percent","peak_rss_mib","stale_samples","clean_shutdown")) + "</tr>")
    checks = "".join(f"<tr><td>{html.escape(x['name'])}</td><td>{html.escape(x['status'])}</td><td>{html.escape(str(x['detail']))}</td></tr>" for x in report["checks"])
    write("dashboard.html", """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="3"><title>CamWall release checks</title>
<style>body{font:15px system-ui;background:#101923;color:#e8f0f7;margin:32px;max-width:1200px}
h1{font-size:27px}p{color:#a9c1d1}table{border-collapse:collapse;width:100%;margin:18px 0}
th,td{padding:10px;text-align:left;border-bottom:1px solid #304456}th{color:#8ed9ee}
tr:nth-child(even){background:#172635}small{color:#a9c1d1}</style></head><body>
<h1>CamWall · offline release dashboard</h1><p>""" + html.escape(report["status"]) +
        """ · Synthetic sources only · zero recorder connections</p>
<h2>Preview throughput</h2><table><thead><tr><th>Profile</th><th>Tiles</th><th>Target FPS</th><th>Mean FPS</th><th>Min FPS</th><th>First frame p95 ms</th><th>CPU %¹</th><th>Peak RSS MiB</th><th>Stale samples</th><th>Shutdown</th></tr></thead><tbody>""" +
        "".join(rows) + """</tbody></table><small>¹ 100% = one logical CPU. Prior caps replayed with current worker; not historical binary or NVR measurement.</small>
<h2>Validation</h2><table><tr><th>Check</th><th>Result</th><th>Detail</th></tr>""" + checks +
        """</table><p>Live hardware acceptance, long-duration stability and Windows packaging are separate release gates.</p></body></html>""")


def benchmark(app, slots, fps, seconds, profile):
    import psutil
    from PyQt6.QtWidgets import QWidget, QGridLayout
    from camwall.video import VideoWorker
    from camwall.wall_widgets import CameraTile
    from camwall.quality import quality_for_layout
    from camwall.performance import FrameTelemetry
    q = quality_for_layout(slots)
    wall = QWidget()
    grid = QGridLayout(wall)
    tiles = [CameraTile(i, wall) for i in range(slots)]
    side = int(slots ** .5)
    for i, tile in enumerate(tiles):
        grid.addWidget(tile, i // side, i % side)
    wall.resize(1280, 720)
    wall.show()
    app.processEvents()
    workers = [VideoWorker(i, None, width=q.width, height=q.height, fps=fps) for i in range(slots)]
    telemetry = FrameTelemetry()
    first = {}
    process = psutil.Process()
    cpu_before = sum(process.cpu_times()[:2])
    start = time.monotonic()
    peak = process.memory_info().rss
    stale = 0
    next_sample = start + 1
    for worker in workers:
        worker.start()
    try:
        while time.monotonic() - start < seconds:
            now = time.monotonic()
            for i, worker in enumerate(workers):
                frame = worker.take_latest_frame()
                if frame is not None:
                    tiles[i].show_frame(frame)
                    telemetry.received(i, now)
                    first.setdefault(i, now - start)
            app.processEvents()
            if now >= next_sample:
                peak = max(peak, process.memory_info().rss)
                stale += sum(telemetry.health(i, now).age_s is not None and
                             telemetry.health(i, now).age_s >= 3 for i in range(slots))
                next_sample = now + 1
            time.sleep(.012)
        end = time.monotonic()
        rates = [telemetry.health(i, end).fps for i in range(slots)]
        cpu = 100*(sum(process.cpu_times()[:2])-cpu_before)/(end-start)
    finally:
        for worker in workers:
            worker.request_stop()
        stopped = [worker.wait(5000) for worker in workers]
        wall.close()
        app.processEvents()
    first_ms = sorted(first.values())
    return dict(profile=profile, streams=slots, target_fps=fps,
        mean_fps=round(statistics.mean(rates),2), min_fps=min(rates),
        first_frame_p95_ms=round(first_ms[max(0, __import__("math").ceil(len(first_ms)*.95)-1)]*1000) if first_ms else None,
        cpu_percent=round(cpu,1), peak_rss_mib=round(peak/1048576,1),
        stale_samples=stale, clean_shutdown=all(stopped), first_frames=len(first),
        pass_check=all(stopped) and len(first)==slots and min(rates)>0 and stale==0)


def rotation_checks(app, interval_ms):
    from unittest.mock import patch
    from PyQt6.QtTest import QTest
    from camwall.app import CamWallWindow
    from camwall.profiles import CameraEntry
    from camwall.layout_store import LayoutLibrary, camera_key
    from camwall.rotation import next_page
    # Full inventory traversal, independent of timer, for all four layouts.
    checks = []
    for size in (1,4,9,16):
        n = (485+size-1)//size
        seen = []
        state = (None,0)
        for _ in range(n):
            seen.append(state[1])
            state = next_page([None], *state, {None:n})
        checks.append(dict(name=f"485 cameras / grid {size} complete loop",
            status="PASS" if seen==list(range(n)) and state==(None,0) else "FAIL",
            detail=f"{n} pages, wrap to first"))
    # Real QTimer/UI navigation, deliberately no credentials or workers.
    with patch("camwall.app.load_profiles",return_value=[]), patch("camwall.app.load_layouts",return_value=LayoutLibrary()), patch("camwall.app.load_auto_connect_preference",return_value=False):
        w = CamWallWindow()
    try:
        entries = [CameraEntry(f"Test {i}",f"fixture-{i//16}.invalid",None,None,"",i%16+1) for i in range(32)]
        w._load_entries(entries)
        w.layout_combo.setCurrentIndex(w.layout_combo.findData(16))
        a = w._layouts.new_view("A",4)
        b = w._layouts.new_view("B",4)
        a.pages[0][0] = camera_key(entries[0].nvr_group,entries[0].nvr_channel)
        b.pages[0][0] = camera_key(entries[17].nvr_group,entries[17].nvr_channel)
        w._refresh_view_options()
        cases = [
            ("current",None,[(None,1),(None,0)]),
            ("all",None,[(None,1),(None,0)]),
            ("presets",a.id,[(b.id,0),(a.id,0)]),
            ("both",a.id,[(b.id,0),(None,0),(None,1),(a.id,0)]),
            ("once",a.id,[(b.id,0),(b.id,0)]),
        ]
        for mode, start, expected in cases:
            w.rotate_button.setChecked(False)
            if start is None:
                w._choose_view(0)
                w.change_page(0)
            else:
                w._set_custom_view(start,resume=False)
            w._layouts.rotation_mode = mode
            w._layouts.rotation_ids = [a.id,b.id] if mode in ("presets","both","once") else []
            observed = []
            def capture():
                observed.append((w._custom_view_id,w.page))
            w.timer.timeout.connect(capture)
            w.timer.setInterval(interval_ms)
            w.rotate_button.setChecked(True)
            deadline=time.monotonic()+(len(expected)+2)*interval_ms/1000+2
            while len(observed)<len(expected) and time.monotonic()<deadline:
                QTest.qWait(10)
            w.timer.timeout.disconnect(capture)
            passed = observed==expected and (mode!="once" or not w.rotate_button.isChecked()) and not w._active
            w.rotate_button.setChecked(False)
            checks.append(dict(name=f"Qt rotation: {mode}",status="PASS" if passed else "FAIL",
                detail=f"{len(observed)}/{len(expected)} ticks, interval {interval_ms} ms, no active workers"))
    finally:
        w.close()
        app.processEvents()
    return checks


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--seconds",type=float,default=4)
    p.add_argument("--rotation-ms",type=int,default=5000)
    args=p.parse_args()
    if args.seconds<3 or not 20<=args.rotation_ms<=5000:
        p.error("seconds >= 3; rotation interval 20..5000 ms")
    args.output=args.output.resolve()
    args.output.mkdir(parents=True,exist_ok=True)
    report=dict(status="RUNNING",benchmarks=[],checks=[])
    publish(args.output,report)
    with tempfile.TemporaryDirectory(prefix="camwall-release-") as home:
        for key,value in {"HOME":home,"XDG_CONFIG_HOME":home+"/config","XDG_DATA_HOME":home+"/data",
                          "XDG_CACHE_HOME":home+"/cache","XDG_STATE_HOME":home+"/state",
                          "QT_QPA_PLATFORM":"offscreen","CAMWALL_SOAK":"0","CAMWALL_DEV_MODE":"0"}.items():
            os.environ[key]=value
        from PyQt6.QtWidgets import QApplication
        from camwall.quality import quality_for_layout
        app=QApplication([])
        for size, old in ((1,15),(4,12),(9,10),(16,8)):
            for profile,fps in (("Prior cap",old),("Current cap",quality_for_layout(size).fps)):
                row=benchmark(app,size,fps,args.seconds,profile)
                report["benchmarks"].append(row)
                print(json.dumps(row),flush=True)
                publish(args.output,report)
        for check in rotation_checks(app,args.rotation_ms):
            report["checks"].append(check)
            print(json.dumps(check),flush=True)
            publish(args.output,report)
    passed=all(x["pass_check"] for x in report["benchmarks"]) and all(x["status"]=="PASS" for x in report["checks"])
    report["status"]="PASS · offline checks" if passed else "FAIL · inspect results"
    publish(args.output,report)
    return 0 if passed else 1


if __name__=="__main__":
    raise SystemExit(main())
