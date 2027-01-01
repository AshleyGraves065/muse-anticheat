from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from .config import CACHE_DIR, CONCURRENCY, FLAGS_DIR, PLATFORMS, TOP_LIMIT
from .detectors import run_detectors
from .models import Chart, Flag, Names, Play, parse_play
from .moe_api import albums as moe_albums
from .moe_api import ce as moe_ce
from .catalog import build_charts, chart_index
from .official_api import OfficialClient
from .scoring import ChartModel, build_model


@dataclass(slots=True)
class ScanResult:
    charts: list[Chart]
    flags: list[Flag]
    names: Names
    acc_exceptions: set[int]
    n_plays: int
    n_charts_modelled: int
    fetched: int
    errors: list[str]
    ceilings: dict[str, dict[str, float]]


def _cache_path(uid: str, diff: int, platform: str) -> Path:
    return CACHE_DIR / f"{uid}_{diff}_{platform}.json"


def _load_cache(uid: str, diff: int, platform: str) -> list[dict[str, Any]] | None:
    path = _cache_path(uid, diff, platform)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        rows = data.get("rows")
        return rows if isinstance(rows, list) else None
    except (OSError, json.JSONDecodeError):
        return None


def _save_cache(uid: str, diff: int, platform: str, rows: list[dict[str, Any]]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _cache_path(uid, diff, platform).write_text(
        json.dumps({"fetched_at": time.time(), "rows": rows}, ensure_ascii=False),
        encoding="utf-8",
    )


def cache_groups() -> dict[tuple[str, int], dict[str, Path]]:
    """(uid, diff) -> {platform: cache path}"""
    groups: dict[tuple[str, int], dict[str, Path]] = {}
    if not CACHE_DIR.exists():
        return groups
    for path in CACHE_DIR.glob("*_*.json"):
        stem = path.stem.rsplit("_", 2)
        if len(stem) != 3:
            continue
        uid, diff, platform = stem
        try:
            groups.setdefault((uid, int(diff)), {})[platform] = path
        except ValueError:
            continue
    return groups


async def run_scan(
    charts: list[Chart],
    names: Names,
    platforms: tuple[str, ...] = PLATFORMS,
    limit: int = TOP_LIMIT,
    refresh: bool = False,
    concurrency: int = CONCURRENCY,
    progress: Any = None,
    use_cache: bool = True,
) -> ScanResult:
    """Fetch, model and flag chart by chart.

    Only one (uid, diff) group is held in memory at a time, so a full-catalog
    scan (~10M rows across the cache) never accumulates in RAM.
    """
    if not use_cache:
        refresh = True
    index = chart_index(charts)
    # characters that can legally display sub-judgment accuracy (acc-boost skills)
    acc_exceptions: set[int] = set()
    acc_uid = names.find_char_uid("Christmas Gift")
    if acc_uid:
        acc_exceptions.add(acc_uid)

    groups = [(c.uid, d) for c in charts for d in c.available_diffs()]
    flags: list[Flag] = []
    errors: list[str] = []
    ceilings: dict[str, dict[str, float]] = {}
    state = {"fetched": 0, "done": 0, "plays": 0, "modelled": 0}
    lock = asyncio.Lock()

    async with OfficialClient(concurrency=concurrency) as client:

        async def one_group(chart_uid: str, diff: int) -> None:
            group_plays: list[Play] = []
            for platform in platforms:
                rows: list[dict[str, Any]] | None = None
                if not refresh:
                    rows = _load_cache(chart_uid, diff, platform)
                if rows is None:
                    try:
                        rows = await client.top(chart_uid, diff, platform, limit)
                        _save_cache(chart_uid, diff, platform, rows)
                        async with lock:
                            state["fetched"] += 1
                    except RuntimeError as e:
                        async with lock:
                            errors.append(str(e))
                        rows = _load_cache(chart_uid, diff, platform) or []
                for raw in rows:
                    play = parse_play(raw, chart_uid, diff, platform)
                    if play:
                        group_plays.append(play)

            chart = index.get(chart_uid)
            if chart is not None and group_plays:
                model = build_model(group_plays, chart_uid, diff)
                flags.extend(run_detectors(group_plays, model, chart, names,
                                           acc_exceptions))
                # ceiling snapshot for the site's live player check
                ceilings[f"{chart_uid}_{diff}"] = ceiling_entry(
                    model, group_plays)
                state["modelled"] += 1
            state["plays"] += len(group_plays)
            async with lock:
                state["done"] += 1
                if progress is not None:
                    progress(state["done"], len(groups))

        await asyncio.gather(*(one_group(*g) for g in groups))

    return ScanResult(
        charts=charts, flags=flags, names=names, acc_exceptions=acc_exceptions,
        n_plays=state["plays"], n_charts_modelled=state["modelled"],
        fetched=state["fetched"], errors=errors, ceilings=ceilings,
    )


async def load_catalog(client: httpx.AsyncClient) -> tuple[list[Chart], Names]:
    albums = await moe_albums(client)
    ce = await moe_ce(client)
    return build_charts(albums), Names.from_ce(ce)


def ceiling_entry(model: ChartModel, plays: list[Play]) -> dict[str, float]:
    """Snapshot row for the site's live player check.

    c = modern chart ceiling, l = best legacy score (legacy records sit
    outside the model), m = deterministic model ceiling — it still fires
    when a repeated cheated cluster pushed c above any real score.
    """
    return {
        "c": model.chart_ceiling.score,
        "l": max((p.score for p in plays if not p.modern), default=0),
        "m": model.model_ceiling,
    }


def save_ceilings(ceilings: dict[str, dict[str, float]]) -> Path:
    """Write the per-chart ceiling snapshot used by the site's live check."""
    FLAGS_DIR.mkdir(parents=True, exist_ok=True)
    path = FLAGS_DIR / "ceilings.json"
    path.write_text(json.dumps(ceilings, ensure_ascii=False), encoding="utf-8")
    return path


def save_flags(flags: list[Flag], charts: list[Chart]) -> Path:
    FLAGS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    index = chart_index(charts)
    payload = []
    for f in flags:
        d = f.to_dict()
        chart = index.get(f.uid)
        d["song"] = chart.name if chart else f.uid
        d["level"] = chart.level(f.difficulty) if chart else "?"
        payload.append(d)
    path = FLAGS_DIR / f"flags_{stamp}.jsonl"
    with path.open("w", encoding="utf-8") as fh:
        for d in payload:
            fh.write(json.dumps(d, ensure_ascii=False) + "\n")
    (FLAGS_DIR / "latest.jsonl").write_text(
        "".join(json.dumps(d, ensure_ascii=False) + "\n" for d in payload),
        encoding="utf-8",
    )
    return path
