"""Build a fully static copy of the dashboard in ./site (for GitHub Pages).

Outputs:
  site/index.html        - dashboard (falls back to static JSON when /api/* is absent)
  site/stats.json        - same payload as GET /api/stats
  site/flags.json        - same payload as GET /api/flags (unfiltered)
  site/flags/<id>.json   - same payload as GET /api/flag/<id>
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from museac.web import _flag_detail, load_flags  # noqa: E402

STATIC_DIR = ROOT / "museac" / "static"
OUT = ROOT / "site"


def main() -> None:
    rows = load_flags()
    OUT.mkdir(exist_ok=True)
    (OUT / "flags").mkdir(exist_ok=True)

    shutil.copy2(STATIC_DIR / "index.html", OUT / "index.html")

    # fetched_at mirrors web._mtime(): mtime of latest.jsonl
    from museac.web import _mtime
    fetched_at = _mtime()

    by_sev: dict[str, int] = {}
    by_rule: dict[str, int] = {}
    by_plat: dict[str, int] = {}
    players: set[str] = set()
    for d in rows:
        by_sev[d.get("severity", "?")] = by_sev.get(d.get("severity", "?"), 0) + 1
        by_rule[d.get("rule", "?")] = by_rule.get(d.get("rule", "?"), 0) + 1
        by_plat[d.get("platform", "?")] = by_plat.get(d.get("platform", "?"), 0) + 1
        players.add(d.get("user_id", ""))

    stats = {
        "total": len(rows),
        "players": len(players),
        "by_severity": by_sev,
        "by_rule": by_rule,
        "by_platform": by_plat,
        "fetched_at": fetched_at,
    }

    details = []
    for d in rows:
        try:
            det = _flag_detail(d)
        except Exception as exc:  # keep export alive on a malformed row
            print(f"warn: detail failed for {d.get('flag_id')}: {exc}")
            continue
        details.append(det)
        (OUT / "flags" / f"{det['flag_id']}.json").write_text(
            json.dumps(det, ensure_ascii=False), encoding="utf-8")

    sev_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    details.sort(key=lambda r: (sev_rank.get(r.get("severity"), 9),
                                r.get("rule", "")))

    from museac.config import PORTAL_REPORT_URL
    (OUT / "flags.json").write_text(
        json.dumps({"flags": details, "total": len(rows),
                    "fetched_at": fetched_at,
                    "portal": PORTAL_REPORT_URL}, ensure_ascii=False),
        encoding="utf-8")

    (OUT / "stats.json").write_text(
        json.dumps(stats, ensure_ascii=False), encoding="utf-8")

    # ceiling snapshot for the site's live player check (may be absent)
    from museac.config import FLAGS_DIR as _FID
    ceil_src = _FID / "ceilings.json"
    if ceil_src.exists():
        shutil.copy2(ceil_src, OUT / "ceilings.json")
    else:
        (OUT / "ceilings.json").write_text("{}", encoding="utf-8")

    # cumulative flag history: seed + deployed Pages history + this scan
    from museac.history import build_history, save_history
    hist = build_history(rows)
    (OUT / "history.json").write_text(
        json.dumps(hist, ensure_ascii=False), encoding="utf-8")
    save_history(hist)

    print(f"site/ built: {len(details)} flags, "
          f"{len(list((OUT / 'flags').glob('*.json')))} detail files, "
          f"{len(hist['flags'])} history entries")


if __name__ == "__main__":
    main()
