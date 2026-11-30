"""Offline measurement of loading repaint cost; no network or camera data."""
import os
import sys
import time
import json
import statistics
from pathlib import Path
from unittest.mock import patch
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest
from camwall.app import CamWallWindow
from camwall.wall_widgets import VideoSurface
from camwall.layout_store import LayoutLibrary
from camwall.profiles import CameraEntry
import psutil

def main():
    app=QApplication([])
    process=psutil.Process()
    rows=[]
    with patch("camwall.app.load_profiles",return_value=[]), patch("camwall.app.load_layouts",return_value=LayoutLibrary()), patch("camwall.app.load_last_session",return_value=None), patch("camwall.app.load_auto_connect_preference",return_value=False), patch("camwall.app.save_grid_preference"), patch("camwall.app.save_last_session"), patch("camwall.app.save_sidebar_preference"):
        w=CamWallWindow()
        w.resize(1500,900)
        w._load_entries([CameraEntry(f"Test {i}",f"fixture-{i//16}.invalid",None,None,"",i%16+1) for i in range(485)])
        w.show()
        try:
            for size in (1,4,9,16):
                w.layout_combo.setCurrentIndex(w.layout_combo.findData(size))
                for tile in w.tiles:tile.show_status("NVR CONNECTING")
                QTest.qWait(250)
                stats={"paints":0,"dirty_pixels":0,"paint_ms":0.0}
                gaps=[]; last=time.monotonic()
                original=VideoSurface.paintEvent
                def paint(surface,event):
                    before=time.perf_counter()
                    original(surface,event)
                    if surface.loading:
                        stats["paints"]+=1
                        bounds=event.rect()
                        stats["dirty_pixels"]+=bounds.width()*bounds.height()
                        stats["paint_ms"]+=(time.perf_counter()-before)*1000
                def tick():
                    nonlocal last
                    now=time.monotonic()
                    gaps.append((now-last)*1000);last=now
                timer=QTimer();timer.setTimerType(Qt.TimerType.PreciseTimer);timer.setInterval(16);timer.timeout.connect(tick)
                cpu0=sum(process.cpu_times()[:2]);start=time.monotonic()
                with patch.object(VideoSurface,"paintEvent",paint):
                    timer.start();QTest.qWait(2500);timer.stop()
                duration=time.monotonic()-start
                rows.append(dict(tiles=size,paints_per_s=round(stats["paints"]/duration,1),
                    dirty_mpix_per_s=round(stats["dirty_pixels"]/duration/1e6,3),
                    paint_ms_per_s=round(stats["paint_ms"]/duration,2),
                    cpu_percent=round(100*(sum(process.cpu_times()[:2])-cpu0)/duration,2),
                    event_gap_p95_ms=round(sorted(gaps)[int(.95*(len(gaps)-1))],2),max_gap_ms=round(max(gaps),2)))
            print(json.dumps(rows,indent=2))
        finally:w.close();app.processEvents()
if __name__=="__main__":main()
