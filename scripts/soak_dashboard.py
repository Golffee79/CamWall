"""Read-only localhost dashboard for an ongoing CamWall soak journal."""
import csv
import json
import re
import time
from collections import Counter, deque
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path.home()/".local/state/camwall/soak"

class Journal:
    def __init__(self):
        self.path = None
        self.pos = 0
        self.header = []
        self.sessions = {}
        self.events = Counter()
        self.recent = deque(maxlen=30)
        self.history = deque(maxlen=720)
        self.wall = {}
        self.first = None
        self.last = None
        self.last_point = -1e9

    def read(self):
        paths = sorted(ROOT.glob("*.csv"), key=lambda p:p.stat().st_mtime)
        if not paths: return
        path = paths[-1]
        if path != self.path or path.stat().st_size < self.pos:
            self.__init__()
            self.path = path
        with path.open("rb") as f:
            f.seek(self.pos)
            # Limit catch-up work per request; never block the viewer.
            data = f.read(2*1024*1024)
        end = data.rfind(b"\n")
        if end < 0: return
        self.pos += end+1
        lines = data[:end+1].decode("utf-8",errors="replace").splitlines()
        if not self.header:
            self.header = next(csv.reader([lines.pop(0)]))
        for vals in csv.reader(lines):
            if len(vals) != len(self.header): continue
            r = dict(zip(self.header,vals))
            try: self.consume(r)
            except (ValueError,KeyError): continue

    def consume(self,r):
        e=r["event"]; t=float(r["monotonic"])
        self.first = self.first or t
        self.last = t
        self.events[e]+=1
        if e=="wall_sample":
            self.wall = dict(re.findall(r"(active|retiring|stale)=(\d+)",r["state"]))
            self.wall={k:int(v) for k,v in self.wall.items()}
            cpu=re.search(r"CPU: ([\d.]+)%",r["resources"])
            ram=re.search(r"RAM: ([\d.]+) MiB",r["resources"])
            self.wall.update(cpu=float(cpu[1]) if cpu else None,ram=float(ram[1]) if ram else None)
            current=[s for s in self.sessions.values() if not s["ended"] and s["last"] is not None and t-s["last"]<3]
            self.wall["fps"]=round(sum(s["fps"] or 0 for s in current)/len(current),2) if current else None
            if t-self.last_point>=5:
                self.history.append(dict(t=r["timestamp"],**self.wall))
                self.last_point=t
        if not r["session"]: return
        key=r["session"]
        s=self.sessions.setdefault(key,dict(id=key,nvr=r["nvr_id"],channel=r["channel"],live=False,ended=False,last=None,fps=None,decoder=None,age=None,state="",zero=0,zero_now=False,down=False,outage=0,recovery=0,retries=0,exits=0,observed=0.,unavailable=0.))
        if e=="planned_stop": s["ended"]=True
        if e=="retry_start": s["retries"]+=1
        if e=="worker_exit": s["exits"]+=1
        if e in ("worker_exit","retry_start","worker_status"):
            if r["state"]!="LIVE": self.recent.append(dict(t=r["timestamp"],camera=s["nvr"]+"/CH"+s["channel"],event=e,state=r["state"]))
        if e!="sample": return
        fps=float(r["display_fps"]) if r["display_fps"] else None
        age=float(r["frame_age"]) if r["frame_age"] else None
        available=age is not None and age<3
        if s["live"] and s["last"] is not None:
            dt=min(2.,max(0.,t-s["last"]))
            s["observed"]+=dt
            if s["down"]: s["unavailable"]+=dt
        if s["live"]:
            zero=fps==0 or fps is None
            if zero and not s["zero_now"]: s["zero"]+=1
            s["zero_now"]=zero
            if not available and not s["down"]:
                s["outage"]+=1
                self.recent.append(dict(t=r["timestamp"],camera=s["nvr"]+"/CH"+s["channel"],event="outage",state=r["state"]))
            if available and s["down"]:
                s["recovery"]+=1
                self.recent.append(dict(t=r["timestamp"],camera=s["nvr"]+"/CH"+s["channel"],event="recovery",state=r["state"]))
            s["down"]=not available
        elif available: s["live"]=True
        s.update(last=t,fps=fps,decoder=float(r["decoder_fps"]) if r["decoder_fps"] else None,age=age,state=r["state"])

    def snapshot(self):
        self.read()
        ss=list(self.sessions.values())
        totals={k:sum(s[k] for s in ss) for k in ("zero","outage","recovery","retries","exits","observed","unavailable")}
        totals["availability"]=100*(1-totals["unavailable"]/totals["observed"]) if totals["observed"] else None
        totals["never_live"]=sum(s["ended"] and not s["live"] for s in ss)
        totals["sessions"]=len(ss)
        groups={}
        for s in ss:
            g=groups.setdefault(s["nvr"]+"/CH"+s["channel"],dict(nvr=s["nvr"],channel=s["channel"],zero=0,outage=0,retries=0,recovery=0,unavailable=0.))
            for k in ("zero","outage","retries","recovery","unavailable"):g[k]+=s[k]
        return dict(file=self.path.name if self.path else None,lag=round(time.time()-self.path.stat().st_mtime,1) if self.path else None,elapsed=(self.last-self.first) if self.last is not None else 0,wall=self.wall,totals=totals,events=dict(self.events),current=[s for s in ss if not s["ended"]],worst=sorted(groups.values(),key=lambda s:(s["outage"],s["zero"],s["retries"]),reverse=True)[:30],history=list(self.history),recent=list(reversed(self.recent)))

J=Journal()
PAGE=Path(__file__).with_name("soak_dashboard.html")
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path=="/": content=PAGE.read_bytes(); typ="text/html; charset=utf-8"
        elif self.path=="/api": content=json.dumps(J.snapshot(),allow_nan=False).encode();typ="application/json"
        else: self.send_error(404);return
        self.send_response(200)
        self.send_header("Content-Type",typ)
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Length",str(len(content)))
        self.end_headers()
        self.wfile.write(content)
    def log_message(self,*args): pass

if __name__=="__main__":
    HTTPServer(("127.0.0.1",8765),Handler).serve_forever()
