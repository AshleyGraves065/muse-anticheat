"""Build data/chart_ceiling.json -- the deterministic per-chart score ceiling.

    ceiling(chart) = max over loadouts of  sum_t  R_t^loadout * B_t(chart)

  * B_t(chart) = summed notedata base scores of the chart's H/E notes of
    note type t, weighted by the combo bucket (data/chart_features.jsonl,
    extracted from the local game bundles -- see extract notes below);
  * R_t^loadout = per-type score rates fitted so that the prediction covers
    every clustered FC mode (>=5 identical runs) of that loadout, by hinge
    loss (IRLS) then scaled to zero violations;
  * a loadout needs >=10 clustered charts to contribute (rarer ones are
    covered by the margin instead).

Validated on 9.5M cached leaderboard rows: 0 clustered-mode violations;
every row above ceiling x1.05 was a confirmed cheat (33/33, isolated tops
+7%..+19600% over), legit level-variant spread stayed below +5%.
Used by museac.scoring.model_ceiling_for (rule score_over_model_ceiling).

Extracting chart_features.jsonl (local, needs the game's Addressables
bundles under MuseDash_Data/StreamingAssets/aa/StandaloneWindows64):
uid -> bundle via api.musedash.moe/albums `cover` field, then one
MonoBehaviour parse per bundle (odin_records.py).
"""
from __future__ import annotations

import argparse
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CAP = 0.1            # combo multiplier cap: min(bucket * 0.1, CAP)
FLAGS = {"H", "E"}   # note flags that build combo (long-press L excluded)
MIN_CHARTS = 10      # clustered charts a loadout needs to contribute rates


def load_charts(features: Path, cache: Path) -> dict[str, dict]:
    """chart key (uid_diff) -> chosen feature candidate.

    The candidate is chosen against the leaderboard's highest observed
    combo: bundles hold several map variants per difficulty, and the right
    one is the one whose combo matches real play.
    """
    raw: dict[str, list[dict]] = {}
    for line in features.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if "err" in row:
            continue
        for diff, cands in (row.get("diffs") or {}).items():
            if isinstance(cands, list) and cands:
                raw[f"{row['uid']}_{diff}"] = cands

    obs_combo: dict[str, list[int]] = defaultdict(list)
    for fn in os.listdir(cache):
        if not fn.endswith(".json"):
            continue
        parts = fn[:-5].rsplit("_", 2)
        if len(parts) != 3:
            continue
        try:
            rows = json.loads((cache / fn).read_text(encoding="utf-8"))["rows"]
        except (OSError, ValueError, KeyError):
            continue
        for r in rows:
            obs_combo[f"{parts[0]}_{parts[1]}"].append(
                (r.get("play") or {}).get("combo") or 0)

    charts: dict[str, dict] = {}
    for key, cands in raw.items():
        top = max(obs_combo.get(key) or [0])
        exact = [c for c in cands if c.get("combo") == top]
        chosen = max(exact, key=lambda c: c.get("_n", 0)) if exact else None
        if chosen is None:
            le = [c for c in cands if c.get("combo", 0) <= top]
            chosen = max(le, key=lambda c: c.get("combo", 0)) if le else \
                     max(cands, key=lambda c: c.get("_n", 0))
        charts[key] = chosen
    return charts


def base_by_type(feat: dict) -> dict[int, float]:
    """B_t: combo-weighted base score per note type (H/E notes only)."""
    out: dict[int, float] = defaultdict(float)
    for k, (_n, score) in feat["agg"].items():
        if score <= 0:
            continue
        note_type, flag, bucket = k.split("|")
        if flag not in FLAGS:
            continue
        out[int(note_type)] += score * (1.0 + min(int(bucket) * 0.1, CAP))
    return out


