"""Check the source manifest and, on an installed system, local native libraries."""

import argparse
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ("sat.so", "project.so", "lib/usr/bin/bwrap")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sources():
    manifest = json.loads((ROOT / "manifest.json").read_bytes())
    if manifest["release"] != (ROOT / "VERSION").read_text().strip():
        raise ValueError("Version mismatch")
    paths = {}
    for name, expected in manifest["gen"].items():
        p = ROOT / name
        if (not p.is_file() or p.resolve() != p or not p.is_relative_to(ROOT)
                or ".." in p.parts or p.is_symlink() or digest(p) != expected):
            raise ValueError("Source mismatch: " + name)
        paths[name] = p
    for folder in ("src", "workers", "tools", "isaac_sim", "tests", "docs"):
        for p in (ROOT / folder).rglob("*"):
            # GitHub Pages shares docs/ with the inference documentation.
            if p == ROOT / "docs/index.html" and not p.is_symlink():
                continue
            if p.is_file() and p.suffix in (".py", ".cpp", ".sh", ".ps1", ".md", ".html"):
                if p.relative_to(ROOT).as_posix() not in paths:
                    raise ValueError("Unlisted source: " + p.name)
    return paths


def runtime(record=False):
    for name in (".runtime/python", "tools/run.sh"):
        if not os.access(ROOT / name, os.X_OK):
            raise ValueError("Not executable: " + name)
    q = ROOT / ".runtime/queue"
    if not q.is_dir() or q.resolve() != q:
        raise ValueError("A project-local queue is required")
    actual = {name: digest(ROOT / ".runtime" / name) for name in NATIVE}
    index = ROOT / ".runtime/native.json"
    if record:
        index.write_text(json.dumps(actual, indent=2) + "\n")
    if json.loads(index.read_bytes()) != actual:
        raise ValueError("Native library mismatch")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--source-only", action="store_true")
    group.add_argument("--record-build", action="store_true", help="Record a new local build during bootstrap")
    args = parser.parse_args()
    files = sources()
    if not args.source_only:
        runtime(args.record_build)
    print(f"Verified {len(files)} source files" + ("" if args.source_only else " and local runtime"))
