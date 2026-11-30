"""Compile an NSIS installer with exact-file uninstall (never recursively delete user data)."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def uninstall_commands(payload: Path) -> str:
    paths = sorted(payload.rglob("*"))
    files = []
    dirs = []
    for path in paths:
        if path.is_symlink():
            raise ValueError(f"Symlinks not allowed: {path}")
        name = str(path.relative_to(payload)).replace("/", "\\")
        if any(c in name for c in ('"', '$', '\n', '\r', ';')):
            raise ValueError(f"Unsafe NSIS name: {name}")
        if path.is_file():
            if name.lower() == "uninstall.exe":
                raise ValueError("Payload conflicts with uninstaller")
            files.append(name)
        elif path.is_dir():
            dirs.append(name)
        else:
            raise ValueError(f"Unsupported payload entry: {path}")
    if not files or not (payload / "CamWall.exe").is_file():
        raise ValueError("Missing CamWall payload")
    return "\n".join(
        [f'  Delete "$INSTDIR\\{name}"' for name in files]
        + [f'  RMDir "$INSTDIR\\{name}"' for name in sorted(dirs, key=lambda n: (-n.count("\\"), n))]
    ) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("payload", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--makensis", default="makensis")
    args = parser.parse_args()
    payload, output = args.payload.resolve(), args.output.resolve()
    if not payload.is_dir() or output.is_relative_to(payload):
        parser.error("Use an existing payload directory and separate output")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        manifest = Path(tmp) / "uninstall.nsh"
        manifest.write_text(uninstall_commands(payload), encoding="utf-8")
        prefix = "/" if __import__("os").name == "nt" else "-"
        subprocess.run([args.makensis, prefix+"V3", prefix+f"DPAYLOAD={payload}",
                        prefix+f"DOUTPUT={output}", prefix+f"DUNINSTALL_MANIFEST={manifest}",
                        str(Path(__file__).resolve().parents[1] / "packaging/CamWall.nsi")], check=True)


if __name__ == "__main__":
    main()
