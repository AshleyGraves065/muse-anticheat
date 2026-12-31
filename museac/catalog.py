from __future__ import annotations

from typing import Any

from .models import Chart


def build_charts(albums: dict[str, Any]) -> list[Chart]:
    charts: list[Chart] = []
    for album_key, album in albums.items():
        if not isinstance(album, dict):
            continue
        album_title = album.get("title") or album_key
        music = album.get("music") or {}
        for uid, m in music.items():
            if not isinstance(m, dict):
                continue
            english = m.get("English") or {}
            name = english.get("name") or m.get("name") or uid
            author = english.get("author") or m.get("author") or ""
            levels = tuple(str(x) for x in (m.get("difficulty") or ["0"] * 5))
            charts.append(
                Chart(uid=str(uid), name=str(name), author=str(author),
                      album=str(album_title), levels=levels)
            )
    charts.sort(key=lambda c: (int(c.uid.split("-")[0]) if c.uid.split("-")[0].isdigit() else 999,
                               int(c.uid.split("-")[1]) if len(c.uid.split("-")) > 1 and c.uid.split("-")[1].isdigit() else 999))
    return charts


def chart_index(charts: list[Chart]) -> dict[str, Chart]:
    return {c.uid: c for c in charts}
