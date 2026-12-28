"""
vault.py -- credential access over a local KeePass (.kdbx) database.

Usage: python vault.py get <entry_title>
       python vault.py list
       python vault.py add <title> <user>   (password via stdin)
       python vault.py update <title>       (new password via stdin)

The database lives at <kit>/secrets/devin.kdbx -- ship an EMPTY
template and let the owner fill it (see docs/secrets.md).

Optional env:
  DEVIN_KEYFILE            path to a keyfile, if the kdbx uses one
  DEVIN_VAULT_PASSWORD     master password (avoid; prefer keyfile
                           or OS keyring integration on your side)

Every access is appended to <kit>/secrets/audit.log -- values are
never logged, only action/target/result.
"""
import sys
import os
import json
from datetime import datetime
from pykeepass import PyKeePass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _kit import ROOT  # noqa: E402

DB_PATH = os.path.join(ROOT, "secrets", "devin.kdbx")
KEY_PATH = os.environ.get("DEVIN_KEYFILE", "")
LOG_PATH = os.path.join(ROOT, "secrets", "audit.log")

_db_cache = None

def log_access(action, target, result):
    line = json.dumps({
        "ts": datetime.now().isoformat(),
        "action": action,
        "target": target,
        "result": result,
        "pid": os.getpid(),
        "script": os.environ.get("_VAULT_CALLER", "direct")
    })
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")

def open_db():
    global _db_cache
    if _db_cache is not None:
        return _db_cache
    if not os.path.exists(DB_PATH):
        print(f"ERROR: {DB_PATH} not found")
        sys.exit(1)
    kwargs = {}
    if KEY_PATH and os.path.exists(KEY_PATH):
        kwargs["keyfile"] = KEY_PATH
    password = os.environ.get("DEVIN_VAULT_PASSWORD") or None
    _db_cache = PyKeePass(DB_PATH, password=password, **kwargs)
    return _db_cache

def cmd_get(title):
    kp = open_db()
    entry = kp.find_entries(title=title, first=True)
    if not entry:
        log_access("get", title, "NOT_FOUND")
        print(f"ERROR: entry '{title}' not found")
        sys.exit(1)
    log_access("get", title, "OK")
    print(entry.password)

def cmd_list():
    kp = open_db()
    log_access("list", "*", "OK")
    for e in kp.entries:
        print(f"{e.title}")

def cmd_add(title, username):
    password = sys.stdin.readline().strip()
    if not password:
        print("ERROR: password must be provided via stdin")
        sys.exit(1)
    kp = open_db()
    kp.add_entry(kp.root_group, title=title, username=username, password=password)
    kp.save()
    log_access("add", title, "OK")
    print(f"Added: {title}")

def cmd_update(title):
    new_password = sys.stdin.readline().strip()
    if not new_password:
        print("ERROR: new password must be provided via stdin")
        sys.exit(1)
    kp = open_db()
    entry = kp.find_entries(title=title, first=True)
    if not entry:
        log_access("update", title, "NOT_FOUND")
        print(f"ERROR: entry '{title}' not found")
        sys.exit(1)
    entry.password = new_password
    kp.save()
    log_access("update", title, "OK")
    print(f"Updated: {title}")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: vault.py <get|list|add|update> [args]")
        sys.exit(1)
    cmd = sys.argv[1]
    if cmd == "get" and len(sys.argv) == 3:
        cmd_get(sys.argv[2])
    elif cmd == "list":
        cmd_list()
    elif cmd == "add" and len(sys.argv) == 4:
        cmd_add(sys.argv[2], sys.argv[3])
    elif cmd == "update" and len(sys.argv) == 3:
        cmd_update(sys.argv[2])
    else:
        print("Usage: vault.py <get|list|add|update> [args]")
        print("  get <title>            - get password by entry title")
        print("  list                   - list all entries")
        print("  add <title> <user>     - add entry (password via stdin)")
        print("  update <title>         - update password (new password via stdin)")
        sys.exit(1)
