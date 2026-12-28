#!/usr/bin/env python3
"""Query expansion v1 for Devin memory search.

Two mechanisms, both cheap and deterministic (no LLM, no network):

1. Russian light stemmer -- iterative suffix stripping, ё->е.
   Applied symmetrically at index time (build_memory_db *_x tables)
   and query time, so inflected forms meet at a common root.

2. Aliases -- curated groups in memory\\aliases.json. Any query term
   matching a group member expands the query with the other members
   (domain synonyms FTS cannot know: hold<->project, heir<->inheritance).

Used by devin_search.py and inject.py. Must stay fast: inject.py runs
on every user prompt.
"""
import json
import os
import re

from _kit import ROOT  # noqa: E402
ALIASES_FILE = os.path.join(ROOT, "memory", "aliases.json")

# Suffixes stripped iteratively (longest first at match time).
# Recall-oriented: over-stemming is acceptable, under-stemming is not.
_ENDINGS = sorted((
    "иями", "ями", "ами", "ого", "его", "ому", "ему", "ыми", "ими",
    "иях", "ах", "ях", "ов", "ев", "ей", "ам", "ям", "ом", "ем",
    "ою", "ею", "ия", "ие", "ию", "ье", "ья", "ью", "ый", "ий",
    "ой", "ая", "яя", "ое", "ее", "ых", "их", "ую", "юю", "ем",
    "им", "ым", "ть", "ти", "чь", "ет", "ит", "ут", "ют", "ат",
    "ят", "ешь", "ишь", "ете", "ите", "ался", "алась", "алось",
    "ались", "лся", "лась", "лось", "лись",
    "ал", "ял", "ил", "ыл", "ол", "ел", "ул",
    "юл", "ла", "ло", "ли", "на", "но", "ны", "та", "то", "ты",
    "тся", "ться", "ся", "сь", "а", "я", "о", "е", "ы", "и", "у",
    "ю", "ь", "л",
), key=len, reverse=True)

MIN_STEM = 3
MAX_PASSES = 3


def stem(word: str) -> str:
    """Light Russian/Latin stemmer. Lowercases, ё->е, strips suffixes."""
    w = word.lower().replace("ё", "е")
    if len(w) <= MIN_STEM:
        return w
    for _ in range(MAX_PASSES):
        stripped = False
        for e in _ENDINGS:
            if w.endswith(e) and len(w) - len(e) >= MIN_STEM:
                w = w[:-len(e)]
                stripped = True
                break
        if not stripped or len(w) <= MIN_STEM:
            break
    return w


def stem_text(text: str) -> str:
    """Stem every token of a text (for index-time expansion)."""
    return " ".join(stem(w) for w in re.findall(r"[\w]+", text, re.UNICODE))


# --- aliases ---------------------------------------------------------------

_groups = None  # list[list[str]] | None
_index = None   # term -> group index


def _load():
    global _groups, _index
    if _groups is not None:
        return
    _groups, _index = [], {}
    try:
        with open(ALIASES_FILE, encoding="utf-8") as f:
            data = json.load(f)
        for g in data.get("groups", []):
            gi = len(_groups)
            members = [str(m).strip() for m in g if str(m).strip()]
            if len(members) < 2:
                continue
            _groups.append(members)
            for m in members:
                # single-token members are matchable; phrases trigger
                # only via their component words
                for tok in re.findall(r"[\w]+", m.lower(), re.UNICODE):
                    _index.setdefault(stem(tok), gi)
    except (OSError, json.JSONDecodeError):
        pass


def alias_expand(ts: list[str], cap_per_term: int = 8) -> list[str]:
    """For each query term add other members of its alias group(s)."""
    _load()
    out, seen = [], set()
    for t in ts:
        for tok in (t,):
            gi = _index.get(stem(tok))
            if gi is None:
                continue
            for m in _groups[gi]:
                if m.lower() != t and m not in seen:
                    seen.add(m)
                    out.append(m)
                    if len(out) >= cap_per_term * max(1, len(ts)):
                        return out
    return out


def expand_terms(ts: list[str]) -> list[str]:
    """Full expansion: original terms + aliases (dedup, order kept)."""
    seen, out = set(), list(ts)
    for t in ts:
        seen.add(t.lower())
    for a in alias_expand(ts):
        if a.lower() not in seen:
            seen.add(a.lower())
            out.append(a)
    return out


def window_snippet(text: str, ts: list[str], width: int = 320) -> str:
    """Naive context window around the first occurrence of any term."""
    if not text:
        return ""
    low = text.lower()
    pos = -1
    for t in sorted(ts, key=len, reverse=True):
        i = low.find(str(t).lower())
        if i >= 0 and (pos < 0 or i < pos):
            pos = i
    if pos < 0:
        snip = text[:width]
    else:
        start = max(0, pos - width // 3)
        snip = text[start:start + width]
    return " ".join(snip.split())


def qexpr(ts: list[str], mode: str) -> str:
    """FTS5 MATCH expression: phrases quoted, terms prefix-matched."""
    parts = []
    for t in ts:
        t = str(t).replace('"', '""')
        parts.append('"%s"' % t if " " in t else '"%s"*' % t)
    return (" AND " if mode == "and" else " OR ").join(parts)


def stem_terms(expanded: list[str]) -> list[str]:
    """Stem each expanded term; multi-word members -> phrases of stems."""
    out = []
    for t in expanded:
        toks = re.findall(r"[\w]+", str(t), re.UNICODE)
        out.append(" ".join(stem(w) for w in toks))
    return out
