"""Summarize a CamWall CSV journal, without contacting devices."""
import csv
import sys
from collections import defaultdict
from pathlib import Path

def summarize(path):
    sessions = defaultdict(lambda: dict(samples=0, zero=0, outage=0, recovery=0, retries=0, exits=0, unavailable_s=0., observed_s=0., live=False, down=False, zero_now=False, last=None, identity=""))
    wall = []
    clean = False
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            event = r["event"]
            if event == "clean_exit": clean = True
            if event == "wall_sample":
                wall.append(r["resources"])
            if not r["session"]: continue
            s = sessions[r["session"]]
            s["identity"] = r["nvr_id"] + "/CH" + r["channel"]
            if event == "retry_start": s["retries"] += 1
            if event == "worker_exit": s["exits"] += 1
            if event != "sample": continue
            t = float(r["monotonic"])
            fps = float(r["display_fps"] or 0)
            age = float(r["frame_age"]) if r["frame_age"] else None
            available = age is not None and age < 3
            if s["last"] is not None:
                dt = min(2., max(0., t-s["last"]))
                s["observed_s"] += dt
                if s["down"]: s["unavailable_s"] += dt
            s["last"] = t
            s["samples"] += 1
            if s["live"]:
                if fps == 0 and not s["zero_now"]: s["zero"] += 1
                s["zero_now"] = fps == 0
                if not available and not s["down"]: s["outage"] += 1
                if available and s["down"]: s["recovery"] += 1
                s["down"] = not available
            elif available:
                s["live"] = True
            else:
                # Startup is excluded from post-live outage duration.
                s["last"] = None
    print("Journal:", path, "| clean exit:", clean)
    print("Sessions:", len(sessions), "| never received frame:", sum(not s["live"] for s in sessions.values()))
    totals = {k:sum(s[k] for s in sessions.values()) for k in ("zero","outage","recovery","retries","exits","observed_s","unavailable_s")}
    print("Totals:", totals)
    if totals["observed_s"]: print("Post-live sampled availability: %.2f%%"%(100*(1-totals["unavailable_s"]/totals["observed_s"])))
    for s in sorted(sessions.values(),key=lambda x:(x["outage"],x["zero"],x["retries"]),reverse=True)[:20]:
        print(s["identity"], {k:v for k,v in s.items() if k in ("zero","outage","recovery","retries","exits","unavailable_s","live")})
    if wall: print("First resource sample:",wall[0],"| Last:",wall[-1])

if __name__ == "__main__":
    paths = sorted((Path.home()/".local/state/camwall/soak").glob("*.csv"))
    if len(sys.argv)>1: summarize(sys.argv[1])
    elif paths: summarize(paths[-1])
    else: sys.exit("No soak journal found")
