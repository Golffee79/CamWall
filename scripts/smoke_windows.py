"""Exercise frozen decoder pipe protocol without connecting to any device."""
from pathlib import Path
import subprocess
import sys

def main():
    folder = Path(__file__).resolve().parents[1] / "dist" / "CamWall"
    gui, decoder = folder / "CamWall.exe", folder / "CamWallDecoder.exe"
    if not gui.is_file() or not decoder.is_file():
        raise RuntimeError("Missing frozen executable")
    result = subprocess.run([str(decoder)], input=b"{}\n",
                            capture_output=True, timeout=60)
    if result.returncode != 1 or result.stdout or b"INVALID_INPUT" not in result.stderr:
        raise RuntimeError("Frozen decoder pipe protocol failed")
    print("PASS: frozen decoder stdin, stdout, stderr and exit code")
    result = subprocess.run([str(gui), "--offline-smoke"], timeout=45)
    if result.returncode != 0:
        raise RuntimeError(f"Frozen GUI smoke failed: {result.returncode}")
    print("PASS: frozen GUI startup and clean shutdown")
    return 0

if __name__ == "__main__":
    sys.exit(main())
