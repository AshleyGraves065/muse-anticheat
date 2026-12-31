from __future__ import annotations

import asyncio
import json

from museac.models import Flag
from museac.portal import PortalClient, album_for, match_top


def load_flags() -> list[dict]:
    rows = []
    for line in open("data/flags/latest.jsonl", encoding="utf-8"):
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


async def main() -> None:
    rows = load_flags()
    print(f"flags: {len(rows)}")
    async with PortalClient() as portal:
        albums = await portal.albums()
        print(f"albums: {len(albums)}")

        # unique (platform, uid, diff) groups
        groups: dict[tuple, list[dict]] = {}
        for r in rows:
            groups.setdefault((r["platform"], r["uid"], r["difficulty"]), []).append(r)

        print(f"groups: {len(groups)}")
        for (platform, uid, diff), items in sorted(groups.items()):
            album = album_for(albums, uid)
            entries = await portal.top(platform, uid, diff)
            song = items[0].get("song", uid)
            print(f"\n{platform} {uid}/{diff} ({song}) album={album!r} top={len(entries)}")
            for r in items:
                flag = Flag(
                    rule=r["rule"], severity=r["severity"], user_id=r["user_id"],
                    nickname=r["nickname"], uid=r["uid"], difficulty=r["difficulty"],
                    platform=r["platform"], score=r["score"], acc=r["acc"],
                    miss=r["miss"], judge=r["judge"], combo=r["combo"],
                    character_uid=r["character_uid"], elfin_uid=r["elfin_uid"],
                    hp=r["hp"], evidence=r.get("evidence", {}),
                )
                e = match_top(entries, flag)
                if e:
                    print(f"  MATCH {r['flag_id']} {flag.nickname} "
                          f"score={flag.score} -> top={e.top} entry_score={e.score}")
                else:
                    print(f"  MISS  {r['flag_id']} {flag.nickname} "
                          f"score={flag.score} (not in top-50)")
            await asyncio.sleep(0.3)


asyncio.run(main())
