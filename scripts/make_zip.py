#!/usr/bin/env python3
"""Build a clean source archive, dist/voltmart-assist.zip (standard library only).

    python3 scripts/make_zip.py            # writes dist/voltmart-assist.zip and prints a summary
    python3 scripts/make_zip.py --list     # show what would be included, without writing

In a git work tree the archive holds only the files git tracks or does not ignore (git ls-files --cached --others
--exclude-standard, which honours .gitignore, .git/info/exclude and the global excludes file); without git it walks
the folder. Either way it leaves out: the Bitext download cache (data/raw/_download/), __pycache__/, *.pyc, SQLite
databases (*.db*), .env and .env.* (except .env.example), results/_cache/ (cached Gemini answers), .claude/, .venv/,
dist/, .DS_Store and editor/OS clutter.
"""
from __future__ import annotations

import argparse
import fnmatch
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "voltmart-assist"
EXCLUDE_DIRS = {"__pycache__", ".claude", "dist", ".git", ".idea", ".vscode", "node_modules", ".venv"}
EXCLUDE_PATHS = {"data/raw/_download", "results/_cache"}
EXCLUDE_GLOBS = ["*.pyc", "*.db", "*.db-*", "*.sqlite", "*.sqlite-*", ".env", ".env.*", ".DS_Store", "~$*", "*.swp", "Thumbs.db"]


def included(rel: Path) -> bool:
    parts = rel.parts
    if any(p in EXCLUDE_DIRS for p in parts):
        return False
    s = rel.as_posix()
    if any(s == p or s.startswith(p + "/") for p in EXCLUDE_PATHS):
        return False
    if rel.name == ".env.example":
        return True
    return not any(fnmatch.fnmatch(rel.name, g) for g in EXCLUDE_GLOBS)


def candidates(root: Path = ROOT) -> list[Path]:
    """Paths relative to root: git's list in a git work tree, otherwise every path found on disk."""
    try:
        out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                             cwd=root, check=True, capture_output=True).stdout.decode("utf-8")
        return [Path(p) for p in out.split("\0") if p]
    except (OSError, subprocess.CalledProcessError):  # no git, or not a git work tree (e.g. an unpacked zip)
        return [p.relative_to(root) for p in root.rglob("*")]


def files(root: Path = ROOT) -> list[Path]:
    return sorted(p for p in candidates(root) if (root / p).is_file() and included(p))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="list the files that would be included")
    ap.add_argument("--out", default=str(ROOT / "dist" / f"{NAME}.zip"))
    args = ap.parse_args(argv)
    todo = files()
    if args.list:
        for f in todo:
            print(f.as_posix())
        print(f"{len(todo)} files")
        return 0
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for f in todo:
            z.write(ROOT / f, f"{NAME}/{f.as_posix()}")
            total += (ROOT / f).stat().st_size
    print(f"wrote {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}: {len(todo)} files, "
          f"{total / 1e6:.1f} MB uncompressed, {out.stat().st_size / 1e6:.1f} MB zipped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
