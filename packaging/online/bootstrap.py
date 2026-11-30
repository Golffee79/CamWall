"""Install dependencies independently from PyPI into a per-user environment."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import venv

def main():
    if not (3, 12) <= sys.version_info[:2] <= (3, 13):
        raise SystemExit("Python 3.12 or 3.13 is required.")
    source = Path(__file__).resolve().parents[2]
    requirements = source / "packaging/online/requirements.txt"
    digest = hashlib.sha256(requirements.read_bytes()).hexdigest()[:16]
    base = Path(os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local/share"))
    state = base / "CamWall" / ("online-" + digest)
    state.mkdir(parents=True, exist_ok=True)
    env = state / "venv"
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        venv.EnvBuilder(with_pip=True).create(env)
    marker = state / "installed"
    if not marker.exists():
        subprocess.check_call([str(python), "-m", "pip", "--isolated", "install", "--index-url", "https://pypi.org/simple", "--only-binary=:all:", "--no-binary=python-dvr", "-r", str(requirements)])
        subprocess.check_call([str(python), "-m", "pip", "check"])
        marker.touch()
    if sys.argv[1:] == ["--prepare"]:
        return 0
    if sys.argv[1:] == ["--launch"]:
        if os.name == "nt":
            python = env / "Scripts/pythonw.exe"
        subprocess.Popen([str(python), "-m", "camwall"], cwd=source)
        return 0
    return subprocess.call([str(python), "-m", "camwall", *sys.argv[1:]], cwd=source)

if __name__ == "__main__":
    sys.exit(main())
