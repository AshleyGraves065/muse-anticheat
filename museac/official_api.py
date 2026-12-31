from __future__ import annotations

import asyncio
from typing import Any

import httpx

from .config import (
    CONCURRENCY,
    GAME_VERSION,
    OFFICIAL_BASE,
    PLATFORM_ENDPOINTS,
    REQUEST_DELAY,
    RETRIES,
    TIMEOUT,
    TOP_LIMIT,
)


class OfficialClient:
    """Direct client for the live Muse Dash leaderboard API."""

    def __init__(self, concurrency: int = CONCURRENCY, delay: float = REQUEST_DELAY):
        self._sem = asyncio.Semaphore(concurrency)
        self._delay = delay
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> OfficialClient:
        self._client = httpx.AsyncClient(timeout=TIMEOUT, http2=False)
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._client:
            await self._client.aclose()

    async def top(
        self, uid: str, difficulty: int, platform: str, limit: int = TOP_LIMIT
    ) -> list[dict[str, Any]]:
        endpoint = PLATFORM_ENDPOINTS[platform]
        params = {
            "music_uid": uid,
            "music_difficulty": str(difficulty + 1),
            "limit": str(limit),
            "offset": "0",
            "version": GAME_VERSION,
            "platform": "musedash.moe",
        }
        url = f"{OFFICIAL_BASE}/{endpoint}/top"
        last_error: Exception | None = None
        for attempt in range(RETRIES):
            try:
                async with self._sem:
                    resp = await self._client.get(url, params=params)
                    if self._delay:
                        await asyncio.sleep(self._delay)
                if resp.status_code >= 500:
                    raise httpx.HTTPStatusError(
                        f"HTTP {resp.status_code}", request=resp.request, response=resp
                    )
                data = resp.json()
                if data.get("code") != 0:
                    raise RuntimeError(f"API code {data.get('code')}: {data.get('msg')}")
                result = data.get("result") or []
                return [r for r in result if r and (r.get("play") or {}).get("score") is not None]
            except (httpx.HTTPError, RuntimeError, ValueError) as e:
                last_error = e
                await asyncio.sleep(0.5 * (attempt + 1))
        raise RuntimeError(f"top({uid},{difficulty},{platform}) failed: {last_error}")
