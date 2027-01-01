from __future__ import annotations

from .config import (
    CHART_CEILING_REL_TOL,
    COMBO_CEILING_REL_TOL,
    COMBO_FEVER_TOL,
    CRITICAL_OVER,
    EXEMPT,
    HP_FLAG,
    MIN_COMBO_SAMPLES,
    MIN_FC_SAMPLES,
    MODEL_CEILING_REL_TOL,
    NOTE_CEILING_TOL,
)
from .models import SEVERITY_ORDER, Chart, Flag, Names, Play
from .scoring import ChartModel


def _add(best: dict[tuple[str, str], Flag], flag: Flag) -> None:
    """One flag per (user, rule); keep the most severe / most over."""
    if flag.nickname.casefold() in EXEMPT:
        # exempt accounts are never reported (their runs still count
        # as data when the ceilings are built)
        return
    key = (flag.user_id, flag.rule)
    prev = best.get(key)
    if prev is None:
        best[key] = flag
        return
    rank = (SEVERITY_ORDER[flag.severity],
            flag.evidence.get("over_by_pct", 0),
            flag.evidence.get("hp", 0))
    prev_rank = (SEVERITY_ORDER[prev.severity],
                 prev.evidence.get("over_by_pct", 0),
                 prev.evidence.get("hp", 0))
    if rank > prev_rank:
        best[key] = flag


