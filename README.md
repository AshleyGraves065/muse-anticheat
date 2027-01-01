# muse-anticheat

Muse Dash leaderboard anticheat — scans the official servers, models the
maximum plausible score per chart from perfect-run consensus, flags anything
that cannot legitimately exist, and files evidence-based reports on the
official PeroPero customer-service portal.

**Live dashboard:** https://ashleygraves065.github.io/muse-anticheat/

## How it works

1. **Fetch** — pulls the live leaderboard (top 2000) for every chart and
   difficulty, both `mobile` and `pc`, straight from
   `prpr-muse-dash.peropero.net` (same source musedash.moe crawls).
2. **Model** — for each chart+difficulty, builds a **data-driven ceiling**:
   - *chart ceiling* — robust max over **every modern run** of the chart,
     poison-refused against the **next distinct** score: a lone top more
     than 5% above #2 is discarded (legit #1 sits ~1-2% above #2;
     impossible records jump 20%+). Dense pools, so the top region being
     all-distinct is normal and never collapses the ceiling.
   - *band ceilings* — per `(character, elfin, hp, skill)` over the
     chart's **perfect runs**, same next-distinct refusal (5%). The key
     separates the score bands (they correlate with hp/skill); pools
     whose top repeats are stable against poisoning by construction.
   - Score is **not monotone in accuracy** (fever/gauge mechanics: a 99%
     run can beat a 100% run of the same band by ~5%), so imperfect
     plays get their own tolerance (`COMBO_FEVER_TOL`).
   Legacy records (`bms_version` empty) predate the scoring schema and are
   excluded from ceilings; the HP invariant applies to every record
   (engine scale, same for legacy). The engine caps hp at **999999**
   (heal-stacked loadouts legitimately reach it) — anything above is
   injected (observed 2.1e9, 143130464, 99614720...).
3. **Flag** — rule pack:
   - `score_over_chart_ceiling` / `score_over_combo_ceiling` (relative
     tolerance 2% / 3% perfect + 8% imperfect, n>=3 band samples,
     >10% over → CRITICAL)
   - `score_over_model_ceiling` — the deterministic chart model (note
      features from the game bundles × per-loadout score rates fitted on
      clustered FC runs, `scripts/build_ceiling.py` →
      `data/chart_ceiling.json`). Independent of the leaderboard, so it
      also fires when a repeated cheated cluster poisons the observed
      ceiling; margin +5% validated on 9.5M rows with zero false
      positives → always CRITICAL
    - `combo_over_note_ceiling` — the note-count invariant: missless
      runs pin the chart's true note count (FC combos are point masses,
      e.g. 1833/1833 @115), so any higher combo is impossible. The
      ceiling is the poison-refused missless combo cluster and needs a
      repeated cluster (>=2 missless runs) — a lone top may itself be
      the injected combo and never defines the invariant; >10% over →
      CRITICAL
   - `judge_sss_with_miss`, `perfect_acc_with_miss`, `judge_sss_without_perfect_acc`
   - `perfect_acc_wrong_judge` (acc-boost characters handled separately)
   - `invalid_character_uid`, `invalid_elfin_uid`, `hp_over_cap`
   - legacy records are excluded from acc/judge/uid invariants, not flagged
4. **Report** — three tiers:
   - `report <flag_id>` / `report --all` — evidence block + links
   - `report <flag_id> --dry-run` — read-only: which selected flags are
      actually sendable (the form only names a player the portal returns
      in `/form/getPCTop` / `getPhoneTop`, i.e. a chart's top 50; lower
      has no row to file against)
   - `report <flag_id> --send` — files the report on the official portal
     (`service.peropero.net`, endpoints `/form/checkReport` then
     `/form/getReport`), mirroring the site's own flow. The daily
      workflow runs it automatically for every flag the portal can
      name (top-50 row); `checkReport` refuses users already under
      investigation, so a case is never filed twice. Locally it
      stays opt-in (`--send`).
   - portal redirect `https://service.peropero.net/#/report` for anything
     the form can't pre-fill (the form is a hash route and has no URL
     prefill; pick platform / song / difficulty / player and paste the
     remark).
5. **Live player check** — the dashboard's 🔍 check player box queries
   `api.musedash.moe` directly from the browser (CORS-reflecting), so
   *any* player can be looked up, not only flagged ones:
   - name search (`/search/<substring>`) → pick a player → full play
     history (`/player/<uid>`)
   - verdict: 🚩 **FLAGGED** (matches a known flag), ⚠ **SUSPECT**
     (a live score sits >2% over the last scan's chart ceiling, or >5%
     over the deterministic model ceiling),
     ✅ **NOT DETECTED** (no signal — an honest "nothing found", not a
     certificate of innocence)
   - the live pass only covers score ceilings; miss/judge/combo/HP rules
     need leaderboard fields and run in the daily scan. Ceilings are
     exported to `ceilings.json` (`c` = modern ceiling, `l` = best legacy
     score, legacy records sit outside the model, `m` = deterministic
     model ceiling — catches a repeated cheated cluster that
     pushed `c` above any real score).
    - **see history** button: every chart where this player was ever
      flagged, served by `history.json` — the cumulative union of the
      committed seed (`data/flag_history.json`), the history deployed on
      Pages and the current scan. Each line carries `first`/`last` scan
      stamps; flags gone from the leaderboard read `removed`
      (`active: false`) instead of disappearing from the record.

## Usage

```bash
cd muse-anticheat

# full scan (all charts, both platforms, uses cache)
python -m museac scan

# quick probe on a few charts
python -m museac scan --uid 0-48,13-5,92-0 --limit-charts 3

# re-run detectors on cached data (no network for ranks)
python -m museac analyze

# flags table + reports
python -m museac list
python -m museac report <flag_id>
python -m museac report --all            # render every flag
python -m museac report --all --send     # file them on the official portal
```

Cache lives in `data/cache/`, flags in `data/flags/` (`latest.jsonl`).

## Config

`museac/config.py` — detector thresholds (`CHART_CEILING_REL_TOL`,
`COMBO_CEILING_REL_TOL`, `COMBO_FEVER_TOL`, `CHART_POISON_GAP_PCT`,
`COMBO_POISON_GAP_PCT`, `HP_FLAG`, ...), portal
endpoints (`PORTAL_API_BASE`, `PORTAL_REPORT_URL`) and `REPORT_SEND_DELAY`
(seconds between automated submissions).

## Tests

```bash
python tests/test_detectors.py     # detector unit tests
python tests/test_history.py       # flag history merge tests
python test_portal.py              # portal read-only integration check
```
