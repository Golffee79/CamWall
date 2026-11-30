"""Offline compressed-video decoder benchmark. No cameras, network or real footage."""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import statistics
import subprocess
import tempfile
import time
import av

def decode(path, threads, width, height):
    start=time.perf_counter()
    first=None
    count=0
    with av.open(str(path)) as container:
        codec=container.streams.video[0].codec_context
        codec.thread_count=threads
        for frame in container.decode(video=0):
            if frame.is_corrupt:
                raise RuntimeError("Corrupt fixture")
            frame.reformat(width=width,height=height,format="rgb24")
            count+=1
            if first is None:
                first=time.perf_counter()-start
    return count,first

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seconds",type=int,default=3)
    a=p.parse_args()
    if not 2<=a.seconds<=10:p.error("seconds must be 2..10")
    results=[]
    with tempfile.TemporaryDirectory(prefix="camwall-compressed-") as folder:
        for codec,encoder in (("h264","libx264"),("hevc","libx265")):
            path=Path(folder)/(codec+".mp4")
            command=["ffmpeg","-nostdin","-loglevel","error","-f","lavfi","-i","testsrc2=size=1920x1080:rate=15","-t",str(a.seconds),"-c:v",encoder,"-threads","2","-preset","ultrafast","-g","30","-bf","0","-pix_fmt","yuv420p"]
            if codec=="hevc":command+=["-x265-params","pools=2:frame-threads=2:log-level=error"]
            subprocess.run(command+[str(path)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=60)
            for slots,w,h in ((1,1280,720),(16,480,270)):
                for threads in (1,2,4):
                    start=time.perf_counter();cpu=time.process_time()
                    with ThreadPoolExecutor(max_workers=slots) as pool:
                        runs=list(pool.map(lambda _:decode(path,threads,w,h),range(slots)))
                    elapsed=time.perf_counter()-start
                    row=dict(codec=codec,streams=slots,threads_per_decoder=threads,frames=sum(x[0] for x in runs),decode_fps=round(sum(x[0] for x in runs)/elapsed,1),first_frame_median_ms=round(1000*statistics.median(x[1] for x in runs),1),cpu_core_equivalents=round((time.process_time()-cpu)/elapsed,2))
                    print(json.dumps(row),flush=True)
                    results.append(row)
    return 0
if __name__=="__main__":raise SystemExit(main())
