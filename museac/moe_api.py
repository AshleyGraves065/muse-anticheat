from __future__ import annotations

from typing import Any

import httpx

from .config import MOE_BASE, TIMEOUT


async def albums(client: httpx.AsyncClient) -> dict[str, Any]:
    resp = await client.get(f"{MOE_BASE}/albums", timeout=TIMEOUT)
    resp.raise_for_status()
    return resp.json()


async def ce(client: httpx.AsyncClient) -> dict[str, Any]:
    resp = await client.get(f"{MOE_BASE}/ce", timeout=TIMEOUT)
    resp.raise_for_status()
    return resp.json()
