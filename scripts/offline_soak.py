"""Bounded synthetic preview soak, with a local auto-refreshing dashboard."""
import csv
import html
import os
from pathlib import Path
import sys
import time
import tempfile
import statistics
from datetime import datetime, timedelta
import argparse
import signal
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ["QT_QPA_PLATFORM"]="offscreen"
from PyQt6.QtWidgets import QApplication,QWidget,QGridLayout
from camwall.video import VideoWorker
from camwall.wall_widgets import CameraTile
from camwall.performance import FrameTelemetry
import psutil

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--minutes',type=float,default=60)
    parser.add_argument('--output',type=Path,default=None)
    args=parser.parse_args()
    if not 1 <= args.minutes <= 1440: parser.error('minutes must be 1..1440')
    end=datetime.now()+timedelta(minutes=args.minutes)
    remaining=(end-datetime.now()).total_seconds()
    if remaining<=0: raise SystemExit("Deadline passed")
    out = args.output.resolve() if args.output else Path(tempfile.mkdtemp(prefix="camwall-offline-soak-"))
    if args.output:
        out.mkdir(mode=0o700, exist_ok=False, parents=True)
    print(f"Output: {out}", flush=True)
    app=QApplication([])
    wall=QWidget()
    grid=QGridLayout(wall)
    tiles=[CameraTile(i,wall) for i in range(16)]
    for i,tile in enumerate(tiles): grid.addWidget(tile,i//4,i%4)
    wall.resize(1280,720);wall.show()
    app.processEvents()
    proc=psutil.Process()
    proc.cpu_percent()
    start=time.monotonic();deadline=start+remaining
    workers=[];telemetry=FrameTelemetry()
    page=0;rotations=0;failures=0;stale=0;zeros=0;peak=0;received=0
    next_sample=start;status="RUNNING"
    ready_at=None;load_timeouts=0;stop_requested=False
    def request_stop(*_):
        nonlocal stop_requested
        stop_requested=True
    signal.signal(signal.SIGINT,request_stop)
    signal.signal(signal.SIGTERM,request_stop)
    first={};session_start=start;rss_first=None;last_rates=[]
    with (out/"samples.csv").open("w",newline="") as log:
        writer=csv.writer(log)
        writer.writerow(["timestamp","elapsed_s","page","rotations","mean_fps","min_fps","rss_mib","cpu_percent","stale_total","zero_total","shutdown_failures","frames","first_frames","load_timeouts","phase"])
        def stop():
            nonlocal failures
            for w in workers:w.request_stop()
            for w in workers:
                if not w.wait(5000):failures+=1
            workers.clear()
        def render(now,status):
            nonlocal peak,rss_first,stale,zeros,last_rates
            rss=proc.memory_info().rss/1048576
            if rss_first is None:rss_first=rss
            peak=max(peak,rss)
            cpu=proc.cpu_percent()
            health=[telemetry.health(i,now) for i in range(16)]
            rates=[h.fps for h in health]
            if ready_at is not None and now-ready_at>=3 and status=="RUNNING":
                stale+=sum(h.age_s is None or h.age_s>=3 for h in health)
                zeros+=sum(h.fps==0 for h in health)
            last_rates=rates
            mean=statistics.mean(rates)
            elapsed=now-start
            writer.writerow([datetime.now().isoformat(timespec="seconds"),round(elapsed,1),page,rotations,round(mean,2),min(rates),round(rss,1),cpu,stale,zeros,failures,received,len(first),load_timeouts,"viewing" if ready_at is not None else "loading"]);log.flush()
            metrics={"Elapsed":time.strftime("%H:%M:%S",time.gmtime(elapsed)),"Deadline":end.strftime("%H:%M:%S"),"Rotation cycles":rotations,"Synthetic page":page+1,"Mean FPS":f"{mean:.2f}","Minimum FPS":f"{min(rates):.2f}","RSS MiB":f"{rss:.1f}","Peak RSS MiB":f"{peak:.1f}","CPU % (one core = 100%)":f"{cpu:.1f}","Stale channel samples":stale,"Zero FPS channel samples":zeros,"Worker shutdown failures":failures,"Frames delivered":received,"First frame channels":len(first),"Page state":"Viewing" if ready_at is not None else "Waiting for frames","Load timeouts":load_timeouts,"Page load seconds":f"{max(first.values()):.2f}" if first else "—","Dwell seconds":30}
            cards="".join(f"<article><small>{html.escape(str(k))}</small><strong>{html.escape(str(v))}</strong></article>" for k,v in metrics.items())
            channels="".join(f"<article><small>Tile {i+1}</small><strong>{r:.1f} FPS</strong></article>" for i,r in enumerate(rates))
            doc=f"""<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="2"><title>CamWall Soak</title><style>body{{font:16px system-ui;background:#101923;color:#e8f0f7;padding:24px}}section{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}}article{{border:1px solid #304456;border-radius:8px;padding:14px;background:#172635}}small,strong{{display:block}}small{{color:#9db6c9}}strong{{font-size:24px;margin-top:8px}}</style><h1>CamWall · Offline Soak · {status}</h1><p>Updated {datetime.now():%H:%M:%S} · 16 synthetic streams · zero NVR connections · 30-second dwell after all first frames (60-second loading limit), not full UI playlist rotation</p><section>{cards}</section><h2>Live preview delivery</h2><section>{channels}</section><p>Startup grace: 3 seconds after page readiness. Load timeouts are counted separately. Counts are sampled channel observations, not incident counts. Hardware compatibility not tested.</p>"""
            tmp=out/"dashboard.tmp";tmp.write_text(doc);os.replace(tmp,out/"dashboard.html")
        try:
            while time.monotonic()<deadline and not stop_requested:
                now=time.monotonic()
                if workers and ready_at is None:
                    if len(first)==16:
                        ready_at=now
                    elif now-session_start>=60:
                        ready_at=now
                        load_timeouts+=1
                if not workers or (ready_at is not None and now-ready_at>=30):
                    if workers:
                        stop();rotations+=1;page=(page+1)%31
                    if failures:raise RuntimeError("Worker shutdown failure")
                    telemetry.clear();first.clear();session_start=time.monotonic();ready_at=None
                    for tile in tiles:tile.show_status("CONNECTING")
                    workers=[VideoWorker(i,None,width=480,height=270,fps=10) for i in range(16)]
                    for w in workers:w.start()
                for i,w in enumerate(workers):
                    frame=w.take_latest_frame()
                    if frame is not None:
                        tiles[i].show_frame(frame);telemetry.received(i);first.setdefault(i,time.monotonic()-session_start);received+=1
                app.processEvents()
                if now>=next_sample:
                    render(time.monotonic(),"RUNNING");next_sample=now+1
                time.sleep(.012)
            status="STOPPED" if stop_requested else ("COMPLETE" if not (failures or stale or zeros or load_timeouts) else "COMPLETE · REVIEW")
        except BaseException:
            status="FAILED"
            raise
        finally:
            stop();wall.close();app.processEvents()
            render(time.monotonic(),status if not failures else "FAILED")
if __name__=="__main__":main()
