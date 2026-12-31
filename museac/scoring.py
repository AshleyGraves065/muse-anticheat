from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .config import (
    CHART_POISON_GAP_PCT,
    COMBO_POISON_GAP_PCT,
    MIN_COMBO_SAMPLES,
    NOTE_POISON_GAP_PCT,
)
from .models import Play

# A legitimate spread between loadouts on one chart tops out around 1.49x
# (measured across 143 charts), so anything above 1.5x the next distinct
# score is a lone outlier and must never define a ceiling.
OUTLIER_FACTOR = 1.5

# ---------------------------------------------------------------------------
# Exact in-game scoring formula (reverse-engineered from GameAssembly.dll,
# IL2CPP build sha256 1b32ebb9...; Ghidra decompilation of
# BattleRoleAttributeComponent.CalScore @ 0x180970a40 and friends):
#
#   per note:  score_i = round( (sum(rates) - 4.0) * BattleScore_i * comboMult )
#   comboMult = 1.0 + min( round(combo / 10) * 0.1, cap_config )
#   rates      = 5 config floats (offsets 0x38/0x98/0xd4/0xdc/0xe0 of the
#                battle ScriptableObject; each 1.0 at rest, raised by fever
#                and character/elfin skills)
#   BattleScore_i = MusicData+0xfc (per-note base from the chart config),
#                overridden by MusicData+0x15c when a skill rewrites it
#                (MusicData.ChangeNoteScore: +0x15c = round(+0xfc * rate))
#   final      = TaskStageTarget.GetScore = round(raw_total * config_factor)
#
# Attack path: note hit -> BaseEnemyObjectController.OnControllerAttacked ->
# BattleRoleAttributeComponent.AttackScore -> CalScore -> TaskStageTarget
# .AddScore. The per-note base and the rate/combo caps are runtime configs
# (not recoverable from static assets), so ceilings here stay data-driven;
# the formula bounds *why* a legit score can never exceed base * rates_max
# * comboCap per note.
# ---------------------------------------------------------------------------


@dataclass(slots=True, frozen=True)
class Ceiling:
    """Observed score ceiling for a chart or a loadout group.

    A run still varies with in-run action bonuses, so the ceiling is the
    highest *clustered* score rather than a single lucky record. A lone
    outlier is refused: one cheated record must not become the ceiling and
    hide every later cheat on that chart.
    """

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
    """Highest defensible score.

    Refusal rules, all anti-poisoning (one cheated record must not become
    the ceiling and hide every later cheat):

    * ``poison_next`` (chart level): a lone top more than
      ``poison_gap_pct`` above the *next distinct* score is refused.
      At chart level the legit top is unique (4000 distinct scores) but
      sits within ~1-2% of #2; impossible records jump 20%+.
    * ``poison_gap_pct`` without ``poison_next`` (combo level): a lone
      (count==1) top that far above the best *repeated* cluster is
      refused -- measured legit lone-top gaps within one loadout have
      p99 = 3.2%.
    * any level: a *lone* top more than ``OUTLIER_FACTOR`` above the next
      distinct score is refused (legit loadout spread on one chart tops out
      ~1.49x). A repeated top is never refused this way: a single low
      outlier below a big cluster must not drag the ceiling down.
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
        # band pools: perfects only. Their tops repeat (near-deterministic
        # score) so poison refusal never fires on them, while adding
        # fever-boosted imperfect runs makes every top unique and the
        # refusal then drops the ceiling below legit records. The fever
        # headroom over the perfect ceiling is handled by the detector's
        # separate imperfect tolerance (COMBO_FEVER_TOL).
        chart_scores.append(p.score)
        if p.miss == 0:
            # missless runs: their max combo pins the chart's note count
            miss0_combos.append(p.combo)
        if not p.perfect:
            continue
        exact[(p.character_uid, p.elfin_uid, p.hp, p.skill)].append(p.score)

    # chart ceiling: poison-refused against the next distinct score so a
    # single impossible record cannot define it (KAF7-style lone tops
    # sit >20% above #2; legit #1 sits ~1-2% above #2)
    model.chart_ceiling = _robust_ceiling(
        chart_scores, poison_gap_pct=CHART_POISON_GAP_PCT,
        poison_next=True, key="chart")

    # note ceiling: the missless combo cluster. An injected combo (a lone
    # missless top 10%+ above every other missless run) is refused, and a
    # lone top is never trusted as the note count (MIN_FC_SAMPLES in the
    # detector) -- an injected combo must not define the invariant either.
    model.note_ceiling = _robust_ceiling(
        miss0_combos, poison_gap_pct=NOTE_POISON_GAP_PCT,
        poison_next=True, key="notes")

    # loadout ceilings: same refusal against the next distinct score --
    # within one loadout the top region is often all-distinct, and a
    # best-repeated reference collapses it to a lower cluster
    for key, scores in exact.items():
        model.combo_ceilings[key] = _robust_ceiling(
            scores, poison_gap_pct=COMBO_POISON_GAP_PCT,
            poison_next=True,
            key=(f"char{key[0]} elfin{key[1]} hp={key[2]} "
                 f"skill={key[3]!r}"))

    return model
