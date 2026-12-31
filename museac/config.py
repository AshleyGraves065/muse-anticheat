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
# score may sit this far above the chart-wide robust perfect ceiling
# (measured: legit non-perfect noise tops out ~1.6% over the chart ceiling)
CHART_CEILING_REL_TOL = 0.02
# combo ceilings are tighter; measured legit spread over the combo ceiling
# is <=2.5% (n>=3 perfect samples)
COMBO_CEILING_REL_TOL = 0.03
# fever/gauge mechanics let a no-miss imperfect run beat the perfect
# ceiling of the same band by up to ~5.5% (measured on 96-0/2), so
# imperfect plays get their own headroom
COMBO_FEVER_TOL = 0.08
# a combo ceiling needs this many perfect samples to be trusted
MIN_COMBO_SAMPLES = 3
# anti-poisoning: refuse a lone (count==1) perfect top that sits more than
# this % above the best repeated cluster of the same combo
# (measured legit lone-top gaps: p99 = 3.2%)
COMBO_POISON_GAP_PCT = 5.0
# same refusal for the chart-wide ceiling: one cheated record must not
# define the chart ceiling (measured: legit tops are repeated clusters)
CHART_POISON_GAP_PCT = 5.0
# over this ratio above any ceiling -> CRITICAL
CRITICAL_OVER = 1.10
# --- note-count invariant (combo ceiling) -------------------------------
# a missless (miss==0) modern run ends with combo == the chart's true note
# count (validated: FC combos are point masses, e.g. 1833/1833 @115), so
# any combo above it is impossible under legitimate play
NOTE_CEILING_TOL = 0.02
# a note ceiling needs at least this many missless runs sharing the top
# combo (a lone top may be an injected combo, so it is never trusted alone)
MIN_FC_SAMPLES = 2
# anti-poisoning for the missless pool: refuse a lone missless top that far
# above the next distinct missless combo (observed injected tops sit
# +10.8%, +21.7% and +69.6% over the real FC cluster)
NOTE_POISON_GAP_PCT = 10.0
# hp sanity cap: the engine itself caps hp at 999999 -- heal-stacked
# loadouts (e.g. Marija Little Devil / Lilith) legitimately reach it
# (observed missless run at 999633). Anything above is injected
# (observed 2.1e9, 143130464, 99614720, 8888/999999-style payloads).
HP_FLAG = 999999

# --- exempt accounts -----------------------------------------------------
# accounts whose runs are never turned into a report. Deliberately kept
# OUT of the source: read from data/exempt.txt (one name per line,
# '#' comments) and/or the MUSEAC_EXEMPT env var (comma-separated),
# so sharing or publishing the code never exposes the list. The web
# dashboard never serves it either (it is not in any API response).
# Their runs still COUNT as data for ceilings -- they just never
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
# Official PeroPero customer-service portal (found in the official site's
# footer: "Feedback/客服支持" -> https://service.peropero.net).
# The report form is a hash route: /report 404s, the working URL is
# https://service.peropero.net/#/report — it has NO url prefill support, so
# the redirect target carries no query params. Auto-submission goes through
# the portal API instead (see museac.portal).
PORTAL_API_BASE = "https://service.peropero.net:4396/api"
PORTAL_REPORT_URL = "https://service.peropero.net/#/report"
REPORT_URL = PORTAL_REPORT_URL
# query params appended to REPORT_URL, .format(**flag) style
REPORT_PARAMS: dict[str, str] = {}
# seconds between automated portal submissions
REPORT_SEND_DELAY = 3.0
MOE_PLAYER_URL = "https://musedash.moe/player/{user_id}"
MOE_API_PLAYER_URL = "https://api.musedash.moe/player/{user_id}"
MOE_SONG_URL = "https://musedash.moe/music/{uid}"