def solve_hinge(a: list[list[float]], y: list[float],
                iters: int = 80, lam: float = 1e-4) -> list[float]:
    """Least squares on the active (violated) set, iterated to convergence.

    Finds rates R >= 0 with a.R ~= y on the constraints that matter; the
    caller then scales R so every constraint a.R >= y holds exactly.
    """
    n = len(a[0])
    r = [1.0] * n
    for _ in range(iters):
        active = [i for i in range(len(y))
                  if y[i] - sum(a[i][t] * r[t] for t in range(n))
                  > -0.0005 * y[i]]
        if not active:
            break
        ata = [[lam if i == j else 0.0 for j in range(n)] for i in range(n)]
        aty = [0.0] * n
        for i in active:
            for x in range(n):
                aty[x] += a[i][x] * y[i]
                for z in range(n):
                    ata[x][z] += a[i][x] * a[i][z]
        m = [ata[i][:] + [aty[i]] for i in range(n)]
        ok = True
        for i in range(n):
            piv = max(range(i, n), key=lambda row: abs(m[row][i]))
            if abs(m[piv][i]) < 1e-14:
                ok = False
                break
            m[i], m[piv] = m[piv], m[i]
            for row in range(n):
                if row == i:
                    continue
                f = m[row][i] / m[i][i]
                for col in range(i, n + 1):
                    m[row][col] -= f * m[i][col]
        if not ok:
            break
        new = [max(0.0, m[i][n] / m[i][i]) for i in range(n)]
        done = all(abs(new[t] - r[t]) < 1e-9 for t in range(n))
        r = new
        if done:
            break
    return r


def clustered_modes(cache: Path, charts: dict[str, dict]
                    ) -> dict[tuple[str, str], dict[str, int]]:
    """loadout -> {chart: top FC mode} (>=5 identical runs, combo matches)."""
    per = defaultdict(lambda: defaultdict(Counter))
    for fn in os.listdir(cache):
        if not fn.endswith(".json"):
            continue
        parts = fn[:-5].rsplit("_", 2)
        if len(parts) != 3:
            continue
        chart = f"{parts[0]}_{parts[1]}"
        if chart not in charts:
            continue
        try:
            rows = json.loads((cache / fn).read_text(encoding="utf-8"))["rows"]
        except (OSError, ValueError, KeyError):
            continue
        for r in rows:
            p = r.get("play") or {}
            if p.get("miss") == 0 and p.get("acc") == 100:
                lo = (str(p.get("character_uid")), str(p.get("elfin_uid") or ""))
                per[lo][chart][(p.get("combo"), p.get("score") or 0)] += 1

    modes: dict[tuple[str, str], dict[str, int]] = {}
    for lo, pc in per.items():
        m = {}
        for chart, cnt in pc.items():
            cands = [(sc, n) for (cb, sc), n in cnt.items()
                     if n >= 5 and cb == charts[chart].get("combo")]
            if cands:
                m[chart] = max(cands)[0]
        if len(m) >= MIN_CHARTS:
            modes[lo] = m
    return modes


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--features", type=Path,
                    default=ROOT / "data" / "chart_features.jsonl")
    ap.add_argument("--cache", type=Path, default=ROOT / "data" / "cache")
    ap.add_argument("--out", type=Path,
                    default=ROOT / "data" / "chart_ceiling.json")
    args = ap.parse_args()

    charts = load_charts(args.features, args.cache)
    base = {c: base_by_type(f) for c, f in charts.items()}
    modes = clustered_modes(args.cache, charts)
    print(f"charts={len(charts)} loadouts={len(modes)}")

    # one rate fit per loadout, scaled so it covers all of its modes
    fits: dict[tuple[str, str], tuple[list[int], list[float]]] = {}
    for lo, m in modes.items():
        types = sorted({t for c in m for t in base[c]})
        a = [[base[c].get(t, 0.0) for t in types] for c in m]
        y = [m[c] for c in m]
        r = solve_hinge(a, y)
        worst = 0.0
        for i in range(len(y)):
            pred = sum(a[i][t] * r[t] for t in range(len(types)))
            if pred > 1e-9:
                worst = max(worst, y[i] / pred)
        fits[lo] = (types, [x * worst for x in r])

    ceiling: dict[str, float] = {}
    for chart in charts:
        best = 0.0
        for lo, (types, r) in fits.items():
            if chart not in modes[lo]:
                continue
            pred = sum(base[chart].get(t, 0.0) * r[i]
                       for i, t in enumerate(types))
            best = max(best, pred)
        if best > 0:
            ceiling[chart] = best

    # validation: every clustered mode must be covered
    violations = 0
    for lo, m in modes.items():
        for chart, score in m.items():
            if score > ceiling.get(chart, 0.0) * (1 + 1e-9):
                violations += 1
    print(f"ceiling entries={len(ceiling)} clustered-mode violations="
          f"{violations}")
    if violations:
        print("REFUSING to write: model does not cover its own training data")
        return 1

    args.out.write_text(json.dumps(ceiling, indent=0), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
