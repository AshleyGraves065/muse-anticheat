from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import lru_cache

from .config import (
    CHART_POISON_GAP_PCT,
    COMBO_POISON_GAP_PCT,
    DATA_DIR,
    MIN_COMBO_SAMPLES,
    NOTE_POISON_GAP_PCT,
)
from .models import Play

# legit loadout spread on one chart tops out at 1.49x (143 charts) --
# above 1.5x the next distinct score is a lone outlier, never a ceiling
OUTLIER_FACTOR = 1.5


@lru_cache(maxsize=1)
def _model_ceilings() -> dict[str, float]:
    """data/chart_ceiling.json -- deterministic per-chart predicted max,
    built by scripts/build_ceiling.py from the chart note features
    (data/chart_features.jsonl) and the cached leaderboard."""
    path = DATA_DIR / "chart_ceiling.json"
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: float(v) for k, v in raw.items() if v}


def model_ceiling_for(uid: str, difficulty: int) -> float | None:
    """Predicted max score of this chart under legitimate play, if modelled."""
    return _model_ceilings().get(f"{uid}_{difficulty}")

# ---------------------------------------------------------------------------
# Exact in-game scoring (Ghidra decompilation of GameAssembly.dll, IL2CPP
# build sha256 1b32ebb9..., BattleRoleAttributeComponent.CalScore @
# 0x180970a40):
#
#   score_i    = round( (sum(rates) - 4.0) * BattleScore_i * comboMult )
#   comboMult  = 1.0 + min( round(combo / 10) * 0.1, cap_config )
#   rates      = 5 floats at 0x38/0x98/0xd4/0xdc/0xe0 of the battle
#                ScriptableObject (1.0 at rest, raised by fever/skills)
#   BattleScore_i = MusicData+0xfc, overridden by +0x15c on skill rewrite
#                (ChangeNoteScore: +0x15c = round(+0xfc * rate))
#   final      = TaskStageTarget.GetScore = round(raw_total * config_factor)
#
# Hit path: note -> OnControllerAttacked -> AttackScore -> CalScore ->
# TaskStageTarget.AddScore. Base and caps are runtime ScriptableObject
# data (absent from shipped assets): ceilings stay data-driven, the
# formula only bounds a legit score at base * max_rates * comboCap/note.
# ---------------------------------------------------------------------------


@dataclass(slots=True, frozen=True)
class Ceiling:
    """Highest *clustered* score -- a lucky single record never defines it:
    one cheated top must not become the ceiling and hide later cheats."""

    score: int = 0        # robust ceiling (outliers refused)
    count: int = 0        # samples sitting exactly at the ceiling
    n: int = 0            # samples behind this ceiling
    max_observed: int = 0  # plain max, may itself be the refused outlier
    key: str = ""         # group key that produced this ceiling

    @property
    def trusted(self) -> bool:
        return self.score > 0


def _robust_ceiling(scores: list[int], poison_gap_pct: float | None = None,
                    key: str = "", poison_next: bool = False) -> Ceiling:
    """Highest defensible score -- anti-poisoning: one cheated record must
    never become the ceiling and hide every later cheat.

    * ``poison_next`` (chart level): a lone top >``poison_gap_pct`` above
      the *next distinct* score is refused (legit #1 sits 1-2% above #2,
      impossible records jump 20%+).
    * ``poison_gap_pct`` alone (combo level): a lone top that far above
      the best *repeated* cluster is refused (legit lone-top p99 = 3.2%).
    * always: a *lone* top >``OUTLIER_FACTOR`` over the next distinct
      score is refused -- but never a repeated top (a lone low outlier
      must not drag the ceiling down).
    """
    if not scores:
        return Ceiling(key=key)
    counts = Counter(scores)
    ordered = sorted(counts, reverse=True)
    top = ordered[0]

    if poison_gap_pct and counts[top] == 1 and len(ordered) >= 2:
        if poison_next:
            ref = ordered[1]
        else:
            ref = next((s for s in ordered[1:] if counts[s] >= 2), None)
        if ref is not None and top > ref * (1 + poison_gap_pct / 100):
            top = ref

    if (top == ordered[0] and counts[top] == 1 and len(ordered) >= 2
            and top > OUTLIER_FACTOR * ordered[1]):
        top = ordered[1]

    return Ceiling(score=top, count=counts[top], n=len(scores),
                   max_observed=ordered[0], key=key)


