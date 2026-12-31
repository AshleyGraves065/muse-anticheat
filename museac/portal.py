from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any

import httpx

from .config import PORTAL_API_BASE, RETRIES, TIMEOUT
from .models import Flag

# portal form platform codes (site radio: "1"=mobile -> payload "phone")
PLATFORM_TO_PORTAL = {"mobile": "phone", "pc": "pc"}

_SCORE_RE = re.compile(r"Score (\d+)")


@dataclass(slots=True)
class TopEntry:
    """One row of the portal's per-song top list (what the form lets you pick)."""

    label: str
    value: str          # obfuscated uid — echoed back as "uid" in the payload
    name: str
    top: int
    user_id: str        # obfuscated user id — echoed back as "user_id"
    score: int          # parsed from label, used to match our flags


class PortalClient:
    """Client for the official PeroPero customer-service portal.

    All endpoints are POST/JSON under ``PORTAL_API_BASE``:

    - ``/album/getList``     albums with song children (value = chart uid)
    - ``/form/getPCTop``     top 50 (Steam)  for song + difficulty
    - ``/form/getPhoneTop``  top 50 (mobile) for song + difficulty
    - ``/form/checkReport``  pre-flight validation before submitting
    - ``/form/getReport``    actual report submission

    The site's slide puzzle is enforced entirely client-side (no server
    token in the payload), so the browser and this client send the same
    body. ``checkReport`` then ``getReport`` mirrors the site's own flow.
    """

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> PortalClient:
        self._client = httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True)
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._client:
            await self._client.aclose()

    async def _post(self, path: str, payload: dict[str, Any] | None = None) -> Any:
        if self._client is None:
            raise RuntimeError("PortalClient not opened")
        last: Exception | None = None
        for attempt in range(RETRIES):
            try:
                r = await self._client.post(
                    f"{PORTAL_API_BASE}{path}", json=payload if payload is not None else {}
                )
                r.raise_for_status()
                # /form/checkReport answers text/plain "OK"
                try:
                    return r.json()
                except ValueError:
                    return {"status": True, "raw": r.text}
            except (httpx.HTTPError, ValueError) as e:
                last = e
                await asyncio.sleep(0.5 * (attempt + 1))
        raise RuntimeError(f"portal {path} failed: {last}")

    async def albums(self) -> list[dict[str, Any]]:
        return await self._post("/album/getList")

    async def top(self, platform: str, uid: str, moe_diff: int) -> list[TopEntry]:
        endpoint = "/form/getPhoneTop" if platform == "mobile" else "/form/getPCTop"
        rows = await self._post(endpoint, {"difficulty": moe_diff + 1, "uid": uid})
        entries: list[TopEntry] = []
        for row in rows or []:
            label = str(row.get("label") or "")
            m = _SCORE_RE.search(label)
            entries.append(
                TopEntry(
                    label=label,
                    value=str(row.get("value") or ""),
                    name=str(row.get("name") or ""),
                    top=int(row.get("top") or 0),
                    user_id=str(row.get("user_id") or ""),
                    score=int(m.group(1)) if m else 0,
                )
            )
        return entries

    async def check_report(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._post("/form/checkReport", payload)

    async def submit_report(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._post("/form/getReport", payload)


def album_for(albums: list[dict[str, Any]], uid: str) -> str:
    """Album ``value`` that contains the chart ``uid`` (portal payload field)."""
    for album in albums:
        for child in album.get("children") or []:
            if child.get("value") == uid:
                return str(album.get("value") or "")
    return ""


def match_top(entries: list[TopEntry], flag: Flag) -> TopEntry | None:
    """Locate the flagged player inside the portal top list.

    The form only allows picking a name that the portal itself returns, so a
    report can only be filed when our flagged record shows up in the top 50.
    """
    for e in entries:
        if e.name == flag.nickname and e.score == flag.score:
            return e
    for e in entries:
        if e.name == flag.nickname:
            return e
    return None


def build_payload(
    flag: Flag, album: str, entry: TopEntry, remark: str
) -> dict[str, Any]:
    """Payload identical to what the site sends after the puzzle passes."""
    return {
        "album": album,
        "diff": flag.difficulty + 1,
        "name": entry.name,
        "platform": PLATFORM_TO_PORTAL.get(flag.platform, flag.platform),
        "remark": remark,
        "song": flag.uid,
        "top": entry.top,
        "uid": entry.value,
        "user_id": entry.user_id,
        "photo": [],
        "video": [],
    }


def build_remark(flag: Flag, song: str) -> str:
    """Compact English evidence line for the portal's free-text field."""
    evidence = "; ".join(f"{k}={v}" for k, v in flag.evidence.items())
    lines = [
        f"[Anticheat] Suspected cheated score: {flag.rule} ({flag.severity}).",
        f"Player {flag.nickname} on '{song}' [{flag.uid}] "
        f"(score {flag.score}, acc {flag.acc:.2f}%, judge {flag.judge}, "
        f"miss {flag.miss}).",
    ]
    if evidence:
        lines.append(f"Evidence: {evidence}.")
    lines.append(
        f"Loadout: char {flag.character_uid} / elfin {flag.elfin_uid}; "
        f"HP {flag.hp}."
    )
    return " ".join(lines)
