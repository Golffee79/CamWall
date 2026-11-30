"""Local opt-in soak journal; no network calls or video content."""
import csv
import hashlib
import os
import time
from pathlib import Path
from datetime import datetime

class SoakRecorder:
    def __init__(self):
        self.file = None
        self.path = None
        self.sessions = {}
        self.sequence = 0
        if os.getenv("CAMWALL_SOAK") == "1":
            try:
                folder = Path.home() / ".local" / "state" / "camwall" / "soak"
                folder.mkdir(parents=True, exist_ok=True, mode=0o700)
                self.path = folder / (datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}.csv")
                self.file = os.fdopen(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", newline="")
                self.writer = csv.writer(self.file)
                self.writer.writerow(["timestamp","monotonic","event","session","nvr_id","channel","display_fps","decoder_fps","frame_age","state","resources"])
                self.file.flush()
                print(f"Soak journal: {self.path}", flush=True)
            except OSError as exc:
                print(f"Soak journal unavailable: {type(exc).__name__}", flush=True)

    def emit(self, event, slot=None, display="", decoder="", age="", state="", resources=""):
        if self.file is None:
            return
        session, host, channel = self.sessions.get(slot, ("","",""))
        try:
            self.writer.writerow([datetime.now().astimezone().isoformat(timespec="milliseconds"),round(time.monotonic(),3),event,session,host,channel,display,decoder,age,state,resources])
            self.file.flush()
        except OSError:
            print("Soak journal write failed", flush=True)
            self.file = None

    def start(self, slot, host, channel):
        if self.file is None:
            return
        if slot not in self.sessions:
            self.sequence += 1
            self.sessions[slot] = (self.sequence, hashlib.sha256(str(host).encode()).hexdigest()[:12], channel)
            self.emit("session_start", slot)
        else:
            self.emit("retry_start", slot)

    def remap(self, mapping):
        for slot in list(self.sessions):
            if slot not in mapping:
                self.emit("planned_stop", slot)
        self.sessions = {mapping[k]: v for k,v in self.sessions.items() if k in mapping}

    def end_all(self):
        for slot in list(self.sessions):
            self.emit("planned_stop", slot)
        self.sessions.clear()

    def sample(self, slot, health, producer, diagnosis):
        if slot in self.sessions:
            self.emit("sample",slot,health.fps if health else "",producer.fps if producer else "",health.age_s if health and health.age_s is not None else "",diagnosis)

    def close(self):
        self.end_all()
        if self.file:
            self.emit("clean_exit")
            self.file.close()
            self.file = None
