"""Desktop launcher for the source-based Debian package (no bundled runtime)."""
import fcntl
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tkinter as tk
from tkinter import messagebox, ttk

ROOT = Path(__file__).resolve().parents[2]
BOOT = ROOT / "packaging/online/bootstrap.py"
REQ = ROOT / "packaging/online/requirements.txt"

def main():
    if not (3, 12) <= sys.version_info[:2] <= (3, 13):
        messagebox.showerror("CamWall", "Python 3.12 or 3.13 is required.")
        return 1
    base = Path(os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME") or Path.home()/".local/share")
    state = base/"CamWall"/("online-"+hashlib.sha256(REQ.read_bytes()).hexdigest()[:16])
    state.mkdir(parents=True, exist_ok=True)
    python = state/"venv/bin/python"
    log = state/"desktop-launch.log"
    smoke = sys.argv[1:] == ["--offline-smoke"]
    def ready():
        return (state/"installed").is_file() and python.is_file() and (state/"venv/pyvenv.cfg").is_file()
    # Serialize setup from concurrent desktop launches.
    with (state/"desktop-setup.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not ready():
            window = tk.Tk()
            window.title("CamWall — First-time setup")
            window.geometry("460x160")
            window.resizable(False, False)
            window.protocol("WM_DELETE_WINDOW", lambda: None)
            frame = ttk.Frame(window, padding=18)
            frame.pack(fill="both", expand=True)
            ttk.Label(frame, text="Preparing CamWall", font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
            ttk.Label(frame, text="Downloading dependencies. Internet access is required.", wraplength=420).pack(anchor="w", pady=10)
            bar = ttk.Progressbar(frame, mode="indeterminate")
            bar.pack(fill="x")
            bar.start(15)
            with log.open("w") as output:
                process = subprocess.Popen([sys.executable, str(BOOT), "--prepare"], cwd=ROOT, stdout=output, stderr=subprocess.STDOUT)
                def poll():
                    if process.poll() is None:
                        window.after(150, poll)
                    else:
                        window.quit()
                window.after(150,poll)
                window.mainloop()
            bar.stop()
            if process.returncode or not ready():
                messagebox.showerror("CamWall setup failed", f"Could not install dependencies. Check your internet connection and reopen CamWall.\n\nLog: {log}", parent=window)
                window.destroy()
                return 1
            window.destroy()
    with log.open("a") as output:
        result = subprocess.run([str(python), "-m", "camwall", *sys.argv[1:]], cwd=ROOT, stdout=output, stderr=subprocess.STDOUT)
    if result.returncode and not smoke:
        messagebox.showerror("CamWall could not start", f"CamWall exited with code {result.returncode}.\n\nLog: {log}")
    return result.returncode

if __name__ == "__main__":
    raise SystemExit(main())