def run_detectors(
    plays: list[Play],
    model: ChartModel,
    chart: Chart,
    names: Names,
    acc_exception_chars: set[int] | None = None,
) -> list[Flag]:
    acc_exceptions = acc_exception_chars or set()
    best: dict[tuple[str, str], Flag] = {}

    for p in plays:
        # --- hp sanity: engine invariant, holds for legacy records too ---
        if p.hp > HP_FLAG:
            _add(best, Flag.from_play(
                "hp_over_cap",
                "CRITICAL" if p.hp >= 10_000_000 else "HIGH", p,
                {"hp": p.hp, "cap": HP_FLAG,
                 "note": "engine caps hp at 999999 (heal-stacked "
                         "loadouts legitimately reach it); higher values "
                         "are injected"}))

        if not p.modern:
            # legacy records predate the current schema: acc/judge/uid
            # invariants and score ceilings do not apply to them
            continue

        # --- structural invariants --------------------------------------
        if p.judge == "sss" and p.acc < 100.0:
            _add(best, Flag.from_play(
                "judge_sss_without_perfect_acc", "CRITICAL", p,
                {"judge": p.judge, "acc": p.acc,
                 "rule": "SSS requires 100.00% accuracy"}))
        if p.judge == "sss" and p.miss > 0:
            _add(best, Flag.from_play(
                "judge_sss_with_miss", "CRITICAL", p,
                {"judge": p.judge, "miss": p.miss}))
        if p.acc >= 100.0 and p.miss > 0:
            _add(best, Flag.from_play(
                "perfect_acc_with_miss", "CRITICAL", p,
                {"acc": p.acc, "miss": p.miss}))
        if p.acc >= 100.0 and p.judge in ("a", "b"):
            # acc >= 100 can only judge S or SSS ('s' at 100.00 is a
            # rounding artifact of the stored acc and is not flagged)
            _add(best, Flag.from_play(
                "perfect_acc_wrong_judge", "HIGH", p,
                {"acc": p.acc, "judge": p.judge,
                 "note": "100% acc must judge S/SSS"}))
        if names.characters and not (0 <= p.character_uid <= len(names.characters)):
            _add(best, Flag.from_play(
                "invalid_character_uid", "HIGH", p,
                {"character_uid": p.character_uid,
                 "known_characters": len(names.characters)}))
        if names.elfins and not (0 <= p.elfin_uid <= len(names.elfins) + 1):
            _add(best, Flag.from_play(
                "invalid_elfin_uid", "HIGH", p,
                {"elfin_uid": p.elfin_uid, "known_elfins": len(names.elfins)}))

    # --- score ceilings (modern records only) ---------------------------
    chart_c = model.chart_ceiling
    chart_limit = chart_c.score * (1.0 + CHART_CEILING_REL_TOL) if chart_c.trusted else 0

    # note-count invariant: missless runs pin the chart's note count, so a
    # higher combo is impossible for any legitimate play (validated on FC
    # point-mass charts: 115/183/107/137/254/116/206). The ceiling needs a
    # repeated missless cluster (>= MIN_FC_SAMPLES): a lone top may itself
    # be the injected combo and must never define the invariant.
    note_c = model.note_ceiling
    note_trusted = note_c.trusted and note_c.count >= MIN_FC_SAMPLES
    note_limit = note_c.score * (1.0 + NOTE_CEILING_TOL) if note_trusted else 0

    for p in plays:
        if not p.modern:
            continue

        # --- note-count invariant ---------------------------------------
        if note_trusted and p.combo > note_limit:
            over = p.combo / note_c.score
            _add(best, Flag.from_play(
                "combo_over_note_ceiling",
                "CRITICAL" if over > CRITICAL_OVER else "HIGH", p,
                {"combo": p.combo,
                 "note_ceiling": note_c.score,
                 "missless_cluster": note_c.count,
                 "missless_runs": note_c.n,
                 "over_by": p.combo - note_c.score,
                 "over_by_pct": round((over - 1) * 100, 3),
                 "limit_used": round(note_limit),
                 "note": "missless runs pin the chart's note count; "
                         "a higher combo is impossible"}))

        # chart-wide ceiling: every modern run on this chart, so any
        # exceedance is impossible under legitimate play (measured legit
        # noise <= 1.6% over the observed top cluster)
        if chart_limit and p.score > chart_limit:
            over = p.score / chart_c.score
            _add(best, Flag.from_play(
                "score_over_chart_ceiling",
                "CRITICAL" if over > CRITICAL_OVER else "HIGH", p,
                {"score": p.score,
                 "ceiling": chart_c.score,
                 "ceiling_kind": "chart",
                 "samples": chart_c.n,
                 "over_by": p.score - chart_c.score,
                 "over_by_pct": round((over - 1) * 100, 3),
                 "limit_used": round(chart_limit)}))

        # deterministic model ceiling: chart note features x fitted score
        # rates (scripts/build_ceiling.py). Independent of the leaderboard,
        # so it also catches a repeated cheated cluster that poisons the
        # observed ceiling (0-28_2: two identical injected tops above a
        # 788-row FC cluster). The +5% margin is the validated tolerance
        # (every cached row above it was a confirmed cheat), so an
        # exceedance is always CRITICAL.
        if model.model_ceiling:
            m_limit = model.model_ceiling * (1.0 + MODEL_CEILING_REL_TOL)
            if p.score > m_limit:
                over = p.score / model.model_ceiling
                _add(best, Flag.from_play(
                    "score_over_model_ceiling", "CRITICAL", p,
                    {"score": p.score,
                     "ceiling": round(model.model_ceiling),
                     "ceiling_kind": "model",
                     "over_by": p.score - round(model.model_ceiling),
                     "over_by_pct": round((over - 1) * 100, 3),
                     "limit_used": round(m_limit),
                     "note": "deterministic chart model (note features x "
                             "fitted rates); +5% margin validated on 9.5M "
                             "cached rows with zero false positives"}))

        # band ceiling: same character + elfin + hp + skill, needs enough
        # perfect samples (measured legit spread over ceiling <= 2.5%;
        # imperfect plays get fever headroom)
        c = model.ceiling_for(p.character_uid, p.elfin_uid, p.hp, p.skill)
        if c is None or not c.trusted or c.n < MIN_COMBO_SAMPLES:
            continue
        tol = COMBO_CEILING_REL_TOL if p.perfect else COMBO_FEVER_TOL
        limit = c.score * (1.0 + tol)
        if p.score > limit:
            over = p.score / c.score
            _add(best, Flag.from_play(
                "score_over_combo_ceiling",
                "CRITICAL" if over > CRITICAL_OVER else "HIGH", p,
                {"score": p.score,
                 "ceiling": c.score,
                 "ceiling_kind": "combo",
                 "combo_key": c.key,
                 "ceiling_cluster_count": c.count,
                 "combo_samples": c.n,
                 "over_by": p.score - c.score,
                 "over_by_pct": round((over - 1) * 100, 3),
                 "limit_used": round(limit)}))

    flags = sorted(
        best.values(),
        key=lambda f: (SEVERITY_ORDER[f.severity], f.rule, f.nickname, f.uid),
    )
    return flags
