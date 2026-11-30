#!/usr/bin/env python3
"""Fail closed unless the exact packaged native files have reviewed evidence.

This checks inventory completeness and recorded evidence, not legal validity.
Use a separately reviewed JSON manifest; do not auto-approve components.
"""
import argparse
import hashlib
import json
from pathlib import Path


def inventory(root):
    root = root.resolve()
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and (path.suffix.lower() in {".dll", ".pyd", ".exe", ".so", ".dylib"} or ".so." in path.name):
            with path.open("rb") as handle:
                result[path.relative_to(root).as_posix()] = hashlib.file_digest(handle, "sha256").hexdigest()
    return result


def verify(actual, reviewed):
    errors = []
    if not actual:
        errors.append("No native files found")
    for path, digest in actual.items():
        entry = reviewed.get(path, {})
        if not isinstance(entry, dict):
            errors.append(f"{path}: malformed entry")
            continue
        if entry.get("sha256") != digest:
            errors.append(f"{path}: missing review or changed binary")
        for field in ("component", "version", "license", "upstream", "evidence", "reviewer"):
            if not isinstance(entry.get(field), str) or not entry[field].strip():
                errors.append(f"{path}: missing {field}")
        if entry.get("approved") is not True:
            errors.append(f"{path}: not approved")
    for path in sorted(reviewed.keys() - actual.keys()):
        errors.append(f"{path}: stale manifest entry")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--inventory", type=Path)
    args = parser.parse_args()
    if not args.root.is_dir():
        parser.error("root must be a directory")
    actual = inventory(args.root)
    if args.inventory:
        args.inventory.write_text(json.dumps({p: {"sha256": h, "approved": False} for p, h in actual.items()}, indent=2) + "\n")
    if not args.manifest:
        print(f"{len(actual)} native files; BLOCKED: no reviewed manifest")
        return 1
    reviewed = json.loads(args.manifest.read_text())
    if not isinstance(reviewed, dict):
        parser.error("manifest must be an object")
    errors = verify(actual, reviewed)
    for error in errors:
        print(error)
    print(f"{len(actual)} native files; {'BLOCKED' if errors else 'manifest checks passed'}")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
