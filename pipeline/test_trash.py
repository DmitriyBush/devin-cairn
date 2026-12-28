#!/usr/bin/env python3
"""Selftest for trash.py -- the only lawful deletion path (law 2).

Creates throwaway files/dirs under <kit>/scratch/trash_test/,
moves them via trash.py into TRASH_ROOT (the legal destination).
Test artifacts stay in trash -- that IS the design; owner cleans trash.
"""
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TRASH = os.path.join(HERE, "trash.py")
from _kit import ROOT as KIT_ROOT, TRASH_ROOT  # noqa: E402

ROOT = os.path.join(KIT_ROOT, "scratch", "trash_test")

failures = []


def run(*args):
    return subprocess.run(
        [sys.executable, TRASH] + list(args),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", timeout=30)


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")
    if not ok:
        failures.append(name)


def fresh_dir():
    d = os.path.join(ROOT, f"case_{int(time.time()*1000)}")
    os.makedirs(d, exist_ok=True)
    return d


def main() -> int:
    os.makedirs(ROOT, exist_ok=True)

    # 1. single file
    d = fresh_dir()
    f = os.path.join(d, "a.txt")
    open(f, "w", encoding="utf-8").write("x")
    p = run(f)
    moved = [l for l in p.stdout.splitlines() if "->" in l]
    check("file_move", p.returncode == 0 and moved
          and os.path.exists(moved[0].split(" -> ")[1].strip())
          and not os.path.exists(f), p.stdout.strip()[:120])
    trash_file = moved[0].split(" -> ")[1].strip() if moved else ""

    # 2. directory recursive
    d = fresh_dir()
    os.makedirs(os.path.join(d, "sub", "deep"))
    for rel in ("f1.txt", os.path.join("sub", "f2.txt"),
                os.path.join("sub", "deep", "f3.txt")):
        open(os.path.join(d, rel), "w").write("x")
    p = run(d)
    dst = p.stdout.split(" -> ")[-1].strip() if "->" in p.stdout else ""
    ok = (p.returncode == 0 and dst and not os.path.exists(d)
          and os.path.exists(os.path.join(dst, "sub", "deep", "f3.txt")))
    check("dir_recursive", ok, p.stdout.strip()[:120])

    # 3. path with spaces + unicode
    d = fresh_dir()
    f = os.path.join(d, "файл с пробелами .txt")
    open(f, "w", encoding="utf-8").write("x")
    p = run(f)
    check("spaces_unicode", p.returncode == 0 and "->" in p.stdout
          and not os.path.exists(f), p.stdout.strip()[:120])

    # 4. not found
    p = run(os.path.join(d, "no_such_file.txt"))
    check("not_found", p.returncode == 1 and "not found" in p.stdout,
          p.stdout.strip()[:120])

    # 5. already in trash -> refused
    if trash_file and os.path.exists(trash_file):
        p = run(trash_file)
        check("trash_refused", p.returncode == 1
              and "refused" in p.stdout, p.stdout.strip()[:120])
    else:
        check("trash_refused", False, "no trashed file from case 1")

    # 6. multiple args, one bad -> partial rc=1, good one still moved
    d = fresh_dir()
    f1 = os.path.join(d, "ok1.txt")
    f2 = os.path.join(d, "ok2.txt")
    open(f1, "w").write("x")
    open(f2, "w").write("x")
    p = run(f1, os.path.join(d, "missing.txt"), f2)
    n = p.stdout.count("->")
    check("multi_partial", p.returncode == 1 and n == 2
          and not os.path.exists(f1) and not os.path.exists(f2),
          p.stdout.strip()[:160])

    # 7. locked/open file -> graceful, no traceback
    d = fresh_dir()
    f = os.path.join(d, "locked.txt")
    open(f, "w").write("x")
    fh = open(f, "r")
    try:
        p = run(f)
    finally:
        fh.close()
    check("locked_graceful", "Traceback" not in p.stdout
          and (p.returncode == 0 or "move failed" in p.stdout
               or "not found" in p.stdout),
          f"rc={p.returncode} {p.stdout.strip()[:120]}")

    # 8. name collision in trash gets suffix (unit-level via import)
    sys.path.insert(0, HERE)
    import trash as trash_mod
    src = os.path.join(d, "collide.txt")
    open(src, "w").write("x")
    d1 = trash_mod.trash_path(src)
    os.makedirs(TRASH_ROOT, exist_ok=True)
    open(d1, "w").write("collider")
    d2 = trash_mod.trash_path(src)
    check("collision_suffix", d2 != d1 and "_1_" in os.path.basename(d2),
          f"{os.path.basename(d1)} vs {os.path.basename(d2)}")
    # return collider to legal flow: move it out, then trash it properly
    back = os.path.join(d, os.path.basename(d1))
    try:
        os.rename(d1, back)
        p = run(back)
    except OSError:
        pass  # collider stays in trash; harmless empty file

    # 9. empty args
    p = run()
    check("no_args", p.returncode == 1 and "usage" in p.stdout,
          p.stdout.strip()[:120])

    print(f"\n{9 - len(failures)}/9 passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
