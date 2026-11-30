"""Measure real window action latency with local synthetic video only."""
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest
from camwall.app import CamWallWindow
from camwall.profiles import CameraEntry, Source
from camwall.layout_store import LayoutLibrary, camera_key

def main():
    app=QApplication([])
    entries=[CameraEntry(f"Test {i}",f"fixture-{i//16}.invalid",None,None,"",i%16+1) for i in range(485)]
    lib=LayoutLibrary()
    preset=lib.new_view("Demo preset",16)
    preset.pages[0]=[camera_key(e.nvr_group,e.nvr_channel) for e in entries[:16]]
    with patch("camwall.app.load_profiles",return_value=[]), patch("camwall.app.load_layouts",return_value=lib), patch("camwall.app.load_last_session",return_value=None), patch("camwall.app.load_auto_connect_preference",return_value=False), patch("camwall.app.save_grid_preference"), patch("camwall.app.save_last_session"), patch("camwall.app.save_layouts"), patch("camwall.app.save_verified_hosts"), patch("camwall.app.save_verified_channels"), patch.object(CamWallWindow,"_nvr_for",return_value=Source("demo","")):
        w=CamWallWindow()
        w.resize(1500,900)
        w._load_entries(entries)
        w.layout_combo.setCurrentIndex(w.layout_combo.findData(16))
        w.show()
        w.play_imported_page()
        def settle():
            until=time.monotonic()+5
            while time.monotonic()<until:
                QTest.qWait(20)
                if not w._pending and not w._retiring and w._active and all(t._live for i,t in w._visible_tiles.items() if w._camera_for_slot(i) is not None):
                    return True
            return False
        gaps=[]; last=time.monotonic()
        def tick():
            nonlocal last
            now=time.monotonic();gaps.append((now-last)*1000);last=now
        heartbeat=QTimer();heartbeat.setTimerType(Qt.TimerType.PreciseTimer);heartbeat.setInterval(16);heartbeat.timeout.connect(tick);heartbeat.start()
        rows={}
        def measure(name,fn):
            before=time.perf_counter();fn();app.processEvents()
            elapsed=(time.perf_counter()-before)*1000
            rows.setdefault(name,[]).append(round(elapsed,2))
            if not settle():raise RuntimeError("Synthetic playback did not settle: "+name)
            QTest.qWait(120)
        if not settle():raise RuntimeError("Initial synthetic playback failed")
        try:
            for repeat in range(3):
                measure("next_page",lambda:w.change_page((w.page+1)%w._total_pages()))
                measure("grid_2x2",lambda:w.layout_combo.setCurrentIndex(w.layout_combo.findData(4)))
                measure("grid_3x3",lambda:w.layout_combo.setCurrentIndex(w.layout_combo.findData(9)))
                measure("grid_4x4",lambda:w.layout_combo.setCurrentIndex(w.layout_combo.findData(16)))
                measure("preset",lambda:w._set_custom_view(preset.id))
                measure("all_cameras",lambda:w._choose_view(0))
                measure("fullscreen",w.toggle_fullscreen)
                measure("exit_fullscreen",w.toggle_fullscreen)
            QTest.qWait(1000)
            print(json.dumps({"actions_ms":rows,"event_loop_gap_ms":{"p95":round(sorted(gaps)[int(.95*(len(gaps)-1))],2),"max":round(max(gaps),2)},"active":len(w._active),"live":sum(t._live for t in w._visible_tiles.values())},indent=2))
        finally:
            heartbeat.stop();w.close()
            until=time.monotonic()+10
            while w._retiring and time.monotonic()<until:QTest.qWait(20)
            if w._retiring:raise RuntimeError("Workers did not retire")
if __name__=="__main__":main()
