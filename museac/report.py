from __future__ import annotations

from .config import (
    MOE_API_PLAYER_URL,
    MOE_PLAYER_URL,
    MOE_SONG_URL,
    REPORT_PARAMS,
    REPORT_URL,
)
from .models import Chart, Flag, Names


def report_url(flag: Flag) -> str:
    if not REPORT_URL:
        return ""
    params = {k: v.format(**flag.to_dict()) for k, v in REPORT_PARAMS.items()}
    if not params:
        return REPORT_URL
    from urllib.parse import urlencode

    return f"{REPORT_URL}?{urlencode(params)}"


def render_report(flag: Flag, chart: Chart | None, names: Names) -> str:
    song = chart.name if chart else flag.uid
    level = chart.label(flag.difficulty) if chart else str(flag.difficulty)
    char_name = names.char(flag.character_uid)
    elfin_name = names.elfin(flag.elfin_uid)
    lines = [
        "=" * 62,
        " MUSE DASH ANTICHEAT — REPORT",
        "=" * 62,
        f" Player : {flag.nickname}  ({flag.user_id})",
        f" Song   : {song}  [{flag.uid}]",
        f" Chart  : {level}  platform: {flag.platform}",
        f" Score  : {flag.score}   Acc: {flag.acc:.2f}%   Judge: {flag.judge}",
        f" Miss   : {flag.miss}   Combo: {flag.combo}   HP: {flag.hp}",
        f" Char   : {flag.character_uid} — {char_name}",
        f" Elfin  : {flag.elfin_uid} — {elfin_name}",
        f" Flag   : {flag.rule} [{flag.severity}]  id={flag.flag_id}",
        "-" * 62,
        " Evidence:",
    ]
    for k, v in flag.evidence.items():
        lines.append(f"   - {k}: {v}")
    lines += [
        "-" * 62,
        " Links:",
        f"   - player API : {MOE_API_PLAYER_URL.format(user_id=flag.user_id)}",
        f"   - player page: {MOE_PLAYER_URL.format(user_id=flag.user_id)}",
        f"   - song page  : {MOE_SONG_URL.format(uid=flag.uid)}",
    ]
    url = report_url(flag)
    if url:
        lines.append(f"   - report     : {url}")
    else:
        lines.append("   - report     : <REPORT_URL not configured>")
    lines.append("=" * 62)
    return "\n".join(lines)


def render_remark(flag: Flag, chart: Chart | str | None) -> str:
    """Free-text body for the portal's remark field (also used for --send)."""
    from .portal import build_remark

    if isinstance(chart, str):
        song = chart
    else:
        song = chart.name if chart else flag.uid
    return build_remark(flag, song)


def render_summary(flags: list[Flag], charts: list[Chart], names: Names) -> str:
    index = {c.uid: c for c in charts}
    if not flags:
        return "No flags. Every score on the board looks human."
    lines = [f"{len(flags)} flag(s):", ""]
    for f in flags:
        song = index[f.uid].name if f.uid in index else f.uid
        lines.append(
            f"  [{f.severity:8}] {f.rule:34} {f.nickname} — {song} "
            f"(Lv {index[f.uid].level(f.difficulty) if f.uid in index else '?'}, {f.platform}) "
            f"score={f.score} acc={f.acc:.2f} id={f.flag_id}"
        )
    return "\n".join(lines)
