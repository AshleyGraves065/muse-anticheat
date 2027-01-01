from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
FLAGS_DIR = DATA_DIR / "flags"

OFFICIAL_BASE = "https://prpr-muse-dash.peropero.net/musedash/v1"
MOE_BASE = "https://api.musedash.moe"
GAME_VERSION = "5.8.0"

PLATFORMS = ("mobile", "pc")
PLATFORM_ENDPOINTS = {"mobile": "leaderboard", "pc": "pcleaderboard"}
TOP_LIMIT = 2000

CONCURRENCY = 4
REQUEST_DELAY = 0.15
RETRIES = 3
TIMEOUT = 20.0

# --- detector thresholds -------------------------------------------------
# measured legit noise: chart ceiling +1.6%, combo ceiling +2.5%
CHART_CEILING_REL_TOL = 0.02
COMBO_CEILING_REL_TOL = 0.03
# fever/gauge lets a no-miss imperfect run beat its band's perfect ceiling
# by ~5.5% (measured on 96-0/2) -> imperfect runs get separate headroom
COMBO_FEVER_TOL = 0.08
MIN_COMBO_SAMPLES = 3
# anti-poison: refuse a lone perfect top this far above the best repeated
# cluster (measured legit lone-top gaps: p99 = 3.2%)
COMBO_POISON_GAP_PCT = 5.0
# same refusal at chart level: one cheated record must not define the max
CHART_POISON_GAP_PCT = 5.0
CRITICAL_OVER = 1.10  # ratio over any ceiling -> CRITICAL
# --- note-count invariant ------------------------------------------------
# missless (miss==0) runs end at combo == the chart's true note count
# (validated: FC combos are point masses, e.g. 1833/1833 @115)
NOTE_CEILING_TOL = 0.02
# a lone top may be an injected combo -> never trusted alone
MIN_FC_SAMPLES = 2
# observed injected tops sit +10.8% / +21.7% / +69.6% over the FC cluster
NOTE_POISON_GAP_PCT = 10.0
# the engine caps hp at 999999 (heal-stacks reach it: missless 999633);
# above = injected (2.1e9, 143130464, 99614720, 8888/999999-style)
HP_FLAG = 999999

# --- deterministic model ceiling ------------------------------------------
# per-chart predicted max (chart note features x fitted per-loadout score
# rates, scripts/build_ceiling.py -> data/chart_ceiling.json). Independent
# of the leaderboard, so it also fires when a repeated cheated cluster
# poisons the observed ceiling. Margin validated on 9.5M cached rows:
# every row above +5% was a confirmed cheat, legit spread stayed below.
MODEL_CEILING_REL_TOL = 0.05

# --- exempt accounts -----------------------------------------------------
# never turned into a report, kept OUT of source: data/exempt.txt +
# MUSEAC_EXEMPT env (published code and the web API never contain the
# list). Their runs still count as data for ceilings, they just never
# produce a report.
def _load_exempt() -> set[str]:
    names: set[str] = set()
    env = os.environ.get("MUSEAC_EXEMPT", "")
    names.update(n.strip() for n in env.split(",") if n.strip())
    wl = DATA_DIR / "exempt.txt"
    if wl.exists():
        for line in wl.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                names.add(line)
    return {n.casefold() for n in names}


EXEMPT = _load_exempt()

# --- report --------------------------------------------------------------
# PeroPero customer-service portal (official site footer -> service.
# peropero.net); the form is a hash route: /report 404s and it has no url
# prefill, so redirect params carry nothing. Auto-submission goes through
# the portal API instead (see museac.portal).
PORTAL_API_BASE = "https://service.peropero.net:4396/api"
PORTAL_REPORT_URL = "https://service.peropero.net/#/report"
# deployed dashboard; export merges its history.json with each new scan
PAGES_BASE = "https://ashleygraves065.github.io/muse-anticheat/"
REPORT_URL = PORTAL_REPORT_URL
# query params appended to REPORT_URL, .format(**flag) style
REPORT_PARAMS: dict[str, str] = {}
# seconds between automated portal submissions
REPORT_SEND_DELAY = 3.0
MOE_PLAYER_URL = "https://musedash.moe/player/{user_id}"
MOE_API_PLAYER_URL = "https://api.musedash.moe/player/{user_id}"
MOE_SONG_URL = "https://musedash.moe/music/{uid}"
