from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from museac.config import EXEMPT
from museac.detectors import run_detectors
from museac.models import Chart, Names, Play
from museac.scoring import build_model

NAMES = Names(
    characters=[f"char{i}" for i in range(1, 40)],
    elfins=[f"elfin{i}" for i in range(1, 40)],
)
CHART = Chart(uid="0-48", name="Test Song", author="x", album="test",
              levels=("1", "3", "0", "0", "0"))


def make_play(**kw) -> Play:
    base = dict(
        user_id="u1", nickname="player", uid="0-48", difficulty=1, platform="pc",
        score=128020, acc=100.0, miss=0, judge="sss", combo=223,
        character_uid=3, elfin_uid=6, hp=200,
        music_uid="0-48", bms_version="v", object_id="o",
        created_at="", updated_at="",
    )
    base.update(kw)
    return Play(**base)


def test_clean_leaderboard_no_flags():
    plays = [
        make_play(user_id=f"u{i}", score=128020)
        for i in range(10)
    ]
    model = build_model(plays, "0-48", 1)
    flags = run_detectors(plays, model, CHART, NAMES, set())
    assert flags == [], flags


def test_score_over_ceiling_flagged():
    plays = [make_play(user_id=f"u{i}") for i in range(5)]
    plays.append(make_play(user_id="cheater", score=999999, nickname="hax"))
    model = build_model(plays, "0-48", 1)
    flags = run_detectors(plays, model, CHART, NAMES, set())
    rules = {f.rule for f in flags}
    assert "score_over_combo_ceiling" in rules


def test_cluster_ceiling_beats_single_outlier():
    # small legit spread: ceiling follows the top cluster; a lone top only
    # 0.2% above the repeated cluster is kept (gap < poison threshold)
    plays = [make_play(user_id=f"low{i}", score=124195) for i in range(10)]
    plays += [make_play(user_id=f"high{i}", score=127720) for i in range(8)]
    plays.append(make_play(user_id="rare", score=128020))  # rare but legit top
    model = build_model(plays, "0-48", 1)
    ceiling = model.ceiling_for(3, 6, 200, "")
    assert ceiling.score == 128020, ceiling
    # rare legit top == ceiling: not flagged
    flags = run_detectors(plays, model, CHART, NAMES, set())
    assert not any(f.user_id == "rare" for f in flags)
    # cheater 13% over the ceiling: flagged CRITICAL
    plays.append(make_play(user_id="cheater", score=145000))
    model = build_model(plays, "0-48", 1)
    flags = run_detectors(plays, model, CHART, NAMES, set())
    hit = [f for f in flags if f.user_id == "cheater"]
    assert hit and all(f.severity == "CRITICAL" for f in hit), hit


def test_poison_gap_refusal():
    # a lone perfect top 8% above the repeated cluster is refused as a
    # ceiling (poisoning guard) and flagged instead
    plays = [make_play(user_id=f"a{i}", score=100000) for i in range(10)]
    plays += [make_play(user_id=f"b{i}", score=102000) for i in range(5)]
    plays.append(make_play(user_id="poison", score=110000))
    model = build_model(plays, "0-48", 1)
    ceiling = model.ceiling_for(3, 6, 200, "")
    assert ceiling.score == 102000, ceiling
    flags = run_detectors(plays, model, CHART, NAMES, set())
    hit = [f for f in flags if f.user_id == "poison"]
    assert any(f.rule == "score_over_combo_ceiling" for f in hit), hit
    combo_hit = next(f for f in hit if f.rule == "score_over_combo_ceiling")
    assert combo_hit.severity == "HIGH"  # 7.8% over: below CRITICAL_OVER
    # the repeated cluster itself is not flagged
    assert not any(f.user_id.startswith(("a", "b")) for f in flags), flags


def test_chart_ceiling_flags_impossible_score():
    # non-perfect run above the chart-wide perfect ceiling: impossible
    plays = [make_play(user_id=f"u{i}") for i in range(5)]
    plays.append(make_play(user_id="cheater", acc=98.5, judge="ss",
                           score=142000, miss=4))
    model = build_model(plays, "0-48", 1)
    flags = run_detectors(plays, model, CHART, NAMES, set())
    hit = [f for f in flags if f.user_id == "cheater"]
    rules = {f.rule for f in hit}
    assert "score_over_chart_ceiling" in rules, rules
    assert all(f.severity == "CRITICAL" for f in hit), hit