@dataclass(slots=True)
class ChartModel:
    uid: str
    difficulty: int
    # loadout band: same character, elfin, hp AND skill variant -- score
    # bands separate by hp/skill when undamaged, and miss>0 runs (which
    # drain hp into per-run noise) are excluded from the pools
    combo_ceilings: dict[tuple[int, int, int, str], Ceiling] = field(
        default_factory=dict)
    chart_ceiling: Ceiling = Ceiling()
    # missless-run combo cluster == the chart's true note count; combo
    # above it is impossible (see NOTE_* in config)
    note_ceiling: Ceiling = Ceiling()
    # deterministic predicted max from the chart model (0.0 = not modelled)
    model_ceiling: float = 0.0
    n_plays: int = 0
    n_modern: int = 0
    n_perfect: int = 0
    max_hp: int = 0
    max_combo: int = 0

    def ceiling_for(self, character_uid: int, elfin_uid: int, hp: int,
                    skill: str) -> Ceiling | None:
        """Ceiling of this loadout band, if it has enough samples."""
        c = self.combo_ceilings.get(
            (character_uid, elfin_uid, hp, skill))
        if c is not None and c.trusted and c.n >= MIN_COMBO_SAMPLES:
            return c
        return None


def build_model(plays: list[Play], uid: str, difficulty: int) -> ChartModel:
    model = ChartModel(uid=uid, difficulty=difficulty)
    model.n_plays = len(plays)
    model.model_ceiling = model_ceiling_for(uid, difficulty) or 0.0

    exact: dict[tuple[int, int, int, str], list[int]] = defaultdict(list)
    chart_scores: list[int] = []
    miss0_combos: list[int] = []

    for p in plays:
        model.max_hp = max(model.max_hp, p.hp)
        model.max_combo = max(model.max_combo, p.combo)
        if not p.modern:
            # legacy scores live on a different scale: never let them
            # define a ceiling
            continue
        model.n_modern += 1
        if p.perfect:
            model.n_perfect += 1
        # band pools: perfects only -- their tops repeat (near-deterministic
        # score), so poison refusal never fires; fever-boosted imperfect
        # runs would make every top unique and collapse the ceiling.
        # Fever headroom over the perfect ceiling = COMBO_FEVER_TOL.
        chart_scores.append(p.score)
        if p.miss == 0:
            # missless runs: their max combo pins the chart's note count
            miss0_combos.append(p.combo)
        if not p.perfect:
            continue
        exact[(p.character_uid, p.elfin_uid, p.hp, p.skill)].append(p.score)

    # poison-refused vs the next distinct score: a lone impossible top
    # (KAF7-style, >20% over #2) must not define the max
    model.chart_ceiling = _robust_ceiling(
        chart_scores, poison_gap_pct=CHART_POISON_GAP_PCT,
        poison_next=True, key="chart")

    # missless combo cluster pins the note count; a lone top may be an
    # injected combo, so MIN_FC_SAMPLES guards the invariant (detectors)
    model.note_ceiling = _robust_ceiling(
        miss0_combos, poison_gap_pct=NOTE_POISON_GAP_PCT,
        poison_next=True, key="notes")

    # per-loadout: tops are often all-distinct, so the refusal compares
    # against the best *repeated* cluster instead of the next distinct
    for key, scores in exact.items():
        model.combo_ceilings[key] = _robust_ceiling(
            scores, poison_gap_pct=COMBO_POISON_GAP_PCT,
            poison_next=True,
            key=(f"char{key[0]} elfin{key[1]} hp={key[2]} "
                 f"skill={key[3]!r}"))

    return model
