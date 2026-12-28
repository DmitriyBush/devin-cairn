#!/usr/bin/env python3
"""_kit.py -- shared path resolution for the devin-memory-kit.

Every pipeline script imports ROOT/SESSIONS_DB from here instead of
hardcoding an install location. Resolution order:

  DEVIN_HOME env var  ->  explicit override (any absolute path)
  otherwise           ->  parent directory of this pipeline/ folder
                          (i.e. the kit root, works out of the box)

Optional env overrides:
  DEVIN_TRASH_ROOT    ->  trash destination root (default: <ROOT>\\_trash)
  DEVIN_INHERITANCE   ->  read-only "heritage" dir for guard.py
                          (e.g. an old agent's archive; unset = no rule)
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("DEVIN_HOME") or os.path.dirname(HERE)

APPDATA = os.environ.get(
    "APPDATA", os.path.join(os.path.expanduser("~"), "AppData", "Roaming"))
SESSIONS_DB = os.path.join(APPDATA, "devin", "cli", "sessions.db")
ACP_DIR = os.path.join(APPDATA, "devin", "User", "acp-messages")

TRASH_ROOT = os.environ.get("DEVIN_TRASH_ROOT") or os.path.join(ROOT, "_trash")
INHERITANCE = os.environ.get("DEVIN_INHERITANCE") or ""