def test_sss_without_perfect_acc_flagged():
    plays = [make_play(user_id=f"u{i}") for i in range(5)]
    plays.append(make_play(user_id="cheater", acc=97.5, judge="sss", score=127000))
    model = build_model(plays, "0-48", 1)
    flags = run_detectors(plays, model, CHART, NAMES, set())
    assert any(f.rule == "judge_sss_without_perfect_acc" for f in flags)


def test_perfect_acc_with_miss_flagged():
    plays = [make_play(user_id=f"u{i}") for i in range(5)]
    plays.append(make_play(user_id="cheater", acc=100.0, miss=3))
    model = build_model(plays, "0-48", 1)
    flags = run_detectors(plays, model, CHART, NAMES, set())
    assert any(f.rule == "perfect_acc_with_miss" for f in flags)


def test_legacy_records_ignored():
    plays = [make_play(user_id=f"u{i}") for i in range(5)]
    legacy = make_play(user_id="old", score=999999, music_uid="", bms_version="")
    model = build_model(plays + [legacy], "0-48", 1)
    flags = run_detectors(plays + [legacy], model, CHART, NAMES, set())
    assert not any(f.user_id == "old" for f in flags)


def test_invalid_character_uid():
    plays = [make_play(user_id=f"u{i}") for i in range(5)]
    plays.append(make_play(user_id="cheater", character_uid=999))
    model = build_model(plays, "0-48", 1)
    flags = run_detectors(plays, model, CHART, NAMES, set())
    assert any(f.rule == "invalid_character_uid" for f in flags)


def test_exempt_player_never_flagged():
    # a lone impossible score from the exempt account is suppressed,
    # while a structural cheater (different rule) is still flagged and
    # the exempt run still participates in the model.
    # The list lives outside the source (data/exempt.txt locally,
    # MUSEAC_EXEMPT in CI): a fresh clone has neither, so seed one —
    # detectors import this very set object, no environment needed.
    if not EXEMPT:
        EXEMPT.add("test exempt account")
    mine_name = next(iter(EXEMPT))
    plays = [make_play(user_id=f"u{i}") for i in range(5)]
    mine = make_play(user_id="me", nickname=mine_name, score=145000)
    other = make_play(user_id="bad", nickname="hax", acc=97.5, judge="sss",
                      score=127000)
    plays += [mine, other]
    model = build_model(plays, "0-48", 1)
    assert model.n_modern == 7  # their run is data, not excluded
    flags = run_detectors(plays, model, CHART, NAMES, set())
    assert any(f.user_id == "bad" for f in flags), flags
    assert not any(f.user_id == "me" for f in flags), flags
    assert not any(f.nickname.casefold() == mine_name.casefold()
                   for f in flags)


def test_perfect_score_low_variance_not_flagged():
    # action bonuses make perfect-run scores vary legitimately: no flag
    plays = [make_play(user_id=f"u{i}", score=s) for i, s in enumerate(
        [128020, 128020, 128020, 127720, 127720, 127720,
         124195, 124195, 124195])]
    model = build_model(plays, "0-48", 1)
    flags = run_detectors(plays, model, CHART, NAMES, set())
    assert not any("consensus" in f.rule or "ceiling" in f.rule for f in flags), flags


def test_combo_over_note_ceiling_flagged():
    # missless cluster at combo 223 pins the note count; a higher combo is
    # impossible no matter the score/acc/judge
    plays = [make_play(user_id=f"u{i}") for i in range(5)]
    plays.append(make_play(user_id="combo_hax", combo=300, nickname="hax2"))
    model = build_model(plays, "0-48", 1)
    flags = run_detectors(plays, model, CHART, NAMES, set())
    hit = [f for f in flags if f.user_id == "combo_hax"]
    assert any(f.rule == "combo_over_note_ceiling" for f in hit), hit
    note_hit = next(f for f in hit if f.rule == "combo_over_note_ceiling")
    assert note_hit.severity == "CRITICAL"  # 300/223 = 1.35x
    # the missless cluster itself is untouched
    assert not any(f.user_id.startswith("u") for f in flags), flags


