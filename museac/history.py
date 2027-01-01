"""Cumulative flag history for the site's per-player "see history" view.

The dashboard only ships the latest scan, so a cheat that got retracted
from the leaderboard vanishes from flags.json. history.json keeps every
flag ever observed, keyed by flag_id (uid|diff|platform|user|rule):

  first / last   scan stamps when the flag was first / last observed
  active         still present in the scan being exported

Three sources are merged, each best-effort: the committed seed
(data/flag_history.json), the history.json currently deployed on Pages,
and the current scan (which always wins for its own flags).
"""
from __future__ import annotations

import json
import time
import urllib.request
from pathlib import Path
from typing import Any

from .config import FLAGS_DIR, PAGES_BASE

SEED = Path(__file__).resolve().parent.parent / "data" / "flag_history.json"

_SEV_RANK = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _fetch_deployed(timeout: float = 10.0) -> dict[str, Any]:
    try:
        with urllib.request.urlopen(PAGES_BASE + "history.json",
                                    timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def build_history(current: list[dict[str, Any]],
                  stamp: str | None = None,
                  sources: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Merge seed + deployed history + current scan into one snapshot.

    sources overrides the two persisted inputs (seed, deployed Pages
    history) for tests; None keeps the real ones.
    """
    stamp = stamp or time.strftime("%Y%m%d_%H%M%S")
    merged: dict[str, dict[str, Any]] = {}

    def absorb(entry: dict[str, Any]) -> None:
        fid = entry.get("flag_id")
        if not fid:
            return
        prev = merged.get(fid)
        if prev is None:
            merged[fid] = dict(entry)
            return
        # keep the payload of the most recent sighting, span both dates
        fresh = entry if entry.get("last", "") >= prev.get("last", "") else prev
        merged[fid] = {**fresh,
                       "first": min(prev.get("first", stamp),
                                    entry.get("first", stamp)),
                       "last": max(prev.get("last", ""),
                                   entry.get("last", ""))}

    if sources is None:
        sources = [_read(SEED), _fetch_deployed()]
    for source in sources:
        for entry in source.get("flags", []):
            absorb(entry)

    current_ids: set[str] = set()
    for row in current:
        fid = row.get("flag_id")
        if not fid:
            continue
        current_ids.add(fid)
        prev = merged.get(fid, {})
        merged[fid] = {**row,
                       "first": min(prev.get("first", stamp), stamp),
                       "last": stamp,
                       "active": True}

    flags = []
    for fid, entry in merged.items():
        if fid not in current_ids:
            entry["active"] = False
        flags.append(entry)

    flags.sort(key=lambda f: (_SEV_RANK.get(f.get("severity"), 9),
                              f.get("rule", ""), f.get("last", "")))
    return {"updated_at": stamp, "flags": flags}


def save_history(history: dict[str, Any]) -> Path:
    """Write the snapshot where the local API and the export both read it."""
    FLAGS_DIR.mkdir(parents=True, exist_ok=True)
    path = FLAGS_DIR / "history.json"
    path.write_text(json.dumps(history, ensure_ascii=False), encoding="utf-8")
    return path
