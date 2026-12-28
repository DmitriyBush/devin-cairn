#!/usr/bin/env python3
"""trash.py -- lawful deletion for the Devin ecosystem.

Law 2: nothing is deleted from disk -- everything moves to TRASH_ROOT (see _kit.py).
This is the command guards and the agent use INSTEAD of rm/del.

Usage: python trash.py <path> [<path> ...]
Prints one "src -> dst" line per moved item. Exit 0 on success, 1 on error.
"""
import os
import shutil
import sys
import time

from _kit import TRASH_ROOT  # noqa: E402


def trash_path(src: str) -> str:
    base = os.path.basename(os.path.normpath(src)) or "item"
    ts = time.strftime("%Y%m%d_%H%M%S")
    dest = os.path.join(TRASH_ROOT, f"{ts}_{base}")
    n = 1
    while os.path.exists(dest):
        dest = os.path.join(TRASH_ROOT, f"{ts}_{n}_{base}")
        n += 1
    return dest


def main() -> int:
    args = [a for a in sys.argv[1:] if a.strip()]
    if not args:
        print("usage: trash.py <path> [<path> ...]", file=sys.stderr)
        return 1
    os.makedirs(TRASH_ROOT, exist_ok=True)
    rc = 0
    for src in args:
        src = os.path.expanduser(src.strip().strip('"'))
        if not os.path.exists(src):
            print(f"not found: {src}", file=sys.stderr)
            rc = 1
            continue
        if os.path.normcase(os.path.abspath(src)).startswith(
                os.path.normcase(os.path.abspath(TRASH_ROOT))):
            print(f"already in trash, refused: {src}", file=sys.stderr)
            rc = 1
            continue
        dest = trash_path(src)
        try:
            shutil.move(src, dest)
            print(f"{src} -> {dest}")
        except OSError as e:
            print(f"move failed: {src}: {e}", file=sys.stderr)
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