def test_note_ceiling_poison_refusal():
    # an injected missless combo far above the real FC cluster must not
    # define the note count: the cluster stays the ceiling and the lone
    # top is flagged instead
    plays = [make_play(user_id=f"u{i}", combo=223) for i in range(5)]
    plays.append(make_play(user_id="poison_combo", combo=500, nickname="hax3"))
    model = build_model(plays, "0-48", 1)
    assert model.note_ceiling.score == 223, model.note_ceiling
    flags = run_detectors(plays, model, CHART, NAMES, set())
    hit = [f for f in flags if f.user_id == "poison_combo"]
    assert any(f.rule == "combo_over_note_ceiling" for f in hit), hit
    assert not any(f.user_id.startswith("u") for f in flags), flags


def test_note_ceiling_needs_repeated_cluster():
    # a single missless run alone cannot pin the note count (it could be
    # the injected combo): no combo flag without a repeated cluster
    plays = [make_play(user_id=f"u{i}", miss=2, judge="ss", acc=98.0,
                       combo=200) for i in range(5)]
    plays.append(make_play(user_id="only_fc", combo=223))
    model = build_model(plays, "0-48", 1)
    assert model.note_ceiling.count == 1, model.note_ceiling
    plays.append(make_play(user_id="suspicious", combo=400, miss=1,
                           judge="s", acc=99.0))
    model = build_model(plays, "0-48", 1)
    flags = run_detectors(plays, model, CHART, NAMES, set())
    assert not any(f.rule == "combo_over_note_ceiling" for f in flags), flags


def test_model_ceiling_data_wired():
    # the committed deterministic ceiling (data/chart_ceiling.json) reaches
    # the model; unknown charts simply have no model rule
    model = build_model([], "0-48", 1)
    assert model.model_ceiling >= 128020, model.model_ceiling
    assert build_model([], "no-such-chart", 0).model_ceiling == 0.0


def test_model_ceiling_margin():
    # rows inside the validated +5% band are not flagged; above it the
    # deterministic model says the score is impossible
    plays = [make_play(user_id=f"u{i}") for i in range(5)]
    model = build_model(plays, "0-48", 1)
    model.model_ceiling = 200000.0
    plays.append(make_play(user_id="band", score=209000))  # +4.5%
    flags = run_detectors(plays, model, CHART, NAMES, set())
    assert not any(f.rule == "score_over_model_ceiling" for f in flags), flags

    plays.append(make_play(user_id="impossible", score=211000))  # +5.5%
    model = build_model(plays, "0-48", 1)
    model.model_ceiling = 200000.0
    flags = run_detectors(plays, model, CHART, NAMES, set())
    hit = [f for f in flags if f.rule == "score_over_model_ceiling"]
    assert [f.user_id for f in hit] == ["impossible"], hit
    assert all(f.severity == "CRITICAL" for f in hit), hit
    # the model rule never touches the legit rows of this chart
    assert not any(f.rule == "score_over_model_ceiling"
                   and f.user_id.startswith("u") for f in flags), flags


def test_model_ceiling_missing_data_disables_rule():
    # no ceiling data -> the model rule stays silent, others still run
    plays = [make_play(user_id=f"u{i}") for i in range(5)]
    model = build_model(plays, "0-48", 1)
    model.model_ceiling = 0.0
    plays.append(make_play(user_id="cheater", score=999999))
    flags = run_detectors(plays, model, CHART, NAMES, set())
    assert not any(f.rule == "score_over_model_ceiling" for f in flags), flags
    assert any(f.rule == "score_over_chart_ceiling" for f in flags), flags


def test_ceiling_snapshot_carries_model_ceiling():
    # the site's live check reads c/l/m out of ceilings.json; dropping m
    # would silently blind it to a poisoned observed ceiling
    from museac.scanner import ceiling_entry

    plays = [make_play(user_id=f"u{i}") for i in range(5)]
    model = build_model(plays, "0-48", 1)
    model.model_ceiling = 144765.0
    entry = ceiling_entry(model, plays)
    assert entry["m"] == 144765.0
    assert entry["c"] == model.chart_ceiling.score
    assert entry["l"] == 0                      # every fixture play is modern

    legacy = make_play(user_id="old", score=999999, bms_version="")
    assert ceiling_entry(model, plays + [legacy])["l"] == 999999


if __name__ == "__main__":
    import traceback

    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception:
                failures += 1
                print(f"FAIL {name}")
                traceback.print_exc()
    sys.exit(1 if failures else 0)
