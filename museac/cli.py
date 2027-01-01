from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx
from rich.console import Console
from rich.table import Table

from .config import FLAGS_DIR, PLATFORMS, TOP_LIMIT
from .models import Chart, Flag, Names
from .report import render_report, render_summary
from .scanner import cache_groups, load_catalog, run_scan, save_ceilings, save_flags

console = Console()


def _load_flags_file(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


async def cmd_scan(args: argparse.Namespace) -> int:
    platforms = tuple(p.strip() for p in args.platforms.split(",") if p.strip())
    async with httpx.AsyncClient() as client:
        console.print("[bold]loading catalog from api.musedash.moe...[/]")
        charts, names = await load_catalog(client)
    if args.uid:
        wanted = set(args.uid.split(","))
        charts = [c for c in charts if c.uid in wanted]
    if args.limit_charts:
        charts = charts[: args.limit_charts]

    total_jobs = sum(len(c.available_diffs()) * len(platforms) for c in charts)
    console.print(
        f"[bold]{len(charts)}[/] charts, [bold]{total_jobs}[/] leaderboard fetches "
        f"(platforms: {','.join(platforms)}, top {args.limit})"
    )

    def progress(done: int, total: int) -> None:
        if done % 25 == 0 or done == total:
            console.print(f"  fetched {done}/{total}")

    result = await run_scan(
        charts, names, platforms=platforms, limit=args.limit,
        refresh=args.refresh, concurrency=args.concurrency, progress=progress,
    )
    if result.errors:
        console.print(f"[yellow]{len(result.errors)} fetch errors[/]")
        for e in result.errors[:5]:
            console.print(f"  [yellow]- {e}[/]")

    path = save_flags(result.flags, result.charts)
    save_ceilings(result.ceilings)
    console.print(render_summary(result.flags, result.charts, result.names))
    console.print(f"\nflags written: [bold]{path}[/]")
    console.print(
        f"plays analyzed: {result.n_plays} | "
        f"charts with model: {result.n_charts_modelled} | "
        f"acc-exception chars: {sorted(result.acc_exceptions)}"
    )
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    from .detectors import run_detectors
    from .scoring import build_model
    from .models import parse_play

    groups = cache_groups()
    if not groups:
        console.print("[red]no cache — run `scan` first[/]")
        return 1

    async def get_ctx() -> tuple[list[Chart], Names]:
        async with httpx.AsyncClient() as client:
            return await load_catalog(client)

    charts, names = asyncio.run(get_ctx())
    acc_exc = set()
    found = names.find_char_uid("Christmas Gift")
    if found:
        acc_exc.add(found)

    index = {c.uid: c for c in charts}
    flags: list[Flag] = []
    ceilings: dict[str, dict[str, float]] = {}
    # one (uid, diff) group at a time: a full cache holds ~10M rows
    for (uid, diff), files in groups.items():
        plays = []
        for platform, path in files.items():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            for raw in data.get("rows", []):
                play = parse_play(raw, uid, diff, platform)
                if play:
                    plays.append(play)
        if not plays:
            continue
        model = build_model(plays, uid, diff)
        ceilings[f"{uid}_{diff}"] = {
            "c": model.chart_ceiling.score,
            "l": max((p.score for p in plays if not p.modern), default=0),
            "m": model.model_ceiling,
        }
        chart = index.get(uid) or _chart_stub(uid, diff)
        flags.extend(run_detectors(plays, model, chart, names, acc_exc))

    from .scanner import save_flags

    path = save_flags(flags, charts)
    save_ceilings(ceilings)
    console.print(f"flags written: [bold]{path}[/]")
    console.print(render_summary(flags, charts, names))
    return 0


def _chart_stub(uid: str, diff: int) -> Chart:
    return Chart(uid=uid, name=uid, author="", album="", levels=("1", "1", "1", "1", "1"))


def _flag_from_dict(d: dict) -> Flag:
    return Flag(
        rule=d["rule"], severity=d["severity"], user_id=d["user_id"],
        nickname=d["nickname"], uid=d["uid"], difficulty=d["difficulty"],
        platform=d["platform"], score=d["score"], acc=d["acc"], miss=d["miss"],
        judge=d["judge"], combo=d["combo"], character_uid=d["character_uid"],
        elfin_uid=d["elfin_uid"], hp=d["hp"], evidence=d.get("evidence", {}),
    )


def _load_names() -> Names:
    async def get_names() -> Names:
        async with httpx.AsyncClient() as client:
            from .moe_api import ce as moe_ce

            return Names.from_ce(await moe_ce(client))

    return asyncio.run(get_names())


async def _send_reports(
    flags: list[tuple[Flag, dict]],
    console: Console,
    names: Names,
) -> int:
    """File reports on the official portal (opt-in via --send).

    Mirrors the site's own flow: resolve album + top-list entry for the
    flagged player, POST /form/checkReport, then /form/getReport.
    """
    from .config import REPORT_SEND_DELAY
    from .portal import PortalClient, album_for, build_payload, match_top
    from .report import render_remark

    sent = skipped = failed = 0
    # one report per cheated record (a player can trip several rules)
    seen: set[tuple] = set()
    async with PortalClient() as portal:
        albums = await portal.albums()
        for flag, d in flags:
            key = (flag.platform, flag.uid, flag.difficulty,
                   flag.nickname, flag.score)
            if key in seen:
                continue
            seen.add(key)
            song = d.get("song", flag.uid)
            album = album_for(albums, flag.uid)
            if not album:
                console.print(f"[yellow]skip {flag.flag_id}: album not found[/]")
                skipped += 1
                continue
            entries = await portal.top(flag.platform, flag.uid, flag.difficulty)
            entry = match_top(entries, flag)
            if entry is None:
                console.print(
                    f"[yellow]skip {flag.flag_id}: {flag.nickname} not in "
                    f"portal top-50 for {song}[/]"
                )
                skipped += 1
                continue
            payload = build_payload(
                flag, album, entry, render_remark(flag, song)
            )
            try:
                check = await portal.check_report(payload)
                if isinstance(check, dict) and check.get("status") is False:
                    console.print(
                        f"[yellow]skip {flag.flag_id}: checkReport refused "
                        f"{check}[/]"
                    )
                    skipped += 1
                    continue
                result = await portal.submit_report(payload)
                console.print(
                    f"[green]sent {flag.flag_id} ({flag.nickname} — {song}): "
                    f"{result}[/]"
                )
                sent += 1
            except RuntimeError as e:
                console.print(f"[red]failed {flag.flag_id}: {e}[/]")
                failed += 1
            await asyncio.sleep(REPORT_SEND_DELAY)
    console.print(f"\nsubmitted={sent} skipped={skipped} failed={failed}")
    return 0 if failed == 0 else 1


async def _check_portal(rows: list[dict], console: Console) -> int:
    """Read-only: which selected flags are pickable in the portal's top-50.

    The form can only name a player the portal itself returns, so a record
    outside a chart's top 50 has no entry to file against.
    """
    from .portal import PortalClient, album_for, match_top

    sendable = blocked = 0
    seen: set[tuple] = set()
    async with PortalClient() as portal:
        albums = await portal.albums()
        for d in rows:
            flag = _flag_from_dict(d)
            key = (flag.platform, flag.uid, flag.difficulty,
                   flag.nickname, flag.score)
            if key in seen:
                continue
            seen.add(key)
            song = d.get("song", flag.uid)
            if not album_for(albums, flag.uid):
                console.print(f"[yellow]no album  {flag.flag_id} "
                              f"{flag.nickname} — {song}[/]")
                blocked += 1
                continue
            entries = await portal.top(flag.platform, flag.uid,
                                       flag.difficulty)
            entry = match_top(entries, flag)
            if entry:
                console.print(f"[green]sendable  {flag.flag_id}[/] "
                              f"{flag.nickname} — {song} (top {entry.top})")
                sendable += 1
            else:
                console.print(f"[yellow]top-50 only {flag.flag_id}[/] "
                              f"{flag.nickname} — {song}: not in top 50")
                blocked += 1
            await asyncio.sleep(0.2)
    console.print(f"\nsendable={sendable} not-sendable={blocked} "
                  "(portal has no row to file against)")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    from .config import PORTAL_REPORT_URL

    latest = FLAGS_DIR / "latest.jsonl"
    if not latest.exists():
        console.print("[red]no flags — run `scan` first[/]")
        return 1
    rows = _load_flags_file(latest)
    if args.rule:
        wanted = {r.strip() for r in args.rule.split(",") if r.strip()}
        rows = [r for r in rows if r["rule"] in wanted]
    if args.all or (args.rule and not args.flag_id):
        selected = rows
        selected = rows
    elif args.flag_id:
        match = [r for r in rows if r["flag_id"] == args.flag_id]
        if not match and args.flag_id.isdigit() and int(args.flag_id) < len(rows):
            match = [rows[int(args.flag_id)]]
        if not match:
            console.print(f"[red]flag {args.flag_id} not found[/]")
            return 1
        selected = match
    else:
        console.print("[red]pass a flag id or --all[/]")
        return 1

    if args.dry_run:
        return asyncio.run(_check_portal(selected, console))

    names = _load_names()
    for d in selected:
        flag = _flag_from_dict(d)
        chart = Chart(uid=d["uid"], name=d.get("song", d["uid"]), author="",
                      album="", levels=("1", "1", "1", "1", "1"))
        console.print(render_report(flag, chart, names))
        console.print(
            f"[dim]portal: {PORTAL_REPORT_URL}  "
            f"(pick platform / song / difficulty / {flag.nickname} then paste "
            f"the remark above)[/]\n"
        )

    if args.send:
        console.print("[bold]submitting to the official portal...[/]")
        return asyncio.run(
            _send_reports([( _flag_from_dict(d), d) for d in selected],
                          console, names)
        )
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    latest = FLAGS_DIR / "latest.jsonl"
    if not latest.exists():
        console.print("[red]no flags — run `scan` first[/]")
        return 1
    rows = _load_flags_file(latest)
    table = Table(title=f"{len(rows)} flags")
    for col in ("#", "sev", "rule", "player", "song", "score", "acc", "id"):
        table.add_column(col)
    for i, r in enumerate(rows):
        table.add_row(str(i), r["severity"], r["rule"], r["nickname"],
                      f"{r.get('song', r['uid'])} [{r['uid']}]",
                      str(r["score"]), f"{r['acc']:.2f}", r["flag_id"])
    console.print(table)
    return 0


def cmd_web(args: argparse.Namespace) -> int:
    from .web import serve

    serve(host=args.host, port=args.port)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="museac", description="Muse Dash score anticheat")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="fetch leaderboards and flag anomalies")
    s.add_argument("--platforms", default=",".join(PLATFORMS))
    s.add_argument("--limit", type=int, default=TOP_LIMIT, help="top N per chart")
    s.add_argument("--uid", default="", help="comma-separated chart uids (e.g. 0-48,13-5)")
    s.add_argument("--limit-charts", type=int, default=0)
    s.add_argument("--refresh", action="store_true", help="ignore cache")
    s.add_argument("--concurrency", type=int, default=4)
    s.set_defaults(func=cmd_scan)

    a = sub.add_parser("analyze", help="re-run detectors on cached data")
    a.set_defaults(func=cmd_analyze)

    l = sub.add_parser("list", help="table of latest flags")
    l.set_defaults(func=cmd_list)

    r = sub.add_parser("report", help="render flags as reports")
    r.add_argument("flag_id", nargs="?", default="", help="flag id from `list` (or index)")
    r.add_argument("--all", action="store_true", help="report every flag")
    r.add_argument("--rule", default="", help="comma-separated rule filter (e.g. score_over_chart_ceiling)")
    r.add_argument(
        "--send", action="store_true",
        help="actually submit to the official portal (checkReport + getReport)",
    )
    r.add_argument(
        "--dry-run", action="store_true",
        help="read-only: check which selected flags are in the portal top-50",
    )
    r.set_defaults(func=cmd_report)

    w = sub.add_parser("web", help="serve the flag dashboard")
    w.add_argument("--host", default="127.0.0.1")
    w.add_argument("--port", type=int, default=8080)
    w.set_defaults(func=cmd_web)

    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    func = args.func
    if asyncio.iscoroutinefunction(func):
        return asyncio.run(func(args))
    return func(args)


if __name__ == "__main__":
    sys.exit(main())
