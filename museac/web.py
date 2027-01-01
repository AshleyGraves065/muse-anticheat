from __future__ import annotations

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .config import FLAGS_DIR, PORTAL_REPORT_URL

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _flags_path() -> Path:
    return FLAGS_DIR / "latest.jsonl"


def load_flags() -> list[dict]:
    path = _flags_path()
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def _flag_detail(d: dict) -> dict:
    """Flag row + derived links / remark for the UI."""
    from .models import Chart, Flag
    from .portal import build_remark

    flag = Flag(
        rule=d["rule"], severity=d["severity"], user_id=d["user_id"],
        nickname=d["nickname"], uid=d["uid"], difficulty=d["difficulty"],
        platform=d["platform"], score=d["score"], acc=d["acc"], miss=d["miss"],
        judge=d["judge"], combo=d["combo"], character_uid=d["character_uid"],
        elfin_uid=d["elfin_uid"], hp=d["hp"], evidence=d.get("evidence", {}),
    )
    song = d.get("song", flag.uid)
    chart = Chart(uid=flag.uid, name=song, author="", album="",
                  levels=(str(d.get("level", "?")),) * 5)
    return {
        **d,
        "flag_id": flag.flag_id,
        "remark": build_remark(flag, song),
        "links": {
            "player": f"https://musedash.moe/player/{flag.user_id}",
            "player_api": f"https://api.musedash.moe/player/{flag.user_id}",
            "song": f"https://musedash.moe/music/{flag.uid}",
            "portal": PORTAL_REPORT_URL,
        },
        "chart_label": chart.label(flag.difficulty),
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "museac/1.0"

    def log_message(self, fmt: str, *args: object) -> None:  # silence
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj: object, code: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send(code, body, "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        path = url.path.rstrip("/") or "/"

        if path in ("/", "/index.html"):
            page = STATIC_DIR / "index.html"
            if page.exists():
                self._send(200, page.read_bytes(),
                           "text/html; charset=utf-8")
            else:
                self._send(404, b"index.html missing", "text/plain")
            return

        if path == "/api/flags":
            rows = load_flags()
            q = parse_qs(url.query)
            severity = (q.get("severity") or [""])[0]
            rule = (q.get("rule") or [""])[0]
            needle = (q.get("q") or [""])[0].lower()
            out = []
            for d in rows:
                if severity and d.get("severity") != severity:
                    continue
                if rule and d.get("rule") != rule:
                    continue
                if needle:
                    hay = f"{d.get('nickname','')} {d.get('song','')} " \
                          f"{d.get('uid','')}".lower()
                    if needle not in hay:
                        continue
                out.append(d)
            sev_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
            out.sort(key=lambda r: (sev_rank.get(r.get("severity"), 9),
                                    r.get("rule", "")))
            self._json({
                "flags": out,
                "total": len(rows),
                "fetched_at": _mtime(),
                "portal": PORTAL_REPORT_URL,
            })
            return

        if path.startswith("/api/flag/"):
            fid = path.rsplit("/", 1)[-1]
            for d in load_flags():
                if d.get("flag_id") == fid:
                    self._json(_flag_detail(d))
                    return
            self._json({"error": "not found"}, 404)
            return

        if path == "/api/ceilings":
            p = FLAGS_DIR / "ceilings.json"
            if p.exists():
                self._json(json.loads(p.read_text(encoding="utf-8")))
            else:
                self._json({})
            return

        if path == "/api/history":
            p = FLAGS_DIR / "history.json"
            if p.exists():
                self._json(json.loads(p.read_text(encoding="utf-8")))
            else:
                self._json({"flags": []})
            return

        if path == "/api/stats":
            rows = load_flags()
            by_sev: dict[str, int] = {}
            by_rule: dict[str, int] = {}
            by_platform: dict[str, int] = {}
            players: set[str] = set()
            for d in rows:
                by_sev[d.get("severity", "?")] = \
                    by_sev.get(d.get("severity", "?"), 0) + 1
                by_rule[d.get("rule", "?")] = \
                    by_rule.get(d.get("rule", "?"), 0) + 1
                by_platform[d.get("platform", "?")] = \
                    by_platform.get(d.get("platform", "?"), 0) + 1
                players.add(d.get("user_id", ""))
            self._json({
                "total": len(rows),
                "players": len(players),
                "by_severity": by_sev,
                "by_rule": by_rule,
                "by_platform": by_platform,
                "fetched_at": _mtime(),
            })
            return

        self._send(404, b"not found", "text/plain")


def _mtime() -> float:
    path = _flags_path()
    try:
        return path.stat().st_mtime if path.exists() else 0.0
    except OSError:
        return 0.0


def serve(host: str = "127.0.0.1", port: int = 8080) -> None:
    httpd = ThreadingHTTPServer((host, port), Handler)
    print(f"museac web on http://{host}:{port}  (flags: {_flags_path()})")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
